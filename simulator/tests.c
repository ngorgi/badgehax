#include <stdio.h>
#include <string.h>

#include "sim.h"
#include "decaydiag.h"

/* Entries of the menu */
enum { ENTRY_WALL, ENTRY_KOI, ENTRY_ANIMATION, ENTRY_EXTRAS, ENTRY_OFF };

/* Boots with picture 1 on the display */
static void start_with_message(void)
{
	start();
	check(send_usb(still(1)) == 0, "message accepted");
	run(1000);
	check(mode == NORMAL && shows(1), "message is on the display");
}

static void select_off(void)
{
	press(&key2, HOLD);
	for (int i = 0; i < ENTRY_OFF; i++)
		press(&key2, TAP);
}

/* Menu ----------------------------------------------------------------------------- */

static void menu(void)
{
	start_with_message();
	press(&key2, TAP);
	press(&key1, TAP);
	run(500);
	check(mode == NORMAL && shows(1), "short presses change nothing");

	press(&key2, HOLD);
	check(mode == MENU, "holding KEY2 opens the menu");
	run(8500);
	check(mode == MENU, "it is still there after 9 s");
	run(3000);
	check(mode == NORMAL && shows(1), "after 10 s the message is back by itself");

	open_entry(ENTRY_WALL);
	check(mode == GAME && ble_link_active() == BLELINK_WALL, "holding KEY2 opens VIDEO WALL");
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE, "holding KEY2 exits to menu");
	press(&key1, HOLD);
	check(mode == GAME && ble_link_active() == BLELINK_WALL, "holding KEY1 opens an entry too");
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE, "back to menu");
	run(11000);
	check(mode == NORMAL && shows(1), "idle menu returns to message");

	press(&key2, HOLD);
	run(8000);
	press(&key2, TAP);
	run(8000);
	check(mode == MENU, "a key press starts the 10 s again");
	run(3000);
	check(mode == NORMAL, "and then the menu closes");
}

static void games(void)
{
	bool steady = true;

	start_with_message();
	open_entry(ENTRY_EXTRAS);
	press(&key2, HOLD);
	run(400);
	check(mode == GAME && ble_link_active() == BLELINK_ARC, "ARC runs");
	send_usb(still(2));
	run(1000);
	for (int i = 0; i < 40; i++) {
		run(500);
		steady &= mode == NORMAL && shows(2);
	}
	check(steady, "a message ends the mode and stays on the display");

	// Top-level VIDEO WALL and KOI POND
	open_entry(ENTRY_WALL);
	check(mode == GAME && ble_link_active() == BLELINK_WALL, "VIDEO WALL runs");
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE, "holding KEY2 exits VIDEO WALL to menu");

	press(&key2, TAP); /* cursor moves from WALL (0) to KOI POND (1) */
	press(&key2, HOLD);
	check(mode == GAME && ble_link_active() == BLELINK_KOI, "KOI POND runs");
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE, "holding KEY2 exits KOI POND to menu");

	// ANIMATION returns directly to message display
	press(&key2, TAP); /* cursor moves from KOI POND (1) to ANIMATION (2) */
	press(&key2, HOLD);
	run(500);
	check(mode == NORMAL && shows(2), "ANIMATION returns to display");

	// Extras submenu: ARC (0), OPT DEMO (1)
	open_entry(ENTRY_EXTRAS);
	press(&key2, HOLD); /* enter ARC */
	check(mode == GAME && ble_link_active() == BLELINK_ARC, "extras demo runs");
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE, "holding KEY2 exits extras demo to menu");
	press(&key2, HOLD); /* re-enter EXTRAS submenu */
	press(&key2, TAP);
	press(&key2, HOLD); /* enter OPT DEMO */
	check(mode == GAME && ble_link_active() == BLELINK_OPTICAL, "extras demo runs");
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE, "holding KEY2 exits extras demo to menu");
}

/* Power ---------------------------------------------------------------------------- */

static void off_with(volatile bool *key)
{
	start_with_message();
	select_off();
	*key = true;
	run(1500);
	check(!seen.power_off, "the badge waits until the key is released");
	check(pixels() == 0, "the display is dark right away");
	*key = false;
	run(500);
	check(seen.power_off && !seen.off_with_key, "then it is off");
}

static void off_with_key1(void)
{
	off_with(&key1);
}

static void off_with_key2(void)
{
	off_with(&key2);
}

/* Off and on. Every part is a new start of the badge, with whatever woke it up. */

static void goes_off(void)
{
	start_with_message();
	select_off();
	press(&key2, HOLD);
	check(seen.power_off && seen.rtc_set == 1, "the badge goes off, the time starts at 0");
}

static void stays_off(void)
{
	bool dark = !seen.usb;

	for (int i = 0; i < 1000; i++) {
		run(10);
		dark &= pixels() == 0 && !seen.usb;
	}
	check(dark, "nothing of this is to be seen");
	check(seen.power_off == 1 && seen.rtc_set == 0, "the badge is off again, the time goes on");
}

static void comes_on(void)
{
	check(pixels() > 0 && seen.usb, "the badge starts");
	run(5000);
	check(mode == NORMAL && shows(1), "the message is there, no menu");
	check(!seen.bootloader && !seen.power_off, "and it keeps running");
}

static void disturbed(void) // a disturbance or a reset, or KEY2 was released
{
	stays_off();
}

static void key1_touched(void)
{
	key1 = true;
	run(700);
	key1 = false;
	stays_off();
}

static void key1_flutters(void)
{
	for (int i = 0; i < 200; i++) {
		key1 = i & 1;
		run(rand() % 60);
	}
	key1 = false;
	stays_off();
}

static void both_touched(void)
{
	for (int i = 0; i < 4; i++) {
		run(1500);
		check(!seen.power_off, "the badge waits for a key");
		press(i & 1 ? &key1 : &key2, 500);
	}
	stays_off();
}

static void key1_held(void)
{
	key1 = true;
	run(1000);
	key1 = false;
	comes_on();
}

static void key1_held_very_long(void)
{
	key1 = true;
	run(8000);
	check(mode == NORMAL && shows(1), "the message is there although KEY1 is still down");
	key1 = false;
	run(1000);
	check(mode == NORMAL && shows(1), "releasing it changes nothing");
	press(&key2, HOLD);
	press(&key1, TAP);
	press(&key1, HOLD);
	check(seen.power_off && seen.rtc_set == 1, "KEY1 works as usual afterwards");
}

static void key2_twice(void)
{
	run(1000); // woke up when it was released
	key2 = true;
	run(1000);
	key2 = false;
	comes_on();
}

static void just_starts(void)
{
	run(5000);
	check(mode == NORMAL && shows(1), "it starts without any key");
}

static void off_and_on(void)
{
	next_start(goes_off);
	next_start(disturbed);
	next_start(key1_touched);
	next_start(key1_flutters);
	next_start(both_touched);
	next_start(key1_held);
	next_start(just_starts); // a reset while the badge is on
	next_start(goes_off);
	next_start(key2_twice);
	next_start(just_starts);
	next_start(goes_off);
	next_start(key1_held_very_long);
	next_start(disturbed);
	next_start(key1_held);
}

static void goes_off_without_key1(void)
{
	run(4000);
	send_usb(still(1));
	run(1000);
	select_off();
	press(&key2, HOLD);
	check(seen.power_off && badge_cfg.key1_pin == KEY1_UNKNOWN, "off, and KEY1 is not known");
}

/* Nobody could know how to switch it on again then, so anything will do */
static void on_without_key1(void)
{
	next_start(goes_off_without_key1);
	next_start(just_starts);
}

/* The wrong pin was learned and looks pressed or not, KEY2 must work anyway */
static void wrong_key1_pressed(void)
{
	board.tied_low[0] = 1u << 6;
	run(1000);
	comes_on();
}

static void learns_wrong_key1(void)
{
	start_with_message();
	badge_cfg.key1_pin = 6;
	cfg_writeflash_def(&badge_cfg);
	switch_off();
	run(100);
}

static void wrong_key1(void)
{
	next_start(learns_wrong_key1);
	next_start(disturbed);
	next_start(key2_twice);
	next_start(learns_wrong_key1);
	next_start(wrong_key1_pressed);
}

/* Whatever was in the flash before does not keep the badge from starting */
static void sends_message(void)
{
	start_with_message();
}

static void old_flash(void)
{
	next_start(sends_message);
	srand(turn);
	for (int i = 0; i < 0x100; i++)
		flash[0x7C00 + i] = turn == 0 ? 0 : turn == 1 ? 0xA1 : rand();
	next_start(just_starts);
	next_start(goes_off);
	next_start(disturbed);
	next_start(key1_held);
}

static void start_on_charger(void)
{
	memcpy(flash, still(1)->data, still(1)->len);
	board.charging = true;
	start();
	check(mode == NORMAL && shows(1), "the message is there on the charger too");
}

static void bootloader(void)
{
	start_with_message();
	press(&key2, 2700);
	check(seen.bootloader && !seen.old_jump, "holding KEY2 for 3 s leads to the bootloader");
}

static void usb_bootloader(void)
{
	uint8_t cmd[GS_BOOT_MAGIC_LEN];
	memcpy(cmd, GS_BOOT_MAGIC, GS_BOOT_MAGIC_LEN);

	start_with_message();
	check(legacy_usb_rx(cmd, sizeof(cmd)) == 0, "G16BOOT! command accepted");
	check(!seen.bootloader, "bootloader jump deferred out of USB ISR");
	run(100);
	check(seen.bootloader && !seen.old_jump, "G16BOOT! enters USB ISP bootloader");
}

