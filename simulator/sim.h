/* What the tests are made of */
#pragma once

#include "bmlist.h"
#include "blelink.h"
#include "button.h"
#include "charging.h"
#include "config.h"
#include "data.h"
#include "gsanim.h"
#include "legacyctrl.h"
#include "ngctrl.h"
#include "offlog.h"

#include "hardware.h"
#include "heap.h"

/* From main.c of the firmware */
enum { MENU, NORMAL, DOWNLOAD, GAME, CHARGING, POWER_OFF };
extern volatile uint16_t fb[LED_COLS];
extern volatile uint8_t grey_fb[2][LED_ROWS * LED_COLS];
extern volatile uint8_t grey_front;
extern volatile uint8_t fb_grayscale;
extern volatile uint8_t gs_vsync_pending;
extern volatile int mode;
void TMR0_IRQHandler(void);

/* Prints failures, and with -v everything else too. A failure ends the test program
 * with an error in the end, the test itself goes on. */
void check(bool ok, const char *what);
extern int failures;

/* Keys. TAP is a short press, HOLD long enough to open something. */
enum { TAP = 150, HOLD = 700 };
void press(volatile bool *key, int ms);
void start(void);                 // boots and shows the badge its KEY1
void open_entry(int entry);       // from the display, 0 is ANIMATION and 5 is OFF

/* Runs a part of a test in a process of its own, so that the badge starts again with
 * the flash as it is. The test itself must not let the firmware run then. */
void next_start(void (*part)(void));

/* Display */
int pixels(void);                 // that are on
bool shows(int picture);
bool shows_text(char *text, int column, int row);

/* Messages. A picture is a pattern of 44 columns that belongs to a number, so that a
 * test can tell which one is on the display. */
struct message {
	uint8_t data[70000];
	int len, parts;
};
void picture(int number, uint16_t *columns);
void message_start(struct message *m);
void message_add(struct message *m, int animation, const uint16_t *columns, int count);
struct message *still(int picture); // stays where it is
int send(const struct message *m);  // over Bluetooth, returns the first error
int send_usb(const struct message *m); // over wired USB, returns the first error

/* Commands of the next generation profile, as hex bytes. Returns the answer. */
int command(const char *hex);

/* Tests, in tests.c. Each one runs in a process of its own with an empty flash.
 * after_restart runs in another process with the flash that the test left. */
struct test {
	const char *name;
	void (*run)(void);
	void (*after_restart)(void);
	int turns; // run it that many times, 0 for once
};
extern const struct test tests[];
extern int turn;

void random_test(int rounds, int seed);
