#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "CH58x_common.h"
#include "ISP583.h"

#include "gsanim.h"
#include "leddrv.h"

#define GS_ROW_BYTES (LED_COLS * 2 / 8) /* 11 bytes per row */

/* Single 4-byte-aligned staging buffer for streaming flash writes & live RX */
static uint32_t gs_page_buf[EEPROM_PAGE_SIZE / 4];
static uint16_t gs_page_fill;
static uint32_t gs_flash_off;
static uint32_t gs_rx_pos;
static uint32_t gs_rx_total;
static uint8_t  gs_rx_active;
static uint8_t  gs_rx_hdr_valid;
static uint8_t  gs_live_active;
static uint16_t gs_live_fill;

/* Playback state */
static uint8_t  gs_playing;
static uint16_t gs_frame_count;
static uint16_t gs_default_delay;
static uint16_t gs_frame_idx;

static int gs_header_valid(const gs_anim_hdr_t *hdr)
{
	if (memcmp(hdr->magic, GS_ANIM_MAGIC, 4) != 0)
		return 0;
	if (hdr->version != GS_ANIM_VERSION)
		return 0;
	if (hdr->frame_count == 0 || hdr->frame_count > GS_MAX_FRAMES)
		return 0;
	uint32_t expected = (uint32_t)sizeof(gs_anim_hdr_t)
	                  + (uint32_t)hdr->frame_count * GS_FRAME_RECORD;
	if (hdr->total_bytes != expected || expected > GS_FLASH_MAX_BYTES)
		return 0;
	return 1;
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

	if (EEPROM_ERASE(gs_flash_off, EEPROM_PAGE_SIZE))
		return -3;
	if (EEPROM_WRITE(gs_flash_off, gs_page_buf, EEPROM_PAGE_SIZE))
		return -4;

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
	gs_live_active = 0;
	gs_live_fill = 0;
	gs_rx_active = 1;
}

void gs_rx_abort(void)
{
	gs_rx_active = 0;
	gs_rx_hdr_valid = 0;
	gs_live_active = 0;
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

void gs_unpack_pixels(const uint8_t *px, uint16_t *lo, uint16_t *hi)
{
	memset(lo, 0, LED_COLS * sizeof(*lo));
	memset(hi, 0, LED_COLS * sizeof(*hi));

	for (int y = 0; y < LED_ROWS; y++) {
		const uint8_t *row = px + y * GS_ROW_BYTES;
		for (int x = 0; x < LED_COLS; x++) {
			uint8_t v = (row[x >> 2] >> ((x & 3) * 2)) & 0x03;
			if (v & 1)
				lo[x] |= (uint16_t)(1u << y);
			if (v & 2)
				hi[x] |= (uint16_t)(1u << y);
		}
	}
}

int gs_rx_feed(const uint8_t *buf, uint16_t len)
{
	uint8_t *pb = (uint8_t *)gs_page_buf;
	uint8_t got_live = 0;

	if (len == 0)
		return (gs_rx_active || gs_live_active) ? 2 : 0;

	/* Allow a new GM4A upload to cleanly take over from a stalled live stream */
	if (gs_live_active && len >= sizeof(gs_anim_hdr_t)) {
		gs_anim_hdr_t maybe;
		memcpy(&maybe, buf, sizeof(maybe));
		if (gs_header_valid(&maybe))
			gs_rx_reset();
	}

	/* Handle RAM-only live GM4F frames (split or coalesced across USB packets) */
	if (gs_live_active || (!gs_rx_active && len >= 4 && memcmp(buf, GS_LIVE_MAGIC, 4) == 0)) {
		while (len > 0) {
			if (!gs_live_active) {
				if (len < 4) {
					if (memcmp(buf, GS_LIVE_MAGIC, len) == 0) {
						memcpy(pb, buf, len);
						gs_live_fill = len;
						gs_live_active = 1;
					}
					break;
				}
				if (memcmp(buf, GS_LIVE_MAGIC, 4) != 0)
					break;
				gs_live_active = 1;
				gs_live_fill = 0;
			}

			uint16_t need = GS_LIVE_PACKET_SIZE - gs_live_fill;
			uint16_t take = len < need ? len : need;
			memcpy(pb + gs_live_fill, buf, take);
			gs_live_fill += take;
			buf += take;
			len -= take;

			if (gs_live_fill == GS_LIVE_PACKET_SIZE) {
				uint16_t lo[LED_COLS];
				uint16_t hi[LED_COLS];
				gs_unpack_pixels(pb + 4, lo, hi);
				gs_stage_frame(lo, hi);
				gs_live_fill = 0;
				gs_live_active = 0;
				got_live = 1;
			}
		}
		return got_live ? 3 : 2;
	}

	if (!gs_rx_active) {
		if (len < 4 || memcmp(buf, GS_ANIM_MAGIC, 4) != 0)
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
			if (!gs_header_valid(&hdr)) {
				gs_rx_abort();
				return -1;
			}
			gs_rx_total = hdr.total_bytes;
			gs_rx_hdr_valid = 1;
			/* Clamp if the first chunk carried trailing bytes past total_bytes */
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
			memcpy(&magic, GS_ANIM_MAGIC, 4);
			if (EEPROM_WRITE(0, &magic, 4)) {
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
	int r = EEPROM_READ(0, raw, sizeof(gs_anim_hdr_t));
	SYS_RecoverIrq(irqs);

	if (r) {
		gs_playing = 0;
		return 0;
	}

	memcpy(&hdr, raw, sizeof(hdr));
	if (!gs_header_valid(&hdr)) {
		gs_playing = 0;
		return 0;
	}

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

	uint32_t off = (uint32_t)sizeof(gs_anim_hdr_t)
	             + (uint32_t)gs_frame_idx * GS_FRAME_RECORD;
	uint32_t raw[(GS_FRAME_RECORD + 3) / 4];
	uint32_t irqs;

	SYS_DisableAllIrq(&irqs);
	int r = EEPROM_READ(off, raw, GS_FRAME_RECORD);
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

	uint16_t lo[LED_COLS];
	uint16_t hi[LED_COLS];
	gs_unpack_pixels(p + 2, lo, hi);
	gs_stage_frame(lo, hi);

	gs_frame_idx++;
	if (gs_frame_idx >= gs_frame_count)
		gs_frame_idx = 0;

	return delay;
}
