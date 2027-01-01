#include <stdint.h>
#include <string.h>

#include "CH58x_common.h"
#include "CH58xBLE_LIB.h"

#include "blelink.h"
#include "ble/setup.h"
#include "button.h"
#include "decaydiag.h"
#include "font.h"
#include "font3x5.h"
#include "gsanim.h"
#include "leddrv.h"

#define EVT_FRAME_TICK   (1 << 0)
#define EVT_BEACON_TICK  (1 << 1)
#define EVT_OPT_SCAN     (1 << 2)
#define EVT_WALL_COMMIT  (1 << 3)
#define EVT_WALL_JOIN_TX (1 << 4)

#define FRAME_PERIOD_MS  (33)   /* ~30 FPS */
#define BEACON_PERIOD_MS (100)  /* refresh ADV payload every 100 ms */
#define PEER_TIMEOUT_MS  (2500) /* drop unseen peers after 2.5 s */
#define MS_TO_TMOS(ms)   ((uint32_t)(ms) * 1000u / 625u)

#define MAX_RIPPLES      (3)
#define SLOT_ID_FRAMES   (91)   /* ~3.0 s numerical ID overlay on join / slot change */
#define FLAG_SLOT_UP     (1u << 2) /* KOI beacon: 1 = moved UP, 0 = moved DOWN */

#define BEZEL_GAP_PX     (3)                       /* 1.5 px bezel per badge edge */
#define SLOT_STRIDE_Y    (LED_ROWS + BEZEL_GAP_PX) /* 14 rows per stacked badge */
#define ARC_STRIDE_X     (LED_COLS + BEZEL_GAP_PX) /* 47 cols between side-by-side badges */

/* From main.c */
extern volatile uint8_t fb_grayscale;

/* 64-entry sine LUT in Flash (.rodata): range -127..127 (0 bytes RAM) */
static const int8_t sin64[64] = {
	   0,   12,   25,   37,   49,   60,   71,   81,
	  90,   98,  106,  112,  117,  122,  125,  126,
	 127,  126,  125,  122,  117,  112,  106,   98,
	  90,   81,   71,   60,   49,   37,   25,   12,
	   0,  -12,  -25,  -37,  -49,  -60,  -71,  -81,
	 -90,  -98, -106, -112, -117, -122, -125, -126,
	-127, -126, -125, -122, -117, -112, -106,  -98,
	 -90,  -81,  -71,  -60,  -49,  -37,  -25,  -12,
};

static inline int8_t isin64(int idx)
{
	return sin64[idx & 63];
}

static inline int8_t icos64(int idx)
{
	return sin64[(idx + 16) & 63];
}

/* Linearly interpolated sine: 1024 steps/cycle, returns -2032..2032 (~+-127<<4) */
static int isin1024(int ang)
{
	unsigned int u = (unsigned int)ang;
	int idx = (int)((u >> 4) & 63u);
	int frac = (int)(u & 15u);
	int a = sin64[idx];
	int b = sin64[(idx + 1) & 63];
	return (a << 4) + (b - a) * frac;
}

static uint16_t isqrt_u32(uint32_t x)
{
	uint32_t r = 0;
	uint32_t bit = 1u << 14;
	while (bit > x)
		bit >>= 2;
	while (bit != 0) {
		if (x >= r + bit) {
			x -= r + bit;
			r = (r >> 1) + bit;
		} else {
			r >>= 1;
		}
		bit >>= 2;
	}
	return (uint16_t)r;
}

static uint32_t hash32(uint32_t x)
{
	x ^= x >> 16;
	x *= 0x7feb352du;
	x ^= x >> 15;
	x *= 0x846ca68bu;
	x ^= x >> 16;
	return x;
}

typedef struct {
	uint8_t  addr[6];
	uint8_t  active;
	uint8_t  last_surge_seq;
	uint8_t  last_ripple_seq;
	uint8_t  want_slot;    /* KOI: peer's claimed slot (0..7, or 0xFF) */
	uint8_t  moved_up;     /* KOI: peer's last move direction (1=UP, 0=DOWN) */
	uint16_t slot_ver;     /* KOI: Lamport version for slot negotiation */
	int16_t  rssi_q4;      /* EMA-smoothed RSSI * 16 */
	uint32_t last_seen_ms;
} ble_peer_t;

typedef struct {
	uint8_t  active;
	uint8_t  x;
	uint8_t  y;
	uint8_t  age;
} ripple_t;

static tmosTaskID link_taskid = INVALID_TASK_ID;
static uint8_t  my_mac[6];
static uint8_t  active_mode;
static uint8_t  tx_seq;
static uint32_t sim_tick;
static uint32_t sim_ms;

static ble_peer_t peers[BLELINK_MAX_PEERS];
static uint8_t  leader_mac[6];
static uint8_t  total_units = 1;
static uint8_t  base_slot = 0;
static uint8_t  my_slot = 0;
static uint8_t  my_want_slot = 0xFF;
static uint8_t  my_moved_up = 0;
static uint16_t my_slot_ver = 0;
static uint8_t  last_total_units = 1;
static uint8_t  slot_hud_timer = 0;

/* ARC autoranging constants (Q4 dBm = dBm * 16), calibrated on 2440 MHz RF_PHY */
#define ARC_INIT_MIN_Q4   (-87 * 16)
#define ARC_INIT_MAX_Q4   (-71 * 16)
#define ARC_MIN_SPAN_Q4   (12 * 16)  /* 12 dB minimum span for 1 dB-stable RF_PHY */
#define ARC_ABS_MIN_Q4    (-100 * 16)
#define ARC_ABS_MAX_Q4    (-30 * 16)
#define ARC_MAX_FLOOR_Q4  (-73 * 16) /* max never relaxes below -73 dBm */

/* ARC state */
static uint8_t  arc_flip = 0;
static uint8_t  surge_seq = 0;
static uint8_t  surge_timer = 0;
static uint8_t  arc_prox = 0;      /* 0..255 proximity from strongest peer RSSI */
static int8_t   strongest_rssi = -127;
static int16_t  arc_rssi_min_q4 = ARC_INIT_MIN_Q4;
static int16_t  arc_rssi_max_q4 = ARC_INIT_MAX_Q4;
static uint8_t  arc_relax_div = 0;

/* KOI state */
static uint8_t  ripple_seq = 0;
static uint8_t  last_rx_ripple_x = 22;
static uint8_t  last_rx_ripple_y = 5;
static ripple_t ripples[MAX_RIPPLES];

/* OPTICAL constants & state (reuses link_taskid & RF_PHY) */
#define OPT_DCOLS        (LED_COLS / 2)
#define OPT_MAX_ITERS    (400000u)
#define OPT_GRACE_FRAMES (18) /* ~600 ms pull-away window after KEY1/KEY2 */
#define OPT_HUD_FRAMES   (28) /* ~0.9 s role/cal HUD */

#define OPT_CAL_NONE     (0)
#define OPT_CAL_GRACE    (1)
#define OPT_CAL_SWEEPING (2)
#define OPT_CAL_READY    (3)

static uint8_t  opt_is_scanner = 0;
static uint8_t  opt_hw_scanning = 0;
static uint8_t  opt_cal_state = OPT_CAL_NONE;
static uint8_t  opt_scan_col = 0;
static uint8_t  opt_grace_ticks = 0;
static uint8_t  opt_grace_is_cal = 0;
static uint16_t opt_role_ver = 0;
static uint16_t opt_max_role_ver = 0;
static uint8_t  opt_cal_seq = 0;
static uint8_t  opt_req_cal_seq = 0;
static uint8_t  opt_remote_cal_seen = 0;
static uint8_t  opt_peer_seen = 0;
static uint8_t  opt_hud_timer = 0;
static uint8_t  opt_hud_kind = 0; /* 1 = "DISP", 2 = "CAL" */
static uint8_t  opt_rx_flags = 0;
static uint8_t  opt_rx_pos_q2 = 0xFF;
static uint8_t  opt_rx_peak = 0;
static uint8_t  opt_tx_pos_q2 = 0xFF;
static uint8_t  opt_tx_peak = 0;
static int16_t  opt_cursor_x_q4 = 0;
static uint8_t  opt_cursor_vis = 0;
static uint32_t opt_scanner_last_ms = 0;

static volatile uint8_t opt_demote_pending = 0;
static volatile uint8_t opt_remote_cal_pending = 0;

static uint32_t opt_base[OPT_DCOLS];
static uint32_t opt_raw[OPT_DCOLS];
static uint8_t  opt_tx_zones[OPT_DCOLS];
static uint8_t  opt_rx_zones[OPT_DCOLS];
static uint16_t opt_disp_q4[OPT_DCOLS];

/* RF Video Wall receiver state */
#define WALL_HDR_BYTES   (5)
#define WALL_HALF0_BYTES (182)
#define WALL_HALF1_BYTES (181)
#define WALL_4BPP_BYTES  (242)
#define WALL_HALF0_LEN   (WALL_HDR_BYTES + WALL_HALF0_BYTES) /* 187 B */
#define WALL_HALF1_LEN   (WALL_HDR_BYTES + WALL_HALF1_BYTES) /* 186 B */
#define WALL_4BPP_LEN    (WALL_HDR_BYTES + WALL_4BPP_BYTES)  /* 247 B */
#define WALL_HUD_FRAMES  (60) /* ~2.0 s slot badge overlay */
#define WALL_TIMEOUT_MS  (2000u)

static uint8_t  wall_slot = 1; /* default #2 (slot 0 is USB TX badge #1) */
static uint8_t  wall_rx_buf[GS64_FRAME_BYTES];
static uint8_t  wall_rx_seq = 0;
static uint8_t  wall_rx_mask = 0;
static uint8_t  wall_rx_fmt = 0; /* 0=6bpp, 1=4bpp, 2=2bpp, 3=h4bpp, 4=1bpp */
static volatile uint8_t wall_commit_now = 0;
static uint8_t  wall_has_signal = 0;
static uint32_t wall_last_rx_ms = 0;
static uint8_t  wall_hud_timer = 0;
static uint8_t  wall_blank_leds = 0;
static uint32_t wall_rx_frames = 0;
static volatile uint8_t wall_fiducial_cmd = 0;
static volatile uint8_t wall_fiducial_arg = 0;
static volatile uint8_t wall_ota_pending = 0;
static volatile uint8_t wall_ota_ch = 0xFF;
static volatile uint8_t wall_ota_phy = 0xFF;
static volatile uint8_t wall_joined_epoch = 0;
static volatile uint8_t wall_join_req_epoch = 0;
static volatile uint8_t wall_join_hud_pending = 0;

static void set_max(uint8_t buf[LED_ROWS][LED_COLS], int x, int y, int v)
{
	if (x < 0 || x >= LED_COLS || y < 0 || y >= LED_ROWS || v <= 0)
		return;
	if (v > 63)
		v = 63;
	if (v > buf[y][x])
		buf[y][x] = (uint8_t)v;
}

static void add_clamped(uint8_t buf[LED_ROWS][LED_COLS], int x, int y, int v)
{
	if (x < 0 || x >= LED_COLS || y < 0 || y >= LED_ROWS || v <= 0)
		return;
	int nv = (int)buf[y][x] + v;
	buf[y][x] = (uint8_t)(nv > 63 ? 63 : nv);
}