/* The main loop is busy while a game shows its end screen, and the key is released and
 * pressed again meanwhile. Those are two presses of 1.9 s and not a long one. */
static void busy_main_loop(void)
{
	static const struct { bool down; int scans; } busy[] = { { true, 10 }, { false, 30 }, { true, 10 } };

	start_with_message();
	key2 = true;
	run(1700);
	for (int i = 0; i < 3; i++) {
		key2 = busy[i].down;
		for (int n = 0; n < busy[i].scans; n++)
			TMR3_IRQHandler();
	}
	run(1700);
	key2 = false;
	run(1000);
	check(!seen.bootloader, "two presses are not a long one");
	press(&key2, 2700);
	check(seen.bootloader, "a long press still leads to the bootloader");
}

static void watchdog(void)
{
	start_with_message();
	run(120000);
	check(!seen.restart, "runs for 2 minutes without a restart");
	for (int i = 0; i < 29 * 50; i++)
		TMR3_IRQHandler();
	check(!seen.restart, "a main loop that hangs for 29 s is fine");
	for (int i = 0; i < 2 * 50; i++)
		TMR3_IRQHandler();
	check(seen.restart, "after 30 s the badge restarts");
}

/* Messages -------------------------------------------------------------------------- */

static struct message *two_pictures(void)
{
	static struct message m;
	uint16_t columns[2 * LED_COLS];

	message_start(&m);
	for (int part = 1; part <= 2; part++) {
		picture(part, columns);
		picture(part, columns + LED_COLS);
		message_add(&m, FIXED, columns, 2 * LED_COLS);
	}
	return &m;
}

static bool shows_both(void)
{
	bool first = false, second = false;

	for (int i = 0; i < 800; i++) {
		run(50);
		first |= shows(1);
		second |= shows(2);
	}
	return first && second;
}

static void two_parts(void)
{
	start();
	press(&key2, TAP); // stops at one part
	run(300);
	send_usb(two_pictures());
	check(shows_both(), "a new message shows all its parts again");
}

static void key_while_starting(void)
{
	memcpy(flash, two_pictures()->data, two_pictures()->len);
	run(1200);
	press(&key2, TAP);
	run(4000);
	press(&key2, HOLD);
	check(mode == MENU, "holding KEY2 opens the menu");
	run(11000);
	check(shows_both(), "a key that was pressed during the start does not count later");
}

static void width_41(void)
{
	static struct message m;
	uint16_t columns[LED_COLS];
	int blank = 0;

	start();
	picture(1, columns);
	message_start(&m);
	message_add(&m, FIXED, columns, 41);
	send_usb(&m);
	run(1000);
	for (int i = 0; i < 600; i++) {
		run(50);
		blank += pixels() == 0;
	}
	check(blank == 0, "41 columns do not blink");
}

static void blank_messages(void)
{
	static struct message m;
	uint16_t columns[8] = { 0 };

	start_with_message();
	message_start(&m);
	message_add(&m, FIXED, columns, 8);
	send_usb(&m);
	run(1000);
	check(pixels() == 0, "a blank message clears the display");
	message_start(&m);
	check(send_usb(&m) == 0, "a message without any part does no harm");
	run(2000);
	check(pixels() == 0, "the display stays dark");
	send_usb(still(2));
	run(1000);
	check(shows(2), "the next message is displayed");
}

static void oversized(void)
{
	static struct message m;
	static uint16_t columns[8 * 900];

	for (int i = 0; i < 8 * 900; i++)
		columns[i] = 0x7FF;
	start_with_message();
	message_start(&m);
	message_add(&m, LEFT, columns, 8 * (LEGACY_MAX_CHUNKS + 1));
	check(send_usb(&m) != 0, "a message that is too large is rejected");
	message_start(&m);
	for (int part = 0; part < 6; part++)
		message_add(&m, LEFT, columns, 8 * 900);
	check(send_usb(&m) != 0, "a very large one too");
	run(1000);
	check(shows(1), "the old message stays");

	message_start(&m);
	message_add(&m, LEFT, columns, 8 * LEGACY_MAX_CHUNKS);
	for (int i = 0; i < 8; i++) {
		check(send_usb(&m) == 0, "the largest one that fits is accepted");
		run(1500);
	}
	send_usb(still(2));
	run(1000);
	check(shows(2), "a normal message works afterwards");
}

/* Keys -------------------------------------------------------------------------------- */

static void quick_taps(void)
{
	start_with_message();
	press(&key2, HOLD);
	for (int i = 0; i < ENTRY_OFF; i++) {
		key2 = true;
		run(80);
		key2 = false;
		run(80);
	}
	run(200);
	press(&key2, HOLD);
	check(seen.power_off, "five quick taps lead to OFF");
}

static void bouncing_key(void)
{
	int before;

	start_with_message();
	press(&key2, HOLD);
	before = pixels();
	for (int i = 0; i < 40; i++) {
		key2 = i & 1;
		run(3);
	}
	key2 = true;
	run(150);
	for (int i = 0; i < 10; i++) {
		key2 = i & 1;
		run(3);
	}
	key2 = false;
	run(400);
	check(pixels() == before && !(fb[0] & 0x1F) && fb[0] & 0x7C0,
			"a bouncing key counts once, the arrow is in the second line");
}

/* KEY1 is found on every free pin, whatever it connects the pin to and whether there
 * is a resistor on the board or not */
static void wire_key1(void)
{
	static const struct { int port, pin; } pins[11] = {
		{ 0, 1 }, { 0, 2 }, { 0, 3 }, { 0, 6 }, { 0, 7 }, { 0, 8 }, { 0, 9 },
		{ 0, 13 }, { 0, 14 }, { 1, 16 }, { 1, 17 },
	};

	board.port = pins[turn / 4].port;
	board.pin = pins[turn / 4].pin;
	board.to_supply = turn & 1;
	if (turn & 2)
		(board.to_supply ? board.tied_low : board.tied_high)[board.port] = 1u << board.pin;
}

/* What the pins do while the badge is off. None may float, and nothing but the keys may
 * wake it up. */
static void off_pins(void)
{
	uint32_t a = 0xFFFF & ~GPIO_Pin_5, b = 0xFFFFFF & ~(GPIO_Pin_10 | GPIO_Pin_11);
	uint32_t key, leds_a = 0x9C10, leds_b = 0x3CF3FF;

	wire_key1();
	board.tied_low[0] |= turn < 4 ? GPIO_Pin_7 : 0; // a pin that is connected to ground
	start();
	check(badge_cfg.key1_pin == board.pin, "KEY1 is known");
	select_off();
	press(&key2, HOLD);
	check(seen.power_off, "the badge is off");

	check((pins[0].up ^ pins[0].down) == a && (pins[1].up ^ pins[1].down) == b,
			"all pins have a resistor, but not the ones of the battery and of USB");
	check((pins[0].up & leds_a) == leds_a && (pins[1].up & leds_b) == leds_b,
			"the pins of the LEDs all have the same level");
	check(!(pins[0].up & board.tied_low[0] & GPIO_Pin_7), "no current flows for nothing");

	key = board.port == 0 ? 1u << board.pin : 0;
	check(pins[0].rise == (board.to_supply ? key : 0) && pins[0].fall == (board.to_supply ? 0 : key),
			"on PA only KEY1 wakes the badge up, and when it is pressed");
	check(pins[board.port].up >> board.pin & 1 ? !board.to_supply : board.to_supply,
			"the resistor pulls KEY1 the other way");
	check(pins[1].rise == GPIO_Pin_22 && !pins[1].fall, "on PB only KEY2 does, when it is released");
	check(seen.off_irqs == (1 << GPIO_A_IRQn | 1 << GPIO_B_IRQn), "no other interrupt is left");
}

/* As long as KEY1 is not known, KEY1 of an older board and the charging cable do too */
static void off_pins_without_key1(void)
{
	goes_off_without_key1();
	check(pins[0].rise == GPIO_Pin_1 && pins[0].fall == GPIO_Pin_0, "PA1 and the cable");
	check(pins[1].rise == GPIO_Pin_22 && !pins[1].fall, "and KEY2");
}

static void find_key1(void)
{
	int off, animation;

	wire_key1();
	run(4000);
	send_usb(still(1));
	run(1500);
	press(&key2, TAP);
	check(badge_cfg.key1_pin == KEY1_UNKNOWN, "KEY1 is not known at first");
	press(&key1, 80);
	check(badge_cfg.key1_pin == board.pin && badge_cfg.key1_high == board.to_supply,
			"a short press is enough to find it");
	check(!shows(1) && pixels() > 30, "KEY1 OK is on the display");
	run(3000);
	check(shows(1), "then the message is back");

	press(&key2, HOLD);
	press(&key1, TAP);
	off = pixels();
	press(&key2, TAP);
	animation = pixels();
	press(&key1, TAP);
	check(off == pixels() && off != animation, "KEY1 goes up in the menu, KEY2 down");
	if (turn == 0) { // once is enough, the badge has to go on
		press(&key1, HOLD);
		check(seen.power_off, "KEY1 opens an entry");
	}
}

