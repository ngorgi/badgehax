#include "CH58xBLE_LIB.h"
#include "CH58x_common.h"
#include "setup.h"

/* Pure proprietary RF_PHY radio manager (no BLE GATT / Peripheral / Central). */

#define RF_MODE_OFF          (0)
#define RF_MODE_LINK         (1)
#define RF_MODE_WALL_RX      (2)
#define RF_MODE_WALL_TX      (3)
#define RF_MODE_WALL_JOIN_RX (4)

#define RF_EVT_RX            (1 << 0)
#define RF_EVT_TX            (1 << 1)
#define RF_EVT_WALL_NEXT     (1 << 2)

#define WALL_RF_CHANNEL      (23)          /* 2452 MHz (between Wi-Fi ch 6 & 11) */
#define WALL_RF_ACCESS_ADDR  (0x5246574Cu) /* "RFWL" */
#define WALL_RF_HDR_BYTES    (5)
#define WALL_RF_HALF0_BYTES  (182)
#define WALL_RF_HALF1_BYTES  (181)         /* 182 + 181 = 363 B (6bpp frame in 2 pkts) */
#define WALL_RF_4BPP_BYTES   (242)         /* 5 + 242 = 247 B <= 251 (4bpp in 1 pkt) */
#define WALL_RF_HALF0_LEN    (WALL_RF_HDR_BYTES + WALL_RF_HALF0_BYTES) /* 187 B */
#define WALL_RF_HALF1_LEN    (WALL_RF_HDR_BYTES + WALL_RF_HALF1_BYTES) /* 186 B */
#define WALL_RF_4BPP_LEN     (WALL_RF_HDR_BYTES + WALL_RF_4BPP_BYTES)  /* 247 B */

static uint8_t rf_mode = RF_MODE_OFF;
static uint8 link_taskid = INVALID_TASK_ID;
static ble_link_rx_cb_t link_rx_cb = NULL;
static ble_wall_rx_cb_t wall_rx_cb = NULL;
static ble_wall_join_cb_t wall_join_cb = NULL;

static uint32_t link_rx_all_cnt = 0;
static uint32_t link_rx_bl_cnt = 0;
static uint8_t link_last_disc_rc = 0xFF;
static uint8_t link_last_adv_rc = 0xFF;

static uint8_t rf_tx_buf[252];
static uint8_t rf_tx_len = 0;
static uint16_t rf_link_tx_base_ticks = 40;

static uint8_t wall_tx_half1[WALL_RF_HALF1_BYTES];
static uint8_t wall_tx_slot = 0;
static uint8_t wall_tx_seq = 0;
static uint8_t wall_tx_half1_pending = 0;
static uint8_t wall_tx_busy = 0;
static uint8_t wall_rf_phy = 3; /* 0=1M, 1=2M, 2=Coded S8, 3=Coded S2 (default: Coded S2 FEC) */
static uint8_t wall_rf_channel = WALL_RF_CHANNEL;
static uint8_t wall_rf_gap_ticks = 2;

static uint8_t wall_cmd_buf[16];
static uint8_t wall_cmd_len = 0;
static uint8_t wall_cmd_rem = 0;
static uint8_t wall_cmd_enter_join_rx = 0;

static void wall_send_half1(void)
{
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = (uint8_t)((1u << 6) | (wall_tx_slot & 0x1Fu));
	rf_tx_buf[3] = wall_tx_seq;
	rf_tx_buf[4] = 0;
	tmos_memcpy(rf_tx_buf + WALL_RF_HDR_BYTES, wall_tx_half1, WALL_RF_HALF1_BYTES);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, WALL_RF_HALF1_LEN, 0xAA, 0xFF);
	if (link_last_adv_rc != 0)
		wall_tx_busy = 0;
}

