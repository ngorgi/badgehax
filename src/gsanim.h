#ifndef __GSANIM_H__
#define __GSANIM_H__

#include <stdint.h>

#include "leddrv.h"

#define GS_ANIM_MAGIC       "G16A"
#define GS_LIVE_MAGIC       "G16F"
#define GS64_ANIM_MAGIC     "G64A"
#define GS64_LIVE_MAGIC     "G64F"
#define GS_BOOT_MAGIC       "G16BOOT!"
#define GS_BOOT_MAGIC_LEN   (8)
#define GS_STAT_MAGIC       "G16STAT?"
#define GS_STAT_MAGIC_LEN   (8)
#define GS_DECAY_MAGIC      "G16D"
#define GS_DECAY_REQ_LEN    (10)
#define GS_WALL_CTRL_MAGIC  "GWAL"
#define GS_WALL_CTRL_LEN    (8)
#define GS_ANIM_VERSION     (1)
#define GS_FRAME_BYTES      (LED_COLS * LED_ROWS * 4 / 8) /* 242 bytes, 4bpp packed */
#define GS_FRAME_RECORD     (2 + GS_FRAME_BYTES)          /* 2-byte LE delay_ms + pixels */
#define GS_LIVE_PACKET_SIZE (4 + GS_FRAME_BYTES)          /* "G16F" + 242-byte 4bpp frame */
#define GS64_FRAME_BYTES      (LED_COLS * LED_ROWS * 6 / 8) /* 363 bytes, 6bpp packed */
#define GS64_FRAME_RECORD     (2 + GS64_FRAME_BYTES)        /* 2-byte LE delay_ms + pixels */
#define GS64_LIVE_PACKET_SIZE (4 + GS64_FRAME_BYTES)        /* "G64F" + 363-byte 6bpp frame */
#define GS64_WALL_MAGIC       "G64W"
#define GS16_WALL_MAGIC       "G16W"
#define GS04_WALL_MAGIC       "G04W"
#define GSH4_WALL_MAGIC       "GH4W"
#define GS01_WALL_MAGIC       "G01W"
#define GS_WALL_CMD_MAGIC     "GWC!"
#define GS_WALL_CMD_LEN       (10)
#define GS_WALL_ASSIGN_MAGIC  "GWA!"
#define GS_WALL_ASSIGN_LEN    (13)
#define GS64_WALL_HDR_BYTES   (7)                           /* magic(4) + slot + seq + flags */
#define GS64_WALL_PACKET_SIZE (GS64_WALL_HDR_BYTES + GS64_FRAME_BYTES) /* 370 bytes */
#define GS16_WALL_PACKET_SIZE (GS64_WALL_HDR_BYTES + GS_FRAME_BYTES)   /* 249 bytes */
#define GS04_WALL_PACKET_SIZE (7 + 242)                     /* 249 B: magic(4)+seq+s0+s1+2*121 */
#define GSH4_WALL_PACKET_SIZE (7 + 242)                     /* 249 B: magic(4)+seq+s0+s1+2*121 */
#define GS01_WALL_PACKET_SIZE (9 + 242)                     /* 251 B: magic(4)+seq+s0..s3+242 */
#define GS64_WALL_FLAG_COMMIT (1u << 0)
#define GS_WALL_FMT_6BPP      (0)
#define GS_WALL_FMT_4BPP      (1)
#define GS_WALL_FMT_2BPP      (2)
#define GS_WALL_FMT_H4BPP     (3)
#define GS_WALL_FMT_1BPP      (4)
#define GS_FLASH_MAX_BYTES  (0x7C00)                      /* strictly below offlog @ 0x7C00 */
#define GS_MAX_FRAMES       ((GS_FLASH_MAX_BYTES - sizeof(gs_anim_hdr_t)) / GS_FRAME_RECORD)
#define GS64_MAX_FRAMES     ((GS_FLASH_MAX_BYTES - sizeof(gs_anim_hdr_t)) / GS64_FRAME_RECORD)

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

/* Map 4-bit brightness (0..15) evenly onto perceptual 64-level scale (0..63) */
static inline uint8_t gs4_to_64(uint8_t v4)
{
	return (uint8_t)(((uint16_t)(v4 & 0x0Fu) * 63u + 7u) / 15u);
}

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

/* Implemented in main.c: unpacks into active or vsync back buffer. */
void gs_commit_packed_frame(const uint8_t *px);   /* 242-byte 4bpp */
void gs_commit_packed64_frame(const uint8_t *px); /* 363-byte 6bpp */
void gs_commit_packed2_frame(const uint8_t *px121);     /* 121-byte 2bpp (4 levels) */
void gs_commit_packed_half4_frame(const uint8_t *px121);/* 121-byte 22x11 4bpp (horiz 2x) */
void gs_commit_packed1_frame(const uint8_t *px61);      /* 61-byte 1bpp (484 bits) */
void gs_commit_fiducial_frame(uint8_t cmd, uint8_t arg, uint8_t slot);
void gs_commit_levels64(const uint8_t *levels);   /* 484-byte raw 0..63 */
void gs_wall_packet_received(uint8_t slot, uint8_t seq, uint8_t flags, uint8_t is64, const uint8_t *px);
void gs_wall_packed_received(uint8_t fmt, uint8_t seq, const uint8_t slots[4], const uint8_t *px);

/* Implemented in main.c: schedules software jump to USB ISP bootloader. */
void gs_request_bootloader(void);
/* Implemented in main.c: sends BLE link diagnostic line over USB CDC. */
void gs_request_stat(void);
/* Implemented in main.c: triggers digital LED decay diagnostic scan over USB CDC. */
void gs_request_decay(uint8_t flags, uint8_t on_us_div10, uint32_t max_iters);
/* Implemented in main.c: switches into/out of WALL mode and configures RF parameters. */
void gs_request_wall_ctrl(uint8_t slot, uint8_t phy, uint8_t channel, uint8_t flags);
/* Implemented in main.c: broadcasts RF fiducial/control command (GWC!). */
void gs_request_wall_cmd(uint8_t seq, uint8_t cmd, uint8_t arg,
                         uint8_t next_ch, uint8_t next_phy, uint8_t repeat);
/* Implemented in main.c: sends ALOHA JOIN_ASSIGN (GWA!) for a discovered badge MAC. */
void gs_request_wall_assign(uint8_t seq, uint8_t epoch, uint8_t slot, const uint8_t mac[6]);
/* Implemented in main.c: blanks all display buffers and stops grayscale refresh. */
void gs_blank_display(void);

/* Playback from Data-Flash. */
int gs_anim_load(void);
uint8_t gs_anim_active(void);
void gs_anim_stop(void);
void gs_anim_restart(void);
uint16_t gs_anim_step(void);

#endif /* __GSANIM_H__ */
