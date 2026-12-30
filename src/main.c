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
#include "game.h"
#include "flappy.h"
#include "pong.h"
#include "blelink.h"
#include "decaydiag.h"

#include "power.h"
#include "charging.h"
#include "offlog.h"
#include "data.h"
#include "config.h"
#include "debug.h"

#include "ble/setup.h"
#include "ble/profile.h"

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
    DOWNLOAD,
    CLOCK,
	GAME,
	CHARGING,
	POWER_OFF,
    MODES_COUNT,
};

static int menu_cursor=0;
#define MENU_ITEMS_COUNT 6
static const char *menu_labels[] = {
	"ANIMATION",
	"BT-PAIRING",
	"CLOCK MODE",
	"GAMES",
	"SECURITY",
	"OFF"
};
#define MENU_IDX_ANIMATION 0
#define MENU_IDX_BLE       1
#define MENU_IDX_CLOCK     2
#define MENU_IDX_GAMES     3
#define MENU_IDX_SECURITY  4
#define MENU_IDX_OFF       5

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
#define BLE_NEXT_STEP       (1 << 4)
#define CLOCK_TICK          (1 << 5)
#define STOPWATCH_TICK  	(1 << 6)
#define BLE_OFF_DONE 		(1 << 7)
#define MENU_IDLE           (1 << 8)
#define GS_NEXT_STEP        (1 << 9)
#define GS_NOTIFY           (1 << 10)
#define GS_LIVE_ENTER       (1 << 11)
#define GS_LIVE_UNPACK      (1 << 12)
#define GS_BOOTLOADER       (1 << 13)
#define GS_STAT             (1 << 14)

#define TMR0_1BIT_TICKS     ((FREQ_SYS / 2000) / 2)
#define TMR0_GS_BASE_TICKS  (FREQ_SYS / 1000000 * 7)  /* 7, 14, 28, 56, 112, 112+112 us (441 us/dcol -> ~99 Hz) */
#define TMR0_GS_MIN_TICKS   (FREQ_SYS / 1000000 * 4)  /* 4 us minimum sub-slot */
#define TMR0_GS_SAG_K       (4)                       /* R_cathode_ballast / R_anode */
#define GS_BCM_PASSES       (7)                       /* 6 planes with bit-5 split into two 112 us halves */

typedef enum {
    SW_STOPPED,
    SW_RUNNING,
} sw_state_t;

static sw_state_t sw_state = SW_STOPPED;
static uint32_t sw_centiseconds = 0;

static tmosTaskID common_taskid = INVALID_TASK_ID ;

volatile uint16_t fb[LED_COLS] = {0};
volatile uint16_t fb_bcm[GS_BCM_PLANES - 1][LED_COLS] = {{0}};
volatile uint16_t fb_next_planes[GS_BCM_PLANES][LED_COLS] = {{0}};
volatile uint8_t fb_grayscale = 0;
volatile uint8_t gs_vsync_pending = 0;
static volatile uint8_t gs_live_mode = 0;
static volatile int8_t gs_notify_status = 0;
static volatile uint8_t gs_decay_pending = 0;
static volatile uint8_t gs_decay_flags = 0;
static volatile uint8_t gs_decay_on10 = 0;
static volatile uint32_t gs_decay_max = 0;
volatile int mode, is_play_sequentially = 1;
static int clock_active = 0;