static void splat_soft(uint8_t buf[LED_ROWS][LED_COLS], int x_q4, int y_q4,
                       int radius_q4, int peak, int is_add)
{
	int x0 = (x_q4 - radius_q4) >> 4;
	int x1 = ((x_q4 + radius_q4) >> 4) + 1;
	int y0 = (y_q4 - radius_q4) >> 4;
	int y1 = ((y_q4 + radius_q4) >> 4) + 1;
	int r2 = radius_q4 * radius_q4;
	if (r2 <= 0)
		return;

	if (x0 < 0) x0 = 0;
	if (x1 >= LED_COLS) x1 = LED_COLS - 1;
	if (y0 < 0) y0 = 0;
	if (y1 >= LED_ROWS) y1 = LED_ROWS - 1;

	for (int y = y0; y <= y1; y++) {
		int dy = (y << 4) - y_q4;
		int dy2 = dy * dy;
		for (int x = x0; x <= x1; x++) {
			int dx = (x << 4) - x_q4;
			int d2 = dx * dx + dy2;
			if (d2 >= r2)
				continue;
			int w = r2 - d2;
			/* Quadratic falloff (smooth glowing core) */
			int v = (peak * w) / r2;
			if (is_add)
				add_clamped(buf, x, y, v);
			else
				set_max(buf, x, y, v);
		}
	}
}

static int mac_cmp(const uint8_t a[6], const uint8_t b[6])
{
	for (int i = 0; i < 6; i++) {
		if (a[i] != b[i])
			return (int)a[i] - (int)b[i];
	}
	return 0;
}

static uint8_t current_slot(void)
{
	if (total_units == 0)
		return 0;
	uint8_t s = (active_mode == BLELINK_KOI) ? my_slot : base_slot;
	return s < total_units ? s : (uint8_t)(total_units - 1);
}

typedef struct {
	uint8_t  mac[6];
	uint8_t  want_slot;
	uint8_t  moved_up;
	uint8_t  is_self;
	uint16_t slot_ver;
} koi_slot_node_t;

static void resolve_koi_slots(void)
{
	if (total_units <= 1) {
		my_slot = 0;
		my_want_slot = 0xFF;
		my_moved_up = 0;
		my_slot_ver = 0;
		return;
	}

	koi_slot_node_t nodes[BLELINK_MAX_PEERS + 1];
	uint8_t n = 0;

	memcpy(nodes[n].mac, my_mac, 6);
	nodes[n].want_slot = my_want_slot;
	nodes[n].moved_up = my_moved_up;
	nodes[n].is_self = 1;
	nodes[n].slot_ver = my_slot_ver;
	n++;

	for (int i = 0; i < BLELINK_MAX_PEERS && n < BLELINK_MAX_PEERS + 1; i++) {
		if (!peers[i].active)
			continue;
		memcpy(nodes[n].mac, peers[i].addr, 6);
		nodes[n].want_slot = peers[i].want_slot;
		nodes[n].moved_up = peers[i].moved_up;
		nodes[n].is_self = 0;
		nodes[n].slot_ver = peers[i].slot_ver;
		n++;
	}

	/* Insertion sort by priority: higher slot_ver first, then lower MAC */
	for (int i = 1; i < (int)n; i++) {
		koi_slot_node_t key = nodes[i];
		int j = i - 1;
		while (j >= 0) {
			int higher = 0;
			if (key.slot_ver > nodes[j].slot_ver)
				higher = 1;
			else if (key.slot_ver == nodes[j].slot_ver && mac_cmp(key.mac, nodes[j].mac) < 0)
				higher = 1;
			if (!higher)
				break;
			nodes[j + 1] = nodes[j];
			j--;
		}
		nodes[j + 1] = key;
	}

	uint8_t taken[BLELINK_MAX_PEERS + 1];
	uint8_t taken_dir[BLELINK_MAX_PEERS + 1];
	uint8_t assigned[BLELINK_MAX_PEERS + 1];
	memset(taken, 0, sizeof(taken));
	memset(taken_dir, 0, sizeof(taken_dir));
	memset(assigned, 0xFF, sizeof(assigned));

	/* Pass 1: honor nodes with claimed slot versions in priority order */
	for (int i = 0; i < (int)n; i++) {
		if (nodes[i].slot_ver == 0)
			continue;
		uint8_t s = nodes[i].want_slot < n ? nodes[i].want_slot : (uint8_t)(n - 1);
		if (!taken[s]) {
			taken[s] = 1;
			taken_dir[s] = nodes[i].moved_up;
			assigned[i] = s;
		} else {
			/* Displace along winner's move direction (UP pushes DOWN/+1, DOWN pushes UP/-1) */
			int step = taken_dir[s] ? 1 : -1;
			for (int off = 1; off < (int)n; off++) {
				uint8_t cand = (uint8_t)(((int)s + step * off + (int)n * 2) % (int)n);
				if (!taken[cand]) {
					taken[cand] = 1;
					taken_dir[cand] = taken_dir[s];
					assigned[i] = cand;
					break;
				}
			}
		}
	}

	/* Pass 2: assign unclaimed nodes (slot_ver == 0) lowest free slots in MAC order */
	for (int i = 0; i < (int)n; i++) {
		if (assigned[i] != 0xFF)
			continue;
		for (uint8_t s = 0; s < n; s++) {
			if (!taken[s]) {
				taken[s] = 1;
				assigned[i] = s;
				break;
			}
		}
	}

	uint8_t new_slot = my_slot;
	for (int i = 0; i < (int)n; i++) {
		if (nodes[i].is_self) {
			new_slot = assigned[i];
			break;
		}
	}

	if (new_slot != my_slot) {
		my_slot = new_slot;
		slot_hud_timer = SLOT_ID_FRAMES;
	}
	/* Quietly align advertised slot_hint to converged slot without bumping slot_ver */
	if (my_slot_ver > 0 && my_want_slot != my_slot)
		my_want_slot = my_slot;
}

static void spawn_ripple(uint8_t x, uint8_t y)
{
	for (int i = 0; i < MAX_RIPPLES; i++) {
		if (!ripples[i].active) {
			ripples[i].active = 1;
			ripples[i].x = x;
			ripples[i].y = y;
			ripples[i].age = 0;
			return;
		}
	}
	/* Overwrite oldest ripple */
	int oldest = 0;
	for (int i = 1; i < MAX_RIPPLES; i++) {
		if (ripples[i].age > ripples[oldest].age)
			oldest = i;
	}
	ripples[oldest].active = 1;
	ripples[oldest].x = x;
	ripples[oldest].y = y;
	ripples[oldest].age = 0;
}

static void recompute_topology(uint8_t do_relax)
{
	uint8_t count = 1;
	uint8_t rank = 0;
	int16_t best_rssi_q4 = -127 * 16;

	memcpy(leader_mac, my_mac, 6);

	for (int i = 0; i < BLELINK_MAX_PEERS; i++) {
		if (!peers[i].active)
			continue;
		if ((int32_t)(sim_ms - peers[i].last_seen_ms) > PEER_TIMEOUT_MS) {
			peers[i].active = 0;
			continue;
		}
		count++;
		if (mac_cmp(peers[i].addr, my_mac) < 0)
			rank++;
		if (mac_cmp(peers[i].addr, leader_mac) < 0)
			memcpy(leader_mac, peers[i].addr, 6);
		if (peers[i].rssi_q4 > best_rssi_q4)
			best_rssi_q4 = peers[i].rssi_q4;
	}

	total_units = count;
	base_slot = rank;
	if (active_mode == BLELINK_KOI)
		resolve_koi_slots();

	if (total_units != last_total_units) {
		last_total_units = total_units;
	}

	if (count > 1) {
		int16_t r_q4 = best_rssi_q4;
		if (r_q4 < ARC_ABS_MIN_Q4) r_q4 = ARC_ABS_MIN_Q4;
		if (r_q4 > ARC_ABS_MAX_Q4) r_q4 = ARC_ABS_MAX_Q4;
		strongest_rssi = (int8_t)(r_q4 >> 4);

		/* Instant downward expansion; gentle upward slew ignores brief placement spikes */
		if (r_q4 < arc_rssi_min_q4)
			arc_rssi_min_q4 = r_q4;
		if (r_q4 > arc_rssi_max_q4)
			arc_rssi_max_q4 = (int16_t)(arc_rssi_max_q4 + ((r_q4 - arc_rssi_max_q4 + 3) >> 2));

		/* Gentle inward relaxation (~0.95 dB/s at 30 FPS) down to 12 dB min span */
		if (do_relax && ++arc_relax_div >= 2) {
			arc_relax_div = 0;
			if (arc_rssi_max_q4 > r_q4 && arc_rssi_max_q4 > ARC_MAX_FLOOR_Q4) {
				arc_rssi_max_q4--;
				if ((int)arc_rssi_max_q4 - (int)arc_rssi_min_q4 < ARC_MIN_SPAN_Q4
				    && arc_rssi_min_q4 > ARC_ABS_MIN_Q4)
					arc_rssi_min_q4--;
			}
			if ((int)arc_rssi_max_q4 - (int)arc_rssi_min_q4 > ARC_MIN_SPAN_Q4
			    && arc_rssi_min_q4 < r_q4)
				arc_rssi_min_q4++;
		}

		/* Map Q4 RSSI across [min..max-1.5dB] -> 0..255 for steady 100% at edge-to-edge */
		int span = (int)arc_rssi_max_q4 - (int)arc_rssi_min_q4;
		int eff_span = span - 24;
		if (eff_span < 16)
			eff_span = 16;
		int target = ((int)r_q4 - (int)arc_rssi_min_q4) * 255 / eff_span;
		if (target < 0) target = 0;
		if (target > 255) target = 255;
		arc_prox = (uint8_t)(((uint16_t)arc_prox * 3u + (uint16_t)target) >> 2);
	} else {
		strongest_rssi = -127;
		arc_prox = (uint8_t)(((uint16_t)arc_prox * 3u) >> 2);
	}
}

static void build_beacon(ble_link_pkt_t *pkt)
{
	memset(pkt, 0, sizeof(*pkt));
	pkt->magic[0] = 'B';
	pkt->magic[1] = 'L';
	pkt->mode = active_mode;
	pkt->seq = ++tx_seq;
	pkt->sim_tick = sim_tick;
	if (active_mode == BLELINK_ARC) {
		pkt->slot_hint = current_slot();
		pkt->flags = surge_timer > 0 ? 1u : 0u;
		pkt->param0 = surge_seq;
		pkt->param1 = arc_flip;
	} else if (active_mode == BLELINK_KOI) {
		pkt->slot_hint = my_want_slot;
		pkt->slot_ver = my_slot_ver;
		pkt->flags = (uint8_t)((ripple_seq ? 2u : 0u) | (my_moved_up ? FLAG_SLOT_UP : 0u));
		pkt->param0 = last_rx_ripple_x;
		pkt->param1 = last_rx_ripple_y;
		pkt->ripple_seq = ripple_seq;
	}
}

