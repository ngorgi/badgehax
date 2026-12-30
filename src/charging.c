#include <stdint.h>
#include <string.h>

#include "CH58x_common.h"
#include "CH58xBLE_LIB.h"

#include "charging.h"
#include "font3x5.h"
#include "gsanim.h"
#include "leddrv.h"
#include "power.h"
#include "usb/usb.h"

#define EVT_CHARGE_POLL   (1 << 0)
#define EVT_CHARGE_ANIM   (1 << 1)

#define POLL_PERIOD_MS    (200)
#define ANIM_PERIOD_MS    (80)
#define MS_TO_TMOS(ms)    ((uint32_t)(ms) * 1000u / 625u)

#define PLUG_DEBOUNCE     (2)   /* 2 * 200 ms = 400 ms */
#define UNPLUG_DEBOUNCE   (4)   /* 4 * 200 ms = 800 ms */
#define SAMPLE_DIV_MAX    (12)  /* ~1 s between ADC samples while animating */

/* From main.c */
extern volatile uint8_t fb_grayscale;

static tmosTaskID charging_taskid = INVALID_TASK_ID;
static void (*on_enter_cb)(void);
static void (*on_exit_cb)(void);

static uint8_t  active;
static uint8_t  dismissed;
static uint8_t  was_plugged;
static uint8_t  debounce_cnt;
static uint8_t  sample_div;
static uint32_t anim_tick;
static int      ema_raw;
static int      cached_pct;

static uint8_t is_usb_plugged(void)
{
	return (uint8_t)((charging_status() || usb_is_connected()) ? 1 : 0);
}

static void set_px(uint8_t buf[LED_ROWS][LED_COLS], int x, int y, int v)
{
	if (x < 0 || x >= LED_COLS || y < 0 || y >= LED_ROWS || v <= 0)
		return;
	if (v > 15)
		v = 15;
	buf[y][x] = (uint8_t)v;
}

static void draw_char_3x5(uint8_t buf[LED_ROWS][LED_COLS], char c, int col, int row, int bright)
{
	if (c < ' ' || c > '~')
		c = ' ';
	const uint8_t *glyph = font3x5[c - ' '];
	for (int i = 0; i < 4; i++) {
		uint8_t bits = glyph[i];
		for (int y = 0; y < 5; y++) {
			if (bits & (1u << y))
				set_px(buf, col + i, row + y, bright);
		}
	}
}

static void draw_str_3x5(uint8_t buf[LED_ROWS][LED_COLS], const char *s, int col, int row, int bright)
{
	while (*s) {
		draw_char_3x5(buf, *s++, col, row, bright);
		col += 4;
	}
}

static void pack_4bpp(const uint8_t buf[LED_ROWS][LED_COLS], uint8_t out[GS_FRAME_BYTES])
{
	for (int y = 0; y < LED_ROWS; y++) {
		uint8_t *row = out + y * (LED_COLS / 2);
		for (int x = 0; x < LED_COLS; x += 2) {
			row[x >> 1] = (uint8_t)((buf[y][x] & 0x0F) | ((buf[y][x + 1] & 0x0F) << 4));
		}
	}
}

static int compute_pct_from_ema(void)
{
	int pct = batt_raw2percent(ema_raw);
	if (pct > 100)
		pct = 100;
	return pct;
}

