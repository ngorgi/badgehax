#ifndef __GSANIM_H__
#define __GSANIM_H__

#include <stdint.h>

#include "leddrv.h"

#define GS_ANIM_MAGIC       "G16A"
#define GS_LIVE_MAGIC       "G16F"
#define GS_BOOT_MAGIC       "G16BOOT!"
#define GS_BOOT_MAGIC_LEN   (8)
#define GS_STAT_MAGIC       "G16STAT?"
#define GS_STAT_MAGIC_LEN   (8)
#define GS_DECAY_MAGIC      "G16D"
#define GS_DECAY_REQ_LEN    (10)
#define GS_ANIM_VERSION     (1)
#define GS_BCM_PLANES       (6)                           /* 6-bit linear BCM (0..63) */
#define GS_FRAME_BYTES      (LED_COLS * LED_ROWS * 4 / 8) /* 242 bytes, 4bpp packed */
#define GS_FRAME_RECORD     (2 + GS_FRAME_BYTES)          /* 2-byte LE delay_ms + pixels */
#define GS_LIVE_PACKET_SIZE (4 + GS_FRAME_BYTES)          /* "G16F" + 242-byte 4bpp frame */
#define GS_FLASH_MAX_BYTES  (0x7C00)                      /* strictly below offlog @ 0x7C00 */
#define GS_MAX_FRAMES       ((GS_FLASH_MAX_BYTES - sizeof(gs_anim_hdr_t)) / GS_FRAME_RECORD)

#define GS_MIN_DELAY_MS     (17)                          /* ~58.8 FPS */
#define GS_MAX_DELAY_MS     (10000)

typedef struct {
	uint8_t  magic[4];      /* "G16A" */
	uint8_t  version;       /* 1 */
	uint8_t  flags;         /* 0 */
	uint16_t frame_count;   /* 1..GS_MAX_FRAMES */
	uint16_t default_delay; /* ms, used if a frame's delay is 0 */
	uint16_t reserved;      /* 0 */
	uint32_t total_bytes;   /* sizeof(gs_anim_hdr_t) + frame_count * GS_FRAME_RECORD */
} __attribute__((packed)) gs_anim_hdr_t;

extern const uint8_t gs4_gamma_lut[16];

/* Streaming RX over USB.
 * Returns:
 *   0  - not a grayscale stream (pass buffer to legacy handler)
 *   2  - grayscale chunk accepted, more expected
 *   1  - G16A animation complete and atomically committed to flash
 *   3  - one or more G16F live RAM frames queued for main-loop unpacking
 *  <0  - error (invalid header, overflow, flash write/erase error)
 */
int gs_rx_feed(const uint8_t *buf, uint16_t len);
uint8_t gs_rx_is_active(void);
uint32_t gs_rx_bytes(void);
void gs_rx_abort(void);

/* Deferred live G16F frame handling (main-loop context). */
void gs_live_process_pending(void);
void gs_live_discard_pending(void);

/* Unpack 242-byte row-major 4bpp pixels into gamma-corrected 6-bit BCM planes. */
void gs_unpack_pixels_to_planes(const uint8_t *px,
                                volatile uint16_t *p0,
                                volatile uint16_t p_hi[GS_BCM_PLANES - 1][LED_COLS]);

/* Implemented in main.c: unpacks directly into active or vsync shadow planes. */
void gs_commit_packed_frame(const uint8_t *px);

/* Implemented in main.c: schedules software jump to USB ISP bootloader. */
void gs_request_bootloader(void);
/* Implemented in main.c: sends BLE link diagnostic line over USB CDC. */
void gs_request_stat(void);
/* Implemented in main.c: triggers digital LED decay diagnostic scan over USB CDC. */
void gs_request_decay(uint8_t flags, uint8_t on_us_div10, uint32_t max_iters);

/* Playback from Data-Flash. */
int gs_anim_load(void);
uint8_t gs_anim_active(void);
void gs_anim_stop(void);
void gs_anim_restart(void);
uint16_t gs_anim_step(void);

#endif /* __GSANIM_H__ */
