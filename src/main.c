#include "CH58x_common.h"
#include "CH58x_sys.h"
#include "CH58xBLE_LIB.h"

#include "leddrv.h"
#include "button.h"
#include "bmlist.h"
#include "resource.h"
#include "animation.h"
#include "font.h"
#include "font3x5.h"
#if HW_KEY_COUNT == 4
#include "auxbtn.h"
#endif
#include "blelink.h"
#include "decaydiag.h"
#include "greycal.h"

#include "power.h"
#include "charging.h"
#include "offlog.h"
#include "data.h"
#include "config.h"
#include "debug.h"

#include "ble/setup.h"

#include "usb/usb.h"
#include "legacyctrl.h"
#include "gsanim.h"

#define NEXT_STATE(v, min, max) \
				(v)++; \
				if ((v) >= (max)) \
					(v) = (min)

enum MODES {
	MENU = 0,
    NORMAL,
	GAME,
	CHARGING,
	POWER_OFF,
    MODES_COUNT,
};

static int menu_cursor=0;
#define MENU_ITEMS_COUNT 5
static const char *menu_labels[] = {
	"VIDEO WALL",
	"KOI POND",
	"ANIMATION",
	"EXTRAS",
	"OFF"
};
#define MENU_IDX_WALL      0
#define MENU_IDX_KOI       1
#define MENU_IDX_ANIMATION 2
#define MENU_IDX_EXTRAS    3
#define MENU_IDX_OFF       4

#define ANI_BASE_SPEED_T      (200000) // uS
#define ANI_MARQUE_SPEED_T    (100000) // uS
#define ANI_FLASH_SPEED_T     (500000) // uS
#define SCAN_BOOTLD_BTN_SPEED_T         (200000) // uS
#define MENU_IDLE_T           (10000000) // uS
#define ANI_SPEED_STRATEGY(speed_level) \
				(ANI_BASE_SPEED_T - ((speed_level) \
				* ANI_BASE_SPEED_T / 8))

#define ANI_NEXT_STEP       (1 << 0)
#define ANI_MARQUE          (1 << 1)
#define ANI_FLASH           (1 << 2)
#define SCAN_BOOTLD_BTN     (1 << 3)
#define GS_WALL_ASSIGN      (1 << 4)
#define GS_WALL_CTRL        (1 << 5)
#define GS_WALL_CMD         (1 << 6)
#define GS_WALL_JOIN_LOG    (1 << 7)
#define MENU_IDLE           (1 << 8)
#define GS_NEXT_STEP        (1 << 9)
#define GS_NOTIFY           (1 << 10)
#define GS_LIVE_ENTER       (1 << 11)
#define GS_LIVE_UNPACK      (1 << 12)
#define GS_BOOTLOADER       (1 << 13)
#define GS_STAT             (1 << 14)

#define TMR0_1BIT_TICKS     ((FREQ_SYS / 2000) / 2)
#ifdef __riscv
#define TMR0_RESTART(end) do { \
		R32_TMR0_CNT_END = (end); \
		R8_TMR0_CTRL_MOD = RB_TMR_ALL_CLEAR; \
		R8_TMR0_CTRL_MOD = RB_TMR_COUNT_EN; \
	} while (0)
#endif

static tmosTaskID common_taskid = INVALID_TASK_ID ;

volatile uint16_t fb[LED_COLS] = {0};
volatile uint8_t grey_fb[2][LED_ROWS * LED_COLS] = {{0}};
volatile uint8_t grey_front = 0;
volatile uint8_t fb_grayscale = 0;
volatile uint8_t gs_vsync_pending = 0;
static uint32_t grey_pin[GREY_PINS][2], grey_mask[2];
static volatile uint8_t gs_live_mode = 0;
static uint8_t wall_tx_radio_on = 0;
static uint8_t wall_tx_dedicated = 0;
static uint8_t gs_live_was_wall = 0;
static volatile int8_t gs_notify_status = 0;
static volatile uint8_t gs_decay_pending = 0;
static volatile uint8_t gs_decay_flags = 0;
static volatile uint8_t gs_decay_on10 = 0;
static volatile uint32_t gs_decay_max = 0;
static volatile uint8_t gs_wctrl_slot = 0;
static volatile uint8_t gs_wctrl_phy = 0xFF;
static volatile uint8_t gs_wctrl_ch = 0xFF;
static volatile uint8_t gs_wctrl_flags = 0;
static volatile uint8_t gs_wcmd_seq = 0;
static volatile uint8_t gs_wcmd_cmd = 0;
static volatile uint8_t gs_wcmd_arg = 0;
static volatile uint8_t gs_wcmd_ch = 0xFF;
static volatile uint8_t gs_wcmd_phy = 0xFF;
static volatile uint8_t gs_wcmd_rep = 1;
static volatile uint8_t gs_wassign_seq = 0;
static volatile uint8_t gs_wassign_epoch = 0;
static volatile uint8_t gs_wassign_slot = 0;
static uint8_t gs_wassign_mac[6];

typedef struct {
	int8_t  rssi;
	uint8_t epoch;
	uint8_t mac[6];
} wall_join_ev_t;
#define WALL_JOIN_Q_LEN (4)
static wall_join_ev_t wall_join_q[WALL_JOIN_Q_LEN];
static volatile uint8_t wall_join_head = 0;
static volatile uint8_t wall_join_tail = 0;
volatile int mode, is_play_sequentially = 1;

static void mode_setup_normal();
static void enter_animation_mode();
static void menu_idle_start();
static void menu_idle_stop();
static void games_stop();
static void stop_all_animation();
static void disp_menu();
static void menu_up();
static void menu_down();
void return_to_menu();
static void enter_extras_submenu(void);

__HIGH_CODE
static void bm_transition()
{
	if (gs_anim_active()) {
		gs_anim_restart();
		return;
	}
	if (is_play_sequentially) {
		is_play_sequentially = 0;
		bmlist_gohead();
		return;
	}

	bmlist_current()->anim_step = 0;
	bmlist_gonext();
	if (bmlist_current() == bmlist_head()) {
		is_play_sequentially = 1;
		return;
	}
}
void play_splash(xbm_t *xbm, int col, int row, int spT)
{
	while (ani_xbm_scrollup_pad(xbm, 11, 11, 11, fb, 0, 0) != 0) {
		DelayMs(spT);
	}
}