static void mode_setup_normal();
static void enter_animation_mode();
static void menu_idle_start();
static void menu_idle_stop();
static void games_stop();
static void disp_clock();
static void disp_menu();
static void menu_up();
static void menu_down();
static void enter_clock_submenu();
static void disp_stopwatch();
void return_to_menu();
static void enter_games_submenu(void);
static void enter_security_submenu();
static void bt_pairing_bypass();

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

	if (events & BLE_NEXT_STEP) {
		ani_xbm_next_frame(&bluetooth, fb, 10, 0);

		return events ^ BLE_NEXT_STEP;
	}
	
	if (events & CLOCK_TICK) {
		disp_clock();
		return events ^ CLOCK_TICK;
	}

	if (events & STOPWATCH_TICK) {
		sw_centiseconds++;
		disp_stopwatch();
		return events ^ STOPWATCH_TICK;
	}

	if (events & MENU_IDLE) {
		enter_animation_mode();
		return events ^ MENU_IDLE;
	}

	if (events & BLE_OFF_DONE) {
		ble_disable_advertise();
		if (badge_cfg.ble_always_on) {
			enter_animation_mode();
		} else {
			return_to_menu();
		}
		return events ^ BLE_OFF_DONE;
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
		ble_disable_advertise();
		charging_dismiss();
		menu_idle_stop();
		games_stop();
		tmos_stop_task(common_taskid, ANI_NEXT_STEP);
		tmos_stop_task(common_taskid, ANI_MARQUE);
		tmos_stop_task(common_taskid, ANI_FLASH);
		tmos_stop_task(common_taskid, BLE_NEXT_STEP);
		tmos_stop_task(common_taskid, GS_NEXT_STEP);
		tmos_stop_task(common_taskid, CLOCK_TICK);
		tmos_stop_task(common_taskid, STOPWATCH_TICK);
		sw_state = SW_STOPPED;
		clock_active = 0;
		gs_anim_stop();
		mode = NORMAL;
		btn_onOnePress(KEY1, NULL);
		btn_onOnePress(KEY2, NULL);
		btn_onLongPress(KEY1, NULL);
		btn_onLongPress(KEY2, return_to_menu);
		return events ^ GS_LIVE_ENTER;
	}

	if (events & GS_LIVE_UNPACK) {
		gs_live_process_pending();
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
		char buf[160];

		ble_link_get_mac(mac);
		ble_link_radio_stats(&all_rx, &bl_rx, &disc_rc, &adv_rc);
		ble_link_arc_range(&rmin, &rmax, &prox);
		int n = snprintf(buf, sizeof(buf),
			"BL m=%u n=%u s=%u rssi=%d mac=%02x%02x%02x%02x%02x%02x disc=%u adv=%u all=%lu bl=%lu chg=%u usb=%u bat=%d mode=%d cact=%u rng=%d..%d p=%u\n",
			ble_link_active(), ble_link_unit_count(), ble_link_my_slot(),
			(int)ble_link_rssi_dbm(),
			mac[5], mac[4], mac[3], mac[2], mac[1], mac[0],
			disc_rc, adv_rc, (unsigned long)all_rx, (unsigned long)bl_rx,
			(unsigned)charging_status(), (unsigned)usb_is_connected(),
			batt_raw2percent(batt_raw()), mode, (unsigned)charging_is_active(),
			(int)rmin, (int)rmax, (unsigned)prox);
		if (n > 0)
			cdc_tx_poll((uint8_t *)buf, n, 50);
		return events ^ GS_STAT;
	}

	return 0;
}

void ble_setup()
{
	ble_hardwareInit();
	tmos_clockInit();
	RF_RoleInit();

	peripheral_init();
	ble_link_radio_init(ble_link_on_rx);
	ble_disable_advertise();

	devInfo_registerService();
	legacy_registerService();
	batt_registerService();
	ng_registerService();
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
	game_stop();
	flappy_stop();
	pong_stop();
	ble_link_stop();
}

static void start_ble_animation()
{
	tmos_stop_task(common_taskid, ANI_NEXT_STEP);
	tmos_stop_task(common_taskid, ANI_MARQUE);
	tmos_stop_task(common_taskid, ANI_FLASH);
	memset(fb, 0, sizeof(fb));

	tmos_start_reload_task(common_taskid, BLE_NEXT_STEP, 500000 / 625);
}

static void start_normal_animation()
{
	tmos_start_reload_task(common_taskid, ANI_MARQUE, ANI_MARQUE_SPEED_T / 625);
	tmos_start_reload_task(common_taskid, ANI_FLASH, ANI_FLASH_SPEED_T / 625);
	tmos_start_task(common_taskid, ANI_NEXT_STEP, 500000 / 625);
	tmos_stop_task(common_taskid, BLE_NEXT_STEP);
}

static void resume_from_streaming()
{
	if (badge_cfg.ble_always_on) {
		ble_disable_advertise();
		enter_animation_mode();
	} else {
		start_ble_animation();
	}
}