static void render_charging(void)
{
	uint8_t buf[LED_ROWS][LED_COLS];
	uint8_t px[GS_FRAME_BYTES];
	memset(buf, 0, sizeof(buf));

	int chg_pin = charging_status();
	int usb_on = usb_is_connected();
	int pct = cached_pct;
	int is_full = (!chg_pin && usb_on && pct >= 95);
	int disp_pct = is_full ? 100 : pct;

	/* Smooth triangle wave 0..7 for gentle pulsing */
	int phase16 = (int)(anim_tick & 15u);
	int tri = phase16 < 8 ? phase16 : (15 - phase16);

	/* Outer battery casing: x = 1..22, y = 1..9 */
	for (int x = 1; x <= 22; x++) {
		set_px(buf, x, 1, 8);
		set_px(buf, x, 9, 8);
	}
	for (int y = 2; y <= 8; y++) {
		set_px(buf, 1, y, 8);
		set_px(buf, 22, y, 8);
	}
	/* Positive terminal nub: x = 23..24, y = 3..7 */
	int nub_b = is_full ? 14 : 9;
	for (int y = 3; y <= 7; y++) {
		set_px(buf, 23, y, nub_b);
		set_px(buf, 24, y, nub_b);
	}

	/* Inner progress cavity: x = 3..20 (18 cols), y = 3..7 (5 rows) */
	if (disp_pct < 0) {
		int warn_b = 4 + tri;
		for (int i = 0; i < 18; i++) {
			int x = 3 + i;
			int bar_b = ((i & 3) < 2) ? warn_b : 1;
			for (int y = 3; y <= 7; y++) {
				set_px(buf, x, y, bar_b);
			}
		}
	} else {
		int fill_q4 = (disp_pct * 18 * 16) / 100;
		int full_cols = fill_q4 >> 4;
		int frac = fill_q4 & 15;
		int shimmer_span = (full_cols > 0 ? full_cols : 1) + 4;
		int wave_pos = (int)(anim_tick % (uint32_t)shimmer_span);
		int full_b = 13 + ((tri * 2) / 7); /* 13..15 steady breathing */

		for (int i = 0; i < 18; i++) {
			int x = 3 + i;
			int v;
			if (i < full_cols) {
				if (is_full) {
					v = full_b;
				} else {
					v = 10;
					int d = wave_pos - i;
					if (d == 0)
						v = 15;
					else if (d == 1 || d == -1)
						v = 13;
					else if (d == 2 || d == -2)
						v = 11;
				}
			} else if (i == full_cols && frac > 0) {
				v = (10 * frac + 8) >> 4;
				if (v < 2)
					v = 2;
			} else {
				v = 1;
			}
			for (int y = 3; y <= 7; y++) {
				set_px(buf, x, y, v);
			}
		}
	}

	/* Right side: percentage text at brightness 15 */
	char text[5];
	int tx;
	if (disp_pct < 0) {
		text[0] = '-';
		text[1] = '-';
		text[2] = '%';
		text[3] = '\0';
		tx = 31;
	} else if (disp_pct >= 100) {
		text[0] = '1';
		text[1] = '0';
		text[2] = '0';
		text[3] = '%';
		text[4] = '\0';
		tx = 27;
	} else if (disp_pct >= 10) {
		text[0] = (char)('0' + (disp_pct / 10));
		text[1] = (char)('0' + (disp_pct % 10));
		text[2] = '%';
		text[3] = '\0';
		tx = 31;
	} else {
		text[0] = (char)('0' + disp_pct);
		text[1] = '%';
		text[2] = '\0';
		tx = 33;
	}
	draw_str_3x5(buf, text, tx, 3, 15);

	/* Crisp 3x6 lightning bolt when actively charging (x = 26..28, y = 2..7) */
	if (!is_full && disp_pct >= 0 && disp_pct < 100) {
		int bolt_b = 6 + (tri * 9) / 7; /* 6..15 smooth pulse */
		set_px(buf, 28, 2, bolt_b);
		set_px(buf, 27, 3, bolt_b);
		set_px(buf, 26, 4, bolt_b);
		set_px(buf, 27, 4, bolt_b);
		set_px(buf, 28, 4, bolt_b);
		set_px(buf, 28, 5, bolt_b);
		set_px(buf, 27, 6, bolt_b);
		set_px(buf, 26, 7, bolt_b);
	}

	pack_4bpp(buf, px);
	gs_commit_packed_frame(px);
}

static uint16_t charging_task(tmosTaskID task_id, uint16_t events)
{
	(void)task_id;

	if (events & EVT_CHARGE_POLL) {
		uint8_t plugged = is_usb_plugged();
		if (plugged != was_plugged) {
			debounce_cnt++;
			uint8_t thresh = plugged ? PLUG_DEBOUNCE : UNPLUG_DEBOUNCE;
			if (debounce_cnt >= thresh) {
				debounce_cnt = 0;
				was_plugged = plugged;
				if (plugged) {
					if (!dismissed && !active && on_enter_cb)
						on_enter_cb();
				} else {
					dismissed = 0;
					if (active && on_exit_cb)
						on_exit_cb();
				}
			}
		} else {
			debounce_cnt = 0;
		}
		return events ^ EVT_CHARGE_POLL;
	}

	if (events & EVT_CHARGE_ANIM) {
		if (active) {
			anim_tick++;
			if (++sample_div >= SAMPLE_DIV_MAX) {
				sample_div = 0;
				int raw = batt_raw();
				ema_raw = (ema_raw * 3 + raw) / 4;
				cached_pct = compute_pct_from_ema();
			}
			render_charging();
			tmos_start_task(charging_taskid, EVT_CHARGE_ANIM, MS_TO_TMOS(ANIM_PERIOD_MS));
		}
		return events ^ EVT_CHARGE_ANIM;
	}

	return 0;
}

void charging_init(void (*on_enter)(void), void (*on_exit)(void))
{
	on_enter_cb = on_enter;
	on_exit_cb = on_exit;
	active = 0;
	dismissed = 0;
	was_plugged = 0;
	debounce_cnt = 0;
	sample_div = 0;
	anim_tick = 0;
	ema_raw = 0;
	cached_pct = 0;

	if (charging_taskid == INVALID_TASK_ID)
		charging_taskid = TMOS_ProcessEventRegister(charging_task);
	tmos_start_reload_task(charging_taskid, EVT_CHARGE_POLL, MS_TO_TMOS(POLL_PERIOD_MS));
}

void charging_start(void)
{
	active = 1;
	anim_tick = 0;
	sample_div = 0;
	ema_raw = batt_raw();
	cached_pct = compute_pct_from_ema();

	fb_grayscale = 0; /* load first frame directly into fb/fb_bcm */
	render_charging();
	fb_grayscale = 1;

	if (charging_taskid != INVALID_TASK_ID)
		tmos_start_task(charging_taskid, EVT_CHARGE_ANIM, MS_TO_TMOS(ANIM_PERIOD_MS));
}

void charging_stop(void)
{
	if (!active)
		return;
	active = 0;
	if (charging_taskid != INVALID_TASK_ID)
		tmos_stop_task(charging_taskid, EVT_CHARGE_ANIM);
	fb_grayscale = 0;
}

void charging_dismiss(void)
{
	if (was_plugged || is_usb_plugged())
		dismissed = 1;
	charging_stop();
}

uint8_t charging_is_active(void)
{
	return active;
}

int charging_percent(void)
{
	return cached_pct;
}