void load_bmlist()
{
	data_legacy_t header;
	data_get_header(&header);
	if (memcmp(header.header, "wang", 5))
		return; // There is no bitmap stored in flash
	if (bigendian16_sum(header.sizes, 8) > LEGACY_MAX_CHUNKS)
		return; // Would not fit into RAM

	bm_t *curr_bm = bmlist_current();
	int loaded = 0;

	// Nothing is drawn while this runs, so the new bitmaps can take the place of
	// the old ones
	bm_ram_reset();

	for (int i=0; i<8; i++) {
		bm_t *bm = flash2newbm(i);
		if (bm == NULL)
			continue;
		bmlist_append(bm);
		loaded++;
	}
	if (loaded == 0) {
		bm_t *blank = bm_new(LED_COLS); // an empty message clears the display
		if (!blank)
			return;
		bmlist_append(blank);
	}
	bmlist_gonext();

	bmlist_drop(curr_bm);
}

static uint16_t common_tasks(tmosTaskID task_id, uint16_t events)
{
	static int marque_step, flash_step;

	if(events & SYS_EVENT_MSG) {
		uint8 *pMsg = tmos_msg_receive(common_taskid);
		if(pMsg != NULL)
		{
			tmos_msg_deallocate(pMsg);
		}
		return (events ^ SYS_EVENT_MSG);
	}

	if(events & ANI_NEXT_STEP) {

		static int (*animations[])(bm_t *bm, uint16_t *fb) = {
			ani_scroll_left,
			ani_scroll_right,
			ani_scroll_up,
			ani_scroll_down,
			ani_fixed,
			ani_animation,
			ani_snowflake,
			ani_picture,
			ani_laser
		};

		bm_t *bm = bmlist_current();
		if (animations[LEGACY_GET_ANIMATION(bm->modes)])
			if (animations[LEGACY_GET_ANIMATION(bm->modes)](bm, fb) == 0
				&& is_play_sequentially) {
				bm->anim_step = 0;
				bmlist_gonext();
			}
		if (bm->is_flash) {
			ani_flash(bm, fb, flash_step);
		}
		if (bm->is_marquee) {
			ani_marque(bm, fb, marque_step);
		}

		uint32_t t = ANI_SPEED_STRATEGY(LEGACY_GET_SPEED(bm->modes));
		tmos_start_task(common_taskid, ANI_NEXT_STEP, t / 625);

		return events ^ ANI_NEXT_STEP;
	}

	if (events & ANI_MARQUE) {
		bm_t *bm = bmlist_current();
		marque_step++;
		if (bm->is_marquee) {
			ani_marque(bm, fb, marque_step);
		}

		return events ^ ANI_MARQUE;
	}

	if (events & SCAN_BOOTLD_BTN) {
		// Survives the reset. Still set with the key held all along means that
		// the first way did not lead into the bootloader
		static __attribute__((section(".noinit"))) uint32_t tried;
		if (!btn_held(KEY2))
			tried = 0;
		if (btn_held(KEY2) > 2200) {
			if (tried != 0xB0071DAD) {
				tried = 0xB0071DAD;
				reset_to_bootloader();
			}
			tried = 0;
			reset_jump();
		}

		static uint32_t gs_last_bytes;
		static uint8_t gs_stall_ticks;
		if (gs_rx_is_active()) {
			uint32_t cur = gs_rx_bytes();
			if (cur == gs_last_bytes) {
				if (++gs_stall_ticks >= 15) {
					gs_rx_abort();
					gs_stall_ticks = 0;
				}
			} else {
				gs_last_bytes = cur;
				gs_stall_ticks = 0;
			}
		} else {
			gs_last_bytes = 0;
			gs_stall_ticks = 0;
		}

		charging_poll_tick();
		decay_diag_tick_200ms();
		return events ^ SCAN_BOOTLD_BTN;
	}

	if (events & ANI_FLASH) {
		bm_t *bm = bmlist_current();
		flash_step++;

		if (bm->is_flash) {
			ani_flash(bm, fb, flash_step);
		}
		if (bm->is_marquee) {
			ani_marque(bm, fb, marque_step);
		}

		return events ^ ANI_FLASH;
	}

	if (events & MENU_IDLE) {
		enter_animation_mode();
		return events ^ MENU_IDLE;
	}

	if (events & GS_WALL_JOIN_LOG) {
		while (wall_join_tail != wall_join_head) {
			wall_join_ev_t ev = wall_join_q[wall_join_tail];
			wall_join_tail = (uint8_t)((wall_join_tail + 1u) % WALL_JOIN_Q_LEN);
			char jbuf[48];
			int n = snprintf(jbuf, sizeof(jbuf),
				"WJ %u %02x%02x%02x%02x%02x%02x %d\n",
				(unsigned)ev.epoch,
				ev.mac[5], ev.mac[4], ev.mac[3], ev.mac[2], ev.mac[1], ev.mac[0],
				(int)ev.rssi);
			if (n > 0)
				cdc_tx_poll((uint8_t *)jbuf, n, 20);
		}
		return events ^ GS_WALL_JOIN_LOG;
	}

	if (events & GS_WALL_ASSIGN) {
		uint8_t seq = gs_wassign_seq;
		uint8_t epoch = gs_wassign_epoch;
		uint8_t slot = gs_wassign_slot;
		uint8_t mac[6];
		memcpy(mac, gs_wassign_mac, 6);
		if (!wall_tx_radio_on) {
			ble_rf_wall_start(1);
			wall_tx_radio_on = 1;
		}
		ble_rf_wall_tx_join_assign(seq, epoch, slot, mac, 3);
		cdc_tx_poll((uint8_t *)"GWA OK\n", 7, 50);
		return events ^ GS_WALL_ASSIGN;
	}

	if (events & GS_NEXT_STEP) {
		if (mode == CHARGING && charging_is_active()) {
			charging_anim_tick();
			tmos_start_task(common_taskid, GS_NEXT_STEP, 80000 / 625);
		} else if (gs_rx_is_active()) {
			tmos_start_task(common_taskid, GS_NEXT_STEP, 50000 / 625);
		} else if (gs_anim_active()) {
			uint16_t delay = gs_anim_step();
			uint32_t ticks = (uint32_t)delay * 1000 / 625;
			tmos_start_task(common_taskid, GS_NEXT_STEP, ticks ? ticks : 1);
		}
		return events ^ GS_NEXT_STEP;
	}

	if (events & GS_LIVE_ENTER) {
		charging_dismiss();
		menu_idle_stop();
		games_stop();
		tmos_stop_task(common_taskid, ANI_NEXT_STEP);
		tmos_stop_task(common_taskid, ANI_MARQUE);
		tmos_stop_task(common_taskid, ANI_FLASH);
		tmos_stop_task(common_taskid, GS_NEXT_STEP);
		gs_anim_stop();
		mode = NORMAL;
		btn_onOnePress(KEY1, NULL);
		btn_onOnePress(KEY2, NULL);
		btn_onLongPress(KEY1, NULL);
		btn_onLongPress(KEY2, return_to_menu);
		return events ^ GS_LIVE_ENTER;
	}

	if (events & GS_LIVE_UNPACK) {
		gs_live_was_wall = 0;
		gs_live_process_pending();
		if (!gs_live_was_wall && wall_tx_radio_on && !wall_tx_dedicated) {
			ble_rf_wall_stop();
			wall_tx_radio_on = 0;
		}
		if (!wall_tx_dedicated)
			fb_grayscale = 1;
		return events ^ GS_LIVE_UNPACK;
	}

	if (events & GS_NOTIFY) {
		int8_t st = gs_notify_status;
		gs_notify_status = 0;
		if (st > 0)
			cdc_tx_poll((uint8_t *)"G16A OK\n", 8, 50);
		else if (st < 0)
			cdc_tx_poll((uint8_t *)"G16A ERR\n", 9, 50);
		return events ^ GS_NOTIFY;
	}

	if (events & GS_BOOTLOADER) {
		jump_to_bootloader();
		return events ^ GS_BOOTLOADER;
	}

	if (events & GS_WALL_CTRL) {
		uint8_t slot  = gs_wctrl_slot;
		uint8_t phy   = gs_wctrl_phy;
		uint8_t ch    = gs_wctrl_ch;
		uint8_t flags = gs_wctrl_flags;
		ble_rf_wall_config(phy, ch, (uint8_t)(flags & 0x0Fu));
		if (slot < BLELINK_WALL_MAX_SLOTS) {
			charging_dismiss();
			menu_idle_stop();
			games_stop();
			stop_all_animation();
			mode = GAME;
			btn_onLongPress(KEY2, return_to_menu);
#if HW_KEY_COUNT == 4
			auxbtn_onOnePress(KEY4, return_to_menu);
#endif
			ble_link_wall_enter_slot(slot, (flags & 0x10u) != 0);
		} else if (slot == 0xFC) {
			charging_dismiss();
			menu_idle_stop();
			games_stop();
			stop_all_animation();
			mode = GAME;
			btn_onLongPress(KEY2, return_to_menu);
#if HW_KEY_COUNT == 4
			auxbtn_onOnePress(KEY4, return_to_menu);
#endif
			ble_link_start(BLELINK_KOI);
		} else if (slot == 0xFD) {
			charging_dismiss();
			menu_idle_stop();
			games_stop();
			stop_all_animation();
			mode = NORMAL;
			gs_live_mode = 1;
			wall_tx_dedicated = 1;
			ble_rf_wall_start(1);
			wall_tx_radio_on = 1;
			gs_blank_display();
		} else if (slot == 0xFE) {
			wall_tx_dedicated = 0;
			ble_rf_wall_start(1);
			wall_tx_radio_on = 1;
		} else if (slot == 0xFF) {
			return_to_menu();
		}
		cdc_tx_poll((uint8_t *)"GWAL OK\n", 8, 50);
		return events ^ GS_WALL_CTRL;
	}

	if (events & GS_WALL_CMD) {
		uint8_t seq = gs_wcmd_seq;
		uint8_t cmd = gs_wcmd_cmd;
		uint8_t arg = gs_wcmd_arg;
		uint8_t nch = gs_wcmd_ch;
		uint8_t nphy = gs_wcmd_phy;
		uint8_t rep = gs_wcmd_rep;
		if (!wall_tx_radio_on) {
			ble_rf_wall_start(1);
			wall_tx_radio_on = 1;
		}
		if (cmd == 6) {
			ble_rf_wall_tx_join_open(seq, arg, rep);
		} else {
			ble_rf_wall_tx_cmd(seq, cmd, arg, nch, nphy, rep);
			if (!wall_tx_dedicated && cmd >= 1 && cmd <= 4) {
				charging_dismiss();
				menu_idle_stop();
				tmos_stop_task(common_taskid, ANI_NEXT_STEP);
				tmos_stop_task(common_taskid, ANI_MARQUE);
				tmos_stop_task(common_taskid, ANI_FLASH);
				tmos_stop_task(common_taskid, GS_NEXT_STEP);
				gs_anim_stop();
				mode = NORMAL;
				gs_live_mode = 1;
				btn_onLongPress(KEY2, return_to_menu);
				gs_commit_fiducial_frame(cmd, arg, 0);
				fb_grayscale = 1;
			}
		}
		cdc_tx_poll((uint8_t *)"GWC OK\n", 7, 50);
		return events ^ GS_WALL_CMD;
	}

	if (events & GS_STAT) {
		if (gs_decay_pending) {
			gs_decay_pending = 0;
			decay_diag_run(gs_decay_flags, gs_decay_on10, gs_decay_max);
			return events ^ GS_STAT;
		}
		uint32_t all_rx = 0, bl_rx = 0;
		uint8_t disc_rc = 0xFF, adv_rc = 0xFF, prox = 0;
		int8_t rmin = 0, rmax = 0;
		uint8_t mac[6];
		char buf[176];

		ble_link_get_mac(mac);
		ble_link_radio_stats(&all_rx, &bl_rx, &disc_rc, &adv_rc);
		ble_link_arc_range(&rmin, &rmax, &prox);
		int n = snprintf(buf, sizeof(buf),
			"BL m=%u n=%u s=%u rssi=%d mac=%02x%02x%02x%02x%02x%02x disc=%u adv=%u all=%lu bl=%lu chg=%u usb=%u bat=%d mode=%d cact=%u rng=%d..%d p=%u wf=%lu\n",
			ble_link_active(), ble_link_unit_count(), ble_link_my_slot(),
			(int)ble_link_rssi_dbm(),
			mac[5], mac[4], mac[3], mac[2], mac[1], mac[0],
			disc_rc, adv_rc, (unsigned long)all_rx, (unsigned long)bl_rx,
			(unsigned)charging_status(), (unsigned)usb_is_connected(),
			batt_raw2percent(batt_raw()), mode, (unsigned)charging_is_active(),
			(int)rmin, (int)rmax, (unsigned)prox,
			(unsigned long)ble_link_wall_frames());
		if (n > 0)
			cdc_tx_poll((uint8_t *)buf, n, 50);
		return events ^ GS_STAT;
	}

	return 0;
}