static void find_key1_after_restart(void)
{
	int before;

	wire_key1();
	key1 = turn == 0; // it was switched off
	run(1000);
	key1 = false;
	run(4000);
	check(shows(1), "message is on the display");
	press(&key2, HOLD);
	before = pixels();
	press(&key1, TAP);
	check(mode == MENU && pixels() != before, "KEY1 is still known after a restart");
}

static void key1_held_at_start(void)
{
	key1 = true;
	run(4000);
	key1 = false;
	run(3000);
	check(badge_cfg.key1_pin == KEY1_UNKNOWN, "a key held at the start is not learned");
	run(3000);
	press(&key1, TAP);
	check(badge_cfg.key1_pin == 1, "the next press is");
}

static void key1_held_long(void)
{
	run(4000);
	press(&key1, 7000);
	run(6000);
	check(badge_cfg.key1_pin == KEY1_UNKNOWN, "7 s are not a key press");
	press(&key1, TAP);
	check(badge_cfg.key1_pin == 1, "the next short one is");
}

static void key1_on_two_pins(void)
{
	board.also = 6;
	run(4000);
	press(&key1, TAP);
	check(badge_cfg.key1_pin == 1 || badge_cfg.key1_pin == 6, "either pin will do");
}

/* A pin that tells whether the cable is plugged in */
static void key1_is_no_cable(void)
{
	board.pin = 13;
	for (int plugged = 1; plugged >= -1; plugged--) {
		board.tied_high[0] = plugged ? 1u << 6 : 0;
		board.tied_low[0] = plugged ? 0 : 1u << 6;
		run(8000);
		check(badge_cfg.key1_pin == KEY1_UNKNOWN, "the cable is not taken for KEY1");
	}
	press(&key1, TAP);
	check(badge_cfg.key1_pin == 13, "KEY1 is found afterwards");
}

static void key1_with_noise(void)
{
	board.pin = 13;
	board.noisy[0] = 1u << 7;
	run(4000);
	press(&key1, TAP);
	check(badge_cfg.key1_pin == 13, "a noisy pin does not get in the way");
}

static void key1_stuck(void)
{
	run(4000);
	board.tied_low[0] = 1u << 6;
	btn_key1_set(6, 0);
	run(14000);
	select_off();
	press(&key2, HOLD);
	run(6000);
	check(seen.power_off, "OFF works when KEY1 looks pressed all the time");
}

static uint8_t get_grey_val(int x, int y)
{
	return grey_fb[grey_front][y * LED_COLS + x];
}

static bool shows_gs(int offset)
{
	for (int y = 0; y < LED_ROWS; y++) {
		for (int x = 0; x < LED_COLS; x++) {
			uint8_t exp = (x + y + offset) & 0x0F;
			if (get_grey_val(x, y) != gs4_to_64(exp))
				return false;
		}
	}
	return true;
}

static bool shows_gs64(int offset)
{
	for (int y = 0; y < LED_ROWS; y++) {
		for (int x = 0; x < LED_COLS; x++) {
			uint8_t exp = (uint8_t)((x + y + offset) & 0x3F);
			if (get_grey_val(x, y) != exp)
				return false;
		}
	}
	return true;
}

static void pack_gs_pixels(uint8_t *dst, int offset)
{
	memset(dst, 0, GS_FRAME_BYTES);
	for (int y = 0; y < LED_ROWS; y++) {
		for (int x = 0; x < LED_COLS; x++) {
			uint8_t v = (x + y + offset) & 0x0F;
			dst[y * (LED_COLS / 2) + (x >> 1)] |= v << ((x & 1) * 4);
		}
	}
}

static void pack_gs64_pixels(uint8_t *dst, int offset)
{
	memset(dst, 0, GS64_FRAME_BYTES);
	for (int i = 0; i < LED_ROWS * LED_COLS; i += 4) {
		int x0 = i % LED_COLS, y0 = i / LED_COLS;
		uint32_t v = 0;
		for (int k = 0; k < 4; k++) {
			int idx = i + k;
			int x = idx % LED_COLS, y = idx / LED_COLS;
			uint32_t lv = (uint32_t)((x + y + offset) & 0x3F);
			v |= lv << (k * 6);
		}
		(void)x0; (void)y0;
		int j = (i / 4) * 3;
		dst[j + 0] = (uint8_t)(v & 0xFF);
		dst[j + 1] = (uint8_t)((v >> 8) & 0xFF);
		dst[j + 2] = (uint8_t)((v >> 16) & 0xFF);
	}
}

static int build_gs_anim(uint8_t *buf)
{
	static const uint16_t delays[3] = { 60, 100, 80 };
	uint32_t total = sizeof(gs_anim_hdr_t) + 3 * GS_FRAME_RECORD;
	gs_anim_hdr_t hdr = {
		.magic = { 'G', '1', '6', 'A' },
		.version = GS_ANIM_VERSION,
		.flags = 0,
		.frame_count = 3,
		.default_delay = 100,
		.reserved = 0,
		.total_bytes = total,
	};
	memcpy(buf, &hdr, sizeof(hdr));
	int pos = sizeof(hdr);

	for (int f = 0; f < 3; f++) {
		buf[pos++] = delays[f] & 0xFF;
		buf[pos++] = delays[f] >> 8;
		pack_gs_pixels(buf + pos, f);
		pos += GS_FRAME_BYTES;
	}
	return pos;
}

static void grayscale_anim(void)
{
	uint8_t buf[sizeof(gs_anim_hdr_t) + 3 * GS_FRAME_RECORD];
	int len = build_gs_anim(buf);

	start();
	for (int at = 0; at < len; at += 64) {
		int chunk = len - at < 64 ? len - at : 64;
		check(legacy_usb_rx(buf + at, chunk) == 0, "4-bit grayscale chunk accepted");
	}
	run(20);
	check(fb_grayscale == 1 && shows_gs(0), "frame 0 shows all 16 levels mapped to 64-level grey_fb");
	run(60);
	check(shows_gs(1), "frame 1 shown after 60 ms");
	run(100);
	check(shows_gs(2), "frame 2 shown after 100 ms");
	run(80);
	check(shows_gs(0), "loops back to frame 0 after 80 ms");

	press(&key2, HOLD);
	check(mode == MENU && fb_grayscale == 0, "menu switches back to 1-bit mode");
	run(11000);
	check(mode == NORMAL && fb_grayscale == 1 && (shows_gs(0) || shows_gs(1) || shows_gs(2)),
			"menu idle timeout resumes 4-bit grayscale animation");

	// Oversized G16A header (>130 frames) must be rejected without corrupting stored animation
	gs_anim_hdr_t bad = {
		.magic = { 'G', '1', '6', 'A' },
		.version = GS_ANIM_VERSION,
		.flags = 0,
		.frame_count = GS_MAX_FRAMES + 1,
		.default_delay = 100,
		.reserved = 0,
		.total_bytes = sizeof(gs_anim_hdr_t) + (GS_MAX_FRAMES + 1) * GS_FRAME_RECORD,
	};
	check(legacy_usb_rx((uint8_t *)&bad, sizeof(bad)) < 0, "oversized G16A rejected");
	check(fb_grayscale == 1 && gs_anim_active(), "valid 4-bit animation preserved");
}

static void grayscale_anim_after_restart(void)
{
	start();
	run(20);
	check(fb_grayscale == 1 && (shows_gs(0) || shows_gs(1) || shows_gs(2)),
			"4-bit grayscale animation persists after restart");

	// Sending a legacy wang message over USB switches cleanly back to 1-bit mode
	check(send_usb(still(1)) == 0, "legacy message accepted after grayscale");
	run(1500);
	check(fb_grayscale == 0 && shows(1), "legacy message replaces grayscale mode");
}

