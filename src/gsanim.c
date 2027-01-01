#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "CH58x_common.h"
#include "ISP583.h"

#include "gsanim.h"
#include "leddrv.h"

/* Single 4-byte-aligned staging buffer for streaming flash writes & live RX.
 * 384 bytes holds a full 367-byte G64F packet; flash writes still flush in 256 B pages. */
static uint32_t gs_page_buf[384 / 4];
static uint16_t gs_page_fill;
static uint32_t gs_flash_off;
static uint32_t gs_rx_pos;
static uint32_t gs_rx_total;
static uint8_t  gs_rx_active;
static uint8_t  gs_rx_hdr_valid;
static uint8_t  gs_rx_is64;
static uint8_t  gs_live_active;
static uint8_t  gs_live_kind; /* 0=G16F, 1=G64F, 2=G64W, 3=G16W, 4=G04W, 5=GH4W, 6=G01W */
static uint16_t gs_live_fill;
static uint8_t  gs_live_rx_px[GS64_FRAME_BYTES];
static volatile uint8_t gs_live_rx_kind;
static volatile uint8_t gs_live_rx_slot;
static volatile uint8_t gs_live_rx_slots[4];
static volatile uint8_t gs_live_rx_seq;
static volatile uint8_t gs_live_rx_flags;
static volatile uint8_t gs_live_unpack_pending;

/* Playback state */
static uint8_t  gs_playing;
static uint8_t  gs_playing_is64;
static uint16_t gs_frame_count;
static uint16_t gs_default_delay;
static uint16_t gs_frame_idx;

/* Returns 0 = invalid, 1 = valid G16A (4bpp), 2 = valid G64A (6bpp). */
static int gs_header_valid(const gs_anim_hdr_t *hdr)
{
	int is64;
	if (memcmp(hdr->magic, GS_ANIM_MAGIC, 4) == 0)
		is64 = 0;
	else if (memcmp(hdr->magic, GS64_ANIM_MAGIC, 4) == 0)
		is64 = 1;
	else
		return 0;
	if (hdr->version != GS_ANIM_VERSION)
		return 0;
	uint16_t max_f = is64 ? (uint16_t)GS64_MAX_FRAMES : (uint16_t)GS_MAX_FRAMES;
	uint32_t rec = is64 ? (uint32_t)GS64_FRAME_RECORD : (uint32_t)GS_FRAME_RECORD;
	if (hdr->frame_count == 0 || hdr->frame_count > max_f)
		return 0;
	uint32_t expected = (uint32_t)sizeof(gs_anim_hdr_t)
	                  + (uint32_t)hdr->frame_count * rec;
	if (hdr->total_bytes != expected || expected > GS_FLASH_MAX_BYTES)
		return 0;
	return is64 ? 2 : 1;
}

static int gs_flush_page(void)
{
	uint8_t *pb = (uint8_t *)gs_page_buf;

	if (gs_page_fill == 0)
		return 0;
	if (gs_flash_off + EEPROM_PAGE_SIZE > GS_FLASH_MAX_BYTES)
		return -2;

	if (gs_page_fill < EEPROM_PAGE_SIZE)
		memset(pb + gs_page_fill, 0xFF, EEPROM_PAGE_SIZE - gs_page_fill);

	/* Keep offset 0..3 erased (0xFF) until the entire upload commits */
	if (gs_flash_off == 0)
		memset(pb, 0xFF, 4);

	uint32_t irqs;
	int err = 0;

	SYS_DisableAllIrq(&irqs);
	leds_releaseall();
	if (EEPROM_ERASE(gs_flash_off, EEPROM_PAGE_SIZE))
		err = -3;
	else if (EEPROM_WRITE(gs_flash_off, gs_page_buf, EEPROM_PAGE_SIZE))
		err = -4;
	SYS_RecoverIrq(irqs);
	if (err)
		return err;

	gs_flash_off += EEPROM_PAGE_SIZE;
	gs_page_fill = 0;
	return 0;
}

static void gs_rx_reset(void)
{
	gs_page_fill = 0;
	gs_flash_off = 0;
	gs_rx_pos = 0;
	gs_rx_total = 0;
	gs_rx_hdr_valid = 0;
	gs_rx_is64 = 0;
	gs_live_active = 0;
	gs_live_kind = 0;
	gs_live_fill = 0;
	gs_rx_active = 1;
}