static void on_wall_join_rx(int8_t rssi, uint8_t epoch, const uint8_t mac[6])
{
	uint8_t next = (uint8_t)((wall_join_head + 1u) % WALL_JOIN_Q_LEN);
	if (next != wall_join_tail) {
		wall_join_q[wall_join_head].rssi = rssi;
		wall_join_q[wall_join_head].epoch = epoch;
		memcpy(wall_join_q[wall_join_head].mac, mac, 6);
		wall_join_head = next;
	}
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_WALL_JOIN_LOG);
}

void ble_setup()
{
	ble_hardwareInit();
	tmos_clockInit();
	RF_RoleInit();

	ble_link_radio_init(ble_link_on_rx);
	ble_rf_wall_set_join_cb(on_wall_join_rx);
}

static void spawn_tasks()
{
	common_taskid = TMOS_ProcessEventRegister(common_tasks);

	tmos_start_reload_task(common_taskid, ANI_MARQUE, ANI_MARQUE_SPEED_T / 625);
	tmos_start_reload_task(common_taskid, ANI_FLASH, ANI_FLASH_SPEED_T / 625);
	tmos_start_reload_task(common_taskid, SCAN_BOOTLD_BTN,
				SCAN_BOOTLD_BTN_SPEED_T / 625);
	tmos_start_task(common_taskid, ANI_NEXT_STEP, 500000 / 625);
}