static void grayscale_vsync_and_live(void)
{
	// 1. Upload a 2-frame G16A animation with 17 ms (~58 FPS) frame delay
	uint8_t anim[sizeof(gs_anim_hdr_t) + 2 * GS_FRAME_RECORD];
	uint32_t total = sizeof(anim);
	gs_anim_hdr_t hdr = {
		.magic = { 'G', '1', '6', 'A' },
		.version = GS_ANIM_VERSION,
		.flags = 0,
		.frame_count = 2,
		.default_delay = 17,
		.reserved = 0,
		.total_bytes = total,
	};
	memcpy(anim, &hdr, sizeof(hdr));
	int pos = sizeof(hdr);
	for (int f = 0; f < 2; f++) {
		anim[pos++] = 17;
		anim[pos++] = 0;
		pack_gs_pixels(anim + pos, f);
		pos += GS_FRAME_BYTES;
	}

	start();
	for (int at = 0; at < pos; at += 64) {
		int chunk = pos - at < 64 ? pos - at : 64;
		check(legacy_usb_rx(anim + at, chunk) == 0, "17ms G16A chunk accepted");
	}
	run(5);
	check(fb_grayscale == 1 && shows_gs(0), "17ms G16A frame 0 displayed");

	// 2. Verify gs_anim_step returns 17 ms and stages behind 64-level vsync
	uint16_t ret_delay = gs_anim_step();
	check(ret_delay == 17, "GS_MIN_DELAY_MS allows 17 ms (~58 FPS)");
	check(gs_vsync_pending == 1 && shows_gs(0),
			"frame staged without tearing active grey_fb");

	// gcol=0 -> latches now
	TMR0_IRQHandler();
	check(gs_vsync_pending == 0 && shows_gs(1),
			"vsync latches pending frame at gcol=0");

	// Stage frame 0 while mid-scan (gcol=1) -> must NOT latch yet
	gs_anim_step();
	check(gs_vsync_pending == 1 && shows_gs(1),
			"mid-scan staged frame waits for vsync");
	for (int t = 0; t < 10; t++)
		TMR0_IRQHandler();
	check(gs_vsync_pending == 1 && shows_gs(1),
			"mid-scan TMR0 ticks do not tear active grey_fb");

	// Finish remaining 22-dcol sweep -> latches cleanly at gcol=0
	for (int t = 0; t < 30 && gs_vsync_pending; t++)
		TMR0_IRQHandler();
	check(gs_vsync_pending == 0 && shows_gs(0),
			"wrapped 22-dcol stacked PWM scan latches pending frame cleanly");

	// 3. Send a single 246-byte G16F live frame split into 64+64+64+54 byte chunks; flash untouched
	uint8_t live1[GS_LIVE_PACKET_SIZE];
	memcpy(live1, GS_LIVE_MAGIC, 4);
	pack_gs_pixels(live1 + 4, 7);
	for (int at = 0; at < (int)sizeof(live1); at += 64) {
		int chunk = (int)sizeof(live1) - at < 64 ? (int)sizeof(live1) - at : 64;
		check(legacy_usb_rx(live1 + at, chunk) == 0, "G16F chunk accepted");
	}
	check(gs_vsync_pending == 0 && shows_gs(0), "G16F unpack deferred out of USB ISR");
	run(20);
	check(fb_grayscale == 1 && shows_gs(7), "split G16F live frame displayed");
	check(memcmp(flash, GS_ANIM_MAGIC, 4) == 0,
			"live G16F stream does not overwrite flash");

	// 4. Send two coalesced G16F frames (492 bytes) in 64-byte chunks (tests split header!)
	uint8_t live2[GS_LIVE_PACKET_SIZE * 2];
	memcpy(live2, GS_LIVE_MAGIC, 4);
	pack_gs_pixels(live2 + 4, 3);
	memcpy(live2 + GS_LIVE_PACKET_SIZE, GS_LIVE_MAGIC, 4);
	pack_gs_pixels(live2 + GS_LIVE_PACKET_SIZE + 4, 11);
	for (int at = 0; at < (int)sizeof(live2); at += 64) {
		int chunk = (int)sizeof(live2) - at < 64 ? (int)sizeof(live2) - at : 64;
		check(legacy_usb_rx(live2 + at, chunk) == 0, "coalesced G16F chunk accepted");
	}
	run(20);
	check(fb_grayscale == 1 && shows_gs(11),
			"coalesced G16F frames across 64B boundary display cleanly");

	// 5. Send a 367-byte G64F 64-level live frame (all 64 brightness levels 0..63)
	uint8_t live64[GS64_LIVE_PACKET_SIZE];
	memcpy(live64, GS64_LIVE_MAGIC, 4);
	pack_gs64_pixels(live64 + 4, 5);
	for (int at = 0; at < (int)sizeof(live64); at += 64) {
		int chunk = (int)sizeof(live64) - at < 64 ? (int)sizeof(live64) - at : 64;
		check(legacy_usb_rx(live64 + at, chunk) == 0, "G64F chunk accepted");
	}
	run(20);
	check(fb_grayscale == 1 && shows_gs64(5),
			"64-level G64F live frame displays all 64 brightness levels cleanly");

	// 6. Upload a 2-frame G64A persistent animation (6bpp packed)
	uint8_t anim64[sizeof(gs_anim_hdr_t) + 2 * GS64_FRAME_RECORD];
	gs_anim_hdr_t hdr64 = {
		.magic = { 'G', '6', '4', 'A' },
		.version = GS_ANIM_VERSION,
		.flags = 0,
		.frame_count = 2,
		.default_delay = 17,
		.reserved = 0,
		.total_bytes = sizeof(anim64),
	};
	memcpy(anim64, &hdr64, sizeof(hdr64));
	int p64 = sizeof(hdr64);
	for (int f = 0; f < 2; f++) {
		anim64[p64++] = 17;
		anim64[p64++] = 0;
		pack_gs64_pixels(anim64 + p64, f * 13);
		p64 += GS64_FRAME_BYTES;
	}
	for (int at = 0; at < p64; at += 64) {
		int chunk = p64 - at < 64 ? p64 - at : 64;
		check(legacy_usb_rx(anim64 + at, chunk) == 0, "G64A chunk accepted");
	}
	run(5);
	check(fb_grayscale == 1 && shows_gs64(0), "G64A frame 0 displays all 64 levels");
	run(25);
	check(shows_gs64(13), "G64A advances to frame 1");
}

static void make_link_pkt(ble_link_pkt_t *p, uint8_t mode, uint32_t tick)
{
	memset(p, 0, sizeof(*p));
	p->magic[0] = 'B';
	p->magic[1] = 'L';
	p->mode = mode;
	p->sim_tick = tick;
}

static int gs_energy(void)
{
	int sum = 0;
	for (int i = 0; i < LED_ROWS * LED_COLS; i++)
		sum += grey_fb[grey_front][i];
	return sum;
}