void gs_rx_abort(void)
{
	gs_rx_active = 0;
	gs_rx_hdr_valid = 0;
	gs_rx_is64 = 0;
	gs_live_active = 0;
	gs_live_kind = 0;
	gs_live_fill = 0;
	gs_page_fill = 0;
	gs_flash_off = 0;
	gs_rx_pos = 0;
	gs_rx_total = 0;
}

uint8_t gs_rx_is_active(void)
{
	return gs_rx_active;
}

uint32_t gs_rx_bytes(void)
{
	return gs_rx_pos;
}

void gs_live_discard_pending(void)
{
	gs_live_unpack_pending = 0;
}

void gs_live_process_pending(void)
{
	while (gs_live_unpack_pending) {
		PFIC_DisableIRQ(USB_IRQn);
		uint8_t kind = gs_live_rx_kind;
		uint8_t slot = gs_live_rx_slot;
		uint8_t seq = gs_live_rx_seq;
		uint8_t flags = gs_live_rx_flags;

		if (kind >= 4) {
			uint8_t slots[4] = {
				gs_live_rx_slots[0], gs_live_rx_slots[1],
				gs_live_rx_slots[2], gs_live_rx_slots[3]
			};
			uint8_t fmt = (kind == 4) ? GS_WALL_FMT_2BPP
			            : (kind == 5) ? GS_WALL_FMT_H4BPP
			                          : GS_WALL_FMT_1BPP;
			gs_wall_packed_received(fmt, seq, slots, gs_live_rx_px);
		} else if (kind >= 2) {
			gs_wall_packet_received(slot, seq, flags, kind == 2 ? 1u : 0u, gs_live_rx_px);
		} else if (kind == 1) {
			gs_commit_packed64_frame(gs_live_rx_px);
		} else {
			gs_commit_packed_frame(gs_live_rx_px);
		}

		gs_live_unpack_pending = 0;
		PFIC_EnableIRQ(USB_IRQn);
	}
}

static int gs_live_prefix_ok(const uint8_t *b, uint16_t n)
{
	return memcmp(b, GS_LIVE_MAGIC, n) == 0 ||
	       memcmp(b, GS64_LIVE_MAGIC, n) == 0 ||
	       memcmp(b, GS64_WALL_MAGIC, n) == 0 ||
	       memcmp(b, GS16_WALL_MAGIC, n) == 0 ||
	       memcmp(b, GS04_WALL_MAGIC, n) == 0 ||
	       memcmp(b, GSH4_WALL_MAGIC, n) == 0 ||
	       memcmp(b, GS01_WALL_MAGIC, n) == 0;
}

static uint8_t gs_live_kind_from_magic(const uint8_t *b)
{
	if (memcmp(b, GS01_WALL_MAGIC, 4) == 0)
		return 6u;
	if (memcmp(b, GSH4_WALL_MAGIC, 4) == 0)
		return 5u;
	if (memcmp(b, GS04_WALL_MAGIC, 4) == 0)
		return 4u;
	if (memcmp(b, GS16_WALL_MAGIC, 4) == 0)
		return 3u;
	if (memcmp(b, GS64_WALL_MAGIC, 4) == 0)
		return 2u;
	if (memcmp(b, GS64_LIVE_MAGIC, 4) == 0)
		return 1u;
	return 0u;
}