/* ------------------------------------------------------------------------- */
/* Effect 1: Plasma / Magnetic Arc (RSSI-driven)                             */
/* ------------------------------------------------------------------------- */
static __attribute__((noinline)) void render_arc(uint8_t buf[LED_ROWS][LED_COLS])
{
	memset(buf, 0, LED_ROWS * LED_COLS);

	int prox = arc_prox;
	if (surge_timer > 0) {
		int boost = (int)surge_timer * 14;
		prox = prox + boost;
		if (prox > 255) prox = 255;
	}

	/* Lower-MAC badge is on the left (facing right, x=43); higher-MAC on the right (x=47). */
	int face_right = (base_slot == 0) ^ (arc_flip != 0);
	int edge_x = face_right ? (LED_COLS - 1) : 0;
	int dir = face_right ? -1 : 1; /* inward direction */
	int win_x0_q4 = face_right ? 0 : (ARC_STRIDE_X << 4);
	int total_w_q4 = (LED_COLS + ARC_STRIDE_X) << 4; /* 0..43, bezel 44..46, 47..90 */

	/* Shared vertical bridge anchor drifting smoothly across y = 2..8 */
	int bridge_y_q4 = (5 << 4) + (isin1024((int)sim_tick * 7) * 48) / 2032;

	/* Plasma pulses travelling across the unified 2-badge horizontal span (incl. 3-px bezel) */
	for (int e = 0; e < 7; e++) {
		int speed = (e & 1) ? 14 : 22;
		int ex_world_q4 = (int)((sim_tick * (uint32_t)speed + (uint32_t)e * 211u) % (uint32_t)total_w_q4);
		if (e & 2)
			ex_world_q4 = (total_w_q4 - 1) - ex_world_q4;
		int ex_local_q4 = ex_world_q4 - win_x0_q4;
		if (ex_local_q4 < -32 || ex_local_q4 > ((LED_COLS + 2) << 4))
			continue;
		int ey_q4 = bridge_y_q4 + (isin64((int)(sim_tick / 2u) + e * 11 + (ex_world_q4 >> 6)) * 28) / 127;
		int b = 8 + (prox * 42) / 255;
		splat_soft(buf, ex_local_q4, ey_q4, 22, b, 1);
	}

	/* Facing-edge magnetic corona blooming inward from the bezel bridge anchor */
	int corona_len = 3 + (prox * 26) / 255;
	int corona_peak = 4 + (prox * 58) / 255;
	for (int d = 0; d < corona_len && d < LED_COLS; d++) {
		int x = edge_x + dir * d;
		int gap_d = d + 2; /* distance from bezel center (45) */
		int falloff = (corona_len - d) * (corona_len - d);
		int denom = corona_len * corona_len;
		int base_v = (corona_peak * falloff) / denom;
		for (int y = 0; y < LED_ROWS; y++) {
			int dy_q4 = (y << 4) - bridge_y_q4;
			int dy_px = dy_q4 >> 4;
			int y_att = 100 - dy_px * dy_px * 3;
			if (y_att < 25) y_att = 25;
			int shimmer = 100 + (isin64((int)sim_tick + y * 5 + gap_d * 4) >> 3);
			int v = (base_v * y_att * shimmer) / 10000;
			add_clamped(buf, x, y, v);
		}
	}

	/* 3 curved magnetic field tendrils pinching into the shared bezel bridge point */
	int tendril_reach = 4 + (prox * 38) / 255;
	for (int t = 0; t < 3; t++) {
		int base_y_q4 = (2 + t * 3) << 4;
		int amp = (t == 1) ? 10 : 18;
		for (int s = 0; s <= tendril_reach && s < LED_COLS; s++) {
			int x = edge_x + dir * s;
			int gap_d = s + 2;
			int frac = (s << 8) / (tendril_reach ? tendril_reach : 1);
			int sway = (isin64((int)(sim_tick * 2u) + gap_d * 3 + t * 21) * amp) >> 7;
			/* Pinch to bridge_y_q4 right at the 3-px bezel gap; fan out inward */
			int pull_y = bridge_y_q4 + ((base_y_q4 - bridge_y_q4) * frac) / 256;
			int y_q4 = pull_y + (sway * (64 + frac)) / 320;
			int fade = ((256 - frac) * (8 + (prox * 54) / 255)) >> 8;
			splat_soft(buf, x << 4, y_q4, 18, fade, 0);
		}
	}

	/* Hot-spot discharge glowing directly on the facing edge at bridge_y */
	if (prox > 20)
		splat_soft(buf, edge_x << 4, bridge_y_q4, 24, 8 + (prox * 55) / 255, 1);

	/* Crackling lightning arcs synchronized at bridge_y across the 3-px bezel gap */
	int arc_chance = prox > 70 ? ((prox - 70) * 255) / 185 : 0;
	if (surge_timer > 0)
		arc_chance = 255;
	if (arc_chance > 0) {
		uint32_t seed = hash32((sim_tick / 2u) * 2654435761u);
		int num_bolts = (arc_chance > 110) ? 2 : 1;
		int anchor_y = (bridge_y_q4 + 8) >> 4;
		if (anchor_y < 1) anchor_y = 1;
		if (anchor_y > LED_ROWS - 2) anchor_y = LED_ROWS - 2;
		for (int b = 0; b < num_bolts; b++) {
			uint32_t bs = hash32(seed + (uint32_t)b * 7919u);
			if ((bs & 255u) > (uint32_t)(arc_chance + 70))
				continue;
			int reach = 14 + (arc_chance * 29) / 255;
			if (reach > LED_COLS - 1) reach = LED_COLS - 1;
			int cur_y = anchor_y;
			for (int d = 0; d <= reach; d++) {
				int x = edge_x + dir * d;
				int core = 63 - (d * 24) / (reach + 1);
				int halo = core / 2;
				set_max(buf, x, cur_y, core);
				set_max(buf, x, cur_y - 1, halo);
				set_max(buf, x, cur_y + 1, halo);
				if (d > 0 && (d & 1) == 0) {
					uint32_t step = hash32(bs + (uint32_t)(d + 2) * 131u);
					int dy = (int)(step % 3u) - 1;
					cur_y += dy;
					if (cur_y < 1) cur_y = 1;
					if (cur_y > LED_ROWS - 2) cur_y = LED_ROWS - 2;
				}
			}
			/* Soft impact glow at tip */
			int tip_x = edge_x + dir * reach;
			splat_soft(buf, tip_x << 4, cur_y << 4, 28, 42, 1);
		}
	}

	/* Tiny status pulse in far corner when no peer is in range */
	if (total_units == 1) {
		int far_x = face_right ? 1 : (LED_COLS - 2);
		int p = 12 + ((isin64((int)sim_tick) + 127) * 26) / 254;
		set_max(buf, far_x, 1, p);
	}
}

/* ------------------------------------------------------------------------- */
/* Effect 2: Bounded-Tank Multi-Badge Koi Pond (3-px bezel gap between units) */
/* ------------------------------------------------------------------------- */
typedef struct {
	int8_t   vx;        /* horizontal angular speed (steps/tick of 1024) */
	int8_t   vy;        /* vertical angular speed (steps/tick of 1024) */
	int16_t  px;        /* horizontal phase */
	int16_t  py;        /* vertical phase */
	int16_t  px2;       /* second-harmonic phase for organic figure-8 turns */
	uint8_t  phase;     /* body swish phase */
	uint8_t  calico;    /* pattern bitmask */
} koi_cfg_t;

static const koi_cfg_t koi_defs[4] = {
	{  5,  11,   0,   0, 128,  0, 0x2A },
	{ -6,  13, 340, 420, 512, 23, 0x4C },
	{  4,  -9, 700, 780, 256, 41, 0x16 },
	{ -5, -12, 180, 220, 768, 55, 0x34 },
};

/* Deterministic bounded-tank trajectory (Q4 pixels) with prominent vertical weaving */
static void koi_pos_q4(int k, int tick, int tank_h_q4, int *ox, int *oy)
{
	const koi_cfg_t *kc = &koi_defs[k];
	int x_mid_q4 = 344; /* 21.5 px */
	int x_amp_q4 = 272; /* +-17.0 px -> stays strictly in [4.5..38.5] */

	int margin_y = (tank_h_q4 <= (LED_ROWS << 4)) ? 32 : 40;
	int y_min_q4 = margin_y;
	int y_max_q4 = (tank_h_q4 - 16) - margin_y;
	if (y_max_q4 < y_min_q4) {
		y_min_q4 = (tank_h_q4 - 16) >> 1;
		y_max_q4 = y_min_q4;
	}
	int y_mid_q4 = (y_min_q4 + y_max_q4) >> 1;
	int y_amp_q4 = (y_max_q4 - y_min_q4) >> 1;

	int ax = tick * (int)kc->vx + (int)kc->px;
	int ay = tick * (int)kc->vy + (int)kc->py;

	int sx = isin1024(ax) * 3 + isin1024(ax * 2 + (int)kc->px2);
	*ox = x_mid_q4 + (sx * x_amp_q4) / (4 * 2032);
	*oy = y_mid_q4 + (isin1024(ay) * y_amp_q4) / 2032;
}

static void draw_char_5x7(uint8_t buf[LED_ROWS][LED_COLS], char c, int col, int row, int bright)
{
	if (c < ' ' || c > '~')
		c = ' ';
	const uint8_t *glyph = font5x7[c - ' '];
	for (int i = 0; i < 6; i++) {
		uint8_t bits = glyph[i];
		for (int y = 0; y < 7; y++) {
			if (bits & (1u << y)) {
				int px = col + i;
				int py = row + y;
				if (px >= 0 && px < LED_COLS && py >= 0 && py < LED_ROWS)
					buf[py][px] = (uint8_t)bright;
			}
		}
	}
}