/* Always-on display: nobody may be there to close the menu, so go back to the
 * messages by itself. Every key press redraws the menu and restarts this. */
static void menu_idle_stop()
{
	tmos_stop_task(common_taskid, MENU_IDLE);
}

static void menu_idle_start()
{
	menu_idle_stop();
	if (badge_cfg.ble_always_on)
		tmos_start_task(common_taskid, MENU_IDLE, MENU_IDLE_T / 625);
}

static void games_stop()
{
	ble_link_stop();
	if (wall_tx_radio_on) {
		ble_rf_wall_stop();
		wall_tx_radio_on = 0;
	}
	wall_tx_dedicated = 0;
}

static void start_normal_animation()
{
	tmos_start_reload_task(common_taskid, ANI_MARQUE, ANI_MARQUE_SPEED_T / 625);
	tmos_start_reload_task(common_taskid, ANI_FLASH, ANI_FLASH_SPEED_T / 625);
	tmos_start_task(common_taskid, ANI_NEXT_STEP, 500000 / 625);
}

static void resume_from_streaming()
{
	enter_animation_mode();
}

static void stop_all_animation()
{
	charging_stop();
	tmos_stop_task(common_taskid, ANI_NEXT_STEP);
	tmos_stop_task(common_taskid, ANI_MARQUE);
	tmos_stop_task(common_taskid, ANI_FLASH);
	tmos_stop_task(common_taskid, GS_NEXT_STEP);
	tmos_stop_task(common_taskid, GS_LIVE_ENTER);
	tmos_stop_task(common_taskid, GS_LIVE_UNPACK);
	gs_live_discard_pending();
	gs_anim_stop();
	if (wall_tx_radio_on) {
		ble_rf_wall_stop();
		wall_tx_radio_on = 0;
	}
	wall_tx_dedicated = 0;
	gs_vsync_pending = 0;
	gs_live_mode = 0;
	fb_grayscale = 0;
	memset(fb, 0, sizeof(fb));
	memset((void *)grey_fb, 0, sizeof(grey_fb));
	grey_front = 0;
}

int streaming_enabled;

uint8_t streaming_setting(uint8_t *params, uint16_t len)
{
	if (params[0] == 0x00) { // enter streaming mode
		charging_dismiss();
		menu_idle_stop();
		games_stop();
		stop_all_animation();
		streaming_enabled = 1;
	} else if (params[0] == 0x01) { // return to normal mode
		resume_from_streaming();
		streaming_enabled = 0;
	}
	return 0;
}

uint8_t stream_bitmap(uint8_t *params, uint16_t len)
{
	if (! streaming_enabled) {
		return -1;
	}

	tmos_memcpy(fb, params, min(LED_COLS * 2, len));
	return 0;
}

#ifdef DEBUG
static void debug_init()
{
	GPIOA_SetBits(GPIO_Pin_9);
	GPIOA_ModeCfg(GPIO_Pin_8, GPIO_ModeIN_PU);
	GPIOA_ModeCfg(GPIO_Pin_9, GPIO_ModeOut_PP_5mA);
	UART1_DefInit();
	UART1_BaudRateCfg(921600);
}
#endif

static void disp_bat_stt(int bat_percent, int col, int row)
{
	if (bat_percent < 0) {
		xbm2fb(&batwarn_xbm, fb, col, row);
		return;
	}

	xbm2fb(&bat_xbm, fb, col, row);
	bat_percent /= 10;
	for (int i=1; i <= bat_percent; i++) {
		fb[col + i] = fb[col];
	}
}

static void fb_putchar(char c, int col, int row)
{
	for (int i=0; i < 6; i++) {
		if (col + i >= LED_COLS) break;
		fb[col + i] = (fb[col + i] & ~(0x7f << row))
				| (font5x7[c - ' '][i] << row);
	}
}

static void fb_puts(char *s, int len, int col, int row)
{
	while (*s && len--) {
		fb_putchar(*s, col, row);
		col += 6;
		s++;
	}
}

static void fb_putchar_small(char c, int col, int row)
{
    for (int i = 0; i < 4; i++) {
        if (col + i >= LED_COLS) break;
        fb[col + i] = (fb[col + i] & ~(0x1f << row)) | (font3x5[c - ' '][i] << row);
    }
}

static void fb_puts_small(char *s, int len, int col, int row)
{
    while (*s && len--) {
        fb_putchar_small(*s, col, row);
        col += 4;
        s++;
    }
}

static void disp_auth_code(uint16_t code)
{
	memset(fb, 0, sizeof(fb));
	char buf[5];
	buf[0] = '0' + (code / 1000) % 10;
	buf[1] = '0' + (code / 100)  % 10;
	buf[2] = '0' + (code / 10)   % 10;
	buf[3] = '0' + (code)        % 10;
	buf[4] = '\0';
	fb_puts(buf, 4, 8, 2);   // centered on 44-col display, row 2
}

static void disp_menu()
{
    memset(fb, 0, sizeof(fb));

    int page = menu_cursor / 2;
    int item0 = page * 2;
    int item1 = page * 2 + 1;

    // top item
    if (menu_cursor == item0)
        fb_putchar_small('>', 0, 0);
    fb_puts_small((char *)menu_labels[item0],
                  strlen(menu_labels[item0]), 4, 0);

    // bottom item
    if (item1 < MENU_ITEMS_COUNT) {
        if (menu_cursor == item1)
            fb_putchar_small('>', 0, 6);
        fb_puts_small((char *)menu_labels[item1],
                      strlen(menu_labels[item1]), 4, 6);
    }
    menu_idle_start();
}