static void ble_link_modes(void)
{
	const uint8_t mac_lo[6] = { 0x10, 0x20, 0x30, 0x40, 0x50, 0x10 }; // < sim_mac (0x20)
	const uint8_t mac_hi1[6] = { 0x10, 0x20, 0x30, 0x40, 0x50, 0x30 };
	const uint8_t mac_hi2[6] = { 0x10, 0x20, 0x30, 0x40, 0x50, 0x40 };
	ble_link_pkt_t pkt;

	start_with_message();

	// 1. Enter ARC from Extras submenu (index 0)
	open_entry(ENTRY_EXTRAS);
	press(&key2, HOLD);
	check(mode == GAME && ble_link_active() == BLELINK_ARC && fb_grayscale == 1 &&
	      seen.ble_rf_active && !seen.ble_link_active,
			"ARC starts in 4-bit grayscale with proprietary RF_PHY active");

	// Weak RSSI (-88 dBm) vs strong RSSI (-40 dBm)
	make_link_pkt(&pkt, BLELINK_ARC, 10);
	for (int i = 0; i < 12; i++) {
		ble_link_on_rx(mac_hi1, -88, (const uint8_t *)&pkt, sizeof(pkt));
		run(40);
	}
	int far_energy = gs_energy();
	for (int i = 0; i < 20; i++) {
		pkt.sim_tick++;
		ble_link_on_rx(mac_hi1, -40, (const uint8_t *)&pkt, sizeof(pkt));
		run(40);
	}
	int near_energy = gs_energy();
	int8_t rmin = 0, rmax = 0;
	uint8_t prox = 0;
	ble_link_arc_range(&rmin, &rmax, &prox);
	check(ble_link_unit_count() == 2 && ble_link_rssi_dbm() > -50,
			"ARC tracks peer and smooths RSSI");
	check(rmax >= -42 && prox >= 240,
			"ARC autoranging expands max RSSI upward and reaches near-100% proximity");
	check(near_energy > far_energy,
			"ARC brightens strongly as badges get closer");

	// Weaker RSSI (-94 dBm) expands min bound downward
	for (int i = 0; i < 16; i++) {
		pkt.sim_tick++;
		ble_link_on_rx(mac_hi1, -94, (const uint8_t *)&pkt, sizeof(pkt));
		run(40);
	}
	ble_link_arc_range(&rmin, &rmax, &prox);
	check(rmin <= -92, "ARC autoranging expands min RSSI downward on weak signal");

	// Return to menu stops radio & exits grayscale
	press(&key2, HOLD);
	check(mode == MENU && !seen.ble_rf_active && !seen.ble_link_active &&
	      ble_link_active() == BLELINK_NONE && fb_grayscale == 0,
			"leaving ARC stops RF_PHY radio and restores 1-bit mode");

	// 2. Enter KOI POND from top-level menu (cursor is on EXTRAS = 3 -> tap KEY1 twice to KOI POND = 1)
	press(&key1, TAP);
	press(&key1, TAP);
	press(&key2, HOLD);
	check(mode == GAME && ble_link_active() == BLELINK_KOI && fb_grayscale == 1 &&
	      seen.ble_rf_active && !seen.ble_link_active,
			"KOI POND starts in 64-level grayscale with Coded S2 RF_PHY active");
	check(ble_link_unit_count() == 1 && ble_link_my_slot() == 0,
			"KOI POND starts solo (11x44)");
	check(!ble_link_id_overlay_active(),
			"KOI POND does not show ID overlay when starting solo");

	// Auto-discover 1 peer -> 2-badge tank (25 rows incl. 3-px bezel) sorted by MAC
	make_link_pkt(&pkt, BLELINK_KOI, 20);
	ble_link_on_rx(mac_lo, -55, (const uint8_t *)&pkt, sizeof(pkt));
	check(ble_link_unit_count() == 2 && ble_link_my_slot() == 1,
			"1 lower-MAC peer forms 2-badge pond with self in slot 1");
	check(ble_link_id_overlay_active(),
			"new peer join triggers 3-second numerical ID overlay");

	// Keep mac_lo alive ~1.5 s: overlay must still be visible
	int slot1_energy = 0;
	for (int i = 0; i < 45; i++) {
		pkt.sim_tick++;
		ble_link_on_rx(mac_lo, -55, (const uint8_t *)&pkt, sizeof(pkt));
		run(35);
		int e = gs_energy();
		if (e > slot1_energy)
			slot1_energy = e;
	}
	check(ble_link_id_overlay_active(),
			"ID overlay remains active at ~1.5 s after join");

	// Advance another ~2.0 s: overlay must expire cleanly after ~3 s
	for (int i = 0; i < 60; i++) {
		pkt.sim_tick++;
		ble_link_on_rx(mac_lo, -55, (const uint8_t *)&pkt, sizeof(pkt));
		run(35);
		int e = gs_energy();
		if (e > slot1_energy)
			slot1_energy = e;
	}
	check(!ble_link_id_overlay_active(),
			"ID overlay clears after 3 seconds");

	// KEY1 moves UP (slot 1 -> 0) and advertises claimed slot/version/direction
	press(&key1, TAP);
	check(ble_link_my_slot() == 0, "KEY1 tap moves badge UP to slot 0");
	check(ble_link_id_overlay_active(),
			"KEY1 tap shows updated numerical ID overlay");
	ble_link_pkt_t adv;
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(adv.slot_hint == 0 && adv.slot_ver > 0 && (adv.flags & 4u),
			"moving UP advertises slot_hint=0, version>0, and UP flag");

	int slot0_energy = 0;
	for (int i = 0; i < 60; i++) {
		pkt.sim_tick++;
		ble_link_on_rx(mac_lo, -55, (const uint8_t *)&pkt, sizeof(pkt));
		run(35);
		int e = gs_energy();
		if (e > slot0_energy)
			slot0_energy = e;
	}
	check(slot0_energy > 0 && slot1_energy > 0,
			"KOI POND renders 4-bit pixels across both slots of 25-row bezel tank");

	// KEY2 moves DOWN (slot 0 -> 1) and advertises DOWN
	press(&key2, TAP);
	check(ble_link_my_slot() == 1, "KEY2 tap moves badge DOWN to slot 1");
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(adv.slot_hint == 1 && !(adv.flags & 4u),
			"moving DOWN advertises slot_hint=1 and clears UP flag");

	ble_link_on_rx(mac_hi1, -60, (const uint8_t *)&pkt, sizeof(pkt));
	check(ble_link_id_overlay_active(),
			"second peer join triggers 3-second ID overlay");
	ble_link_on_rx(mac_hi2, -62, (const uint8_t *)&pkt, sizeof(pkt));
	check(ble_link_unit_count() == 4 && ble_link_my_slot() == 1,
			"3 peers auto-expand pond to 4 units with self still in slot 1");
	check(ble_link_id_overlay_active(),
			"third peer join keeps 3-second ID overlay active");

	// Clear overlay so peer-negotiated moves prove they trigger the 3-s ID overlay
	for (int i = 0; i < 100; i++) {
		pkt.sim_tick++;
		ble_link_on_rx(mac_lo, -55, (const uint8_t *)&pkt, sizeof(pkt));
		ble_link_on_rx(mac_hi1, -60, (const uint8_t *)&pkt, sizeof(pkt));
		ble_link_on_rx(mac_hi2, -62, (const uint8_t *)&pkt, sizeof(pkt));
		run(35);
	}
	check(!ble_link_id_overlay_active(), "ID overlay clears before negotiation test");

	// Peer mac_hi1 claims slot 1 moving UP with higher version -> negotiates self DOWN (1 -> 2)
	uint16_t ver_before = adv.slot_ver;
	ble_link_pkt_t claim = pkt;
	claim.slot_hint = 1;
	claim.slot_ver = (uint16_t)(ver_before + 3);
	claim.flags = 4u; /* moved UP */
	ble_link_on_rx(mac_hi1, -60, (const uint8_t *)&claim, sizeof(claim));
	check(ble_link_my_slot() == 2 && ble_link_id_overlay_active(),
			"higher-version peer moving UP into slot 1 negotiates self DOWN to slot 2");
	run(120); /* let periodic beacon refresh */
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(adv.slot_hint == 2 && adv.slot_ver == ver_before,
			"converged slot_hint updates to 2 without bumping slot_ver");

	// Peer mac_lo claims slot 2 moving DOWN with even higher version while mac_hi1 holds slot 1:
	// self is displaced UP past mac_hi1 (1) to the next free slot (0)
	ble_link_pkt_t claim2 = pkt;
	claim2.slot_hint = 2;
	claim2.slot_ver = (uint16_t)(ver_before + 5);
	claim2.flags = 0u; /* moved DOWN */
	ble_link_on_rx(mac_lo, -55, (const uint8_t *)&claim2, sizeof(claim2));
	check(ble_link_my_slot() == 0,
			"higher-version peer moving DOWN into slot 2 negotiates self UP past slot 1 to slot 0");

	// Peers expire after >2.5 s silence back to solo (does not re-trigger ID overlay)
	run(3200);
	check(ble_link_unit_count() == 1 && ble_link_my_slot() == 0,
			"silent peers expire back to solo 11x44 pond");
	check(!ble_link_id_overlay_active(),
			"peer timeout does not re-trigger ID overlay");

	press(&key2, HOLD);
	check(mode == MENU && !seen.ble_rf_active && !seen.ble_link_active && fb_grayscale == 0,
			"leaving KOI POND stops RF_PHY radio and restores 1-bit mode");
}

static void ble_link_optical(void)
{
	const uint8_t peer_mac[6] = { 0x10, 0x20, 0x30, 0x40, 0x50, 0x30 };
	ble_opt_pkt_t adv;

	decay_sim_reset();
	start_with_message();

	// 1. Enter Extras -> OPT DEMO (index 1)
	open_entry(ENTRY_EXTRAS);
	press(&key2, TAP);
	press(&key2, HOLD);
	check(mode == GAME && ble_link_active() == BLELINK_OPTICAL && fb_grayscale == 1 &&
	      seen.ble_rf_active && !seen.ble_link_active && !ble_link_opt_is_scanner(),
			"OPTICAL starts in 4-bit DISPLAY mode on proprietary RF_PHY");

	// 2. KEY1 tap claims SCANNER role, runs grace + calibration sweep, then detects deflection
	press(&key1, TAP);
	check(ble_link_opt_is_scanner() == 1, "KEY1 tap switches badge to SCANNER role");
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(adv.mode == BLELINK_OPTICAL && (adv.flags & OPT_FLAG_IS_SCANNER) &&
	      (adv.flags & OPT_FLAG_CAL_ACTIVE) && adv.role_ver > 0,
			"SCANNER advertises IS_SCANNER, CAL_ACTIVE, and role_ver>0");

	// Wait for ~600 ms grace + 22-column baseline sweep
	run(850);
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(!(adv.flags & OPT_FLAG_CAL_ACTIVE) && !(adv.flags & OPT_FLAG_VALID_POS),
			"baseline calibration completes with no active deflection");

	// Simulate finger/object deflecting dcol 10 and 11 (240000 vs 160000 baseline)
	decay_sim_set_col(10, 240000u);
	decay_sim_set_col(11, 240000u);
	run(120);
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check((adv.flags & OPT_FLAG_VALID_POS) && adv.pos_q2 >= 86 && adv.pos_q2 <= 90 &&
	      (adv.zones[5] & 0x0F) > 0 && ((adv.zones[5] >> 4) & 0x0F) > 0 && adv.peak_lvl > 0,
			"SCANNER localizes deflection at dcol 10/11 (pos_q2~88) and packs zones");

	// 3. KEY2 tap on SCANNER recalibrates against current readings and re-zeros deltas
	press(&key2, TAP);
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check((adv.flags & OPT_FLAG_CAL_ACTIVE) != 0,
			"KEY2 tap on SCANNER enters recalibration");
	run(850);
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(!(adv.flags & OPT_FLAG_CAL_ACTIVE) && !(adv.flags & OPT_FLAG_VALID_POS) &&
	      adv.zones[5] == 0,
			"recalibration re-zeros optical zones cleanly");

	// 4. Higher-version peer scanner demotes self back to DISPLAY
	uint16_t my_ver = adv.role_ver;
	ble_opt_pkt_t peer;
	memset(&peer, 0, sizeof(peer));
	peer.magic[0] = 'B';
	peer.magic[1] = 'L';
	peer.mode = BLELINK_OPTICAL;
	peer.flags = OPT_FLAG_IS_SCANNER | OPT_FLAG_VALID_POS;
	peer.role_ver = (uint16_t)(my_ver + 2);
	peer.pos_q2 = 88;
	peer.peak_lvl = 255;
	peer.zones[5] = 0xFF;
	ble_link_on_rx(peer_mac, -65, (const uint8_t *)&peer, sizeof(peer));
	run(80);
	check(!ble_link_opt_is_scanner(),
			"higher-version peer scanner demotes self to DISPLAY");

	// 5. DISPLAY renders incoming optical wave and KEY2 requests remote calibration
	ble_link_on_rx(peer_mac, -65, (const uint8_t *)&peer, sizeof(peer));
	run(120);
	check(gs_energy() > 0, "DISPLAY renders active 4-bit grayscale optical wave");

	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	uint8_t prev_cal = adv.cal_seq;
	press(&key2, TAP);
	memcpy(&adv, seen.ble_link_adv, sizeof(adv));
	check(!(adv.flags & OPT_FLAG_IS_SCANNER) && adv.cal_seq != prev_cal,
			"KEY2 tap in DISPLAY increments cal_seq to request remote calibration");

	// 6. Leaving OPTICAL stops RF_PHY and restores 1-bit mode
	press(&key2, HOLD);
	check(mode == MENU && !seen.ble_rf_active && !seen.ble_link_active &&
	      ble_link_active() == BLELINK_NONE && fb_grayscale == 0,
			"leaving OPTICAL stops RF_PHY radio and restores 1-bit mode");
}