static __attribute__((noinline)) void render_koi(uint8_t buf[LED_ROWS][LED_COLS])
{
	memset(buf, 0, LED_ROWS * LED_COLS);

	int n_units = total_units > 0 ? total_units : 1;
	int slot = current_slot();
	/* Account for 3-px bezel gap (1.5 px per badge edge): 11 solo, 25 for 2, 39 for 3... */
	int tank_h = n_units * LED_ROWS + (n_units - 1) * BEZEL_GAP_PX;
	int tank_h_q4 = tank_h << 4;
	int win_y0 = slot * SLOT_STRIDE_Y;
	int win_y0_q4 = win_y0 << 4;
	int t = (int)sim_tick;

	/* Subtle seamless pond caustics across the entire virtual tank (0..12) */
	for (int y = 0; y < LED_ROWS; y++) {
		int wy = win_y0 + y;
		for (int x = 0; x < LED_COLS; x++) {
			int w1 = isin64((x * 2) + wy * 3 + (t >> 2));
			int w2 = icos64((x * 3) - wy * 2 - (t >> 3));
			int c = (w1 + w2 + 254) * 12 / 508; /* 0..12 */
			if (c > 0)
				buf[y][x] = (uint8_t)c;
		}
	}

	/* Expanding interactive water ripples (crossing the 3-px bezel gap!) */
	for (int i = 0; i < MAX_RIPPLES; i++) {
		if (!ripples[i].active)
			continue;
		int r_q4 = (int)ripples[i].age * 10 + 8;
		int fade = 54 - ((int)ripples[i].age * 54) / 38;
		if (fade <= 0)
			continue;
		int rx_q4 = (int)ripples[i].x << 4;
		int ry_q4 = ((int)ripples[i].y << 4) - win_y0_q4;
		for (int y = 0; y < LED_ROWS; y++) {
			int dy = (y << 4) - ry_q4;
			if (dy > r_q4 + 24 || dy < -(r_q4 + 24))
				continue;
			for (int x = 0; x < LED_COLS; x++) {
				int dx = (x << 4) - rx_q4;
				int dist = (int)isqrt_u32((uint32_t)(dx * dx + dy * dy));
				int diff = dist - r_q4;
				if (diff < 0) diff = -diff;
				if (diff < 18) {
					int v = (fade * (18 - diff)) / 18;
					add_clamped(buf, x, y, v);
				}
			}
		}
	}

	/* Scale fish count with tank size: 2 solo, 3 for 2-badge tank, 4 for 3+ */
	int n_koi = (n_units == 1) ? 2 : (n_units == 2 ? 3 : 4);
	for (int k = 0; k < n_koi; k++) {
		const koi_cfg_t *kc = &koi_defs[k];

		/* Head position & unit heading/normal for V-wake */
		int hx_q4, hy_world_q4, hfx, hfy, hbx, hby;
		koi_pos_q4(k, t, tank_h_q4, &hx_q4, &hy_world_q4);
		koi_pos_q4(k, t + 1, tank_h_q4, &hfx, &hfy);
		koi_pos_q4(k, t - 1, tank_h_q4, &hbx, &hby);
		int htx = hfx - hbx;
		int hty = hfy - hby;
		int htlen = (int)isqrt_u32((uint32_t)(htx * htx + hty * hty));
		if (htlen < 1) {
			htx = 1;
			hty = 0;
			htlen = 1;
		}
		int hux_q4 = (htx * 16) / htlen;
		int huy_q4 = (hty * 16) / htlen;
		int hnx_q4 = (-hty * 16) / htlen;
		int hny_q4 = (htx * 16) / htlen;

		/* Gentle V-wake trailing behind the head along true 2D heading */
		for (int w = 1; w <= 5; w++) {
			int back = w * 18;
			int spread = 10 + w * 8;
			int wb = (5 - w) * 4;
			if (wb <= 0)
				continue;
			int wbx = hx_q4 - (hux_q4 * back) / 16;
			int wby = hy_world_q4 - (huy_q4 * back) / 16;
			int sx = (hnx_q4 * spread) / 16;
			int sy = (hny_q4 * spread) / 16;
			splat_soft(buf, wbx - sx, (wby - sy) - win_y0_q4, 16, wb, 1);
			splat_soft(buf, wbx + sx, (wby + sy) - win_y0_q4, 16, wb, 1);
		}

		/* Articulated 9-segment tangent-following body + pectoral fins & caudal fan */
		for (int seg = 8; seg >= 0; seg--) {
			int st = t - seg * 2;
			int px, py, fx, fy, bx, by;
			koi_pos_q4(k, st, tank_h_q4, &px, &py);
			koi_pos_q4(k, st + 1, tank_h_q4, &fx, &fy);
			koi_pos_q4(k, st - 1, tank_h_q4, &bx, &by);
			int tx = fx - bx;
			int ty = fy - by;
			int tlen = (int)isqrt_u32((uint32_t)(tx * tx + ty * ty));
			if (tlen < 1) {
				tx = 1;
				ty = 0;
				tlen = 1;
			}
			int ux_q4 = (tx * 16) / tlen;
			int uy_q4 = (ty * 16) / tlen;
			int nx_q4 = (-ty * 16) / tlen;
			int ny_q4 = (tx * 16) / tlen;

			int swish = isin64((t * 3) / 2 - seg * 6 + kc->phase);
			int amp = 2 + seg * 3;
			int sx_q4 = px + (nx_q4 * swish * amp) / (127 * 16);
			int sy_world_q4 = py + (ny_q4 * swish * amp) / (127 * 16);
			int sy_local_q4 = sy_world_q4 - win_y0_q4;

			if (sy_local_q4 < -48 || sy_local_q4 > (LED_ROWS << 4) + 48)
				continue;

			int radius_q4;
			int bright;
			if (seg == 0) {
				radius_q4 = 24;
				bright = 63; /* luminous nose */
			} else if (seg <= 2) {
				radius_q4 = 30 - seg * 2;
				bright = 59 - seg * 3;
			} else if (seg <= 5) {
				radius_q4 = 28 - seg * 2;
				bright = ((kc->calico >> (seg - 2)) & 1) ? 44 : 63; /* calico crest */
			} else if (seg == 6) {
				radius_q4 = 20;
				bright = 38;
			} else {
				/* Flowing translucent fanned caudal tail perpendicular to spine */
				radius_q4 = 14 + (seg - 7) * 5;
				bright = 29 - (seg - 7) * 8;
				int fan = (seg - 6) * 14;
				int fxo = (nx_q4 * fan) / 16;
				int fyo = (ny_q4 * fan) / 16;
				splat_soft(buf, sx_q4 - fxo, sy_local_q4 - fyo, 15, bright, 0);
				splat_soft(buf, sx_q4 + fxo, sy_local_q4 + fyo, 15, bright, 0);
			}

			/* Pectoral fins flanking segment 2 along spine normal */
			if (seg == 2) {
				int fin_off = 26 + (isin64(t + kc->phase) * 5) / 127;
				int fbx = sx_q4 - (ux_q4 * 6) / 16;
				int fby = sy_local_q4 - (uy_q4 * 6) / 16;
				int pxo = (nx_q4 * fin_off) / 16;
				int pyo = (ny_q4 * fin_off) / 16;
				splat_soft(buf, fbx - pxo, fby - pyo, 15, 25, 1);
				splat_soft(buf, fbx + pxo, fby + pyo, 15, 25, 1);
			}

			splat_soft(buf, sx_q4, sy_local_q4, radius_q4, bright, 0);
		}
	}

	/* 3-second centered numerical ID overlay ("#1/2") when a new device joins or slot changes */
	if (slot_hud_timer > 0) {
		slot_hud_timer--;
		int id = slot + 1;
		int tot = n_units;
		if (id < 1) id = 1;
		if (id > 9) id = 9;
		if (tot < 1) tot = 1;
		if (tot > 9) tot = 9;
		char text[5];
		text[0] = '#';
		text[1] = (char)('0' + id);
		text[2] = '/';
		text[3] = (char)('0' + tot);
		text[4] = '\0';

		int bright = slot_hud_timer < 12 ? (slot_hud_timer * 63 + 11) / 12 : 63;
		int border_b = (bright * 4) / 15;

		for (int y = 1; y <= 9; y++) {
			for (int x = 8; x <= 35; x++) {
				if (y == 1 || y == 9 || x == 8 || x == 35)
					buf[y][x] = (uint8_t)border_b;
				else
					buf[y][x] = 0;
			}
		}
		for (int i = 0; i < 4; i++)
			draw_char_5x7(buf, text[i], 10 + i * 6, 2, bright);
	}
}

static void draw_str_5x7(uint8_t buf[LED_ROWS][LED_COLS], const char *s, int col, int row, int bright)
{
	while (*s) {
		draw_char_5x7(buf, *s++, col, row, bright);
		col += 6;
	}
}

/* ------------------------------------------------------------------------- */
/* Effect 3: 2-Badge Optical Reverse-Bias Scanner / Display (RF_PHY 2 Mbps)  */
/* ------------------------------------------------------------------------- */
static void build_opt_beacon(ble_opt_pkt_t *pkt)
{
	memset(pkt, 0, sizeof(*pkt));
	pkt->magic[0] = 'B';
	pkt->magic[1] = 'L';
	pkt->mode = BLELINK_OPTICAL;
	pkt->seq = ++tx_seq;
	pkt->role_ver = opt_role_ver;
	if (opt_is_scanner) {
		pkt->flags = OPT_FLAG_IS_SCANNER;
		if (opt_cal_state != OPT_CAL_READY)
			pkt->flags |= OPT_FLAG_CAL_ACTIVE;
		else if (opt_tx_pos_q2 != 0xFF)
			pkt->flags |= OPT_FLAG_VALID_POS;
		pkt->cal_seq = opt_cal_seq;
		pkt->pos_q2 = opt_tx_pos_q2;
		pkt->peak_lvl = opt_tx_peak;
		for (int i = 0; i < 11; i++) {
			uint8_t lo = opt_tx_zones[i * 2] & 0x0Fu;
			uint8_t hi = opt_tx_zones[i * 2 + 1] & 0x0Fu;
			pkt->zones[i] = (uint8_t)(lo | (hi << 4));
		}
	} else {
		pkt->flags = 0;
		pkt->cal_seq = opt_req_cal_seq;
		pkt->pos_q2 = 0xFF;
		pkt->peak_lvl = 0;
	}
}

static void opt_push_beacon(void)
{
	ble_opt_pkt_t pkt;
	build_opt_beacon(&pkt);
	ble_rf_link_update((const uint8_t *)&pkt, sizeof(pkt));
}

static void opt_stop_hw_scan(void)
{
	if (opt_hw_scanning) {
		opt_hw_scanning = 0;
		if (link_taskid != INVALID_TASK_ID)
			tmos_stop_task(link_taskid, EVT_OPT_SCAN);
		decay_optical_exit();
	}
}

static void opt_compute_tx_zones(void)
{
	uint32_t excess[OPT_DCOLS];
	uint32_t max_excess = 0;
	uint8_t max_lvl = 0;

	for (int i = 0; i < OPT_DCOLS; i++) {
		uint32_t base = opt_base[i] < 20000u ? 20000u : opt_base[i];
		int32_t diff = (int32_t)opt_raw[i] - (int32_t)base;
		uint32_t mag = (uint32_t)(diff < 0 ? -diff : diff);
		uint32_t dead = base / 12u;
		if (dead < 10000u)
			dead = 10000u;
		uint32_t ex = (mag > dead) ? (mag - dead) : 0u;
		uint32_t span = (base * 3u) / 8u;
		if (span < 25000u)
			span = 25000u;
		uint32_t lvl = (ex * 15u + span / 2u) / span;
		if (lvl > 15u)
			lvl = 15u;
		excess[i] = ex;
		opt_tx_zones[i] = (uint8_t)lvl;
		if (ex > max_excess)
			max_excess = ex;
		if (lvl > max_lvl)
			max_lvl = (uint8_t)lvl;
	}

	if (max_excess == 0u) {
		opt_tx_pos_q2 = 0xFF;
		opt_tx_peak = 0;
		return;
	}

	uint32_t thr = max_excess / 4u;
	uint32_t wsum = 0;
	uint32_t xwsum = 0;
	for (int i = 0; i < OPT_DCOLS; i++) {
		if (excess[i] > 0u && excess[i] >= thr) {
			uint32_t w = (excess[i] >> 4) + 1u;
			wsum += w;
			xwsum += (uint32_t)i * w;
		}
	}

	if (wsum == 0u) {
		opt_tx_pos_q2 = 0xFF;
		opt_tx_peak = 0;
		return;
	}

	uint32_t pos = ((xwsum * 8u + wsum / 2u) / wsum) + 4u;
	if (pos > 172u)
		pos = 172u;
	opt_tx_pos_q2 = (uint8_t)pos;
	opt_tx_peak = (uint8_t)(max_lvl * 17u);
}

static void opt_begin_scanner(uint8_t with_grace)
{
	uint16_t base_ver = (opt_max_role_ver > opt_role_ver) ? opt_max_role_ver : opt_role_ver;
	opt_role_ver = (uint16_t)(base_ver + 1u);
	if (opt_role_ver == 0)
		opt_role_ver = 1;

	opt_is_scanner = 1;
	opt_demote_pending = 0;
	opt_remote_cal_pending = 0;
	opt_tx_pos_q2 = 0xFF;
	opt_tx_peak = 0;
	memset(opt_tx_zones, 0, sizeof(opt_tx_zones));

	opt_stop_hw_scan();
	opt_cal_state = OPT_CAL_GRACE;
	opt_grace_ticks = with_grace ? OPT_GRACE_FRAMES : 1;
	opt_grace_is_cal = 0;
	opt_push_beacon();
}