static void menu_up(){
	menu_cursor--;
    if (menu_cursor < 0) menu_cursor = MENU_ITEMS_COUNT - 1;
    disp_menu();
}

static void menu_down(){
	menu_cursor++;
	if(menu_cursor > MENU_ITEMS_COUNT - 1) menu_cursor = 0;
	disp_menu();
}

static void start_ble_link_mode(uint8_t link_mode)
{
    mode = GAME;
    menu_idle_stop();
    stop_all_animation();
#if HW_KEY_COUNT != 4
    btn_onLongPress(KEY1, NULL);
    btn_onLongPress(KEY2, return_to_menu);
#endif
    ble_link_start(link_mode);
}

static void menu_select(){
    switch (menu_cursor) {
        case MENU_IDX_WALL:
            start_ble_link_mode(BLELINK_WALL);
            break;
        case MENU_IDX_KOI:
            start_ble_link_mode(BLELINK_KOI);
            break;
        case MENU_IDX_ANIMATION:
            mode = NORMAL;
            btn_onOnePress(KEY1, NULL);
            btn_onOnePress(KEY2, bm_transition);
            mode_setup_normal();
            break;
        case MENU_IDX_EXTRAS:
            enter_extras_submenu();
            break;
        case MENU_IDX_OFF:
            charging_dismiss();
            mode = POWER_OFF;
            menu_idle_stop();
            stop_all_animation(); // blank the display right away
            // Both keys switch the badge on again, so shutting down while one is
            // held lets its bounce on release do just that. The pin of KEY1 was
            // found by the firmware, do not rely on it being released
            for (int i = 0; isPressed(KEY2) || (isPressed(KEY1) && i < 500); i++)
                DelayMs(10);
            DelayMs(50);
            switch_off();
            break;
    }
}

// Extras submenu: 0 = Arc, 1 = Opt Demo
#define EXTRAS_COUNT 2
static int extras_submenu_sel = 0;

static void disp_extras_submenu(void)
{
    memset(fb, 0, sizeof(fb));
    static const char *labels[] = { "ARC", "OPT DEMO" };

    int page  = extras_submenu_sel / 2;
    int item0 = page * 2;
    int item1 = page * 2 + 1;

    if (extras_submenu_sel == item0)
        fb_putchar_small('>', 0, 0);
    fb_puts_small((char *)labels[item0], strlen(labels[item0]), 4, 0);

    if (item1 < EXTRAS_COUNT) {
        if (extras_submenu_sel == item1)
            fb_putchar_small('>', 0, 6);
        fb_puts_small((char *)labels[item1], strlen(labels[item1]), 4, 6);
    }
    menu_idle_start();
}

static void extras_submenu_nav(void)
{
    extras_submenu_sel = (extras_submenu_sel + 1) % EXTRAS_COUNT;
    disp_extras_submenu();
}

static void extras_submenu_select(void)
{
    switch (extras_submenu_sel) {
        case 0:
            start_ble_link_mode(BLELINK_ARC);
            break;
        case 1:
            start_ble_link_mode(BLELINK_OPTICAL);
            break;
    }
}

static void enter_extras_submenu(void)
{
    extras_submenu_sel = 0;
    stop_all_animation();

    btn_onOnePress(KEY1, extras_submenu_nav);
    btn_onOnePress(KEY2, extras_submenu_nav);
#if HW_KEY_COUNT == 4
    auxbtn_onOnePress(KEY3, extras_submenu_select);
    auxbtn_onOnePress(KEY4, return_to_menu);
#else
    btn_onLongPress(KEY1, extras_submenu_select);
    btn_onLongPress(KEY2, badge_cfg.ble_always_on ? extras_submenu_select : return_to_menu);
#endif

    disp_extras_submenu();
}

void return_to_menu()
{
    charging_dismiss();
    games_stop();
    stop_all_animation();

    mode = MENU;
    btn_onOnePress(KEY1, menu_up);
    btn_onOnePress(KEY2, menu_down);
#if HW_KEY_COUNT == 4
    btn_onLongPress(KEY1, NULL);
    btn_onLongPress(KEY2, NULL);
    auxbtn_onOnePress(KEY3, menu_select);
    auxbtn_onOnePress(KEY4, return_to_menu);
#else
    // Holding either key opens the entry, a short press moves the cursor
    btn_onLongPress(KEY1, menu_select);
    btn_onLongPress(KEY2, menu_select);
#endif
    disp_menu();
}

static void disp_charging()
{
	int blink = 0;
	while (1) {
		if (!badge_cfg.ble_always_on)
			btn_tick();
		int percent = batt_raw2percent(batt_raw());

		// always-on: show the level once and start, even on the charger
		if (charging_status() && !badge_cfg.ble_always_on) {
			disp_bat_stt(blink ? percent : 0, 2, 2);
			if (ani_xbm_next_frame(&fabm_xbm, fb, 16, 0) == 0) {
				fb_puts(VERSION_ABBR, sizeof(VERSION_ABBR), 16, 2);
				fb_putchar(' ', 40, 2);
			}
			blink = !blink;
			DelayMs(500);
		} else {
			disp_bat_stt(percent, 7, 2);
			DelayMs(500);
			return;
		}
	}
}

void clean_bmlist()
{
	bm_t *curr_bm = bmlist_current();
	while (curr_bm->next != curr_bm)
		bmlist_drop(curr_bm->next);
}

void reload_bmlist()
{
	clean_bmlist();
	load_bmlist();
}

static void mode_setup_normal()
{
	menu_idle_stop();
	menu_cursor = MENU_IDX_WALL; // holding the key again leads back here
	btn_onOnePress(KEY2, bm_transition);
	btn_onLongPress(KEY1, NULL);
	btn_onLongPress(KEY2, return_to_menu);
	if (gs_anim_load()) {
		tmos_stop_task(common_taskid, ANI_NEXT_STEP);
		tmos_stop_task(common_taskid, ANI_MARQUE);
		tmos_stop_task(common_taskid, ANI_FLASH);
		gs_live_mode = 0;
		fb_grayscale = 0; /* load frame 0 directly into fb/fb_hi */
		uint16_t delay = gs_anim_step();
		fb_grayscale = 1;
		uint32_t ticks = (uint32_t)delay * 1000 / 625;
		tmos_start_task(common_taskid, GS_NEXT_STEP, ticks ? ticks : 1);
	} else {
		tmos_stop_task(common_taskid, GS_NEXT_STEP);
		gs_anim_stop();
		gs_vsync_pending = 0;
		gs_live_mode = 0;
		fb_grayscale = 0;
		memset((void *)grey_fb, 0, sizeof(grey_fb));
		grey_front = 0;
		reload_bmlist();
		start_normal_animation();
	}
}

