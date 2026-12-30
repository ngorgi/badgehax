#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "CH58x_common.h"
#include "ISP583.h"

#include "gsanim.h"
#include "leddrv.h"

#define GS_ROW_BYTES (LED_COLS / 2) /* 22 bytes per row, 4bpp LSB-first nibbles */

/* Gamma ~2.2 LUT mapping 4-bit brightness (0..15) to 6-bit linear BCM (0..63) */
const uint8_t gs4_gamma_lut[16] = {
	0, 1, 2, 3, 4, 6, 8, 11, 15, 19, 24, 30, 37, 45, 54, 63
};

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
static uint8_t  gs_live_rx_px[GS_FRAME_BYTES];
static volatile uint8_t gs_live_unpack_pending;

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

void gs_live_discard_pending(void)
{
	gs_live_unpack_pending = 0;
}

void gs_live_process_pending(void)
{
	uint8_t px[GS_FRAME_BYTES];

	while (gs_live_unpack_pending) {
		PFIC_DisableIRQ(USB_IRQn);
		memcpy(px, gs_live_rx_px, GS_FRAME_BYTES);
		gs_live_unpack_pending = 0;
		PFIC_EnableIRQ(USB_IRQn);

		gs_commit_packed_frame(px);
	}
}

void gs_unpack_pixels_to_planes(const uint8_t *px,
                                volatile uint16_t *p0,
                                volatile uint16_t p_hi[GS_BCM_PLANES - 1][LED_COLS])
{
	for (int x = 0; x < LED_COLS; x++) {
		p0[x] = 0;
		p_hi[0][x] = 0;
		p_hi[1][x] = 0;
		p_hi[2][x] = 0;
		p_hi[3][x] = 0;
		p_hi[4][x] = 0;
	}

	for (int y = 0; y < LED_ROWS; y++) {
		const uint8_t *row = px + y * GS_ROW_BYTES;
		uint16_t ymask = (uint16_t)(1u << y);
		for (int x = 0; x < LED_COLS; x += 2) {
			uint8_t byte = row[x >> 1];
			if (!byte)
				continue;
			uint8_t lo = byte & 0x0F;
			if (lo) {
				uint8_t b = gs4_gamma_lut[lo];
				if (b & 1u)  p0[x]      |= ymask;
				if (b & 2u)  p_hi[0][x] |= ymask;
				if (b & 4u)  p_hi[1][x] |= ymask;
				if (b & 8u)  p_hi[2][x] |= ymask;
				if (b & 16u) p_hi[3][x] |= ymask;
				if (b & 32u) p_hi[4][x] |= ymask;
			}
			uint8_t hi = byte >> 4;
			if (hi) {
				uint8_t b = gs4_gamma_lut[hi];
				int x1 = x + 1;
				if (b & 1u)  p0[x1]      |= ymask;
				if (b & 2u)  p_hi[0][x1] |= ymask;
				if (b & 4u)  p_hi[1][x1] |= ymask;
				if (b & 8u)  p_hi[2][x1] |= ymask;
				if (b & 16u) p_hi[3][x1] |= ymask;
				if (b & 32u) p_hi[4][x1] |= ymask;
			}
		}
	}
}

int gs_rx_feed(const uint8_t *buf, uint16_t len)
{
	uint8_t *pb = (uint8_t *)gs_page_buf;
	uint8_t got_live = 0;

	if (len == 0)
		return (gs_rx_active || gs_live_active) ? 2 : 0;

	/* Allow a new G16A upload to cleanly take over from a stalled live stream */
	if (gs_live_active && len >= sizeof(gs_anim_hdr_t)) {
		gs_anim_hdr_t maybe;
		memcpy(&maybe, buf, sizeof(maybe));
		if (gs_header_valid(&maybe))
			gs_rx_reset();
	}

	/* Handle RAM-only live G16F frames (split or coalesced across USB packets) */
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
				memcpy(gs_live_rx_px, pb + 4, GS_FRAME_BYTES);
				gs_live_unpack_pending = 1;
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
			memcpy(&magic, GS_ANIM_MAGIC, 4);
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
	leds_releaseall();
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

	gs_commit_packed_frame(p + 2);

	gs_frame_idx++;
	if (gs_frame_idx >= gs_frame_count)
		gs_frame_idx = 0;

	return delay;
}