int gs_rx_feed(const uint8_t *buf, uint16_t len)
{
	uint8_t *pb = (uint8_t *)gs_page_buf;
	uint8_t got_live = 0;

	if (len == 0)
		return (gs_rx_active || gs_live_active) ? 2 : 0;

	/* Allow a new G16A/G64A upload to cleanly take over from a stalled live stream */
	if (gs_live_active && len >= sizeof(gs_anim_hdr_t)) {
		gs_anim_hdr_t maybe;
		memcpy(&maybe, buf, sizeof(maybe));
		if (gs_header_valid(&maybe))
			gs_rx_reset();
	}

	/* Handle RAM-only live G16F/G64F/G64W frames (split or coalesced across USB packets) */
	if (gs_live_active || (!gs_rx_active && len >= 4 && gs_live_prefix_ok(buf, 4))) {
		while (len > 0) {
			if (!gs_live_active) {
				if (len < 4) {
					if (gs_live_prefix_ok(buf, len)) {
						memcpy(pb, buf, len);
						gs_live_fill = len;
						gs_live_active = 1;
						gs_live_kind = 0;
					}
					break;
				}
				if (!gs_live_prefix_ok(buf, 4))
					break;
				gs_live_active = 1;
				gs_live_kind = gs_live_kind_from_magic(buf);
				gs_live_fill = 0;
			}

			if (gs_live_fill < 4) {
				uint16_t need4 = (uint16_t)(4 - gs_live_fill);
				uint16_t take4 = len < need4 ? len : need4;
				memcpy(pb + gs_live_fill, buf, take4);
				gs_live_fill += take4;
				buf += take4;
				len -= take4;
				if (gs_live_fill < 4)
					break;
				if (!gs_live_prefix_ok(pb, 4)) {
					gs_live_fill = 0;
					gs_live_active = 0;
					gs_live_kind = 0;
					continue;
				}
				gs_live_kind = gs_live_kind_from_magic(pb);
			}

			uint16_t pkt_sz = (gs_live_kind == 6) ? GS01_WALL_PACKET_SIZE
			                : (gs_live_kind == 5) ? GSH4_WALL_PACKET_SIZE
			                : (gs_live_kind == 4) ? GS04_WALL_PACKET_SIZE
			                : (gs_live_kind == 3) ? GS16_WALL_PACKET_SIZE
			                : (gs_live_kind == 2) ? GS64_WALL_PACKET_SIZE
			                : (gs_live_kind == 1) ? GS64_LIVE_PACKET_SIZE
			                                      : GS_LIVE_PACKET_SIZE;
			uint16_t hdr_sz = (gs_live_kind == 6) ? 9u
			                : (gs_live_kind >= 2) ? GS64_WALL_HDR_BYTES
			                                      : 4u;
			uint16_t px_sz  = (gs_live_kind == 1 || gs_live_kind == 2) ? GS64_FRAME_BYTES : GS_FRAME_BYTES;
			uint16_t need = (uint16_t)(pkt_sz - gs_live_fill);
			uint16_t take = len < need ? len : need;
			memcpy(pb + gs_live_fill, buf, take);
			gs_live_fill += take;
			buf += take;
			len -= take;

			if (gs_live_fill == pkt_sz) {
				if (gs_live_kind >= 4) {
					gs_live_rx_seq      = pb[4];
					gs_live_rx_slots[0] = pb[5];
					gs_live_rx_slots[1] = pb[6];
					gs_live_rx_slots[2] = (gs_live_kind == 6) ? pb[7] : 0xFFu;
					gs_live_rx_slots[3] = (gs_live_kind == 6) ? pb[8] : 0xFFu;
				} else if (gs_live_kind >= 2) {
					gs_live_rx_slot  = pb[4];
					gs_live_rx_seq   = pb[5];
					gs_live_rx_flags = pb[6];
				}
				memcpy(gs_live_rx_px, pb + hdr_sz, px_sz);
				gs_live_rx_kind = gs_live_kind;
				gs_live_unpack_pending = 1;
				gs_live_fill = 0;
				gs_live_active = 0;
				gs_live_kind = 0;
				got_live = 1;
			}
		}
		return got_live ? 3 : 2;
	}

	if (!gs_rx_active) {
		if (len < 4 || (memcmp(buf, GS_ANIM_MAGIC, 4) != 0 && memcmp(buf, GS64_ANIM_MAGIC, 4) != 0))
			return 0;
		gs_rx_reset();
	} else if (len >= sizeof(gs_anim_hdr_t)) {
		gs_anim_hdr_t maybe;
		memcpy(&maybe, buf, sizeof(maybe));
		if (gs_header_valid(&maybe))
			gs_rx_reset();
	}

	while (len > 0) {
		uint16_t space = EEPROM_PAGE_SIZE - gs_page_fill;
		uint16_t take = len < space ? len : space;

		if (gs_rx_hdr_valid) {
			uint32_t rem = gs_rx_total - gs_rx_pos;
			if (take > rem)
				take = (uint16_t)rem;
		}

		memcpy(pb + gs_page_fill, buf, take);
		gs_page_fill += take;
		gs_rx_pos += take;
		buf += take;
		len -= take;

		if (!gs_rx_hdr_valid && gs_rx_pos >= sizeof(gs_anim_hdr_t)) {
			gs_anim_hdr_t hdr;
			memcpy(&hdr, pb, sizeof(hdr));
			int hv = gs_header_valid(&hdr);
			if (!hv) {
				gs_rx_abort();
				return -1;
			}
			gs_rx_is64 = (hv == 2) ? 1u : 0u;
			gs_rx_total = hdr.total_bytes;
			gs_rx_hdr_valid = 1;
			if (gs_rx_pos > gs_rx_total) {
				uint32_t extra = gs_rx_pos - gs_rx_total;
				gs_page_fill -= (uint16_t)extra;
				gs_rx_pos = gs_rx_total;
			}
		}

		if (gs_rx_hdr_valid && gs_rx_pos >= gs_rx_total) {
			int err = gs_flush_page();
			if (err) {
				gs_rx_abort();
				return err;
			}
			/* Atomically commit magic bytes at flash offset 0 */
			uint32_t magic;
			uint32_t irqs;
			memcpy(&magic, gs_rx_is64 ? GS64_ANIM_MAGIC : GS_ANIM_MAGIC, 4);
			SYS_DisableAllIrq(&irqs);
			leds_releaseall();
			int werr = EEPROM_WRITE(0, &magic, 4);
			SYS_RecoverIrq(irqs);
			if (werr) {
				gs_rx_abort();
				return -5;
			}
			gs_rx_abort();
			return 1;
		}

		if (gs_page_fill == EEPROM_PAGE_SIZE) {
			int err = gs_flush_page();
			if (err) {
				gs_rx_abort();
				return err;
			}
		}
	}

	return 2;
}