static void opt_step_down_to_display(uint8_t bump_ver)
{
	opt_stop_hw_scan();
	opt_is_scanner = 0;
	opt_cal_state = OPT_CAL_NONE;
	opt_grace_ticks = 0;
	opt_hud_timer = OPT_HUD_FRAMES;
	opt_hud_kind = 1; /* "DISP" */
	memset(opt_disp_q4, 0, sizeof(opt_disp_q4));
	memset(opt_rx_zones, 0, sizeof(opt_rx_zones));
	opt_rx_pos_q2 = 0xFF;
	opt_cursor_vis = 0;

	if (bump_ver) {
		uint16_t base_ver = (opt_max_role_ver > opt_role_ver) ? opt_max_role_ver : opt_role_ver;
		opt_role_ver = (uint16_t)(base_ver + 1u);
		if (opt_role_ver == 0)
			opt_role_ver = 1;
	}
	opt_push_beacon();
}

static void opt_start_calibrate(uint8_t with_grace)
{
	memset(opt_tx_zones, 0, sizeof(opt_tx_zones));
	opt_tx_pos_q2 = 0xFF;
	opt_tx_peak = 0;
	opt_scan_col = 0;

	if (with_grace) {
		opt_stop_hw_scan();
		opt_cal_state = OPT_CAL_GRACE;
		opt_grace_ticks = OPT_GRACE_FRAMES;
		opt_grace_is_cal = 1;
	} else {
		if (!opt_hw_scanning) {
			decay_optical_enter();
			opt_hw_scanning = 1;
		}
		opt_cal_state = OPT_CAL_SWEEPING;
		if (link_taskid != INVALID_TASK_ID)
			tmos_start_task(link_taskid, EVT_OPT_SCAN, 1);
	}
	opt_push_beacon();
}

static __attribute__((noinline)) void render_optical(uint8_t buf[LED_ROWS][LED_COLS])
{
	memset(buf, 0, LED_ROWS * LED_COLS);

	if (opt_is_scanner) {
		const char *lbl = opt_grace_is_cal ? "CAL" : "SCAN";
		int lx = opt_grace_is_cal ? 13 : 10;
		draw_str_5x7(buf, lbl, lx, 1, 63);
		int bar_w = (opt_grace_ticks * LED_COLS) / OPT_GRACE_FRAMES;
		if (bar_w > LED_COLS)
			bar_w = LED_COLS;
		int x0 = (LED_COLS - bar_w) / 2;
		for (int x = x0; x < x0 + bar_w; x++)
			buf[10][x] = 63;
		return;
	}

	if (!opt_peer_seen || (int32_t)(sim_ms - opt_scanner_last_ms) > PEER_TIMEOUT_MS) {
		int br = 38 + (isin64((int)sim_tick * 2) * 18) / 127;
		draw_str_5x7(buf, "OPTIC", 7, 2, br);
		int dot_x = (int)((sim_tick / 2u) % (uint32_t)LED_COLS);
		set_max(buf, dot_x, 10, 63);
		if (dot_x > 0) set_max(buf, dot_x - 1, 10, 30);
		if (dot_x < LED_COLS - 1) set_max(buf, dot_x + 1, 10, 30);
		return;
	}

	if (opt_rx_flags & OPT_FLAG_CAL_ACTIVE) {
		draw_str_5x7(buf, "CAL", 13, 2, 63);
		int pos = (int)((sim_tick * 2u) % (uint32_t)(LED_COLS * 2));
		int sx = pos < LED_COLS ? pos : (LED_COLS * 2 - 1 - pos);
		splat_soft(buf, sx << 4, 10 << 4, 48, 63, 0);
	} else {
		for (int i = 0; i < OPT_DCOLS; i++) {
			int target = (int)gs4_to_64(opt_rx_zones[i]) << 4;
			int cur = (int)opt_disp_q4[i];
			cur += (target - cur) / 2;
			if (cur < 0) cur = 0;
			if (cur > 63 * 16) cur = 63 * 16;
			opt_disp_q4[i] = (uint16_t)cur;
		}

		for (int x = 0; x < LED_COLS; x++) {
			int z = x >> 1;
			int v_q4 = opt_disp_q4[z];
			if ((x & 1) && z + 1 < OPT_DCOLS)
				v_q4 = (v_q4 + opt_disp_q4[z + 1]) >> 1;
			else if (!(x & 1) && z > 0)
				v_q4 = (v_q4 * 3 + opt_disp_q4[z - 1]) >> 2;

			if (v_q4 <= 8)
				continue;

			int h_q4 = (v_q4 * 10) / 63; /* 0..160 (rows y=10..1) */
			for (int y = LED_ROWS - 1; y >= 1; y--) {
				int dy_q4 = ((LED_ROWS - 1) - y) << 4;
				if (dy_q4 >= h_q4 + 16)
					break;
				int b;
				if (dy_q4 + 16 <= h_q4) {
					int dist_top = h_q4 - dy_q4;
					b = dist_top < 24 ? 63 : (16 + (47 * (160 - dist_top)) / 160);
				} else {
					int frac = h_q4 - dy_q4;
					b = (frac * 63) / 16;
				}
				if (b > 0)
					set_max(buf, x, y, b);
			}
		}

		if ((opt_rx_flags & OPT_FLAG_VALID_POS) && opt_rx_pos_q2 <= 172u) {
			int target_x_q4 = (int)opt_rx_pos_q2 << 2;
			if (opt_cursor_vis == 0)
				opt_cursor_x_q4 = target_x_q4;
			else
				opt_cursor_x_q4 = (int16_t)(opt_cursor_x_q4 + (target_x_q4 - opt_cursor_x_q4) / 2);
			if (opt_cursor_vis < 63)
				opt_cursor_vis = (uint8_t)(opt_cursor_vis + 12 > 63 ? 63 : opt_cursor_vis + 12);
		} else if (opt_cursor_vis > 0) {
			opt_cursor_vis = (uint8_t)(opt_cursor_vis > 8 ? opt_cursor_vis - 8 : 0);
		}

		if (opt_cursor_vis > 0) {
			splat_soft(buf, opt_cursor_x_q4, 3 << 4, 24, opt_cursor_vis, 1);
			int px = (opt_cursor_x_q4 + 8) >> 4;
			if (px < 0) px = 0;
			if (px >= LED_COLS) px = LED_COLS - 1;
			set_max(buf, px, 0, opt_cursor_vis);
			if (px > 0) set_max(buf, px - 1, 0, opt_cursor_vis / 2);
			if (px < LED_COLS - 1) set_max(buf, px + 1, 0, opt_cursor_vis / 2);
		}
	}

	if (opt_hud_timer > 0) {
		opt_hud_timer--;
		int bright = opt_hud_timer < 8 ? (opt_hud_timer * 63 + 7) / 8 : 63;
		int border_b = (bright * 4) / 15;
		const char *lbl = (opt_hud_kind == 2) ? "CAL" : "DISP";
		int lx = (opt_hud_kind == 2) ? 13 : 10;

		for (int y = 1; y <= 9; y++) {
			for (int x = 8; x <= 35; x++) {
				if (y == 1 || y == 9 || x == 8 || x == 35)
					buf[y][x] = (uint8_t)border_b;
				else
					buf[y][x] = 0;
			}
		}
		draw_str_5x7(buf, lbl, lx, 2, bright);
	}
}

static void draw_wall_char_3x5(uint8_t buf[LED_ROWS][LED_COLS], char c, int col, int row, int bright)
{
	if (c < ' ' || c > '~')
		c = ' ';
	const uint8_t *glyph = font3x5[c - ' '];
	for (int i = 0; i < 4; i++) {
		uint8_t bits = glyph[i];
		for (int y = 0; y < 5; y++) {
			if (bits & (1u << y)) {
				int px = col + i;
				int py = row + y;
				if (px >= 0 && px < LED_COLS && py >= 0 && py < LED_ROWS)
					buf[py][px] = (uint8_t)bright;
			}
		}
	}
}

static void draw_wall_str_3x5(uint8_t buf[LED_ROWS][LED_COLS], const char *s, int col, int row, int bright)
{
	while (*s) {
		draw_wall_char_3x5(buf, *s++, col, row, bright);
		col += 4;
	}
}

static void wall_overlay_slot_hud(uint8_t buf[LED_ROWS][LED_COLS], uint8_t slot)
{
	char txt[4];
	int num = (int)(slot % BLELINK_WALL_MAX_SLOTS) + 1;
	int nlen = 0;
	txt[nlen++] = '#';
	if (num >= 10)
		txt[nlen++] = (char)('0' + (num / 10));
	txt[nlen++] = (char)('0' + (num % 10));
	txt[nlen] = '\0';
	int x0 = (num >= 10) ? 14 : 16;
	int x1 = (num >= 10) ? 29 : 27;
	/* Dim a centered pill behind "#N" for crisp readability over video */
	for (int y = 2; y <= 8; y++) {
		for (int x = x0; x <= x1; x++)
			buf[y][x] >>= 2;
	}
	draw_wall_str_3x5(buf, txt, x0 + 2, 3, 63);
}

static __attribute__((noinline)) void wall_commit_with_hud(const uint8_t *px, uint8_t fmt)
{
	uint8_t buf[LED_ROWS][LED_COLS];
	uint8_t *dst = &buf[0][0];
	if (fmt == GS_WALL_FMT_4BPP) {
		for (int i = 0; i < GS_FRAME_BYTES; i++) {
			uint8_t b = px[i];
			dst[i * 2 + 0] = gs4_to_64(b & 0x0Fu);
			dst[i * 2 + 1] = gs4_to_64((b >> 4) & 0x0Fu);
		}
	} else if (fmt == GS_WALL_FMT_2BPP) {
		for (int i = 0; i < 121; i++) {
			uint8_t b = px[i];
			dst[i * 4 + 0] = (uint8_t)((b & 0x03u) * 21u);
			dst[i * 4 + 1] = (uint8_t)(((b >> 2) & 0x03u) * 21u);
			dst[i * 4 + 2] = (uint8_t)(((b >> 4) & 0x03u) * 21u);
			dst[i * 4 + 3] = (uint8_t)(((b >> 6) & 0x03u) * 21u);
		}
	} else if (fmt == GS_WALL_FMT_H4BPP) {
		for (int i = 0; i < 121; i++) {
			uint8_t b = px[i];
			uint8_t v0 = gs4_to_64(b & 0x0Fu);
			uint8_t v1 = gs4_to_64((b >> 4) & 0x0Fu);
			dst[i * 4 + 0] = v0;
			dst[i * 4 + 1] = v0;
			dst[i * 4 + 2] = v1;
			dst[i * 4 + 3] = v1;
		}
	} else if (fmt == GS_WALL_FMT_1BPP) {
		for (int i = 0; i < LED_ROWS * LED_COLS; i++)
			dst[i] = (px[i >> 3] & (1u << (i & 7))) ? 63u : 0u;
	} else {
		for (int i = 0; i < (LED_ROWS * LED_COLS) / 4; i++) {
			const uint8_t *s = px + i * 3;
			uint32_t v = (uint32_t)s[0] | ((uint32_t)s[1] << 8) | ((uint32_t)s[2] << 16);
			dst[i * 4 + 0] = (uint8_t)(v & 0x3Fu);
			dst[i * 4 + 1] = (uint8_t)((v >> 6) & 0x3Fu);
			dst[i * 4 + 2] = (uint8_t)((v >> 12) & 0x3Fu);
			dst[i * 4 + 3] = (uint8_t)((v >> 18) & 0x3Fu);
		}
	}
	wall_overlay_slot_hud(buf, wall_slot);
	gs_commit_levels64(dst);
}

