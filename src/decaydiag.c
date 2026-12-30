#include "decaydiag.h"
#include "leddrv.h"

#ifdef __riscv

#include "CH58x_common.h"
#include "button.h"
#include "usb/usb.h"

#define TMR1_MASK     (0x03FFFFFFu)
#define TICKS_PER_US  (FREQ_SYS / 1000000u)
#define LED_DCOLS     (LED_COLS / 2)
#define PB19_PIN_IDX  (22)

/* Keeps TMR0_IRQn paused for ~400-600 ms after each G16D poll so normal
 * animation/charging screens never flash behind live optical scans. */
static volatile uint8_t decay_blank_hold;

void decay_diag_init(void)
{
	TMR1_TimerInit(TMR1_MASK);
	decay_blank_hold = 0;
}

void decay_diag_tick_200ms(void)
{
	if (decay_blank_hold > 0u) {
		decay_blank_hold--;
		if (decay_blank_hold == 0u) {
			leds_releaseall();
			PFIC_EnableIRQ(TMR0_IRQn);
		}
	}
}

static inline void led_bank_clear(uint32_t mask_a, uint32_t mask_b)
{
	R32_PA_DIR &= ~mask_a;
	R32_PA_PU &= ~mask_a;
	R32_PA_PD_DRV &= ~mask_a;
	R32_PA_CLR = mask_a;

	R32_PB_DIR &= ~mask_b;
	R32_PB_PU &= ~mask_b;
	R32_PB_PD_DRV &= ~mask_b;
	R32_PB_CLR = mask_b;
}

static void add_pin_to_masks(int idx, uint32_t *pa, uint32_t *pb)
{
	uint8_t is_b = 0;
	uint32_t m = 0;
	led_get_pin(idx, &is_b, &m);
	if (is_b)
		*pb |= m;
	else
		*pa |= m;
}

static void drive_low_20ma(uint32_t la, uint32_t lb)
{
	R32_PA_PU &= ~la;
	R32_PA_CLR = la;
	R32_PA_PD_DRV |= la;
	R32_PA_DIR |= la;

	R32_PB_PU &= ~lb;
	R32_PB_CLR = lb;
	R32_PB_PD_DRV |= lb;
	R32_PB_DIR |= lb;
}

static void drive_high_pin(int idx, uint8_t high_20ma)
{
	uint8_t is_b = 0;
	uint32_t m = 0;
	led_get_pin(idx, &is_b, &m);
	if (is_b) {
		R32_PB_PU &= ~m;
		R32_PB_OUT |= m;
		if (high_20ma)
			R32_PB_PD_DRV |= m;
		else
			R32_PB_PD_DRV &= ~m;
		R32_PB_DIR |= m;
	} else {
		R32_PA_PU &= ~m;
		R32_PA_OUT |= m;
		if (high_20ma)
			R32_PA_PD_DRV |= m;
		else
			R32_PA_PD_DRV &= ~m;
		R32_PA_DIR |= m;
	}
}

/* Tiny zero-wait-state RAM loop: flips the reverse-biased sense pin from HIGH
 * to true floating digital input in one store and counts loop cycles (or
 * 60 MHz TMR1 ticks) until it drops LOW. */
__HIGH_CODE
static uint32_t decay_flip_and_poll(volatile uint32_t *s_dir, uint32_t s_dir_in,
                                    volatile uint32_t *s_pin, uint32_t s_mask,
                                    uint32_t max_val, uint8_t use_timer)
{
	if (use_timer) {
		uint32_t t0 = R32_TMR1_COUNT;
		*s_dir = s_dir_in;
		while ((*s_pin & s_mask) != 0u) {
			uint32_t el = (uint32_t)(R32_TMR1_COUNT - t0) & TMR1_MASK;
			if (el >= max_val)
				return max_val;
		}
		uint32_t el = (uint32_t)(R32_TMR1_COUNT - t0) & TMR1_MASK;
		return el > max_val ? max_val : el;
	}

	uint32_t iters = 0;
	*s_dir = s_dir_in;
	while ((*s_pin & s_mask) != 0u && iters < max_val) {
		iters++;
	}
	return iters;
}

static int dcol_row_cathode(int anode, int k)
{
	return (k < anode) ? k : (k + 1);
}

/* Mode 0 (pb19): pure cathode-only PB19 reverse-bias decay.
 * Zero antiparallel LEDs on PB19; illuminates flanking neighbor anodes
 * illum_L and illum_R against their physical bottom-row (y=9,10) cathodes
 * (or all 21 non-illum pins in wide mode) right next to (dcol -> PB19). */
