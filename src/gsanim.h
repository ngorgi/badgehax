#ifndef __GSANIM_H__
#define __GSANIM_H__

#include <stdint.h>

#include "leddrv.h"

#define GS_ANIM_MAGIC       "GM4A"
#define GS_LIVE_MAGIC       "GM4F"
#define GS_ANIM_VERSION     (1)
#define GS_FRAME_BYTES      (LED_COLS * LED_ROWS * 2 / 8) /* 121 bytes, 2bpp packed */
#define GS_FRAME_RECORD     (2 + GS_FRAME_BYTES)          /* 2-byte LE delay_ms + pixels */
#define GS_LIVE_PACKET_SIZE (4 + GS_FRAME_BYTES)          /* "GM4F" + 121-byte 2bpp frame */
#define GS_FLASH_MAX_BYTES  (0x7C00)                      /* strictly below offlog @ 0x7C00 */
#define GS_MAX_FRAMES       ((GS_FLASH_MAX_BYTES - sizeof(gs_anim_hdr_t)) / GS_FRAME_RECORD)

#define GS_MIN_DELAY_MS     (17)                          /* ~58 FPS scan rate */
#define GS_MAX_DELAY_MS     (10000)

typedef struct {
	uint8_t  magic[4];      /* "GM4A" */
	uint8_t  version;       /* 1 */
	uint8_t  flags;         /* 0 */
	uint16_t frame_count;   /* 1..GS_MAX_FRAMES */
	uint16_t default_delay; /* ms, used if a frame's delay is 0 */
	uint16_t reserved;      /* 0 */
	uint32_t total_bytes;   /* sizeof(gs_anim_hdr_t) + frame_count * GS_FRAME_RECORD */
} __attribute__((packed)) gs_anim_hdr_t;

/* Streaming RX over USB.
 * Returns:
 *   0  - not a grayscale stream (pass buffer to legacy handler)
 *   2  - grayscale chunk accepted, more expected
 *   1  - GM4A animation complete and atomically committed to flash
 *   3  - one or more GM4F live RAM frames unpacked and staged
 *  <0  - error (invalid header, overflow, flash write/erase error)
 */
int gs_rx_feed(const uint8_t *buf, uint16_t len);
uint8_t gs_rx_is_active(void);
uint32_t gs_rx_bytes(void);
void gs_rx_abort(void);

/* Unpack 121-byte row-major 2bpp pixels into lo/hi column bitplanes. */
void gs_unpack_pixels(const uint8_t *px, uint16_t *lo, uint16_t *hi);

/* Implemented in main.c: stages unpacked bitplanes for vsync flip. */
void gs_stage_frame(const uint16_t *lo, const uint16_t *hi);

/* Playback from Data-Flash. */
int gs_anim_load(void);
uint8_t gs_anim_active(void);
void gs_anim_stop(void);
void gs_anim_restart(void);
uint16_t gs_anim_step(void);

#endif /* __GSANIM_H__ */