static void charging_screen(void)
{
	start_with_message();

	// 1. Hardware CHARGE_STT pin active -> enters 4-bit charging progress screen
	board.charging = true;
	run(600);
	check(mode == CHARGING && fb_grayscale == 1 && charging_is_active() && gs_energy() > 0,
			"charging screen activates when CHARGE_STT goes active");

	// 2. Charging screen persists while power stays connected
	run(3000);
	check(mode == CHARGING && charging_is_active(),
			"charging screen persists while power remains connected");

	// Unplugging automatically exits charging screen back to normal message after debounce
	board.charging = false;
	run(1600);
	check(mode == NORMAL && fb_grayscale == 0 && !charging_is_active() && shows(1),
			"unplugging exits charging screen and restores message");

	// 3. USB enumeration active (even without CHARGE_STT) -> enters charging screen
	board.usb_connected = true;
	run(600);
	check(mode == CHARGING && fb_grayscale == 1 && charging_is_active(),
			"charging screen activates when USB is connected");

	// Short-press KEY2 dismisses charging screen and stays dismissed while still plugged in
	press(&key2, TAP);
	run(1200);
	check(mode == NORMAL && !charging_is_active() && shows(1),
			"button press dismisses charging screen while still plugged in");

	// 4. Unplug then replug clears dismissed state and shows charging screen again
	board.usb_connected = false;
	run(1000);
	board.charging = true;
	run(600);
	check(mode == CHARGING && charging_is_active(),
			"replugging re-enables charging screen");

	// 6. Receiving a live G16F frame takes over cleanly from charging screen
	uint8_t live[GS_LIVE_PACKET_SIZE];
	memcpy(live, GS_LIVE_MAGIC, 4);
	pack_gs_pixels(live + 4, 2);
	for (int at = 0; at < (int)sizeof(live); at += 64) {
		int chunk = (int)sizeof(live) - at < 64 ? (int)sizeof(live) - at : 64;
		check(legacy_usb_rx(live + at, chunk) == 0, "G16F chunk accepted on charging screen");
	}
	run(50);
	check(mode == NORMAL && fb_grayscale == 1 && !charging_is_active(),
			"live G16F stream dismisses charging screen cleanly");
}

static void pack_wall_6bpp(uint8_t out[GS64_FRAME_BYTES], uint8_t seed)
{
	uint8_t raw[LED_ROWS * LED_COLS];
	for (int i = 0; i < LED_ROWS * LED_COLS; i++)
		raw[i] = (uint8_t)((i * 3 + seed * 7) & 63u);
	for (int i = 0; i < (LED_ROWS * LED_COLS) / 4; i++) {
		uint32_t v = (uint32_t)raw[i * 4 + 0]
		           | ((uint32_t)raw[i * 4 + 1] << 6)
		           | ((uint32_t)raw[i * 4 + 2] << 12)
		           | ((uint32_t)raw[i * 4 + 3] << 18);
		out[i * 3 + 0] = (uint8_t)(v & 0xFFu);
		out[i * 3 + 1] = (uint8_t)((v >> 8) & 0xFFu);
		out[i * 3 + 2] = (uint8_t)((v >> 16) & 0xFFu);
	}
}

static bool shows_wall_seed(uint8_t seed)
{
	const volatile uint8_t *f = grey_fb[grey_front];
	for (int i = 0; i < LED_ROWS * LED_COLS; i++) {
		uint8_t exp = (uint8_t)((i * 3 + seed * 7) & 63u);
		if (f[i] != exp)
			return false;
	}
	return true;
}

static void pack_wall_4bpp(uint8_t out[GS_FRAME_BYTES], uint8_t seed)
{
	for (int i = 0; i < GS_FRAME_BYTES; i++) {
		uint8_t p0 = (uint8_t)((i * 2 + seed) & 15u);
		uint8_t p1 = (uint8_t)((i * 2 + 1 + seed) & 15u);
		out[i] = (uint8_t)(p0 | (p1 << 4));
	}
}

static bool shows_wall4_seed(uint8_t seed)
{
	const volatile uint8_t *f = grey_fb[grey_front];
	for (int i = 0; i < LED_ROWS * LED_COLS; i++) {
		uint8_t exp = gs4_to_64((uint8_t)((i + seed) & 15u));
		if (f[i] != exp)
			return false;
	}
	return true;
}

static void inject_wall_rf2(uint8_t slot, uint8_t seq, const uint8_t px[GS64_FRAME_BYTES])
{
	uint8_t pkt[187];
	pkt[0] = 'W';
	pkt[1] = 'L';
	pkt[2] = (uint8_t)(slot & 0x0Fu); /* kind = 0 */
	pkt[3] = seq;
	pkt[4] = 0;
	memcpy(pkt + 5, px, 182);
	ble_link_wall_on_rx(-65, pkt, 187);

	pkt[2] = (uint8_t)((1u << 6) | (slot & 0x0Fu)); /* kind = 1 */
	memcpy(pkt + 5, px + 182, 181);
	ble_link_wall_on_rx(-65, pkt, 186);
}

static void inject_wall_rf4(uint8_t slot, uint8_t seq, const uint8_t px[GS_FRAME_BYTES])
{
	uint8_t pkt[247];
	pkt[0] = 'W';
	pkt[1] = 'L';
	pkt[2] = (uint8_t)((2u << 6) | (slot & 0x0Fu)); /* kind = 2: single-packet 4bpp */
	pkt[3] = seq;
	pkt[4] = 0;
	memcpy(pkt + 5, px, 242);
	ble_link_wall_on_rx(-65, pkt, 247);
}

static void send_usb_g64w(uint8_t slot, uint8_t seq, uint8_t flags, const uint8_t px[GS64_FRAME_BYTES])
{
	uint8_t pkt[GS64_WALL_PACKET_SIZE];
	memcpy(pkt, GS64_WALL_MAGIC, 4);
	pkt[4] = slot;
	pkt[5] = seq;
	pkt[6] = flags;
	memcpy(pkt + 7, px, GS64_FRAME_BYTES);
	for (int at = 0; at < (int)sizeof(pkt); at += 64) {
		int chunk = (int)sizeof(pkt) - at < 64 ? (int)sizeof(pkt) - at : 64;
		check(legacy_usb_rx(pkt + at, chunk) == 0, "G64W USB chunk accepted");
	}
}

static void send_usb_g16w(uint8_t slot, uint8_t seq, uint8_t flags, const uint8_t px[GS_FRAME_BYTES])
{
	uint8_t pkt[GS16_WALL_PACKET_SIZE];
	memcpy(pkt, GS16_WALL_MAGIC, 4);
	pkt[4] = slot;
	pkt[5] = seq;
	pkt[6] = flags;
	memcpy(pkt + 7, px, GS_FRAME_BYTES);
	for (int at = 0; at < (int)sizeof(pkt); at += 64) {
		int chunk = (int)sizeof(pkt) - at < 64 ? (int)sizeof(pkt) - at : 64;
		check(legacy_usb_rx(pkt + at, chunk) == 0, "G16W USB chunk accepted");
	}
}