static void rf_status_cb(uint8_t sta, uint8_t rsr, uint8_t *rxBuf)
{
	if (rf_mode == RF_MODE_OFF)
		return;

	if (rf_mode == RF_MODE_WALL_RX) {
		if (sta == RX_MODE_RX_DATA) {
			link_rx_all_cnt++;
			if ((rsr & 0x03) == 0 && rxBuf != NULL) {
				uint8_t plen = rxBuf[1];
				if (plen >= WALL_RF_HDR_BYTES && rxBuf[2] == 'W' && rxBuf[3] == 'L') {
					int8_t rssi = (int8_t)rxBuf[0];
					link_rx_bl_cnt++;
					if (wall_rx_cb)
						wall_rx_cb(rssi, rxBuf + 2, plen);
				}
			}
			tmos_set_event(link_taskid, RF_EVT_RX);
		} else if (sta == TX_MODE_TX_FINISH || sta == TX_MODE_TX_FAIL) {
			/* Return to RX immediately after sending ALOHA JOIN_REQ */
			tmos_set_event(link_taskid, RF_EVT_RX);
		}
		return;
	}

	if (rf_mode == RF_MODE_WALL_TX || rf_mode == RF_MODE_WALL_JOIN_RX) {
		if (sta == RX_MODE_RX_DATA && rf_mode == RF_MODE_WALL_JOIN_RX) {
			link_rx_all_cnt++;
			if ((rsr & 0x03) == 0 && rxBuf != NULL) {
				uint8_t plen = rxBuf[1];
				if (plen >= 10 && rxBuf[2] == 'W' && rxBuf[3] == 'L' && rxBuf[4] == 0xC4u) {
					int8_t rssi = (int8_t)rxBuf[0];
					link_rx_bl_cnt++;
					if (wall_join_cb)
						wall_join_cb(rssi, rxBuf[5], rxBuf + 6);
				}
			}
			tmos_set_event(link_taskid, RF_EVT_RX);
		} else if (sta == TX_MODE_TX_FINISH || sta == TX_MODE_TX_FAIL) {
			if (wall_tx_half1_pending) {
				tmos_start_task(link_taskid, RF_EVT_WALL_NEXT, wall_rf_gap_ticks);
			} else if (wall_cmd_rem > 0) {
				tmos_start_task(link_taskid, RF_EVT_WALL_NEXT, 16);
			} else {
				wall_tx_busy = 0;
				if (wall_cmd_enter_join_rx) {
					wall_cmd_enter_join_rx = 0;
					rf_mode = RF_MODE_WALL_JOIN_RX;
					tmos_set_event(link_taskid, RF_EVT_RX);
				} else if (rf_mode == RF_MODE_WALL_JOIN_RX) {
					tmos_set_event(link_taskid, RF_EVT_RX);
				}
			}
		}
		return;
	}

	if (sta == RX_MODE_RX_DATA) {
		link_rx_all_cnt++;
		if ((rsr & 0x03) == 0 && rxBuf != NULL) {
			int8_t rssi = (int8_t)rxBuf[0];
			uint8_t plen = rxBuf[1];
			if (plen >= 8 && rxBuf[2 + 6] == 'B' && rxBuf[2 + 7] == 'L') {
				link_rx_bl_cnt++;
				if (link_rx_cb)
					link_rx_cb(rxBuf + 2, rssi, rxBuf + 8, (uint8_t)(plen - 6));
			}
		}
		tmos_set_event(link_taskid, RF_EVT_RX);
	} else if (sta == TX_MODE_TX_FINISH || sta == TX_MODE_TX_FAIL) {
		tmos_set_event(link_taskid, RF_EVT_RX);
	}
}

