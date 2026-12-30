#include "leddrv.h"

#define LED_PINCOUNT (23)

static uint32_t g_pindrive_strong;

typedef struct pinbank {
	volatile uint8_t *base;

	uint32_t bankpins_mask;

	uint32_t out_val;
	uint32_t dir_val;
	uint32_t drv_val;
} pinbank_t;

typedef struct pindesc {
	pinbank_t *bank;
	uint32_t pin_mask;
} pindesc_t;

static struct pinbanks {
	pinbank_t A;
	pinbank_t B;
} g_PinBanks;


__HIGH_CODE
static void gpio_bank_tristate(pinbank_t *bank)
{
	volatile uint32_t *out = (volatile uint32_t *)(bank->base + GPIO_OUT);
	volatile uint32_t *drv = (volatile uint32_t *)(bank->base + GPIO_PD_DRV);
	volatile uint32_t *dir = (volatile uint32_t *)(bank->base + GPIO_DIR);
	uint32_t bankpins_mask;

	// Get state for pins we do NOT control
	bankpins_mask = bank->bankpins_mask;
	bank->out_val =
		(bank->out_val & bankpins_mask) | (*out & ~bankpins_mask);
	bank->dir_val =
		(bank->dir_val & bankpins_mask) | (*dir & ~bankpins_mask);
	bank->drv_val =
		(g_pindrive_strong & bank->dir_val & bankpins_mask) | (*drv & ~bankpins_mask);

	// ... and tristate pins, we DO control
	*dir = (bank->dir_val & ~bankpins_mask);
}

__HIGH_CODE
static void gpio_bank_apply(pinbank_t *bank)
{
	volatile uint32_t *out = (volatile uint32_t *)(bank->base + GPIO_OUT);
	volatile uint32_t *drv = (volatile uint32_t *)(bank->base + GPIO_PD_DRV);
	volatile uint32_t *dir = (volatile uint32_t *)(bank->base + GPIO_DIR);

	*out = bank->out_val;
	*drv = bank->drv_val;
	*dir = bank->dir_val;
}

#define GPIO_APPLY_ALL() do { \
	gpio_bank_tristate(&g_PinBanks.A); \
	gpio_bank_tristate(&g_PinBanks.B); \
	gpio_bank_apply(&g_PinBanks.A); \
	gpio_bank_apply(&g_PinBanks.B); \
} while (0)


#define PINDESC(bank_, pinnr_) { \
	&g_PinBanks.bank_ , \
	GPIO_Pin_##pinnr_ \
}

static const pindesc_t led_pins[LED_PINCOUNT] = {
	PINDESC(A, 15), // A
	PINDESC(B, 18), // B
	PINDESC(B, 0),  // C
	PINDESC(B, 7),  // D
	PINDESC(A, 12), // E
	PINDESC(A, 10), // F
	PINDESC(A, 11), // G
	PINDESC(B, 9),  // H
	PINDESC(B, 8),  // I
#ifdef HARDWARE_REV3
	PINDESC(B, 17), // J
#else
	PINDESC(B, 15), // J
#endif
#ifdef HARDWARE_REV3
	PINDESC(B, 16), // K
#else
	PINDESC(B, 14), // K
#endif
	PINDESC(B, 13), // L
	PINDESC(B, 12), // M
	PINDESC(B, 5),  // N
	PINDESC(A, 4),  // O
	PINDESC(B, 3),  // P
	PINDESC(B, 4),  // Q
	PINDESC(B, 2),  // R
	PINDESC(B, 1),  // S
	PINDESC(B, 6), // T, PB23 is the RESET pin of the B1144C (#186)
	PINDESC(B, 21), // U
	PINDESC(B, 20), // V
	PINDESC(B, 19), // W
};

void led_init()
{
	int i;

	g_PinBanks.A.base = BA_PA;
	g_PinBanks.B.base = BA_PB;
	for (i = 0; i < LED_PINCOUNT; i++) {
		led_pins[i].bank->bankpins_mask |= led_pins[i].pin_mask;
	}
}

