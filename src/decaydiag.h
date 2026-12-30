#ifndef __DECAYDIAG_H__
#define __DECAYDIAG_H__

#include <stdint.h>

#define DECAY_FLAG_COL_MODE    (1u << 0) /* 0 = PB19 cathode-only 22-zone, 1 = dcol 22-col */
#define DECAY_FLAG_ILLUM       (1u << 1) /* 1 = light nearby LEDs DC during reverse-bias decay */
#define DECAY_FLAG_ILLUM_20MA  (1u << 2) /* 0 = 5 mA clamped neighbor drive, 1 = 20 mA drive */
#define DECAY_FLAG_TIMER_TICKS (1u << 3) /* 0 = tight CPU loop count, 1 = 60 MHz TMR1 ticks */
#define DECAY_FLAG_WIDE_SENSE  (1u << 4) /* pb19 mode: 0 = 4-pin local cluster, 1 = all 21 pins */

void decay_diag_init(void);
void decay_diag_run(uint8_t flags, uint8_t on_us_div10, uint32_t max_val);
void decay_diag_tick_200ms(void);

/* Reusable optical scanner primitives (used by BLELINK_OPTICAL) */
void decay_optical_enter(void);
void decay_optical_exit(void);
uint32_t decay_optical_probe_col(int dcol, uint32_t max_val);

#ifndef __riscv
void decay_sim_set_col(int dcol, uint32_t val);
void decay_sim_reset(void);
#endif

#endif /* __DECAYDIAG_H__ */