static uint16 link_rf_task(uint8 task_id, uint16 events)
{
	(void)task_id;
	if (events & SYS_EVENT_MSG) {
		uint8 *pMsg = tmos_msg_receive(link_taskid);
		if (pMsg)
			tmos_msg_deallocate(pMsg);
		return events ^ SYS_EVENT_MSG;
	}
	if (events & RF_EVT_RX) {
		if (rf_mode == RF_MODE_LINK || rf_mode == RF_MODE_WALL_RX || rf_mode == RF_MODE_WALL_JOIN_RX) {
			RF_Shut();
			link_last_disc_rc = RF_Rx(NULL, 0, 0xFF, 0xFF);
			if (link_last_disc_rc != 0)
				tmos_start_task(link_taskid, RF_EVT_RX, 8);
		}
		return events ^ RF_EVT_RX;
	}
	if (events & RF_EVT_TX) {
		if (rf_mode == RF_MODE_LINK) {
			RF_Shut();
			link_last_adv_rc = RF_Tx(rf_tx_buf, rf_tx_len, 0xAA, 0xFF);
			if (link_last_adv_rc != 0)
				tmos_set_event(link_taskid, RF_EVT_RX);
			uint16_t jitter = (uint16_t)(tmos_rand() & 0x3Fu);
			tmos_start_task(link_taskid, RF_EVT_TX, (uint32_t)rf_link_tx_base_ticks + jitter);
		}
		return events ^ RF_EVT_TX;
	}
	if (events & RF_EVT_WALL_NEXT) {
		if (rf_mode == RF_MODE_WALL_TX || rf_mode == RF_MODE_WALL_JOIN_RX) {
			if (wall_tx_half1_pending) {
				wall_tx_half1_pending = 0;
				wall_send_half1();
			} else if (wall_cmd_rem > 0) {
				wall_cmd_rem--;
				tmos_memcpy(rf_tx_buf, wall_cmd_buf, wall_cmd_len);
				RF_Shut();
				link_last_adv_rc = RF_Tx(rf_tx_buf, wall_cmd_len, 0xAA, 0xFF);
				if (link_last_adv_rc != 0) {
					wall_cmd_rem = 0;
					wall_tx_busy = 0;
				}
			} else {
				wall_tx_busy = 0;
			}
		}
		return events ^ RF_EVT_WALL_NEXT;
	}
	return 0;
}

void ble_link_radio_init(ble_link_rx_cb_t cb)
{
	link_rx_cb = cb;
	link_taskid = TMOS_ProcessEventRegister(link_rf_task);
}

void ble_rf_link_start_cfg(const uint8_t *payload, uint8_t len,
                           uint8_t phy, uint8_t channel,
                           uint32_t access_addr, uint16_t tx_period_ticks)
{
	rfConfig_t rf_cfg;
	uint8_t mac[6];

	if (len > (uint8_t)(sizeof(rf_tx_buf) - 6))
		len = (uint8_t)(sizeof(rf_tx_buf) - 6);

	if (rf_mode >= RF_MODE_WALL_RX)
		ble_rf_wall_stop();

	link_rx_all_cnt = 0;
	link_rx_bl_cnt = 0;
	rf_link_tx_base_ticks = tx_period_ticks ? tx_period_ticks : 40u;

	GetMACAddress(mac);
	tmos_memcpy(rf_tx_buf, mac, 6);
	tmos_memcpy(rf_tx_buf + 6, payload, len);
	rf_tx_len = (uint8_t)(6 + len);

	tmos_memset(&rf_cfg, 0, sizeof(rf_cfg));
	rf_cfg.LLEMode = LLE_MODE_BASIC | LLE_WHITENING_ON | ((phy & 3u) << 4);
	rf_cfg.Channel = (uint8_t)(channel <= 39 ? channel : 17);
	rf_cfg.accessAddress = access_addr;
	rf_cfg.CRCInit = 0x555555u;
	rf_cfg.rfStatusCB = rf_status_cb;
	rf_cfg.RxMaxlen = 64;
	rf_cfg.TxMaxlen = 64;

	RF_Shut();
	link_last_adv_rc = RF_Config(&rf_cfg);
	link_last_disc_rc = 0xFF;
	rf_mode = RF_MODE_LINK;

	if (link_taskid != INVALID_TASK_ID) {
		tmos_set_event(link_taskid, RF_EVT_RX);
		uint16_t init_d = (uint16_t)(16u + ((tmos_rand() ^ mac[0] ^ (mac[1] << 2)) & 0x3Fu));
		tmos_start_task(link_taskid, RF_EVT_TX, init_d);
	}
}

void ble_rf_link_start(const uint8_t *payload, uint8_t len)
{
	/* ARC / OPTICAL: 2 Mbps RF_PHY on ch 17 (2440 MHz) */
	ble_rf_link_start_cfg(payload, len, 1u, 17u, 0x52464152u, 40u);
}