static void wall_unpack_and_commit(const uint8_t *px, uint8_t fmt, uint8_t overlay_hud)
{
	if (overlay_hud) {
		wall_commit_with_hud(px, fmt);
		return;
	}
	if (fmt == GS_WALL_FMT_4BPP)
		gs_commit_packed_frame(px);
	else if (fmt == GS_WALL_FMT_2BPP)
		gs_commit_packed2_frame(px);
	else if (fmt == GS_WALL_FMT_H4BPP)
		gs_commit_packed_half4_frame(px);
	else if (fmt == GS_WALL_FMT_1BPP)
		gs_commit_packed1_frame(px);
	else
		gs_commit_packed64_frame(px);
}

static __attribute__((noinline)) void render_wall_idle(uint8_t buf[LED_ROWS][LED_COLS])
{
	memset(buf, 0, LED_ROWS * LED_COLS);

	/* Subtle breathing corner accents while awaiting RF frames */
	int pulse = 10 + ((isin64((int)(sim_tick >> 1)) + 127) >> 4);
	if (pulse > 28)
		pulse = 28;
	for (int k = 0; k < 3; k++) {
		buf[0][k] = (uint8_t)pulse;
		buf[0][LED_COLS - 1 - k] = (uint8_t)pulse;
		buf[LED_ROWS - 1][k] = (uint8_t)pulse;
		buf[LED_ROWS - 1][LED_COLS - 1 - k] = (uint8_t)pulse;
	}
	buf[1][0] = (uint8_t)pulse;
	buf[1][LED_COLS - 1] = (uint8_t)pulse;
	buf[LED_ROWS - 2][0] = (uint8_t)pulse;
	buf[LED_ROWS - 2][LED_COLS - 1] = (uint8_t)pulse;

	char txt[9];
	int num = (int)(wall_slot % BLELINK_WALL_MAX_SLOTS) + 1;
	int p = 0;
	txt[p++] = 'W';
	txt[p++] = 'A';
	txt[p++] = 'L';
	txt[p++] = 'L';
	if (num < 10)
		txt[p++] = ' ';
	txt[p++] = '#';
	if (num >= 10)
		txt[p++] = (char)('0' + (num / 10));
	txt[p++] = (char)('0' + (num % 10));
	txt[p] = '\0';
	draw_wall_str_3x5(buf, txt, 6, 3, 63);
}

static void render_and_submit(void);

static void wall_change_slot(int delta)
{
	wall_slot = (uint8_t)((wall_slot + delta + BLELINK_WALL_MAX_SLOTS) % BLELINK_WALL_MAX_SLOTS);
	wall_rx_mask = 0;
	wall_commit_now = 0;
	wall_hud_timer = WALL_HUD_FRAMES;
	if (wall_has_signal && wall_fiducial_cmd == 0)
		wall_unpack_and_commit(wall_rx_buf, wall_rx_fmt, 1);
	else
		render_and_submit();
}

static void render_and_submit(void)
{
	uint8_t buf[LED_ROWS][LED_COLS];

	if (active_mode == BLELINK_ARC)
		render_arc(buf);
	else if (active_mode == BLELINK_KOI)
		render_koi(buf);
	else if (active_mode == BLELINK_OPTICAL)
		render_optical(buf);
	else if (active_mode == BLELINK_WALL)
		render_wall_idle(buf);
	else
		return;

	gs_commit_levels64(&buf[0][0]);
}

static void koi_move_slot(uint8_t move_up)
{
	if (total_units <= 1)
		return;

	uint16_t max_ver = my_slot_ver;
	for (int i = 0; i < BLELINK_MAX_PEERS; i++) {
		if (peers[i].active && peers[i].slot_ver > max_ver)
			max_ver = peers[i].slot_ver;
	}
	my_slot_ver = (uint16_t)(max_ver + 1u);
	if (my_slot_ver == 0)
		my_slot_ver = 1;
	my_moved_up = move_up ? 1u : 0u;
	my_want_slot = move_up
		? (uint8_t)((my_slot + total_units - 1) % total_units)
		: (uint8_t)((my_slot + 1) % total_units);

	recompute_topology(0);
	slot_hud_timer = SLOT_ID_FRAMES;

	ble_link_pkt_t pkt;
	build_beacon(&pkt);
	ble_rf_link_update((const uint8_t *)&pkt, sizeof(pkt));
}

static void on_key1_long(void)
{
	if (active_mode != BLELINK_KOI)
		return;
	uint8_t rx = LED_COLS / 2;
	uint8_t ry = (uint8_t)(current_slot() * SLOT_STRIDE_Y + LED_ROWS / 2);
	ripple_seq++;
	if (ripple_seq == 0)
		ripple_seq = 1;
	last_rx_ripple_x = rx;
	last_rx_ripple_y = ry;
	spawn_ripple(rx, ry);
	ble_link_pkt_t pkt;
	build_beacon(&pkt);
	ble_rf_link_update((const uint8_t *)&pkt, sizeof(pkt));
}

static void on_key1(void)
{
	if (active_mode == BLELINK_ARC) {
		arc_flip ^= 1;
	} else if (active_mode == BLELINK_KOI) {
		koi_move_slot(1);
	} else if (active_mode == BLELINK_OPTICAL) {
		if (!opt_is_scanner)
			opt_begin_scanner(1);
		else
			opt_step_down_to_display(1);
	} else if (active_mode == BLELINK_WALL) {
		wall_change_slot(1);
	}
}

static void on_key2(void)
{
	if (active_mode == BLELINK_ARC) {
		surge_seq++;
		surge_timer = 14;
		ble_link_pkt_t pkt;
		build_beacon(&pkt);
		ble_rf_link_update((const uint8_t *)&pkt, sizeof(pkt));
	} else if (active_mode == BLELINK_KOI) {
		koi_move_slot(0);
	} else if (active_mode == BLELINK_OPTICAL) {
		if (opt_is_scanner) {
			opt_start_calibrate(1);
		} else {
			opt_req_cal_seq++;
			if (opt_req_cal_seq == 0)
				opt_req_cal_seq = 1;
			opt_hud_timer = OPT_HUD_FRAMES;
			opt_hud_kind = 2; /* "CAL" */
			opt_push_beacon();
		}
	} else if (active_mode == BLELINK_WALL) {
		wall_change_slot(-1);
	}
}

static uint16_t ble_link_task(tmosTaskID task_id, uint16_t events)
{
	(void)task_id;

	if (events & EVT_OPT_SCAN) {
		if (active_mode == BLELINK_OPTICAL && opt_is_scanner && opt_hw_scanning) {
			opt_raw[opt_scan_col] = decay_optical_probe_col(opt_scan_col, OPT_MAX_ITERS);
			opt_scan_col++;
			if (opt_cal_state == OPT_CAL_SWEEPING) {
				if (opt_scan_col >= OPT_DCOLS) {
					memcpy(opt_base, opt_raw, sizeof(opt_base));
					opt_scan_col = 0;
					opt_cal_state = OPT_CAL_READY;
					opt_cal_seq++;
					if (opt_cal_seq == 0)
						opt_cal_seq = 1;
					opt_compute_tx_zones();
					opt_push_beacon();
				}
			} else if (opt_cal_state == OPT_CAL_READY) {
				if (opt_scan_col >= OPT_DCOLS)
					opt_scan_col = 0;
				opt_compute_tx_zones();
				opt_push_beacon();
			}
			tmos_start_task(link_taskid, EVT_OPT_SCAN, 1);
		}
		return events ^ EVT_OPT_SCAN;
	}

	if (events & EVT_WALL_JOIN_TX) {
		if (active_mode == BLELINK_WALL &&
		    wall_join_req_epoch != 0 &&
		    wall_join_req_epoch != wall_joined_epoch) {
			ble_rf_wall_rx_send_join(wall_join_req_epoch, my_mac);
		}
		return events ^ EVT_WALL_JOIN_TX;
	}

	if (events & EVT_WALL_COMMIT) {
		if (active_mode == BLELINK_WALL) {
			if (wall_ota_pending) {
				uint8_t ch = wall_ota_ch;
				uint8_t phy = wall_ota_phy;
				wall_ota_pending = 0;
				ble_rf_wall_config(phy, ch, 0);
				ble_rf_wall_start(0);
			}
			if (wall_join_hud_pending) {
				wall_join_hud_pending = 0;
				if (!wall_blank_leds)
					render_and_submit();
			}
			if (wall_commit_now) {
				wall_commit_now = 0;
				if (!wall_blank_leds) {
					if (wall_fiducial_cmd != 0)
						gs_commit_fiducial_frame(wall_fiducial_cmd, wall_fiducial_arg, wall_slot);
					else
						wall_unpack_and_commit(wall_rx_buf, wall_rx_fmt, wall_hud_timer > 0);
				}
			}
		}
		return events ^ EVT_WALL_COMMIT;
	}

	if (events & EVT_FRAME_TICK) {
		if (active_mode == BLELINK_WALL) {
			sim_ms += FRAME_PERIOD_MS;
			sim_tick++;
			if (wall_hud_timer > 0) {
				wall_hud_timer--;
				if (!wall_blank_leds && wall_has_signal && !wall_commit_now && wall_fiducial_cmd == 0)
					wall_unpack_and_commit(wall_rx_buf, wall_rx_fmt, wall_hud_timer > 0);
			}
			if (wall_has_signal && wall_fiducial_cmd == 0 && (sim_ms - wall_last_rx_ms) > WALL_TIMEOUT_MS)
				wall_has_signal = 0;
			if (!wall_blank_leds && !wall_has_signal)
				render_and_submit();
			tmos_start_task(link_taskid, EVT_FRAME_TICK, MS_TO_TMOS(FRAME_PERIOD_MS));
			return events ^ EVT_FRAME_TICK;
		}
		if (active_mode != BLELINK_NONE) {
			sim_ms += FRAME_PERIOD_MS;
			sim_tick++;
			if (surge_timer > 0)
				surge_timer--;
			for (int i = 0; i < MAX_RIPPLES; i++) {
				if (!ripples[i].active)
					continue;
				if (++ripples[i].age >= 38)
					ripples[i].active = 0;
			}
			if (active_mode == BLELINK_OPTICAL) {
				if (opt_demote_pending) {
					opt_demote_pending = 0;
					opt_step_down_to_display(0);
				}
				if (opt_remote_cal_pending) {
					opt_remote_cal_pending = 0;
					if (opt_is_scanner)
						opt_start_calibrate(0);
				}
				if (opt_is_scanner && opt_cal_state == OPT_CAL_GRACE) {
					if (opt_grace_ticks > 0)
						opt_grace_ticks--;
					if (opt_grace_ticks == 0) {
						opt_cal_state = OPT_CAL_SWEEPING;
						opt_scan_col = 0;
						decay_optical_enter();
						opt_hw_scanning = 1;
						tmos_start_task(link_taskid, EVT_OPT_SCAN, 1);
						opt_push_beacon();
					}
				}
			}
			recompute_topology(1);
			if (!(active_mode == BLELINK_OPTICAL && opt_hw_scanning))
				render_and_submit();
			tmos_start_task(link_taskid, EVT_FRAME_TICK, MS_TO_TMOS(FRAME_PERIOD_MS));
		}
		return events ^ EVT_FRAME_TICK;
	}

	if (events & EVT_BEACON_TICK) {
		if (active_mode != BLELINK_NONE) {
			if (active_mode == BLELINK_OPTICAL) {
				opt_push_beacon();
			} else {
				ble_link_pkt_t pkt;
				build_beacon(&pkt);
				ble_rf_link_update((const uint8_t *)&pkt, sizeof(pkt));
			}
			tmos_start_task(link_taskid, EVT_BEACON_TICK, MS_TO_TMOS(BEACON_PERIOD_MS));
		}
		return events ^ EVT_BEACON_TICK;
	}

	return 0;
}