__HIGH_CODE
void leds_releaseall() {
	volatile uint32_t *dirA = (volatile uint32_t *)(g_PinBanks.A.base + GPIO_DIR);
	volatile uint32_t *dirB = (volatile uint32_t *)(g_PinBanks.B.base + GPIO_DIR);
	*dirA &= ~g_PinBanks.A.bankpins_mask;
	*dirB &= ~g_PinBanks.B.bankpins_mask;
	g_PinBanks.A.dir_val &= ~g_PinBanks.A.bankpins_mask;
	g_PinBanks.B.dir_val &= ~g_PinBanks.B.bankpins_mask;
	g_pindrive_strong = 0x00000000;
}

//applies the calculated output, direction, and drive-strength states to both banks
static inline void led_apply_bank_states_drv(uint32_t out_A, uint32_t dir_A, uint32_t drv_A,
                                             uint32_t out_B, uint32_t dir_B, uint32_t drv_B)
{
	gpio_bank_tristate(&g_PinBanks.A);
	gpio_bank_tristate(&g_PinBanks.B);

	g_PinBanks.A.out_val = (g_PinBanks.A.out_val & ~g_PinBanks.A.bankpins_mask) | out_A;
	g_PinBanks.A.dir_val = (g_PinBanks.A.dir_val & ~g_PinBanks.A.bankpins_mask) | dir_A;
	g_PinBanks.A.drv_val = (g_PinBanks.A.drv_val & ~g_PinBanks.A.bankpins_mask) | drv_A;

	g_PinBanks.B.out_val = (g_PinBanks.B.out_val & ~g_PinBanks.B.bankpins_mask) | out_B;
	g_PinBanks.B.dir_val = (g_PinBanks.B.dir_val & ~g_PinBanks.B.bankpins_mask) | dir_B;
	g_PinBanks.B.drv_val = (g_PinBanks.B.drv_val & ~g_PinBanks.B.bankpins_mask) | drv_B;

	gpio_bank_apply(&g_PinBanks.A);
	gpio_bank_apply(&g_PinBanks.B);
}

//applies the calculated output and direction states to both banks
static inline void led_apply_bank_states(uint32_t out_A, uint32_t dir_A, uint32_t out_B, uint32_t dir_B)
{
	led_apply_bank_states_drv(out_A, dir_A, g_pindrive_strong & dir_A,
	                          out_B, dir_B, g_pindrive_strong & dir_B);
}

static void led_write2dcol_raw(int dcol, uint32_t val)
{
	int on_count;
	uint32_t out_A = 0, dir_A = 0;
	uint32_t out_B = 0, dir_B = 0;

	if (led_pins[dcol].bank == &g_PinBanks.A) {
		dir_A |= led_pins[dcol].pin_mask;
		out_A |= led_pins[dcol].pin_mask;
	} else {
		dir_B |= led_pins[dcol].pin_mask;
		out_B |= led_pins[dcol].pin_mask;
	}

	on_count = 0;
	for (int i=0; i<LED_PINCOUNT; i++) {
		if (i == dcol) continue;
		if (val & 0x01) {
			on_count++;
			if (led_pins[i].bank == &g_PinBanks.A) {
				dir_A |= led_pins[i].pin_mask;
			} else {
				dir_B |= led_pins[i].pin_mask;
			}
		}
		val >>= 1;
	}

	g_pindrive_strong = 0x00000000;
	if (on_count > 5)
		g_pindrive_strong = 0xFFFFFFFF;

	led_apply_bank_states(out_A, dir_A, out_B, dir_B);
}

__HIGH_CODE
static uint32_t combine_cols(uint16_t col1_val, uint16_t col2_val)
{
	uint32_t dval = 0;
	dval |= ((col1_val & 0x01) << (LED_ROWS*2));
	dval |= ((col2_val & 0x01) << (LED_ROWS*2+1));
	for (int i=0; i<LED_ROWS; i++) {
		col1_val >>= 1;
		col2_val >>= 1;

		dval >>= 2;
		dval |= ((col1_val & 0x01) << (LED_ROWS*2));
		dval |= ((col2_val & 0x01) << (LED_ROWS*2+1));
	}
	return dval;
}

