#ifndef __CHARGING_H__
#define __CHARGING_H__

#include <stdint.h>

void charging_init(void (*on_enter)(void), void (*on_exit)(void));
void charging_poll_tick(void);
void charging_anim_tick(void);
void charging_start(void);
void charging_stop(void);
void charging_dismiss(void);
uint8_t charging_is_active(void);
int charging_percent(void);

#endif /* __CHARGING_H__ */