int gs_anim_load(void)
{
	uint32_t raw[(sizeof(gs_anim_hdr_t) + 3) / 4];
	gs_anim_hdr_t hdr;
	uint32_t irqs;

	SYS_DisableAllIrq(&irqs);
	leds_releaseall();
	int r = EEPROM_READ(0, raw, sizeof(gs_anim_hdr_t));
	SYS_RecoverIrq(irqs);

	if (r) {
		gs_playing = 0;
		return 0;
	}

	memcpy(&hdr, raw, sizeof(hdr));
	int hv = gs_header_valid(&hdr);
	if (!hv) {
		gs_playing = 0;
		return 0;
	}

	gs_playing_is64 = (hv == 2) ? 1u : 0u;
	gs_frame_count = hdr.frame_count;
	gs_default_delay = hdr.default_delay;
	gs_frame_idx = 0;
	gs_playing = 1;
	return 1;
}

uint8_t gs_anim_active(void)
{
	return gs_playing;
}

void gs_anim_stop(void)
{
	gs_playing = 0;
}

void gs_anim_restart(void)
{
	gs_frame_idx = 0;
}

uint16_t gs_anim_step(void)
{
	if (!gs_playing || gs_frame_count == 0)
		return 100;

	uint32_t rec_sz = gs_playing_is64 ? (uint32_t)GS64_FRAME_RECORD : (uint32_t)GS_FRAME_RECORD;
	uint32_t off = (uint32_t)sizeof(gs_anim_hdr_t)
	             + (uint32_t)gs_frame_idx * rec_sz;
	uint32_t raw[(GS64_FRAME_RECORD + 3) / 4];
	uint32_t irqs;

	SYS_DisableAllIrq(&irqs);
	leds_releaseall();
	int r = EEPROM_READ(off, raw, (uint16_t)rec_sz);
	SYS_RecoverIrq(irqs);

	if (r)
		return 100;

	const uint8_t *p = (const uint8_t *)raw;
	uint16_t delay = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
	if (delay == 0)
		delay = gs_default_delay;
	if (delay < GS_MIN_DELAY_MS)
		delay = GS_MIN_DELAY_MS;
	else if (delay > GS_MAX_DELAY_MS)
		delay = GS_MAX_DELAY_MS;

	if (gs_playing_is64)
		gs_commit_packed64_frame(p + 2);
	else
		gs_commit_packed_frame(p + 2);

	gs_frame_idx++;
	if (gs_frame_idx >= gs_frame_count)
		gs_frame_idx = 0;

	return delay;
}