static void wall_mode(void)
{
	uint8_t px1[GS64_FRAME_BYTES], px2[GS64_FRAME_BYTES], px0[GS64_FRAME_BYTES];
	uint8_t px4_0[GS_FRAME_BYTES], px4_1[GS_FRAME_BYTES];
	pack_wall_6bpp(px0, 1);
	pack_wall_6bpp(px1, 5);
	pack_wall_6bpp(px2, 9);
	pack_wall_4bpp(px4_0, 3);
	pack_wall_4bpp(px4_1, 7);

	start();
	open_entry(ENTRY_WALL);
	run(60);
	check(mode == GAME && ble_link_active() == BLELINK_WALL, "WALL mode starts");
	check(ble_link_wall_slot() == 1 && seen.wall_rf_active && !seen.wall_rf_is_tx,
	      "WALL RX defaults to slot #2 (index 1)");

	// Button-driven slot selection: KEY1 increments, KEY2 decrements
	press(&key1, TAP);
	check(ble_link_wall_slot() == 2, "KEY1 increments WALL slot to #3");
	press(&key2, TAP);
	check(ble_link_wall_slot() == 1, "KEY2 decrements WALL slot back to #2");

	// Wait out HUD overlay timer (~2 s) so incoming frame is unobstructed
	run(2500);

	// Receive complete 2-packet 6bpp RF frame for slot 1 (commits immediately!)
	inject_wall_rf2(1, 10, px1);
	run(20);
	check(shows_wall_seed(5), "WALL RX commits 2-pkt 64-level frame immediately");

	// Receive complete 2-packet frame for a DIFFERENT slot (2): must not overwrite slot 1
	inject_wall_rf2(2, 11, px2);
	run(20);
	check(shows_wall_seed(5), "WALL RX ignores frames addressed to other slots");

	// Receive single-packet 4bpp RF frame for slot 1
	inject_wall_rf4(1, 12, px4_1);
	run(20);
	check(shows_wall4_seed(7), "WALL RX commits 1-pkt 16-level frame immediately");

	// Exit WALL mode cleanly
	press(&key2, HOLD);
	check(mode == MENU && ble_link_active() == BLELINK_NONE && !seen.wall_rf_active,
	      "holding KEY2 exits WALL mode and stops RF");

	// USB TX bridge: G64W for slot 2, slot 1, then slot 0
	seen.wall_tx_count = 0;
	send_usb_g64w(2, 42, 0, px2);
	run(30);
	send_usb_g64w(1, 42, 0, px1);
	run(30);
	send_usb_g64w(0, 42, GS64_WALL_FLAG_COMMIT, px0);
	run(40);
	check(mode == NORMAL && seen.wall_rf_active && seen.wall_rf_is_tx,
	      "G64W switches USB badge into WALL TX bridge mode");
	check(seen.wall_tx_count == 2 && seen.wall_last_is64,
	      "G64W transmits 2 64-level RF badges");
	check(seen.wall_last_slot == 1 && seen.wall_last_seq == 42,
	      "G64W RF TX preserves slot and sequence");
	check(memcmp(seen.wall_last_px, px1, GS64_FRAME_BYTES) == 0,
	      "G64W RF TX payload matches slot 1 pixels");
	check(shows_wall_seed(1), "USB badge #1 displays slot 0 64-level pixels");

	// USB TX bridge: G16W (1-pkt 4bpp RF)
	seen.wall_tx_count = 0;
	send_usb_g16w(1, 43, 0, px4_1);
	run(30);
	send_usb_g16w(0, 43, GS64_WALL_FLAG_COMMIT, px4_0);
	run(40);
	check(seen.wall_tx_count == 1 && !seen.wall_last_is64 && seen.wall_last_seq == 43,
	      "G16W forwards 1-pkt 4bpp frame over RF");
	check(memcmp(seen.wall_last_px, px4_1, GS_FRAME_BYTES) == 0,
	      "G16W RF TX payload matches slot 1 4bpp pixels");
	check(shows_wall4_seed(3), "USB badge #1 displays slot 0 4bpp pixels");

	// USB GWAL control: enter WALL RX slot #3 (index 2), then exit back to MENU
	uint8_t gwal_enter[8] = { 'G', 'W', 'A', 'L', 2, 0xFF, 0xFF, 0 };
	check(legacy_usb_rx(gwal_enter, sizeof(gwal_enter)) == 0, "GWAL enter accepted");
	run(30);
	check(mode == GAME && ble_link_active() == BLELINK_WALL &&
	      ble_link_wall_slot() == 2 && seen.wall_rf_active && !seen.wall_rf_is_tx,
	      "GWAL enters WALL RX on requested slot #3");

	uint8_t gwal_exit[8] = { 'G', 'W', 'A', 'L', 0xFF, 0xFF, 0xFF, 0 };
	check(legacy_usb_rx(gwal_exit, sizeof(gwal_exit)) == 0, "GWAL exit accepted");
	run(30);
	check(mode == MENU && ble_link_active() == BLELINK_NONE && !seen.wall_rf_active,
	      "GWAL 0xFF exits WALL mode back to MENU");
}

static void wall_packed_and_fiducial(void)
{
	start();

	// 1. GWAL enters 32-slot WALL RX at slot 19 (#20)
	uint8_t gwal_s19[8] = { 'G', 'W', 'A', 'L', 19, 0xFF, 0xFF, 0 };
	check(legacy_usb_rx(gwal_s19, sizeof(gwal_s19)) == 0, "GWAL slot 19 accepted");
	run(40);
	check(mode == GAME && ble_link_active() == BLELINK_WALL && ble_link_wall_slot() == 19,
	      "GWAL supports 32-slot addressing (#20 / index 19)");
	run(2500); // expire HUD overlay

	// 2. Receive 2-badge 2bpp (0xC0) matching second slot (19)
	uint8_t pkt2[248];
	memset(pkt2, 0, sizeof(pkt2));
	pkt2[0] = 'W'; pkt2[1] = 'L'; pkt2[2] = 0xC0; pkt2[3] = 5;
	pkt2[4] = 4; pkt2[5] = 19;
	for (int i = 0; i < 121; i++)
		pkt2[6 + 121 + i] = (uint8_t)(((i * 4 + 0) & 3u) | (((i * 4 + 1) & 3u) << 2) |
		                              (((i * 4 + 2) & 3u) << 4) | (((i * 4 + 3) & 3u) << 6));
	ble_link_wall_on_rx(-70, pkt2, sizeof(pkt2));
	run(20);
	bool ok2 = true;
	for (int i = 0; i < 484; i++)
		if (grey_fb[grey_front][i] != (uint8_t)((i & 3u) * 21u))
			ok2 = false;
	check(ok2, "WALL RX unpacks 2-badge 2bpp packet for slot 19");

	// 3. Receive 2-badge 22x11 4bpp (0xC2) matching first slot (19)
	uint8_t pkth[248];
	memset(pkth, 0, sizeof(pkth));
	pkth[0] = 'W'; pkth[1] = 'L'; pkth[2] = 0xC2; pkth[3] = 6;
	pkth[4] = 19; pkth[5] = 20;
	for (int i = 0; i < 121; i++)
		pkth[6 + i] = (uint8_t)(((i * 2) & 15u) | (((i * 2 + 1) & 15u) << 4));
	ble_link_wall_on_rx(-70, pkth, sizeof(pkth));
	run(20);
	bool okh = true;
	for (int i = 0; i < 242; i++) {
		uint8_t exp = gs4_to_64((uint8_t)(i & 15u));
		if (grey_fb[grey_front][i * 2] != exp || grey_fb[grey_front][i * 2 + 1] != exp)
			okh = false;
	}
	check(okh, "WALL RX unpacks 2-badge 22x11 4bpp packet");

	// 4. Receive 4-badge 1bpp (0xC1) matching k=2 (slot 19)
	uint8_t pkt1[250];
	memset(pkt1, 0, sizeof(pkt1));
	pkt1[0] = 'W'; pkt1[1] = 'L'; pkt1[2] = 0xC1; pkt1[3] = 7;
	pkt1[4] = 1; pkt1[5] = 2; pkt1[6] = 19; pkt1[7] = 25;
	for (int i = 0; i < 484; i++) {
		if ((i & 3) == 0) {
			int sb = 2 * 484 + i;
			pkt1[8 + (sb >> 3)] |= (uint8_t)(1u << (sb & 7));
		}
	}
	ble_link_wall_on_rx(-70, pkt1, sizeof(pkt1));
	run(20);
	bool ok1 = true;
	for (int i = 0; i < 484; i++)
		if (grey_fb[grey_front][i] != ((i & 3) == 0 ? 63u : 0u))
			ok1 = false;
	check(ok1, "WALL RX unpacks 4-badge 1bpp packet for k=2");

	// 5. Fiducial broadcast commands on RX (slot 19 -> ID 20 = 0b10100)
	uint8_t fcmd[8] = { 'W', 'L', 0xC3, 1, 1, 0, 0xFF, 0xFF };
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 63 && grey_fb[grey_front][483] == 63,
	      "fiducial cmd=1 turns all LEDs ON");
	fcmd[4] = 2; // top-left quadrant
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 63 && grey_fb[grey_front][16] == 0 &&
	      grey_fb[grey_front][5 * 44] == 0,
	      "fiducial cmd=2 lights only top-left quadrant");
	fcmd[4] = 3; fcmd[5] = 2; // bit 2 of ID 20 (0b10100) is 1
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 63, "fiducial cmd=3 bit2=1 for slot 19 (ID 20)");
	fcmd[5] = 0; // bit 0 of ID 20 is 0
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 0, "fiducial cmd=3 bit0=0 for slot 19 (ID 20)");
	fcmd[4] = 4; fcmd[5] = 19; // highlight slot 19
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 63, "fiducial cmd=4 highlights matching slot 19");
	fcmd[5] = 19 | 0x80; // single-slot TL marker on slot 19
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 63 && grey_fb[grey_front][8 * LED_COLS + 20] == 0,
	      "fiducial cmd=4 with 0x80 lights TL marker only on slot 19");
	fcmd[5] = 20 | 0x80; // non-matching slot with TL marker
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 0, "fiducial cmd=4 with 0x80 blanks non-matching slot");
	fcmd[5] = 18;
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);
	check(grey_fb[grey_front][0] == 0, "fiducial cmd=4 blanks non-matching slot");
	fcmd[4] = 0; // resume
	ble_link_wall_on_rx(-70, fcmd, sizeof(fcmd));
	run(20);

	// 6. Dedicated TX mode (GWAL 0xFD) forwards slot 0 over RF instead of displaying locally
	uint8_t gwal_dtx[8] = { 'G', 'W', 'A', 'L', 0xFD, 0xFF, 0xFF, 0 };
	check(legacy_usb_rx(gwal_dtx, sizeof(gwal_dtx)) == 0, "GWAL 0xFD accepted");
	run(40);
	check(seen.wall_rf_active && seen.wall_rf_is_tx && ble_link_active() == BLELINK_NONE,
	      "GWAL 0xFD enters Dedicated TX mode");
	seen.wall_tx_count = 0;
	uint8_t g04[GS04_WALL_PACKET_SIZE];
	memcpy(g04, GS04_WALL_MAGIC, 4);
	g04[4] = 9; g04[5] = 0; g04[6] = 1;
	memset(g04 + 7, 0xFF, 242);
	for (int at = 0; at < (int)sizeof(g04); at += 64) {
		int chunk = (int)sizeof(g04) - at < 64 ? (int)sizeof(g04) - at : 64;
		check(legacy_usb_rx(g04 + at, chunk) == 0, "G04W USB chunk accepted");
	}
	run(30);
	check(seen.wall_tx_count == 1 && seen.wall_last_fmt == 2 &&
	      seen.wall_last_slots[0] == 0 && seen.wall_last_slots[1] == 1 &&
	      grey_fb[grey_front][0] == 0,
	      "Dedicated TX forwards G04W slot 0 over RF without lighting local LEDs");

	// 7. Hybrid TX (GWAL 0xFE) + GWC! fiducial broadcast + local display on slot 0
	uint8_t gwal_htx[8] = { 'G', 'W', 'A', 'L', 0xFE, 0xFF, 0xFF, 0 };
	check(legacy_usb_rx(gwal_htx, sizeof(gwal_htx)) == 0, "GWAL 0xFE accepted");
	run(30);
	uint8_t gwc[GS_WALL_CMD_LEN] = { 'G', 'W', 'C', '!', 3, 1, 0, 0xFF, 0xFF, 4 };
	check(legacy_usb_rx(gwc, sizeof(gwc)) == 0, "GWC! accepted");
	run(30);
	check(seen.wall_cmd_count == 1 && seen.wall_last_cmd == 1 && grey_fb[grey_front][0] == 63,
	      "Hybrid TX broadcasts GWC! cmd=1 and displays locally on #1");

	// 8. G01W & GH4W USB TX bridge
	seen.wall_tx_count = 0;
	uint8_t gh4[GSH4_WALL_PACKET_SIZE];
	memcpy(gh4, GSH4_WALL_MAGIC, 4);
	gh4[4] = 11; gh4[5] = 0; gh4[6] = 2;
	memset(gh4 + 7, 0x55, 242);
	for (int at = 0; at < (int)sizeof(gh4); at += 64) {
		int chunk = (int)sizeof(gh4) - at < 64 ? (int)sizeof(gh4) - at : 64;
		check(legacy_usb_rx(gh4 + at, chunk) == 0, "GH4W USB chunk accepted");
	}
	run(30);
	check(seen.wall_tx_count == 1 && seen.wall_last_fmt == 3,
	      "GH4W USB TX forwards 2-badge 22x11 4bpp over RF");

	seen.wall_tx_count = 0;
	uint8_t g01[GS01_WALL_PACKET_SIZE];
	memcpy(g01, GS01_WALL_MAGIC, 4);
	g01[4] = 12; g01[5] = 0; g01[6] = 1; g01[7] = 2; g01[8] = 3;
	memset(g01 + 9, 0xAA, 242);
	for (int at = 0; at < (int)sizeof(g01); at += 64) {
		int chunk = (int)sizeof(g01) - at < 64 ? (int)sizeof(g01) - at : 64;
		check(legacy_usb_rx(g01 + at, chunk) == 0, "G01W USB chunk accepted");
	}
	run(30);
	check(seen.wall_tx_count == 1 && seen.wall_last_fmt == 4 &&
	      seen.wall_last_slots[3] == 3,
	      "G01W USB TX forwards 4-badge 1bpp over RF");
}