void led_write2dcol(int dcol, uint16_t col1_val, uint16_t col2_val)
{
	// first leds in first two columns are switched
	if (dcol == 0) {
		uint16_t b1 = col1_val & 0x01;
		uint16_t b2 = col2_val & 0x01;
		col1_val = (col1_val & 0xFFFE) | b2;
		col2_val = (col2_val & 0xFFFE) | b1;
	}
	led_write2dcol_raw(dcol, combine_cols(col1_val, col2_val));
}

/* Grayscale column driver: always 20 mA on the single common anode and 5 mA
 * ballast on every active cathode (eliminates the on_count > 5 drive cliff).
 * Returns the number of lit LEDs in this double-column (0..22). */
__HIGH_CODE
int led_write2dcol_gs(int dcol, uint16_t col1_val, uint16_t col2_val)
{
	if (dcol == 0) {
		uint16_t b1 = col1_val & 0x01;
		uint16_t b2 = col2_val & 0x01;
		col1_val = (col1_val & 0xFFFE) | b2;
		col2_val = (col2_val & 0xFFFE) | b1;
	}
	uint32_t val = combine_cols(col1_val, col2_val);
	uint32_t out_A = 0, dir_A = 0;
	uint32_t out_B = 0, dir_B = 0;

	if (led_pins[dcol].bank == &g_PinBanks.A) {
		dir_A |= led_pins[dcol].pin_mask;
		out_A |= led_pins[dcol].pin_mask;
	} else {
		dir_B |= led_pins[dcol].pin_mask;
		out_B |= led_pins[dcol].pin_mask;
	}

	int on_count = 0;
	for (int i = 0; i < LED_PINCOUNT; i++) {
		if (i == dcol) continue;
		if (val & 0x01) {
			on_count++;
			if (led_pins[i].bank == &g_PinBanks.A)
				dir_A |= led_pins[i].pin_mask;
			else
				dir_B |= led_pins[i].pin_mask;
		}
		val >>= 1;
	}

	/* drv = out: ONLY the anode gets 20 mA, cathodes stay at 5 mA ballast */
	led_apply_bank_states_drv(out_A, dir_A, out_A, out_B, dir_B, out_B);
	return on_count;
}

void led_write2row_raw(int row, int which_half, uint32_t val)
{
	int on_count;
	uint32_t out_A = 0, dir_A = 0;
	uint32_t out_B = 0, dir_B = 0;

	row = row*2 + (which_half != 0);

	if (led_pins[row].bank == &g_PinBanks.A) {
		dir_A |= led_pins[row].pin_mask;
	} else {
		dir_B |= led_pins[row].pin_mask;
	}

	on_count = 0;
	for (int i=0; i<LED_PINCOUNT; i++) {
		if (i == row) continue;
		if (val & 0x01) {
			on_count++;
			if (led_pins[i].bank == &g_PinBanks.A) {
				dir_A |= led_pins[i].pin_mask;
				out_A |= led_pins[i].pin_mask;
			} else {
				dir_B |= led_pins[i].pin_mask;
				out_B |= led_pins[i].pin_mask;
			}
		}
		val >>= 1;
	}

	g_pindrive_strong = 0x00000000;
	if (on_count > 5)
		g_pindrive_strong = 0xFFFFFFFF;

	led_apply_bank_states(out_A, dir_A, out_B, dir_B);
}

void led_get_pin(int idx, uint8_t *is_bank_b, uint32_t *pin_mask)
{
	if (idx < 0 || idx >= LED_PINCOUNT) {
		if (is_bank_b) *is_bank_b = 0;
		if (pin_mask) *pin_mask = 0;
		return;
	}
	if (is_bank_b)
		*is_bank_b = (led_pins[idx].bank == &g_PinBanks.B) ? 1 : 0;
	if (pin_mask)
		*pin_mask = led_pins[idx].pin_mask;
}

void led_get_bank_masks(uint32_t *mask_a, uint32_t *mask_b)
{
	if (mask_a)
		*mask_a = g_PinBanks.A.bankpins_mask;
	if (mask_b)
		*mask_b = g_PinBanks.B.bankpins_mask;
}