static void stop_all_animation()
{
	charging_stop();
	tmos_stop_task(common_taskid, ANI_NEXT_STEP);
	tmos_stop_task(common_taskid, ANI_MARQUE);
	tmos_stop_task(common_taskid, ANI_FLASH);
	tmos_stop_task(common_taskid, BLE_NEXT_STEP);
	tmos_stop_task(common_taskid, GS_NEXT_STEP);
	tmos_stop_task(common_taskid, GS_LIVE_ENTER);
	tmos_stop_task(common_taskid, GS_LIVE_UNPACK);
	gs_live_discard_pending();
	gs_anim_stop();
	gs_vsync_pending = 0;
	gs_live_mode = 0;
	fb_grayscale = 0;
	memset(fb, 0, sizeof(fb));
	memset((void *)fb_bcm, 0, sizeof(fb_bcm));
	memset((void *)fb_next_planes, 0, sizeof(fb_next_planes));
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

// The BLE stack runs on the RTC, setting it drops the connection. So the RTC is
// left alone and the time of day is kept as an offset to it.
static uint32_t clock_offset;

static uint32_t rtc_seconds()
{
    uint16_t year, month, day, hour, minute, second;
    RTC_GetTime(&year, &month, &day, &hour, &minute, &second);
    return hour * 3600UL + minute * 60UL + second;
}

void clock_sync(uint8_t hour, uint8_t minute, uint8_t second)
{
    uint32_t now = (hour * 3600UL + minute * 60UL + second) % 86400;
    clock_offset = (now + 86400 - rtc_seconds()) % 86400;
}

static void disp_clock()
{
    uint32_t t = (rtc_seconds() + clock_offset) % 86400;
    uint16_t hour = t / 3600, minute = t % 3600 / 60;
    memset(fb, 0, sizeof(fb));

    char buf[6];
    buf[0] = '0' + hour / 10;
    buf[1] = '0' + hour % 10;
    buf[2] = ':';
    buf[3] = '0' + minute / 10;
    buf[4] = '0' + minute % 10;
    buf[5] = '\0';

    fb_puts(buf, 5, 2, 2);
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

static void menu_select(){
    switch (menu_cursor) {
        case MENU_IDX_ANIMATION:
            mode = NORMAL;
            btn_onOnePress(KEY1, NULL);
            btn_onOnePress(KEY2, bm_transition);
            mode_setup_normal();
            break;
        case MENU_IDX_BLE:
			mode = DOWNLOAD;
			menu_idle_stop();
			btn_onOnePress(KEY1, NULL);
			btn_onOnePress(KEY2, NULL);
			btn_onLongPress(KEY1, NULL);
			btn_onLongPress(KEY2, return_to_menu);
			if (badge_cfg.ble_security) {
				uint16_t auth_code = tmos_rand() % 10000;
				legacy_set_auth_code(auth_code);
				ble_enable_advertise();
		#if HW_KEY_COUNT == 4
				auxbtn_onOnePress(KEY4, bt_pairing_bypass);
		#else
				btn_onLongPress(KEY1, bt_pairing_bypass);
		#endif
				disp_auth_code(auth_code);
			} else {
				ble_enable_advertise();
				start_ble_animation();
		#if HW_KEY_COUNT == 4
				auxbtn_onOnePress(KEY4, return_to_menu);
		#else
				btn_onLongPress(KEY1, return_to_menu);
		#endif
			}
			break;
        case MENU_IDX_CLOCK:
            enter_clock_submenu();
            break;
        case MENU_IDX_GAMES:
            enter_games_submenu();
            break;
        case MENU_IDX_SECURITY:
            enter_security_submenu();
            break;
        case MENU_IDX_OFF:
            ble_disable_advertise();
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

static void disp_stopwatch()
{
    uint32_t cs = sw_centiseconds;
    uint32_t minutes = cs / 6000;
    uint32_t seconds = (cs % 6000) / 100;
    uint32_t centis  = cs % 100;

    char buf[8];
    buf[0] = '0' + minutes % 10;  // M:SS:cs - to be able to fit it on the badge at the usual font size 5x7
    buf[1] = ':';
    buf[2] = '0' + seconds / 10;
    buf[3] = '0' + seconds % 10;
    buf[4] = ':';
    buf[5] = '0' + centis / 10;
    buf[6] = '0' + centis % 10;
    buf[7] = '\0';

    memset(fb, 0, sizeof(fb));
    fb_puts(buf, 7, 2, 2);  
}

static void sw_startstop()
{
    if (sw_state == SW_STOPPED) {
        sw_state = SW_RUNNING;
        tmos_start_reload_task(common_taskid, STOPWATCH_TICK, 10000 / 625);
    } else {
        sw_state = SW_STOPPED;
        tmos_stop_task(common_taskid, STOPWATCH_TICK);
    }
}

static void sw_reset()
{
    sw_centiseconds = 0;
    disp_stopwatch();
}

static void sw_back()
{
    sw_state = SW_STOPPED;
    tmos_stop_task(common_taskid, STOPWATCH_TICK);
    enter_clock_submenu();
}

// Clock submenu: 0 = Time, 1 = Stopwatch
static int clock_submenu_sel = 0;

static void disp_clock_submenu()
{
    memset(fb, 0, sizeof(fb));
    if (clock_submenu_sel == 0)
        fb_putchar_small('>', 0, 0);
    else
        fb_putchar_small('>', 0, 6);

    fb_puts_small("TIME", 4, 4, 0);
    fb_puts_small("STOPWATCH", 9, 4, 6);
    menu_idle_start();
}

static void clock_submenu_nav()
{
    clock_submenu_sel ^= 1;
    disp_clock_submenu();
}

static void clock_submenu_select()
{
    menu_idle_stop();
    if (clock_submenu_sel == 0) {
        // Enter Time mode
        clock_active = 1;
        tmos_start_reload_task(common_taskid, CLOCK_TICK, 1000000 / 625);
        btn_onOnePress(KEY1, NULL);
        btn_onOnePress(KEY2, NULL);
		btn_onLongPress(KEY1, NULL);
        btn_onLongPress(KEY2, enter_clock_submenu);
    } else {
        // Enter Stopwatch mode
        sw_state = SW_STOPPED;
        sw_centiseconds = 0;
        disp_stopwatch();
        btn_onOnePress(KEY1, sw_startstop);
        btn_onOnePress(KEY2, sw_reset);
		btn_onLongPress(KEY1, NULL);
        btn_onLongPress(KEY2, sw_back);
    }
}

static int security_submenu_sel = 0;  // 0 = ENABLE, 1 = DISABLE 

static void disp_security_submenu()
{
    memset(fb, 0, sizeof(fb));
    if (security_submenu_sel == 0)
        fb_putchar_small('>', 0, 0);
    else
        fb_putchar_small('>', 0, 6);

    fb_puts_small("ENABLE", 6, 4, 0);
    fb_puts_small("DISABLE", 7, 4, 6);
    menu_idle_start();
}

static void security_submenu_nav()
{
    security_submenu_sel ^= 1;
    disp_security_submenu();
}

static void security_submenu_select()
{
    badge_cfg.ble_security = (security_submenu_sel == 0) ? 1 : 0;
    cfg_writeflash_def(&badge_cfg);
    return_to_menu();
}

static void bt_pairing_bypass()
{
    legacy_bypass_auth();       // skip auth for this session
#if HW_KEY_COUNT == 4
    auxbtn_onOnePress(KEY4, return_to_menu);  // restore KEY4 to normal
#else
    btn_onLongPress(KEY1, return_to_menu);    // restore KEY1 long-press to normal
#endif
    start_ble_animation();      // drop PIN display, show BT animation
}

static void enter_security_submenu()
{
    stop_all_animation();
    // cursor starts on current state
    security_submenu_sel = badge_cfg.ble_security ? 0 : 1;
    btn_onOnePress(KEY1, security_submenu_nav);   // navigate up/down
    btn_onOnePress(KEY2, security_submenu_nav);   // navigate up/down
#if HW_KEY_COUNT == 4
    auxbtn_onOnePress(KEY3, security_submenu_select);  // confirm
    auxbtn_onOnePress(KEY4, return_to_menu);           // cancel
#else
    btn_onLongPress(KEY1, security_submenu_select);    // confirm
    btn_onLongPress(KEY2, badge_cfg.ble_always_on ? security_submenu_select : return_to_menu);
#endif
    disp_security_submenu();
}

static void enter_clock_submenu()
{
    clock_active = 0;
    tmos_stop_task(common_taskid, CLOCK_TICK);
    stop_all_animation();
    clock_submenu_sel = 0;

    btn_onOnePress(KEY1, clock_submenu_nav);
    btn_onOnePress(KEY2, clock_submenu_nav);
#if HW_KEY_COUNT == 4
	btn_onLongPress(KEY1, NULL);
    btn_onLongPress(KEY2, NULL);
    auxbtn_onOnePress(KEY3, clock_submenu_select);
    auxbtn_onOnePress(KEY4, return_to_menu);
#else
    btn_onLongPress(KEY1, clock_submenu_select);
    btn_onLongPress(KEY2, badge_cfg.ble_always_on ? clock_submenu_select : return_to_menu);
#endif

    disp_clock_submenu();
}

// Games submenu: 0 = Snake, 1 = Flappy, 2 = Pong, 3 = Arc, 4 = Koi Pond, 5 = Optical
#define GAMES_COUNT 6
static int games_submenu_sel = 0;

static void disp_games_submenu(void)
{
    memset(fb, 0, sizeof(fb));
    static const char *labels[] = { "SNAKE", "FLAPPY", "PONG", "ARC", "KOI POND", "OPTICAL" };

    int page  = games_submenu_sel / 2;
    int item0 = page * 2;
    int item1 = page * 2 + 1;

    if (games_submenu_sel == item0)
        fb_putchar_small('>', 0, 0);
    fb_puts_small((char *)labels[item0], strlen(labels[item0]), 4, 0);

    if (item1 < GAMES_COUNT) {
        if (games_submenu_sel == item1)
            fb_putchar_small('>', 0, 6);
        fb_puts_small((char *)labels[item1], strlen(labels[item1]), 4, 6);
    }
    menu_idle_start();
}

static void games_submenu_nav(void)
{
    games_submenu_sel = (games_submenu_sel + 1) % GAMES_COUNT;
    disp_games_submenu();
}

static void games_submenu_select(void)
{
    mode = GAME;
    menu_idle_stop();
    stop_all_animation();
#if HW_KEY_COUNT != 4
    btn_onLongPress(KEY1, NULL);
    btn_onLongPress(KEY2, return_to_menu);
#endif
    switch (games_submenu_sel) {
        case 0:
            game_start((uint16_t *)fb);
            break;
        case 1:
            flappy_start((uint16_t *)fb);
            break;
        case 2:
            pong_start((uint16_t *)fb);
            break;
        case 3:
            ble_link_start(BLELINK_ARC);
            break;
        case 4:
            ble_link_start(BLELINK_KOI);
            break;
        case 5:
            ble_link_start(BLELINK_OPTICAL);
            break;
    }
}

static void enter_games_submenu(void)
{
    games_submenu_sel = 0;
    stop_all_animation();

    btn_onOnePress(KEY1, games_submenu_nav);
    btn_onOnePress(KEY2, games_submenu_nav);
#if HW_KEY_COUNT == 4
    auxbtn_onOnePress(KEY3, games_submenu_select);
    auxbtn_onOnePress(KEY4, return_to_menu);
#else
    btn_onLongPress(KEY1, games_submenu_select);
    btn_onLongPress(KEY2, badge_cfg.ble_always_on ? games_submenu_select : return_to_menu);
#endif

    disp_games_submenu();
}

void return_to_menu()
{
    ble_disable_advertise();
    charging_dismiss();
    games_stop();
    stop_all_animation();
    tmos_stop_task(common_taskid, CLOCK_TICK);
    tmos_stop_task(common_taskid, STOPWATCH_TICK);
    sw_state = SW_STOPPED;
    clock_active = 0;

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
	menu_cursor = MENU_IDX_ANIMATION; // holding the key again leads back here
	btn_onOnePress(KEY2, bm_transition);
	btn_onLongPress(KEY1, NULL);
	btn_onLongPress(KEY2, return_to_menu);
	if (gs_anim_load()) {
		tmos_stop_task(common_taskid, ANI_NEXT_STEP);
		tmos_stop_task(common_taskid, ANI_MARQUE);
		tmos_stop_task(common_taskid, ANI_FLASH);
		tmos_stop_task(common_taskid, BLE_NEXT_STEP);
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
		memset((void *)fb_bcm, 0, sizeof(fb_bcm));
		memset((void *)fb_next_planes, 0, sizeof(fb_next_planes));
		reload_bmlist();
		start_normal_animation();
	}
}

static void enter_animation_mode()
{
	mode = NORMAL;
	streaming_enabled = 0;
	games_stop();
	tmos_stop_task(common_taskid, CLOCK_TICK);
	tmos_stop_task(common_taskid, STOPWATCH_TICK);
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
	ble_disable_advertise();
	menu_idle_stop();
	games_stop();
	stop_all_animation();
	tmos_stop_task(common_taskid, CLOCK_TICK);
	tmos_stop_task(common_taskid, STOPWATCH_TICK);
	sw_state = SW_STOPPED;
	clock_active = 0;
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
	for (int k = 0; k < LED_COLS; k++) {
		fb[k] = fb_next_planes[0][k];
		for (int p = 0; p < GS_BCM_PLANES - 1; p++)
			fb_bcm[p][k] = fb_next_planes[p + 1][k];
	}
	gs_vsync_pending = 0;
}

void gs_commit_packed_frame(const uint8_t *px)
{
	if (!fb_grayscale) {
		gs_vsync_pending = 0;
		gs_unpack_pixels_to_planes(px, fb, fb_bcm);
		return;
	}
	gs_vsync_pending = 0;
	gs_unpack_pixels_to_planes(px, fb_next_planes[0], &fb_next_planes[1]);
	gs_vsync_pending = 1;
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

uint8_t ble_rx_allowed(void)
{
	return mode == DOWNLOAD ? 1 : 0;
}

void handle_after_rx()
{
    if (common_taskid == INVALID_TASK_ID)
        return; // still booting, the message is loaded from flash anyway
    int from_ble = (mode == DOWNLOAD);
    mode = NORMAL; /* close ble_rx_allowed() immediately; GATT write ACK still completes */
    charging_dismiss();
    is_play_sequentially = 1; // show all parts of the new message
    if (badge_cfg.reset_rx) {
        SYS_ResetExecute();
    } else {
        tmos_stop_task(common_taskid, CLOCK_TICK);
        tmos_stop_task(common_taskid, STOPWATCH_TICK);
        sw_state = SW_STOPPED;
        clock_active = 0;
        stop_all_animation();
        if (from_ble) {
            disp_ble_off();
            tmos_start_task(common_taskid, BLE_OFF_DONE, 1500000 / 625);
        } else if (badge_cfg.ble_always_on) {
            tmos_set_event(common_taskid, BLE_OFF_DONE);
        } else {
            disp_ble_off();
            tmos_start_task(common_taskid, BLE_OFF_DONE, 1500000 / 625);
        }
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
	game_init();
	flappy_init();
	pong_init();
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
	static uint8_t gs_dcol, gs_pass, was_gs, gs_off_sub;
	static uint32_t gs_off_ticks;
	static const uint8_t gs_pass_plane[GS_BCM_PASSES] = { 5, 0, 2, 4, 1, 5, 3 };
	static const uint8_t gs_pass_shift[GS_BCM_PASSES] = { 4, 0, 2, 4, 1, 4, 3 };
	int state;

	if (TMR0_GetITFlag(TMR0_3_IT_CYC_END)) {
		TMR0_ClearITFlag(TMR0_3_IT_CYC_END);

		if (fb_grayscale) {
			if (gs_off_sub) {
				leds_releaseall();
				gs_off_sub = 0;
				TMR0_TimerInit(gs_off_ticks);
				return;
			}

			leds_releaseall();

			if (gs_pass == 0 && gs_dcol == 0)
				gs_vsync_latch();

			uint8_t dcol = gs_dcol;
			uint8_t pass = gs_pass;
			uint8_t plane = gs_pass_plane[pass];
			int col = dcol << 1;
			uint16_t out1, out2;
			if (plane == 0) {
				out1 = fb[col];
				out2 = fb[col + 1];
			} else {
				out1 = fb_bcm[plane - 1][col];
				out2 = fb_bcm[plane - 1][col + 1];
			}
			uint32_t phase_ticks = TMR0_GS_BASE_TICKS << gs_pass_shift[pass];

			gs_dcol++;
			if ((gs_dcol << 1) >= LED_COLS) {
				gs_dcol = 0;
				gs_pass++;
				if (gs_pass >= GS_BCM_PASSES)
					gs_pass = 0;
			}

			if (out1 | out2) {
				int n = led_write2dcol_gs(dcol, out1, out2);
				uint32_t on_ticks = (phase_ticks * (uint32_t)(n + TMR0_GS_SAG_K))
				                  / (uint32_t)(22 + TMR0_GS_SAG_K);
				if (on_ticks < TMR0_GS_MIN_TICKS)
					on_ticks = TMR0_GS_MIN_TICKS;
				if (on_ticks + TMR0_GS_MIN_TICKS < phase_ticks) {
					gs_off_ticks = phase_ticks - on_ticks;
					gs_off_sub = 1;
					TMR0_TimerInit(on_ticks);
				} else {
					TMR0_TimerInit(phase_ticks);
				}
			} else {
				TMR0_TimerInit(phase_ticks);
			}
			was_gs = 1;
		} else {
			if (was_gs) {
				was_gs = 0;
				gs_dcol = 0;
				gs_pass = 0;
				gs_off_sub = 0;
				TMR0_TimerInit(TMR0_1BIT_TICKS);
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
}