static uint32_t decay_probe_pb19(int dcol, uint32_t mask_a, uint32_t mask_b,
                                 uint32_t chg_ticks, uint32_t max_val, uint8_t flags)
{
	uint8_t use_illum = (flags & DECAY_FLAG_ILLUM) ? 1u : 0u;
	uint8_t illum_20ma = (flags & DECAY_FLAG_ILLUM_20MA) ? 1u : 0u;
	uint8_t use_timer = (flags & DECAY_FLAG_TIMER_TICKS) ? 1u : 0u;
	uint8_t wide = (flags & DECAY_FLAG_WIDE_SENSE) ? 1u : 0u;

	int illum_L = (dcol > 0) ? (dcol - 1) : 2;
	int illum_R = (dcol < LED_DCOLS - 1) ? (dcol + 1) : (LED_DCOLS - 3);
	uint8_t pb19_b = 0;
	uint32_t pb19_mask = 0;
	led_get_pin(PB19_PIN_IDX, &pb19_b, &pb19_mask);
	(void)pb19_b;

	uint32_t gnd_a = 0, gnd_b = 0;
	uint32_t ill_a = 0, ill_b = 0;
	add_pin_to_masks(illum_L, &ill_a, &ill_b);
	add_pin_to_masks(illum_R, &ill_a, &ill_b);

	if (wide) {
		gnd_a = mask_a & ~ill_a;
		gnd_b = mask_b & ~pb19_mask & ~ill_b;
	} else {
		/* Target photodiode (dcol -> PB19) at (2*dcol+1, y=10). */
		add_pin_to_masks(dcol, &gnd_a, &gnd_b);
		/* Physical bottom-row cathodes (y=9,10: k=18,19,20) for both flanks. */
		static const uint8_t bot_k[3] = { 20, 19, 18 };
		for (int i = 0; i < 3; i++) {
			add_pin_to_masks(dcol_row_cathode(illum_L, bot_k[i]), &gnd_a, &gnd_b);
			add_pin_to_masks(dcol_row_cathode(illum_R, bot_k[i]), &gnd_a, &gnd_b);
		}
		gnd_a &= ~ill_a;
		gnd_b &= ~pb19_mask & ~ill_b;
	}

	uint32_t irq_state = 0;
	uint8_t lock_irq = (max_val <= 16000u) ? 1u : 0u;
	if (lock_irq)
		SYS_DisableAllIrq(&irq_state);

	/* 1. Reverse-bias charge: local cathode pins LOW (20 mA), PB19 HIGH (20 mA) */
	drive_low_20ma(gnd_a, gnd_b);
	drive_high_pin(PB19_PIN_IDX, 1u);

	if (chg_ticks > 0u) {
		uint32_t t0 = R32_TMR1_COUNT;
		while (((uint32_t)(R32_TMR1_COUNT - t0) & TMR1_MASK) < chg_ticks)
			;
	}

	/* 2. Turn ON flanking bottom-row LEDs at 100% DC during decay */
	if (use_illum) {
		drive_high_pin(illum_L, illum_20ma);
		drive_high_pin(illum_R, illum_20ma);
	}

	/* 3. Clear PD_DRV before clearing DIR so PB19 flips to true floating input */
	R32_PB_PD_DRV &= ~pb19_mask;
	uint32_t pb_dir_in = R32_PB_DIR & ~pb19_mask;
	uint32_t result = decay_flip_and_poll(&R32_PB_DIR, pb_dir_in,
	                                      &R32_PB_PIN, pb19_mask,
	                                      max_val, use_timer);

	led_bank_clear(mask_a, mask_b);
	if (lock_irq)
		SYS_RecoverIrq(irq_state);

	return result;
}

/* Mode 1 (col): full-height 22-column reverse-bias decay across all 11 rows.
 * Charges dcol HIGH against all other non-illum pins LOW (20 mA), then turns ON
 * illum_idx=(dcol+1)%22 against those grounded pins while polling dcol. */
static uint32_t decay_probe_col(int dcol, uint32_t mask_a, uint32_t mask_b,
                                uint32_t chg_ticks, uint32_t max_val, uint8_t flags)
{
	uint8_t use_illum = (flags & DECAY_FLAG_ILLUM) ? 1u : 0u;
	uint8_t illum_20ma = (flags & DECAY_FLAG_ILLUM_20MA) ? 1u : 0u;
	uint8_t use_timer = (flags & DECAY_FLAG_TIMER_TICKS) ? 1u : 0u;

	int illum_idx = (dcol + 1) % LED_DCOLS;
	uint8_t s_b = 0;
	uint32_t s_mask = 0;
	led_get_pin(dcol, &s_b, &s_mask);

	uint32_t ill_a = 0, ill_b = 0;
	if (use_illum)
		add_pin_to_masks(illum_idx, &ill_a, &ill_b);

	uint32_t gnd_a = mask_a & ~(s_b ? 0u : s_mask) & ~ill_a;
	uint32_t gnd_b = mask_b & ~(s_b ? s_mask : 0u) & ~ill_b;

	volatile uint32_t *s_dir = s_b ? &R32_PB_DIR : &R32_PA_DIR;
	volatile uint32_t *s_pd  = s_b ? &R32_PB_PD_DRV : &R32_PA_PD_DRV;
	volatile uint32_t *s_pin = s_b ? &R32_PB_PIN : &R32_PA_PIN;

	uint32_t irq_state = 0;
	uint8_t lock_irq = (max_val <= 16000u) ? 1u : 0u;
	if (lock_irq)
		SYS_DisableAllIrq(&irq_state);

	drive_low_20ma(gnd_a, gnd_b);
	drive_high_pin(dcol, 1u);

	if (chg_ticks > 0u) {
		uint32_t t0 = R32_TMR1_COUNT;
		while (((uint32_t)(R32_TMR1_COUNT - t0) & TMR1_MASK) < chg_ticks)
			;
	}

	if (use_illum)
		drive_high_pin(illum_idx, illum_20ma);

	*s_pd &= ~s_mask;
	uint32_t s_dir_in = *s_dir & ~s_mask;
	uint32_t result = decay_flip_and_poll(s_dir, s_dir_in, s_pin, s_mask,
	                                      max_val, use_timer);

	led_bank_clear(mask_a, mask_b);
	if (lock_irq)
		SYS_RecoverIrq(irq_state);

	return result;
}

