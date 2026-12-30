#ifndef FLAPPY_H
#define FLAPPY_H

#include <stdint.h>

void flappy_init(void);
void flappy_stop(void);
void flappy_start(uint16_t *fb);
void flappy_on_tick(void);

#endif // FLAPPY_H