void ble_rf_link_update(const uint8_t *payload, uint8_t len)
{
	if (rf_mode != RF_MODE_LINK)
		return;
	if (len > (uint8_t)(32 - 6))
		len = (uint8_t)(32 - 6);
	tmos_memcpy(rf_tx_buf + 6, payload, len);
	rf_tx_len = (uint8_t)(6 + len);
}

void ble_rf_link_stop(void)
{
	if (rf_mode != RF_MODE_LINK)
		return;
	rf_mode = RF_MODE_OFF;
	if (link_taskid != INVALID_TASK_ID) {
		tmos_stop_task(link_taskid, RF_EVT_RX);
		tmos_stop_task(link_taskid, RF_EVT_TX);
	}
	RF_Shut();
}

void ble_rf_wall_init(ble_wall_rx_cb_t cb)
{
	wall_rx_cb = cb;
}

void ble_rf_wall_set_join_cb(ble_wall_join_cb_t cb)
{
	wall_join_cb = cb;
}

void ble_rf_wall_config(uint8_t phy, uint8_t channel, uint8_t gap_ticks)
{
	if (phy <= 3)
		wall_rf_phy = phy;
	if (channel <= 39)
		wall_rf_channel = channel;
	if (gap_ticks >= 1 && gap_ticks <= 15)
		wall_rf_gap_ticks = gap_ticks;
}

void ble_rf_wall_start(uint8_t is_tx)
{
	rfConfig_t rf_cfg;

	if (rf_mode == RF_MODE_LINK)
		ble_rf_link_stop();
	else if (rf_mode >= RF_MODE_WALL_RX)
		ble_rf_wall_stop();

	link_rx_all_cnt = 0;
	link_rx_bl_cnt = 0;
	wall_tx_half1_pending = 0;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 0;

	tmos_memset(&rf_cfg, 0, sizeof(rf_cfg));
	rf_cfg.LLEMode = LLE_MODE_BASIC | LLE_WHITENING_ON | ((wall_rf_phy & 3u) << 4);
	rf_cfg.Channel = wall_rf_channel;
	rf_cfg.accessAddress = WALL_RF_ACCESS_ADDR;
	rf_cfg.CRCInit = 0x555555u;
	rf_cfg.rfStatusCB = rf_status_cb;
	rf_cfg.RxMaxlen = 251;
	rf_cfg.TxMaxlen = 251;

	RF_Shut();
	link_last_adv_rc = RF_Config(&rf_cfg);
	link_last_disc_rc = 0xFF;
	rf_mode = is_tx ? RF_MODE_WALL_TX : RF_MODE_WALL_RX;

	if (!is_tx && link_taskid != INVALID_TASK_ID)
		tmos_set_event(link_taskid, RF_EVT_RX);
}

void ble_rf_wall_stop(void)
{
	if (rf_mode < RF_MODE_WALL_RX)
		return;
	rf_mode = RF_MODE_OFF;
	wall_tx_half1_pending = 0;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 0;
	if (link_taskid != INVALID_TASK_ID) {
		tmos_stop_task(link_taskid, RF_EVT_RX);
		tmos_stop_task(link_taskid, RF_EVT_TX);
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	}
	RF_Shut();
}

static void wall_ensure_tx_mode(void)
{
	if (rf_mode == RF_MODE_WALL_JOIN_RX) {
		rf_mode = RF_MODE_WALL_TX;
		if (link_taskid != INVALID_TASK_ID)
			tmos_stop_task(link_taskid, RF_EVT_RX);
	}
}

void ble_rf_wall_tx_frame(uint8_t slot, uint8_t seq, const uint8_t *px363)
{
	if (rf_mode < RF_MODE_WALL_TX || !px363)
		return;
	wall_ensure_tx_mode();
	tmos_memcpy(wall_tx_half1, px363 + WALL_RF_HALF0_BYTES, WALL_RF_HALF1_BYTES);
	wall_tx_slot = (uint8_t)(slot & 0x1Fu);
	wall_tx_seq = seq;
	wall_tx_half1_pending = 1;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 1;
	if (link_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = (uint8_t)(slot & 0x1Fu); /* kind = 0 */
	rf_tx_buf[3] = seq;
	rf_tx_buf[4] = 0;
	tmos_memcpy(rf_tx_buf + WALL_RF_HDR_BYTES, px363, WALL_RF_HALF0_BYTES);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, WALL_RF_HALF0_LEN, 0xAA, 0xFF);
	if (link_last_adv_rc != 0) {
		wall_tx_half1_pending = 0;
		wall_tx_busy = 0;
	}
}