void decay_diag_run(uint8_t flags, uint8_t on_us_div10, uint32_t max_val)
{
	uint32_t mask_a = 0, mask_b = 0;
	uint32_t chg_ticks = (uint32_t)on_us_div10 * 10u * TICKS_PER_US;
	uint8_t col_mode = (flags & DECAY_FLAG_COL_MODE) ? 1u : 0u;
	if (max_val == 0u)
		max_val = 300000u;

	uint8_t hdr[8];
	hdr[0] = 'D';
	hdr[1] = 'E';
	hdr[2] = 'C';
	hdr[3] = '4';
	hdr[4] = (uint8_t)(LED_DCOLS & 0xFFu);
	hdr[5] = 0;
	hdr[6] = flags;
	hdr[7] = on_us_div10;

	/* Refresh keepalive so TMR0 stays blanked between consecutive polls */
	decay_blank_hold = 3;
	led_get_bank_masks(&mask_a, &mask_b);
	PFIC_DisableIRQ(TMR0_IRQn);
	leds_releaseall();
	led_bank_clear(mask_a, mask_b);

	cdc_tx_poll(hdr, sizeof(hdr), 100);

	uint32_t cols[LED_DCOLS];
	for (int dcol = 0; dcol < LED_DCOLS; dcol++) {
		if (col_mode)
			cols[dcol] = decay_probe_col(dcol, mask_a, mask_b,
			                             chg_ticks, max_val, flags);
		else
			cols[dcol] = decay_probe_pb19(dcol, mask_a, mask_b,
			                              chg_ticks, max_val, flags);
		watchdog_feed();
	}
	cdc_tx_poll((uint8_t *)cols, sizeof(cols), 150);
	watchdog_feed();

	led_bank_clear(mask_a, mask_b);
	leds_releaseall();
}

void decay_optical_enter(void)
{
	uint32_t mask_a = 0, mask_b = 0;
	decay_blank_hold = 0;
	led_get_bank_masks(&mask_a, &mask_b);
	PFIC_DisableIRQ(TMR0_IRQn);
	leds_releaseall();
	led_bank_clear(mask_a, mask_b);
}

void decay_optical_exit(void)
{
	uint32_t mask_a = 0, mask_b = 0;
	led_get_bank_masks(&mask_a, &mask_b);
	led_bank_clear(mask_a, mask_b);
	leds_releaseall();
	PFIC_EnableIRQ(TMR0_IRQn);
}

uint32_t decay_optical_probe_col(int dcol, uint32_t max_val)
{
	if (dcol < 0 || dcol >= LED_DCOLS)
		return max_val;
	uint32_t mask_a = 0, mask_b = 0;
	led_get_bank_masks(&mask_a, &mask_b);
	uint32_t val = decay_probe_pb19(dcol, mask_a, mask_b,
	                                50u * TICKS_PER_US, max_val,
	                                DECAY_FLAG_ILLUM | DECAY_FLAG_ILLUM_20MA);
	watchdog_feed();
	return val;
}

#else /* PC simulator stub */

static uint32_t sim_cols[LED_COLS / 2];
static uint8_t sim_inited;

void decay_sim_reset(void)
{
	for (int i = 0; i < (LED_COLS / 2); i++)
		sim_cols[i] = 160000u;
	sim_inited = 1;
}

void decay_sim_set_col(int dcol, uint32_t val)
{
	if (!sim_inited)
		decay_sim_reset();
	if (dcol >= 0 && dcol < (LED_COLS / 2))
		sim_cols[dcol] = val;
}

void decay_diag_init(void)
{
	decay_sim_reset();
}

void decay_diag_run(uint8_t flags, uint8_t on_us_div10, uint32_t max_val)
{
	(void)flags;
	(void)on_us_div10;
	(void)max_val;
}

void decay_diag_tick_200ms(void)
{
}

void decay_optical_enter(void)
{
	if (!sim_inited)
		decay_sim_reset();
}

void decay_optical_exit(void)
{
}

uint32_t decay_optical_probe_col(int dcol, uint32_t max_val)
{
	if (!sim_inited)
		decay_sim_reset();
	if (dcol < 0 || dcol >= (LED_COLS / 2))
		return max_val;
	return sim_cols[dcol] > max_val ? max_val : sim_cols[dcol];
}

#endif /* __riscv */