static void wall_aloha_join(void)
{
	extern uint8_t sim_mac[6];
	uint8_t other_mac[6] = { 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0x01 };

	start();
	// 1. Enter WALL RX (default slot 1 = #2)
	uint8_t gwal_rx[8] = { 'G', 'W', 'A', 'L', 1, 0xFF, 0xFF, 0 };
	check(legacy_usb_rx(gwal_rx, sizeof(gwal_rx)) == 0, "GWAL RX accepted");
	run(40);
	check(ble_link_active() == BLELINK_WALL && ble_link_wall_slot() == 1,
	      "WALL RX starts at default slot 1");

	// 2. JOIN_OPEN (epoch 7) triggers ALOHA JOIN_REQ after random backoff
	uint8_t jopen[8] = { 'W', 'L', 0xC3, 1, 6, 7, 0xFF, 0xFF };
	ble_link_wall_on_rx(-68, jopen, sizeof(jopen));
	run(250);
	check(seen.wall_rx_join_count == 1 && seen.wall_last_rx_join_epoch == 7,
	      "JOIN_OPEN triggers ALOHA JOIN_REQ for epoch 7");

	// 3. JOIN_ASSIGN for a DIFFERENT MAC is ignored
	uint8_t jassign[12] = { 'W', 'L', 0xC5, 2, 7, 9, 0,0,0,0,0,0 };
	memcpy(jassign + 6, other_mac, 6);
	ble_link_wall_on_rx(-68, jassign, sizeof(jassign));
	run(30);
	check(ble_link_wall_slot() == 1, "JOIN_ASSIGN for another MAC is ignored");

	// 4. JOIN_ASSIGN for our MAC updates slot to 5 (#6) and silences same epoch
	memcpy(jassign + 6, sim_mac, 6);
	jassign[5] = 5;
	ble_link_wall_on_rx(-68, jassign, sizeof(jassign));
	run(30);
	check(ble_link_wall_slot() == 5, "JOIN_ASSIGN for our MAC sets slot 5 (#6)");

	seen.wall_rx_join_count = 0;
	ble_link_wall_on_rx(-68, jopen, sizeof(jopen));
	run(250);
	check(seen.wall_rx_join_count == 0, "assigned badge stays silent for same epoch");

	// 5. New epoch (8) re-opens discovery
	jopen[5] = 8;
	ble_link_wall_on_rx(-68, jopen, sizeof(jopen));
	run(250);
	check(seen.wall_rx_join_count == 1 && seen.wall_last_rx_join_epoch == 8,
	      "new epoch re-opens ALOHA discovery");

	// 6. TX side: GWC! cmd=6 triggers JOIN_OPEN, GWA! triggers JOIN_ASSIGN
	uint8_t gwal_tx[8] = { 'G', 'W', 'A', 'L', 0xFE, 0xFF, 0xFF, 0 };
	legacy_usb_rx(gwal_tx, sizeof(gwal_tx));
	run(30);
	uint8_t gwc_open[GS_WALL_CMD_LEN] = { 'G', 'W', 'C', '!', 10, 6, 9, 0xFF, 0xFF, 3 };
	check(legacy_usb_rx(gwc_open, sizeof(gwc_open)) == 0, "GWC! JOIN_OPEN accepted");
	run(30);
	check(seen.wall_join_open_count == 1 && seen.wall_last_join_epoch == 9,
	      "TX forwards GWC! cmd=6 to ble_rf_wall_tx_join_open");

	uint8_t gwa[GS_WALL_ASSIGN_LEN];
	memcpy(gwa, GS_WALL_ASSIGN_MAGIC, 4);
	gwa[4] = 11; gwa[5] = 9; gwa[6] = 3;
	memcpy(gwa + 7, other_mac, 6);
	check(legacy_usb_rx(gwa, sizeof(gwa)) == 0, "GWA! accepted");
	run(30);
	check(seen.wall_join_assign_count == 1 && seen.wall_last_join_slot == 3 &&
	      memcmp(seen.wall_last_join_mac, other_mac, 6) == 0,
	      "TX forwards GWA! to ble_rf_wall_tx_join_assign");
}

static void without_key1(void)
{
	run(4000);
	send_usb(still(1));
	run(1000);
	select_off();
	press(&key2, HOLD);
	check(seen.power_off, "OFF works with KEY2 alone");
}

const struct test tests[] = {
	{ "menu", menu },
	{ "games", games },
	{ "off_with_key1", off_with_key1 },
	{ "off_with_key2", off_with_key2 },
	{ "off_and_on", off_and_on },
	{ "on_without_key1", on_without_key1 },
	{ "wrong_key1", wrong_key1 },
	{ "old_flash", old_flash, NULL, 20 },
	{ "off_pins", off_pins, NULL, 44 },
	{ "off_pins_without_key1", off_pins_without_key1 },
	{ "start_on_charger", start_on_charger },
	{ "bootloader", bootloader },
	{ "usb_bootloader", usb_bootloader },
	{ "busy_main_loop", busy_main_loop },
	{ "watchdog", watchdog },
	{ "two_parts", two_parts },
	{ "key_while_starting", key_while_starting },
	{ "width_41", width_41 },
	{ "blank_messages", blank_messages },
	{ "oversized", oversized },
	{ "quick_taps", quick_taps },
	{ "bouncing_key", bouncing_key },
	{ "find_key1", find_key1, find_key1_after_restart, 44 },
	{ "key1_held_at_start", key1_held_at_start },
	{ "key1_held_long", key1_held_long },
	{ "key1_on_two_pins", key1_on_two_pins },
	{ "key1_is_no_cable", key1_is_no_cable },
	{ "key1_with_noise", key1_with_noise },
	{ "key1_stuck", key1_stuck },
	{ "grayscale_anim", grayscale_anim, grayscale_anim_after_restart },
	{ "grayscale_vsync_and_live", grayscale_vsync_and_live },
	{ "ble_link", ble_link_modes },
	{ "ble_link_optical", ble_link_optical },
	{ "wall_mode", wall_mode },
	{ "wall_packed_and_fiducial", wall_packed_and_fiducial },
	{ "wall_aloha_join", wall_aloha_join },
	{ "charging_screen", charging_screen },
	{ "without_key1", without_key1 },
	{ 0 },
};