void ble_link_init(void)
{
	ble_link_get_mac(my_mac);
	ble_rf_wall_init(ble_link_wall_on_rx);
	link_taskid = TMOS_ProcessEventRegister(ble_link_task);
}

void ble_link_start(uint8_t mode)
{
	if (mode != BLELINK_ARC && mode != BLELINK_KOI &&
	    mode != BLELINK_OPTICAL && mode != BLELINK_WALL)
		return;

	ble_link_get_mac(my_mac);
	memcpy(leader_mac, my_mac, 6);
	memset(peers, 0, sizeof(peers));
	memset(ripples, 0, sizeof(ripples));
	active_mode = mode;
	tx_seq = 0;
	sim_tick = 0;
	sim_ms = 0;
	total_units = 1;
	last_total_units = 1;
	base_slot = 0;
	my_slot = 0;
	my_want_slot = 0xFF;
	my_moved_up = 0;
	my_slot_ver = 0;
	slot_hud_timer = 0;
	arc_flip = 0;
	surge_timer = 0;
	arc_prox = 0;
	strongest_rssi = -127;
	arc_rssi_min_q4 = ARC_INIT_MIN_Q4;
	arc_rssi_max_q4 = ARC_INIT_MAX_Q4;
	arc_relax_div = 0;
	ripple_seq = 0;

	opt_is_scanner = 0;
	opt_hw_scanning = 0;
	opt_cal_state = OPT_CAL_NONE;
	opt_scan_col = 0;
	opt_grace_ticks = 0;
	opt_grace_is_cal = 0;
	opt_role_ver = 0;
	opt_max_role_ver = 0;
	opt_cal_seq = 0;
	opt_req_cal_seq = 0;
	opt_remote_cal_seen = 0;
	opt_peer_seen = 0;
	opt_hud_timer = 0;
	opt_hud_kind = 0;
	opt_rx_flags = 0;
	opt_rx_pos_q2 = 0xFF;
	opt_rx_peak = 0;
	opt_tx_pos_q2 = 0xFF;
	opt_tx_peak = 0;
	opt_cursor_x_q4 = 0;
	opt_cursor_vis = 0;
	opt_scanner_last_ms = 0;
	opt_demote_pending = 0;
	opt_remote_cal_pending = 0;
	memset(opt_base, 0, sizeof(opt_base));
	memset(opt_raw, 0, sizeof(opt_raw));
	memset(opt_tx_zones, 0, sizeof(opt_tx_zones));
	memset(opt_rx_zones, 0, sizeof(opt_rx_zones));
	memset(opt_disp_q4, 0, sizeof(opt_disp_q4));

	wall_slot = 1; /* default #2 (slot 0 is USB TX badge #1) */
	wall_rx_seq = 0;
	wall_rx_mask = 0;
	wall_rx_fmt = GS_WALL_FMT_6BPP;
	wall_commit_now = 0;
	wall_has_signal = 0;
	wall_last_rx_ms = 0;
	wall_hud_timer = 0;
	wall_blank_leds = 0;
	wall_rx_frames = 0;
	wall_fiducial_cmd = 0;
	wall_fiducial_arg = 0;
	wall_ota_pending = 0;
	wall_ota_ch = 0xFF;
	wall_ota_phy = 0xFF;
	wall_joined_epoch = 0;
	wall_join_req_epoch = 0;
	wall_join_hud_pending = 0;

	fb_grayscale = 0; /* load first frame directly into fb/fb_bcm */
	render_and_submit();
	fb_grayscale = 1;

	btn_onOnePress(KEY1, on_key1);
	btn_onOnePress(KEY2, on_key2);
	btn_onLongPress(KEY1, mode == BLELINK_KOI ? on_key1_long : NULL);

	if (mode == BLELINK_WALL) {
		ble_rf_wall_start(0);
	} else if (mode == BLELINK_OPTICAL) {
		ble_opt_pkt_t opkt;
		build_opt_beacon(&opkt);
		ble_rf_link_start((const uint8_t *)&opkt, sizeof(opkt));
	} else {
		ble_link_pkt_t pkt;
		build_beacon(&pkt);
		if (mode == BLELINK_ARC)
			ble_rf_link_start((const uint8_t *)&pkt, sizeof(pkt));
		else
			/* KOI POND: Coded S2 (500 kbps FEC) RF_PHY on ch 10 (2424 MHz) */
			ble_rf_link_start_cfg((const uint8_t *)&pkt, sizeof(pkt), 3u, 10u, 0x52464B4Fu, 128u);
	}

	if (link_taskid != INVALID_TASK_ID) {
		tmos_start_task(link_taskid, EVT_FRAME_TICK, MS_TO_TMOS(FRAME_PERIOD_MS));
		if (mode != BLELINK_WALL)
			tmos_start_task(link_taskid, EVT_BEACON_TICK, MS_TO_TMOS(BEACON_PERIOD_MS));
	}
}

void ble_link_wall_enter_slot(uint8_t slot, uint8_t blank_leds)
{
	ble_link_start(BLELINK_WALL);
	wall_slot = (uint8_t)(slot % BLELINK_WALL_MAX_SLOTS);
	wall_blank_leds = blank_leds ? 1u : 0u;
	if (wall_blank_leds) {
		gs_blank_display();
	} else {
		fb_grayscale = 0;
		render_and_submit();
		fb_grayscale = 1;
	}
}

void ble_link_stop(void)
{
	if (active_mode == BLELINK_NONE)
		return;

	uint8_t was_mode = active_mode;
	opt_stop_hw_scan();
	active_mode = BLELINK_NONE;
	opt_is_scanner = 0;
	opt_demote_pending = 0;
	opt_remote_cal_pending = 0;
	wall_commit_now = 0;
	wall_blank_leds = 0;
	wall_fiducial_cmd = 0;
	wall_ota_pending = 0;
	wall_joined_epoch = 0;
	wall_join_req_epoch = 0;
	wall_join_hud_pending = 0;
	if (link_taskid != INVALID_TASK_ID) {
		tmos_stop_task(link_taskid, EVT_FRAME_TICK);
		tmos_stop_task(link_taskid, EVT_BEACON_TICK);
		tmos_stop_task(link_taskid, EVT_OPT_SCAN);
		tmos_stop_task(link_taskid, EVT_WALL_COMMIT);
		tmos_stop_task(link_taskid, EVT_WALL_JOIN_TX);
	}
	if (was_mode == BLELINK_WALL)
		ble_rf_wall_stop();
	else
		ble_rf_link_stop();
	memset(peers, 0, sizeof(peers));
	total_units = 1;
	base_slot = 0;
	my_slot = 0;
	my_want_slot = 0xFF;
	my_moved_up = 0;
	my_slot_ver = 0;
	btn_onLongPress(KEY1, NULL);
	fb_grayscale = 0;
}

uint8_t ble_link_active(void)
{
	return active_mode;
}

void ble_link_on_rx(const uint8_t addr[6], int8_t rssi,
                    const uint8_t *payload, uint8_t len)
{
	if (active_mode == BLELINK_NONE)
		return;
	if (mac_cmp(addr, my_mac) == 0)
		return;

	uint8_t min_len = (active_mode == BLELINK_OPTICAL)
		? (uint8_t)sizeof(ble_opt_pkt_t)
		: (uint8_t)sizeof(ble_link_pkt_t);
	if (len < min_len)
		return;
	if (payload[0] != 'B' || payload[1] != 'L' || payload[2] != active_mode)
		return;

	/* Find existing peer or allocate free slot (or evict oldest) */
	int idx = -1;
	int oldest_idx = 0;
	uint32_t oldest_age = 0;
	for (int i = 0; i < BLELINK_MAX_PEERS; i++) {
		if (peers[i].active && mac_cmp(peers[i].addr, addr) == 0) {
			idx = i;
			break;
		}
		if (!peers[i].active && idx < 0)
			idx = i;
		if (peers[i].active) {
			uint32_t age = sim_ms - peers[i].last_seen_ms;
			if (age >= oldest_age) {
				oldest_age = age;
				oldest_idx = i;
			}
		}
	}
	if (idx < 0)
		idx = oldest_idx;

	ble_peer_t *p = &peers[idx];
	uint8_t is_new = !p->active || mac_cmp(p->addr, addr) != 0;
	if (is_new) {
		memcpy(p->addr, addr, 6);
		p->active = 1;
		p->rssi_q4 = (int16_t)rssi * 16;
	} else {
		/* EMA smoothing: 1/2 old + 1/2 new (fast proximity response) */
		p->rssi_q4 = (int16_t)(((int32_t)p->rssi_q4 + (int32_t)rssi * 16) / 2);
	}
	p->last_seen_ms = sim_ms;

	if (active_mode == BLELINK_OPTICAL) {
		ble_opt_pkt_t opkt;
		memcpy(&opkt, payload, sizeof(opkt));
		recompute_topology(0);
		if (opkt.role_ver > opt_max_role_ver)
			opt_max_role_ver = opkt.role_ver;
		if (opkt.flags & OPT_FLAG_IS_SCANNER) {
			if (opt_is_scanner &&
			    (opkt.role_ver > opt_role_ver ||
			     (opkt.role_ver == opt_role_ver && mac_cmp(addr, my_mac) < 0))) {
				opt_demote_pending = 1;
			} else if (!opt_is_scanner) {
				for (int i = 0; i < 11; i++) {
					opt_rx_zones[i * 2]     = opkt.zones[i] & 0x0Fu;
					opt_rx_zones[i * 2 + 1] = (opkt.zones[i] >> 4) & 0x0Fu;
				}
				opt_rx_flags = opkt.flags;
				opt_rx_pos_q2 = opkt.pos_q2;
				opt_rx_peak = opkt.peak_lvl;
				opt_scanner_last_ms = sim_ms;
				opt_peer_seen = 1;
			}
		} else {
			if (is_new) {
				opt_remote_cal_seen = opkt.cal_seq;
			} else if (opt_is_scanner &&
			           opkt.cal_seq != 0 &&
			           opkt.cal_seq != opt_remote_cal_seen) {
				opt_remote_cal_seen = opkt.cal_seq;
				opt_remote_cal_pending = 1;
			}
		}
		return;
	}

	ble_link_pkt_t pkt;
	memcpy(&pkt, payload, sizeof(pkt));
	if (is_new) {
		p->last_surge_seq = pkt.param0;
		p->last_ripple_seq = pkt.ripple_seq;
	}
	if (active_mode == BLELINK_KOI) {
		p->want_slot = pkt.slot_hint;
		p->moved_up = (pkt.flags & FLAG_SLOT_UP) ? 1u : 0u;
		p->slot_ver = pkt.slot_ver;
	}

	recompute_topology(0);

	/* Phase-lock animation clock strictly to the single leader (lowest MAC) */
	if (base_slot > 0 && mac_cmp(addr, leader_mac) == 0) {
		int32_t diff = (int32_t)(pkt.sim_tick - sim_tick);
		if (diff > 6 || diff < -6)
			sim_tick = pkt.sim_tick;
		else if (diff > 0)
			sim_tick++;
		else if (diff < 0 && sim_tick > 0)
			sim_tick--;
	}

	/* Handle synced events */
	if (active_mode == BLELINK_KOI && is_new) {
		slot_hud_timer = SLOT_ID_FRAMES;
	}
	if (active_mode == BLELINK_ARC && !is_new) {
		if ((pkt.flags & 1u) && pkt.param0 != p->last_surge_seq) {
			p->last_surge_seq = pkt.param0;
			surge_timer = 14;
		}
	} else if (active_mode == BLELINK_KOI && !is_new) {
		if ((pkt.flags & 2u) && pkt.ripple_seq != p->last_ripple_seq) {
			p->last_ripple_seq = pkt.ripple_seq;
			spawn_ripple(pkt.param0, pkt.param1);
		}
	}
}