void ble_rf_wall_tx_frame4(uint8_t slot, uint8_t seq, const uint8_t *px242)
{
	if (rf_mode < RF_MODE_WALL_TX || !px242)
		return;
	wall_ensure_tx_mode();
	wall_tx_half1_pending = 0;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 1;
	if (link_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = (uint8_t)((2u << 6) | (slot & 0x1Fu)); /* kind = 2: 1-pkt 4bpp */
	rf_tx_buf[3] = seq;
	rf_tx_buf[4] = 0;
	tmos_memcpy(rf_tx_buf + WALL_RF_HDR_BYTES, px242, WALL_RF_4BPP_BYTES);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, WALL_RF_4BPP_LEN, 0xAA, 0xFF);
	if (link_last_adv_rc != 0)
		wall_tx_busy = 0;
}

void ble_rf_wall_tx_frame2(uint8_t seq, uint8_t s0, const uint8_t *px0_121,
                           uint8_t s1, const uint8_t *px1_121)
{
	if (rf_mode < RF_MODE_WALL_TX || !px0_121 || !px1_121)
		return;
	wall_ensure_tx_mode();
	wall_tx_half1_pending = 0;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 1;
	if (link_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = 0xC0u; /* kind = 3, sub = 0: 2-badge 2bpp */
	rf_tx_buf[3] = seq;
	rf_tx_buf[4] = s0;
	rf_tx_buf[5] = s1;
	tmos_memcpy(rf_tx_buf + 6, px0_121, 121);
	tmos_memcpy(rf_tx_buf + 6 + 121, px1_121, 121);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, 248, 0xAA, 0xFF);
	if (link_last_adv_rc != 0)
		wall_tx_busy = 0;
}

void ble_rf_wall_tx_frame_h4(uint8_t seq, uint8_t s0, const uint8_t *px0_121,
                             uint8_t s1, const uint8_t *px1_121)
{
	if (rf_mode < RF_MODE_WALL_TX || !px0_121 || !px1_121)
		return;
	wall_ensure_tx_mode();
	wall_tx_half1_pending = 0;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 1;
	if (link_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = 0xC2u; /* kind = 3, sub = 2: 2-badge 22x11 4bpp */
	rf_tx_buf[3] = seq;
	rf_tx_buf[4] = s0;
	rf_tx_buf[5] = s1;
	tmos_memcpy(rf_tx_buf + 6, px0_121, 121);
	tmos_memcpy(rf_tx_buf + 6 + 121, px1_121, 121);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, 248, 0xAA, 0xFF);
	if (link_last_adv_rc != 0)
		wall_tx_busy = 0;
}

void ble_rf_wall_tx_frame1(uint8_t seq, const uint8_t slots4[4], const uint8_t *bits242)
{
	if (rf_mode < RF_MODE_WALL_TX || !slots4 || !bits242)
		return;
	wall_ensure_tx_mode();
	wall_tx_half1_pending = 0;
	wall_cmd_rem = 0;
	wall_cmd_enter_join_rx = 0;
	wall_tx_busy = 1;
	if (link_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = 0xC1u; /* kind = 3, sub = 1: 4-badge 1bpp */
	rf_tx_buf[3] = seq;
	rf_tx_buf[4] = slots4[0];
	rf_tx_buf[5] = slots4[1];
	rf_tx_buf[6] = slots4[2];
	rf_tx_buf[7] = slots4[3];
	tmos_memcpy(rf_tx_buf + 8, bits242, 242);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, 250, 0xAA, 0xFF);
	if (link_last_adv_rc != 0)
		wall_tx_busy = 0;
}