static void enter_animation_mode()
{
	mode = NORMAL;
	streaming_enabled = 0;
	games_stop();
	btn_onOnePress(KEY1, NULL);
	mode_setup_normal();
}

static void charging_dismiss_to_normal(void)
{
	charging_dismiss();
	stop_all_animation();
	enter_animation_mode();
}

static void charging_dismiss_to_menu(void)
{
	charging_dismiss();
	return_to_menu();
}

static void exit_charging_mode(void)
{
	if (mode != CHARGING)
		return;
	charging_stop();
	stop_all_animation();
	enter_animation_mode();
}

static void enter_charging_mode(void)
{
	if (mode == POWER_OFF || gs_live_mode || streaming_enabled || gs_rx_is_active())
		return;
	menu_idle_stop();
	games_stop();
	stop_all_animation();
	mode = CHARGING;
	btn_onOnePress(KEY1, charging_dismiss_to_normal);
	btn_onOnePress(KEY2, charging_dismiss_to_normal);
	btn_onLongPress(KEY1, NULL);
	btn_onLongPress(KEY2, charging_dismiss_to_menu);
	charging_start();
	tmos_start_task(common_taskid, GS_NEXT_STEP, 80000 / 625);
}

static void key1_found(uint8_t pin, uint8_t high)
{
	badge_cfg.key1_pin = pin;
	badge_cfg.key1_high = high;
	cfg_writeflash_def(&badge_cfg);

	charging_dismiss();
	stop_all_animation();
	fb_puts_small("KEY1 OK", 7, 8, 3);
	if (badge_cfg.ble_always_on)
		tmos_start_task(common_taskid, MENU_IDLE, 2000000 / 625);
}

static void disp_ble_off()
{
    memset(fb, 0, sizeof(fb));
    fb_puts_small("BLUETOOTH", 9, 4, 0);
    fb_puts_small("OFF", 3, 4, 6);
}

#define SWITCH_ON_HOLD (800)  // ms that a key has to be held
#define SWITCH_ON_WAIT (2000) // ms without any key until the badge goes off again

/* The badge was off and something woke it up: a key that was only touched, a
 * disturbance, or a reset. Nobody notices that, because it only starts when a key is
 * held. KEY2 does not wake it up before it is released, so that one has to be pressed
 * once more. */
static void wait_for_switch_on()
{
    DelayMs(5); // the pull-ups were switched on just now
    uint8_t keys = (isPressed(KEY1) ? OFFLOG_KEY1 : 0) | (isPressed(KEY2) ? OFFLOG_KEY2 : 0);

    for (int idle = 0; idle < SWITCH_ON_WAIT; idle += 10) {
        // As long as KEY1 is not known holding it does nothing, so then it just starts
        if (!btn_key1_known() || btn_held(KEY1) >= SWITCH_ON_HOLD
                || btn_held(KEY2) >= SWITCH_ON_HOLD) {
            offlog_add(OFFLOG_ON, keys);
            btn_ignore();
            return;
        }
        DelayMs(10);
        if (isPressed(KEY1) || isPressed(KEY2))
            idle = 0;
    }
    offlog_add(OFFLOG_WOKEN, keys);
    poweroff(true);
}

__HIGH_CODE
void gs_vsync_latch(void)
{
	if (!gs_vsync_pending)
		return;
	grey_front ^= 1;
	gs_vsync_pending = 0;
}

void gs_commit_packed_frame(const uint8_t *px)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int i = 0; i < (LED_ROWS * LED_COLS) / 2; i++) {
		uint8_t b = px[i];
		dst[i * 2]     = gs4_to_64(b & 0x0Fu);
		dst[i * 2 + 1] = gs4_to_64(b >> 4);
	}
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

void gs_commit_packed64_frame(const uint8_t *px)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int i = 0; i < (LED_ROWS * LED_COLS) / 4; i++) {
		const uint8_t *s = px + i * 3;
		uint32_t v = (uint32_t)s[0] | ((uint32_t)s[1] << 8) | ((uint32_t)s[2] << 16);
		dst[i * 4 + 0] = (uint8_t)(v & 0x3Fu);
		dst[i * 4 + 1] = (uint8_t)((v >> 6) & 0x3Fu);
		dst[i * 4 + 2] = (uint8_t)((v >> 12) & 0x3Fu);
		dst[i * 4 + 3] = (uint8_t)((v >> 18) & 0x3Fu);
	}
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

static inline uint8_t gs2_to_64(uint8_t v2)
{
	return (uint8_t)((v2 & 0x03u) * 21u);
}

void gs_commit_packed2_frame(const uint8_t *px121)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int i = 0; i < (LED_ROWS * LED_COLS) / 4; i++) {
		uint8_t b = px121[i];
		dst[i * 4 + 0] = gs2_to_64(b & 0x03u);
		dst[i * 4 + 1] = gs2_to_64((b >> 2) & 0x03u);
		dst[i * 4 + 2] = gs2_to_64((b >> 4) & 0x03u);
		dst[i * 4 + 3] = gs2_to_64((b >> 6) & 0x03u);
	}
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

void gs_commit_packed_half4_frame(const uint8_t *px121)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int i = 0; i < (LED_ROWS * (LED_COLS / 2)) / 2; i++) {
		uint8_t b = px121[i];
		uint8_t v0 = gs4_to_64(b & 0x0Fu);
		uint8_t v1 = gs4_to_64(b >> 4);
		dst[i * 4 + 0] = v0;
		dst[i * 4 + 1] = v0;
		dst[i * 4 + 2] = v1;
		dst[i * 4 + 3] = v1;
	}
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

void gs_commit_packed1_frame(const uint8_t *px61)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int i = 0; i < LED_ROWS * LED_COLS; i++) {
		dst[i] = (px61[i >> 3] & (1u << (i & 7))) ? 63u : 0u;
	}
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