void ble_link_wall_on_rx(int8_t rssi, const uint8_t *payload, uint8_t len)
{
	if (active_mode != BLELINK_WALL || !payload || len < WALL_HDR_BYTES)
		return;
	if (payload[0] != 'W' || payload[1] != 'L')
		return;

	strongest_rssi = rssi;

	uint8_t kind = (uint8_t)((payload[2] >> 6) & 0x03u);
	uint8_t slot = (uint8_t)(payload[2] & 0x1Fu);
	uint8_t seq  = payload[3];

	if (kind == 0) {
		if (len < WALL_HALF0_LEN || slot != wall_slot)
			return;
		if (seq != wall_rx_seq || wall_rx_fmt != GS_WALL_FMT_6BPP) {
			wall_rx_seq = seq;
			wall_rx_mask = 0;
			wall_rx_fmt = GS_WALL_FMT_6BPP;
		}
		memcpy(wall_rx_buf, payload + WALL_HDR_BYTES, WALL_HALF0_BYTES);
		wall_rx_mask |= 0x01u;
		if (wall_rx_mask == 0x03u) {
			wall_fiducial_cmd = 0;
			wall_has_signal = 1;
			wall_last_rx_ms = sim_ms;
			wall_rx_frames++;
			wall_commit_now = 1;
			if (link_taskid != INVALID_TASK_ID)
				tmos_set_event(link_taskid, EVT_WALL_COMMIT);
		}
	} else if (kind == 1) {
		if (len < WALL_HALF1_LEN || slot != wall_slot)
			return;
		if (seq != wall_rx_seq || wall_rx_fmt != GS_WALL_FMT_6BPP) {
			wall_rx_seq = seq;
			wall_rx_mask = 0;
			wall_rx_fmt = GS_WALL_FMT_6BPP;
		}
		memcpy(wall_rx_buf + WALL_HALF0_BYTES, payload + WALL_HDR_BYTES, WALL_HALF1_BYTES);
		wall_rx_mask |= 0x02u;
		if (wall_rx_mask == 0x03u) {
			wall_fiducial_cmd = 0;
			wall_has_signal = 1;
			wall_last_rx_ms = sim_ms;
			wall_rx_frames++;
			wall_commit_now = 1;
			if (link_taskid != INVALID_TASK_ID)
				tmos_set_event(link_taskid, EVT_WALL_COMMIT);
		}
	} else if (kind == 2) {
		/* Single-packet 4bpp frame (247 B): instant commit! */
		if (len < WALL_4BPP_LEN || slot != wall_slot)
			return;
		memcpy(wall_rx_buf, payload + WALL_HDR_BYTES, WALL_4BPP_BYTES);
		wall_rx_seq = seq;
		wall_rx_mask = 0x03u;
		wall_rx_fmt = GS_WALL_FMT_4BPP;
		wall_fiducial_cmd = 0;
		wall_has_signal = 1;
		wall_last_rx_ms = sim_ms;
		wall_rx_frames++;
		wall_commit_now = 1;
		if (link_taskid != INVALID_TASK_ID)
			tmos_set_event(link_taskid, EVT_WALL_COMMIT);
	} else {
		/* kind == 3: packed multi-badge frames & broadcast fiducial/control commands */
		uint8_t sub = (uint8_t)(payload[2] & 0x3Fu);
		if (sub == 0) {
			/* 2-badge 2bpp (248 B) */
			if (len < 248)
				return;
			int match = -1;
			if (payload[4] == wall_slot) match = 0;
			else if (payload[5] == wall_slot) match = 1;
			if (match < 0)
				return;
			memcpy(wall_rx_buf, payload + 6 + match * 121, 121);
			wall_rx_seq = seq;
			wall_rx_mask = 0x03u;
			wall_rx_fmt = GS_WALL_FMT_2BPP;
			wall_fiducial_cmd = 0;
			wall_has_signal = 1;
			wall_last_rx_ms = sim_ms;
			wall_rx_frames++;
			wall_commit_now = 1;
			if (link_taskid != INVALID_TASK_ID)
				tmos_set_event(link_taskid, EVT_WALL_COMMIT);
		} else if (sub == 2) {
			/* 2-badge 22x11 4bpp (248 B) */
			if (len < 248)
				return;
			int match = -1;
			if (payload[4] == wall_slot) match = 0;
			else if (payload[5] == wall_slot) match = 1;
			if (match < 0)
				return;
			memcpy(wall_rx_buf, payload + 6 + match * 121, 121);
			wall_rx_seq = seq;
			wall_rx_mask = 0x03u;
			wall_rx_fmt = GS_WALL_FMT_H4BPP;
			wall_fiducial_cmd = 0;
			wall_has_signal = 1;
			wall_last_rx_ms = sim_ms;
			wall_rx_frames++;
			wall_commit_now = 1;
			if (link_taskid != INVALID_TASK_ID)
				tmos_set_event(link_taskid, EVT_WALL_COMMIT);
		} else if (sub == 1) {
			/* 4-badge 1bpp (250 B) */
			if (len < 250)
				return;
			int match = -1;
			for (int k = 0; k < 4; k++) {
				if (payload[4 + k] == wall_slot) {
					match = k;
					break;
				}
			}
			if (match < 0)
				return;
			const uint8_t *bits = payload + 8;
			int base = match * 484;
			memset(wall_rx_buf, 0, 61);
			for (int i = 0; i < 484; i++) {
				int sb = base + i;
				if (bits[sb >> 3] & (1u << (sb & 7)))
					wall_rx_buf[i >> 3] |= (uint8_t)(1u << (i & 7));
			}
			wall_rx_seq = seq;
			wall_rx_mask = 0x03u;
			wall_rx_fmt = GS_WALL_FMT_1BPP;
			wall_fiducial_cmd = 0;
			wall_has_signal = 1;
			wall_last_rx_ms = sim_ms;
			wall_rx_frames++;
			wall_commit_now = 1;
			if (link_taskid != INVALID_TASK_ID)
				tmos_set_event(link_taskid, EVT_WALL_COMMIT);
		} else if (sub == 3) {
			/* Broadcast fiducial/control command (8 B) */
			if (len < 8)
				return;
			uint8_t cmd = payload[4];
			uint8_t arg = payload[5];
			if (cmd <= 4) {
				wall_fiducial_cmd = cmd;
				wall_fiducial_arg = arg;
				if (cmd == 0) {
					wall_has_signal = 0;
					wall_commit_now = 0;
				} else {
					wall_has_signal = 1;
					wall_last_rx_ms = sim_ms;
					wall_commit_now = 1;
				}
				if (link_taskid != INVALID_TASK_ID)
					tmos_set_event(link_taskid, EVT_WALL_COMMIT);
			} else if (cmd == 5) {
				wall_ota_ch = payload[6];
				wall_ota_phy = payload[7];
				wall_ota_pending = 1;
				if (link_taskid != INVALID_TASK_ID)
					tmos_set_event(link_taskid, EVT_WALL_COMMIT);
			} else if (cmd == 6) {
				/* ALOHA JOIN_OPEN: pick random backoff and send JOIN_REQ if not joined */
				uint8_t epoch = payload[5];
				if (epoch != 0 && epoch != wall_joined_epoch) {
					wall_join_req_epoch = epoch;
					uint32_t d = (uint32_t)(((tmos_rand() ^ my_mac[0] ^ (my_mac[1] << 3)) & 0xBFu) + 24u);
					if (link_taskid != INVALID_TASK_ID)
						tmos_start_task(link_taskid, EVT_WALL_JOIN_TX, d);
				}
			}
		} else if (sub == 5) {
			/* ALOHA JOIN_ASSIGN (12 B): ['W','L',0xC5,seq,epoch,slot,mac[6]] */
			if (len < 12)
				return;
			uint8_t epoch = payload[4];
			uint8_t assigned_slot = payload[5];
			if (memcmp(payload + 6, my_mac, 6) == 0) {
				wall_slot = (uint8_t)(assigned_slot % BLELINK_WALL_MAX_SLOTS);
				wall_joined_epoch = epoch;
				wall_join_req_epoch = 0;
				if (link_taskid != INVALID_TASK_ID)
					tmos_stop_task(link_taskid, EVT_WALL_JOIN_TX);
				wall_rx_mask = 0;
				wall_fiducial_cmd = 0;
				wall_has_signal = 0;
				wall_commit_now = 0;
				wall_hud_timer = WALL_HUD_FRAMES;
				wall_join_hud_pending = 1;
				if (link_taskid != INVALID_TASK_ID)
					tmos_set_event(link_taskid, EVT_WALL_COMMIT);
			}
		}
	}
}

uint8_t ble_link_unit_count(void)
{
	return total_units;
}

uint8_t ble_link_my_slot(void)
{
	if (active_mode == BLELINK_WALL)
		return wall_slot;
	return current_slot();
}

uint8_t ble_link_wall_slot(void)
{
	return wall_slot;
}

uint32_t ble_link_wall_frames(void)
{
	return wall_rx_frames;
}

int8_t ble_link_rssi_dbm(void)
{
	return strongest_rssi;
}

void ble_link_arc_range(int8_t *rmin, int8_t *rmax, uint8_t *prox)
{
	if (rmin) *rmin = (int8_t)(arc_rssi_min_q4 >> 4);
	if (rmax) *rmax = (int8_t)(arc_rssi_max_q4 >> 4);
	if (prox) *prox = arc_prox;
}

uint8_t ble_link_id_overlay_active(void)
{
	return slot_hud_timer > 0 ? 1 : 0;
}

uint8_t ble_link_opt_is_scanner(void)
{
	return (active_mode == BLELINK_OPTICAL && opt_is_scanner) ? 1 : 0;
}