static void wall_send_cmd_buf(uint8_t len, uint8_t repeat, uint8_t enter_join_rx)
{
	wall_tx_half1_pending = 0;
	wall_cmd_len = len;
	wall_cmd_rem = (repeat > 1) ? (uint8_t)(repeat - 1u) : 0u;
	wall_cmd_enter_join_rx = enter_join_rx;
	wall_tx_busy = 1;
	if (link_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_taskid, RF_EVT_WALL_NEXT);
	tmos_memcpy(rf_tx_buf, wall_cmd_buf, len);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, len, 0xAA, 0xFF);
	if (link_last_adv_rc != 0) {
		wall_cmd_rem = 0;
		wall_cmd_enter_join_rx = 0;
		wall_tx_busy = 0;
	}
}

void ble_rf_wall_tx_cmd(uint8_t seq, uint8_t cmd, uint8_t arg,
                        uint8_t next_ch, uint8_t next_phy, uint8_t repeat)
{
	if (rf_mode < RF_MODE_WALL_TX)
		return;
	wall_ensure_tx_mode();
	wall_cmd_buf[0] = 'W';
	wall_cmd_buf[1] = 'L';
	wall_cmd_buf[2] = 0xC3u; /* kind = 3, sub = 3: broadcast fiducial/control cmd */
	wall_cmd_buf[3] = seq;
	wall_cmd_buf[4] = cmd;
	wall_cmd_buf[5] = arg;
	wall_cmd_buf[6] = next_ch;
	wall_cmd_buf[7] = next_phy;
	wall_send_cmd_buf(8, repeat, 0);
}

void ble_rf_wall_tx_join_open(uint8_t seq, uint8_t epoch, uint8_t repeat)
{
	if (rf_mode < RF_MODE_WALL_TX)
		return;
	rf_mode = RF_MODE_WALL_TX;
	wall_cmd_buf[0] = 'W';
	wall_cmd_buf[1] = 'L';
	wall_cmd_buf[2] = 0xC3u;
	wall_cmd_buf[3] = seq;
	wall_cmd_buf[4] = 6u; /* JOIN_OPEN */
	wall_cmd_buf[5] = epoch;
	wall_cmd_buf[6] = 0xFF;
	wall_cmd_buf[7] = 0xFF;
	wall_send_cmd_buf(8, repeat, 1);
}

void ble_rf_wall_tx_join_assign(uint8_t seq, uint8_t epoch, uint8_t slot,
                                const uint8_t mac[6], uint8_t repeat)
{
	if (rf_mode < RF_MODE_WALL_TX || !mac)
		return;
	rf_mode = RF_MODE_WALL_TX;
	wall_cmd_buf[0] = 'W';
	wall_cmd_buf[1] = 'L';
	wall_cmd_buf[2] = 0xC5u; /* kind = 3, sub = 5: JOIN_ASSIGN */
	wall_cmd_buf[3] = seq;
	wall_cmd_buf[4] = epoch;
	wall_cmd_buf[5] = slot;
	tmos_memcpy(wall_cmd_buf + 6, mac, 6);
	wall_send_cmd_buf(12, repeat, 1);
}

void ble_rf_wall_rx_send_join(uint8_t epoch, const uint8_t mac[6])
{
	if (rf_mode != RF_MODE_WALL_RX || !mac)
		return;
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = 0xC4u; /* kind = 3, sub = 4: JOIN_REQ */
	rf_tx_buf[3] = epoch;
	tmos_memcpy(rf_tx_buf + 4, mac, 6);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, 10, 0xAA, 0xFF);
	if (link_last_adv_rc != 0 && link_taskid != INVALID_TASK_ID)
		tmos_set_event(link_taskid, RF_EVT_RX);
}

void ble_rf_wall_tx_commit(uint8_t seq)
{
	(void)seq;
}

uint8_t ble_rf_wall_tx_busy(void)
{
	return wall_tx_busy;
}

void ble_link_radio_stats(uint32_t *all_rx, uint32_t *bl_rx, uint8_t *disc_rc, uint8_t *adv_rc)
{
	if (all_rx) *all_rx = link_rx_all_cnt;
	if (bl_rx) *bl_rx = link_rx_bl_cnt;
	if (disc_rc) *disc_rc = link_last_disc_rc;
	if (adv_rc) *adv_rc = link_last_adv_rc;
}

void ble_link_get_mac(uint8_t mac[6])
{
	GetMACAddress(mac);
}