void gs_commit_fiducial_frame(uint8_t cmd, uint8_t arg, uint8_t slot)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int y = 0; y < LED_ROWS; y++) {
		for (int x = 0; x < LED_COLS; x++) {
			uint8_t v = 0;
			if (cmd == 1) {
				v = 63u;
			} else if (cmd == 2) {
				v = (x < 16 && y < 5) ? 63u : 0u;
			} else if (cmd == 3) {
				v = (arg < 5u && ((((uint32_t)slot + 1u) >> arg) & 1u)) ? 63u : 0u;
			} else if (cmd == 4) {
				if (slot == (arg & 0x7Fu))
					v = ((arg & 0x80u) == 0u || (x < 16 && y < 5)) ? 63u : 0u;
			}
			dst[y * LED_COLS + x] = v;
		}
	}
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

void gs_commit_levels64(const uint8_t *levels)
{
	uint8_t target = fb_grayscale ? (uint8_t)(grey_front ^ 1) : grey_front;
	volatile uint8_t *dst = grey_fb[target];
	gs_vsync_pending = 0;
	for (int i = 0; i < LED_ROWS * LED_COLS; i++)
		dst[i] = (uint8_t)(levels[i] & 0x3Fu);
	if (fb_grayscale)
		gs_vsync_pending = 1;
}

void gs_wall_packet_received(uint8_t slot, uint8_t seq, uint8_t flags, uint8_t is64, const uint8_t *px)
{
	(void)flags;
	gs_live_was_wall = 1;
	if (!wall_tx_dedicated && slot == 0) {
		if (is64)
			gs_commit_packed64_frame(px);
		else
			gs_commit_packed_frame(px);
	} else if (slot < BLELINK_WALL_MAX_SLOTS) {
		if (!wall_tx_radio_on) {
			ble_rf_wall_start(1);
			wall_tx_radio_on = 1;
		}
		if (is64)
			ble_rf_wall_tx_frame(slot, seq, px);
		else
			ble_rf_wall_tx_frame4(slot, seq, px);
	}
}

void gs_wall_packed_received(uint8_t fmt, uint8_t seq, const uint8_t slots[4], const uint8_t *px)
{
	uint8_t need_rf = wall_tx_dedicated ? 1u : 0u;
	int count = (fmt == GS_WALL_FMT_1BPP) ? 4 : 2;
	gs_live_was_wall = 1;

	for (int k = 0; k < count; k++) {
		uint8_t s = slots[k];
		if (!wall_tx_dedicated && s == 0) {
			if (fmt == GS_WALL_FMT_2BPP) {
				gs_commit_packed2_frame(px + k * 121);
			} else if (fmt == GS_WALL_FMT_H4BPP) {
				gs_commit_packed_half4_frame(px + k * 121);
			} else {
				uint8_t local61[61];
				int base = k * 484;
				memset(local61, 0, sizeof(local61));
				for (int i = 0; i < 484; i++) {
					int src_bit = base + i;
					if (px[src_bit >> 3] & (1u << (src_bit & 7)))
						local61[i >> 3] |= (uint8_t)(1u << (i & 7));
				}
				gs_commit_packed1_frame(local61);
			}
		} else if (s < BLELINK_WALL_MAX_SLOTS) {
			need_rf = 1u;
		}
	}

	if (need_rf) {
		if (!wall_tx_radio_on) {
			ble_rf_wall_start(1);
			wall_tx_radio_on = 1;
		}
		if (fmt == GS_WALL_FMT_2BPP)
			ble_rf_wall_tx_frame2(seq, slots[0], px, slots[1], px + 121);
		else if (fmt == GS_WALL_FMT_H4BPP)
			ble_rf_wall_tx_frame_h4(seq, slots[0], px, slots[1], px + 121);
		else
			ble_rf_wall_tx_frame1(seq, slots, px);
	}
}

void gs_live_frame_received(void)
{
	if (common_taskid != INVALID_TASK_ID) {
		uint16_t ev = GS_LIVE_UNPACK;
		if (!gs_live_mode) {
			gs_live_mode = 1;
			ev |= GS_LIVE_ENTER;
		}
		tmos_set_event(common_taskid, ev);
	}
}

void gs_notify_result(int ok)
{
	gs_notify_status = ok ? 1 : -1;
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_NOTIFY);
}

void gs_request_bootloader(void)
{
	if (common_taskid != INVALID_TASK_ID)
		tmos_start_task(common_taskid, GS_BOOTLOADER, 30000 / 625);
	else
		jump_to_bootloader();
}

void gs_request_stat(void)
{
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_STAT);
}

void gs_request_decay(uint8_t flags, uint8_t on_us_div10, uint32_t max_iters)
{
	gs_decay_flags = flags;
	gs_decay_on10 = on_us_div10;
	gs_decay_max = max_iters;
	gs_decay_pending = 1;
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_STAT);
}

void gs_request_wall_ctrl(uint8_t slot, uint8_t phy, uint8_t channel, uint8_t flags)
{
	gs_wctrl_slot = slot;
	gs_wctrl_phy = phy;
	gs_wctrl_ch = channel;
	gs_wctrl_flags = flags;
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_WALL_CTRL);
}

void gs_request_wall_cmd(uint8_t seq, uint8_t cmd, uint8_t arg,
                         uint8_t next_ch, uint8_t next_phy, uint8_t repeat)
{
	gs_wcmd_seq = seq;
	gs_wcmd_cmd = cmd;
	gs_wcmd_arg = arg;
	gs_wcmd_ch = next_ch;
	gs_wcmd_phy = next_phy;
	gs_wcmd_rep = repeat ? repeat : 1u;
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_WALL_CMD);
}

void gs_request_wall_assign(uint8_t seq, uint8_t epoch, uint8_t slot, const uint8_t mac[6])
{
	gs_wassign_seq = seq;
	gs_wassign_epoch = epoch;
	gs_wassign_slot = slot;
	memcpy(gs_wassign_mac, mac, 6);
	if (common_taskid != INVALID_TASK_ID)
		tmos_set_event(common_taskid, GS_WALL_ASSIGN);
}

void gs_blank_display(void)
{
	fb_grayscale = 0;
	gs_vsync_pending = 0;
	memset((void *)fb, 0, sizeof(fb));
	memset((void *)grey_fb, 0, sizeof(grey_fb));
	grey_front = 0;
}

void handle_after_rx()
{
    if (common_taskid == INVALID_TASK_ID)
        return; // still booting, the message is loaded from flash anyway
    mode = NORMAL;
    charging_dismiss();
    is_play_sequentially = 1; // show all parts of the new message
    if (badge_cfg.reset_rx) {
        SYS_ResetExecute();
    } else {
        stop_all_animation();
        enter_animation_mode();
    }
}

