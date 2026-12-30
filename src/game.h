#ifndef __GAME_H__
#define __GAME_H__

#include <stdint.h>
#include "CH58xBLE_LIB.h"

#define GAMES_EVT_SNAKE_TICK   (1 << 0)
#define GAMES_EVT_FLAPPY_TICK  (1 << 1)
#define GAMES_EVT_PONG_BALL    (1 << 2)
#define GAMES_EVT_PONG_UP      (1 << 3)
#define GAMES_EVT_PONG_DOWN    (1 << 4)

tmosTaskID game_shared_taskid(void);
void game_init(void);
void game_stop(void);
void game_start(uint16_t *fb);

#endif /* __GAME_H__ */