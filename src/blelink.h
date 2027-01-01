#ifndef __BLELINK_H__
#define __BLELINK_H__

#include <stdint.h>

#define BLELINK_NONE      (0)
#define BLELINK_ARC       (1)
#define BLELINK_KOI       (2)
#define BLELINK_OPTICAL   (3)
#define BLELINK_WALL      (4)

#define BLELINK_MAX_PEERS      (7) /* up to 8 badges total (88x44 virtual pond) */
#define BLELINK_WALL_MAX_SLOTS (32) /* up to 32 wall positions (#1..#32) */

#define OPT_FLAG_IS_SCANNER  (1u << 0)
#define OPT_FLAG_CAL_ACTIVE  (1u << 1)
#define OPT_FLAG_VALID_POS   (1u << 2)

typedef struct {
	uint8_t  magic[2];   /* 'B', 'L' */
	uint8_t  mode;       /* BLELINK_ARC or BLELINK_KOI */
	uint8_t  seq;        /* incrementing tx counter */
	uint32_t sim_tick;   /* shared animation frame counter (LE) */
	uint8_t  flags;      /* bit 0: surge trigger, bit 1: ripple active, bit 2: KOI moved UP */
	uint8_t  param0;     /* ARC: surge_seq | KOI: ripple_x (0..43) */
	uint8_t  param1;     /* ARC: edge_hint | KOI: ripple_y (0..87) */
	uint8_t  ripple_seq; /* KOI: ripple event sequence */
	uint8_t  slot_hint;  /* KOI: claimed slot (0..7, or 0xFF = default/unclaimed) */
	uint16_t slot_ver;   /* KOI: Lamport version for distributed slot negotiation */
} __attribute__((packed)) ble_link_pkt_t;

typedef struct {
	uint8_t  magic[2];   /* 'B', 'L' */
	uint8_t  mode;       /* BLELINK_OPTICAL */
	uint8_t  seq;        /* incrementing tx counter */
	uint8_t  flags;      /* OPT_FLAG_* */
	uint8_t  cal_seq;    /* scanner: completed cal seq | display: requested cal seq */
	uint16_t role_ver;   /* Lamport version for scanner role handoff */
	uint8_t  pos_q2;     /* centroid in quarter-pixels (0..172 -> x=pos_q2/4, 0xFF=none) */
	uint8_t  peak_lvl;   /* peak intensity 0..255 */
	uint8_t  zones[11];  /* 22 zones packed 4-bit (0..15): lo nibble=2*i, hi nibble=2*i+1 */
} __attribute__((packed)) ble_opt_pkt_t;

void ble_link_init(void);
void ble_link_start(uint8_t mode);
void ble_link_wall_enter_slot(uint8_t slot, uint8_t blank_leds);
void ble_link_stop(void);
uint8_t ble_link_active(void);

/* Callback wired to ble_link_radio_init() (also called directly by simulator). */
void ble_link_on_rx(const uint8_t addr[6], int8_t rssi,
                    const uint8_t *payload, uint8_t len);
void ble_link_wall_on_rx(int8_t rssi, const uint8_t *payload, uint8_t len);

/* Inspection helpers (used by simulator tests). */
uint8_t ble_link_unit_count(void);
uint8_t ble_link_my_slot(void);
uint8_t ble_link_wall_slot(void);
uint32_t ble_link_wall_frames(void);
int8_t  ble_link_rssi_dbm(void);
void    ble_link_arc_range(int8_t *rmin, int8_t *rmax, uint8_t *prox);
uint8_t ble_link_id_overlay_active(void);
uint8_t ble_link_opt_is_scanner(void);

#endif /* __BLELINK_H__ */