int main()
{
	SetSysClock(CLK_SOURCE_PLL_60MHz);
	
#ifdef DEBUG
	debug_init(); // takes PA8 and PA9
#endif
	PRINT("\nDebug console is on UART%d\n", DEBUG);

	cfg_init(); // disp_charging() needs ble_always_on
	btn_key1_set(badge_cfg.key1_pin, badge_cfg.key1_high);
	btn_init();
	if (offlog_is_off())
		wait_for_switch_on();

	cdc_onWrite(legacy_usb_rx);
	hiddev_onWrite(legacy_usb_rx);
	usb_start();

	led_init();
	led_pin_masks(grey_pin);
	grey_mask[0] = 0;
	grey_mask[1] = 0;
	for (int k = 0; k < GREY_PINS; k++) {
		grey_mask[0] |= grey_pin[k][0];
		grey_mask[1] |= grey_pin[k][1];
	}
	TMR0_TimerInit((FREQ_SYS / 2000) / 2);
	TMR0_ITCfg(ENABLE, TMR0_3_IT_CYC_END);
	PFIC_SetPriority(TMR0_IRQn, 0x00);
	PFIC_EnableIRQ(TMR0_IRQn);

	bmlist_init(LED_COLS * 4);

	btn_onOnePress(KEY1, menu_up);
	btn_onOnePress(KEY2, menu_down);
	btn_onLongPress(KEY1, menu_select);

#if HW_KEY_COUNT == 4
	auxbtn_init();
	auxbtn_onOnePress(KEY3, menu_select);
	auxbtn_onOnePress(KEY4, return_to_menu);
#endif

	power_init();
	decay_diag_init();
	btn_onKey1Found(key1_found);
	disp_charging();
	xbm_t spl = {
		.bits = &(badge_cfg.splash_bm_bits),
		.w = badge_cfg.splash_bm_w,
		.h = badge_cfg.splash_bm_h,
		.fh = badge_cfg.splash_bm_fh,
	};
	play_splash(&spl, 0, 0, badge_cfg.splash_speedT);

	if (!badge_cfg.ble_always_on)
		load_bmlist(); // otherwise enter_animation_mode() does it below

	ble_setup();

	spawn_tasks();
	btn_init_task();
	btn_ignore(); // whatever was pressed while the badge started
#if HW_KEY_COUNT == 4
	auxbtn_init_task();
#endif
	ble_link_init();
	stop_all_animation();

	if (badge_cfg.ble_always_on) {
		enter_animation_mode();
	} else {
		mode = MENU;
		disp_menu();
	}
	charging_init(enter_charging_mode, exit_charging_mode);
	while (1) {
		TMOS_SystemProcess();
		watchdog_feed();
	}
}

__INTERRUPT
__HIGH_CODE
void TMR0_IRQHandler(void)
{
	static int i;
	static uint8_t grey_timer, gcol, gstep;
#ifdef __riscv
	static uint8_t lag = 60;       // counts from an interrupt to its port writes
#endif
	static grey_plan_t plan;
	int state;

	if (TMR0_GetITFlag(TMR0_3_IT_CYC_END)) {
		TMR0_ClearITFlag(TMR0_3_IT_CYC_END);

		if (fb_grayscale) {
#ifdef __riscv
			/* 64-level calibrated progressive stacked PWM (greycal.h):
			 * brightest LEDs of a column pair turn on first, dimmer ones join. */
			uint32_t late;

			if (!grey_timer) {     // first time: start with a dark pair
				grey_timer = 1;
				gcol = LED_COLS / 2 - 1;
				gstep = plan.n = 0;
				plan.rest = GREY_REST;
			}
			if (gstep < plan.n) {
				uint32_t other_a = R32_PA_DIR & ~grey_mask[0], other_b = R32_PB_DIR & ~grey_mask[1];
				uint32_t drv_a = R32_PA_PD_DRV & ~grey_mask[0], drv_b = R32_PB_PD_DRV & ~grey_mask[1];
				uint32_t wait = 0;
				do {
					const grey_step_t *s = &plan.s[gstep++];
					uint32_t a = s->a, b = s->b, time = s->time;
					uint32_t sa = drv_a | (s->strong ? a : 0), sb = drv_b | (s->strong ? b : 0);
					a |= other_a;
					b |= other_b;
					late = R32_TMR0_COUNT;
					while (wait && R32_TMR0_COUNT < wait)
						;
					R32_PA_PD_DRV = sa;
					R32_PB_PD_DRV = sb;
					R32_PA_DIR = a;
					R32_PB_DIR = b;
					if (time >= GREY_SHORT) {
						TMR0_RESTART(time - lag);
						if (!wait && late < lag)
							lag = late;
						return;
					}
					TMR0_RESTART(0x3ffffff);
					wait = time;
				} while (gstep < plan.n);
				while (R32_TMR0_COUNT < wait)
					;
			}
			R32_PA_DIR &= ~grey_mask[0];   // all LEDs off
			R32_PB_DIR &= ~grey_mask[1];
			TMR0_RESTART(plan.rest);
			gstep = 0;
			if (++gcol >= LED_COLS / 2) {
				gcol = 0;
				gs_vsync_latch();
			}
			R32_PA_OUT = (R32_PA_OUT & ~grey_mask[0]) | grey_pin[gcol][0];
			R32_PB_OUT = (R32_PB_OUT & ~grey_mask[1]) | grey_pin[gcol][1];
			grey_plan(grey_fb[grey_front], LED_COLS, gcol, grey_pin, &plan);
			return;
#else
			/* Simulator: exercise grey_plan() and latch pending frame at gcol=0 */
			if (!grey_timer) {
				grey_timer = 1;
				gcol = 0;
				gstep = 0;
			}
			if (gcol == 0)
				gs_vsync_latch();
			grey_plan(grey_fb[grey_front], LED_COLS, gcol, grey_pin, &plan);
			if (++gcol >= LED_COLS / 2)
				gcol = 0;
			(void)gstep;
			return;
#endif
		}
		if (grey_timer) {
			grey_timer = 0;
			gcol = 0;
			gstep = 0;
			i = 0;
			leds_releaseall();
#ifdef __riscv
			TMR0_RESTART(TMR0_1BIT_TICKS);
#else
			TMR0_TimerInit(TMR0_1BIT_TICKS);
#endif
		}

		i++;
		state = i&3;

		if (state == 0) {
			if ((i >> 1) >= LED_COLS)
				i = 0;
			led_write2dcol(i >> 2, fb[i >> 1], fb[(i >> 1) + 1]);
		}
		else if (state > (badge_cfg.led_brightness&3))
			leds_releaseall();
	}
}