#include "CH58xBLE_LIB.h"
#include "setup.h"
#include "../config.h"
#include "../legacyctrl.h"

#define ADV_UUID    (0xFEE0)

static uint8 taskid = INVALID_TASK_ID;

typedef struct
{
	uint16 connHandle; // Connection handle of current connection
	uint16 connInterval;
	uint16 connSlaveLatency;
	uint16 connTimeout;
} peripheralConnItem_t;

#define SBP_PARAM_UPDATE_DELAY 1600 // Parameter update delay (unit of 0.625ms)
#define SLAVE_LATENCY       0

#define MIN_ADV_INTERVAL    100 // Advertising interval (units of 0.625ms)
#define MAX_ADV_INTERVAL    200 // Advertising interval (units of 0.625ms)

#define MIN_CONN_INTERVAL   20 // Connection interval (units of 1.25ms)
#define MAX_CONN_INTERVAL   100 // Connection interval (units of 1.25ms)

#define CONN_TIMEOUT        100 // Supervision timeout (units of 10ms)

// GAP - Advertisement data (max size = 31 bytes)
// keep short, save energy, save the planet
static uint8 advertData[] = {
	0x02, // section length
	GAP_ADTYPE_FLAGS,
	GAP_ADTYPE_FLAGS_GENERAL | GAP_ADTYPE_FLAGS_BREDR_NOT_SUPPORTED,

	// advertise UUID
	0x03, // section length
	GAP_ADTYPE_16BIT_MORE,
	LO_UINT16(ADV_UUID),
	HI_UINT16(ADV_UUID)
};

// Connection item list
static peripheralConnItem_t conn_list;
static uint8_t ble_adv_allowed = 0;
static uint8_t link_scanning = 0;
#define RF_MODE_OFF     (0)
#define RF_MODE_LINK    (1)
#define RF_MODE_WALL_RX (2)
#define RF_MODE_WALL_TX (3)
static uint8_t rf_mode = RF_MODE_OFF;

static void initConn(peripheralConnItem_t *conn)
{
	conn->connHandle = GAP_CONNHANDLE_INIT;
	conn->connInterval = 0;
	conn->connSlaveLatency = 0;
	conn->connTimeout = 0;
}

static void processTMOSMsg(tmos_event_hdr_t *pMsg)
{
	switch(pMsg->event) {
		default:
			break;
	}
}

static void enable_advertising(uint8_t enable)
{
	GAPRole_SetParameter(GAPROLE_ADVERT_ENABLED, sizeof(uint8), &enable);
}

static void link_onEstablished(gapRoleEvent_t *pe)
{
	gapEstLinkReqEvent_t *e = (gapEstLinkReqEvent_t *)pe;

	// If already connected
	if(conn_list.connHandle != GAP_CONNHANDLE_INIT) {
		// Only allow 1 connection, so the new connection will be dropped:
		GAPRole_TerminateLink(e->connectionHandle);
		GAPRole_PeripheralConnParamUpdateReq(e->connectionHandle,
					MIN_CONN_INTERVAL,
					MAX_CONN_INTERVAL,
					SLAVE_LATENCY,
					CONN_TIMEOUT,
					taskid);
		return;
	}
	conn_list.connHandle = e->connectionHandle;
	conn_list.connInterval = e->connInterval;
	conn_list.connSlaveLatency = e->connLatency;
	conn_list.connTimeout = e->connTimeout;
	enable_advertising(FALSE);
}

static void link_onTerminated(gapRoleEvent_t *pe)
{
	gapTerminateLinkEvent_t *event = (gapTerminateLinkEvent_t *)pe;
	GAPRole_TerminateLink(pe->linkCmpl.connectionHandle);
	legacy_reset_auth(); //clears authorised flag on disconnect
	if (ble_adv_allowed || link_scanning)
		enable_advertising(TRUE);

	if(event->connectionHandle == conn_list.connHandle) {
		conn_list.connHandle = GAP_CONNHANDLE_INIT;
		conn_list.connInterval = 0;
		conn_list.connSlaveLatency = 0;
		conn_list.connTimeout = 0;
	} else {
		// Requested connection is not existed in connection list
	}
}

static void gap_onParamUpdate(uint16 connHandle, uint16 connInterval,
				uint16 connSlaveLatency, uint16 connTimeout)
{
	conn_list.connHandle = connHandle;
	conn_list.connInterval = connInterval;
	conn_list.connSlaveLatency = connSlaveLatency;
	conn_list.connTimeout = connTimeout;
}

static void gap_onStateChange(gapRole_States_t newState, gapRoleEvent_t *pEvent)
{
	switch(newState & GAPROLE_STATE_ADV_MASK) {
	case GAPROLE_ADVERTISING:
		if(pEvent->gap.opcode == GAP_LINK_TERMINATED_EVENT) {
			link_onTerminated(pEvent);
		}
		break;

	case GAPROLE_CONNECTED:
		if(pEvent->gap.opcode == GAP_LINK_ESTABLISHED_EVENT) {
			link_onEstablished(pEvent);
		}
		break;

	case GAPROLE_WAITING:
		if(pEvent->gap.opcode == GAP_LINK_TERMINATED_EVENT) {
			link_onTerminated(pEvent);
		} else {
			// refer to pEvent->gap.opcode
		}
		break;

	default:
		break;
	}
}

// GAP Role Callbacks
static gapRolesCBs_t gap_handlers = {
	gap_onStateChange,
	NULL,
	gap_onParamUpdate
};

// Broadcast Callbacks
static gapRolesBroadcasterCBs_t broadcast_handlers = {
	NULL,
	NULL
};

// GAP Bond Manager Callbacks
static gapBondCBs_t bond_managers = {
	NULL,
	NULL
};


static uint16 peripheral_task(uint8 task_id, uint16 events)
{
	if(events & SYS_EVENT_MSG) { // Handle BLE stack message
		uint8 *pMsg = tmos_msg_receive(taskid);
		if(pMsg) {
			processTMOSMsg((tmos_event_hdr_t *)pMsg);
			tmos_msg_deallocate(pMsg);
		}
		return (events ^ SYS_EVENT_MSG);
	}

	return 0;
}

void ble_enable_advertise()
{
	if (rf_mode == RF_MODE_LINK)
		ble_rf_link_stop();
	else if (rf_mode >= RF_MODE_WALL_RX)
		ble_rf_wall_stop();
	ble_adv_allowed = 1;
	enable_advertising(TRUE);
}

void ble_disable_advertise()
{
	ble_adv_allowed = 0;
	enable_advertising(FALSE);
	if (conn_list.connHandle != GAP_CONNHANDLE_INIT)
		GAPRole_TerminateLink(conn_list.connHandle);
}

// len should not exceed 20 chars excluding null-terminate char. Otherwise it
// will be trimmed off and return -1
static int setup_scan_rsp(char *name, uint8_t len)
{
	int ret = 0;
	// GAP - SCAN RSP data (max size = 31 bytes)
	uint8_t scanRspData[31] = {
		// connection interval range
		0x05, // length of this section
		GAP_ADTYPE_SLAVE_CONN_INTERVAL_RANGE,
		LO_UINT16(MIN_CONN_INTERVAL),
		HI_UINT16(MIN_CONN_INTERVAL),
		LO_UINT16(MAX_CONN_INTERVAL),
		HI_UINT16(MAX_CONN_INTERVAL),

		// Tx power level
		0x02, // length of this data
		GAP_ADTYPE_POWER_LEVEL,
		9, // 9dBm

		len + 1,
		GAP_ADTYPE_LOCAL_NAME_COMPLETE,
	};
	
	if (len < (31 - 11)) {
		tmos_memcpy(&scanRspData[11], name, len);
		ret = -1;
	} else {
		tmos_memcpy(&scanRspData[11], name, 20);
	}
	int total_len = 11 + len;
	tmos_memset(&scanRspData[total_len], 0, 31 - total_len);
	GAPRole_SetParameter(GAPROLE_SCAN_RSP_DATA, total_len, scanRspData);
	return ret;
}

static void gap_init()
{
	GAPRole_PeripheralInit();
	GAPRole_CentralInit(); /* must run before PeripheralStartDevice() calls GAP_DeviceInit() */

	uint16_t min_interval = 6;
	uint16_t max_interval = 500;

	// Set the GAP Role Parameters
	setup_scan_rsp(badge_cfg.ble_devname, 20);
	GAPRole_SetParameter(GAPROLE_ADVERT_DATA, sizeof(advertData), advertData);
	GAPRole_SetParameter(GAPROLE_MIN_CONN_INTERVAL, sizeof(uint16), &min_interval);
	GAPRole_SetParameter(GAPROLE_MAX_CONN_INTERVAL, sizeof(uint16), &max_interval);
	
	// Set the GAP Characteristics
	GGS_SetParameter(GGS_DEVICE_NAME_ATT, 20,
				badge_cfg.ble_devname);
	GAP_SetParamValue(TGAP_DISC_ADV_INT_MIN, MIN_ADV_INTERVAL);
	GAP_SetParamValue(TGAP_DISC_ADV_INT_MAX, MAX_ADV_INTERVAL);

	static uint32 passkey = 0; // passkey "000000"
	static uint8  pairMode = GAPBOND_PAIRING_MODE_NO_PAIRING;
	static uint8  mitm = FALSE;
	static uint8  bonding = FALSE;
	static uint8  ioCap = GAPBOND_IO_CAP_DISPLAY_ONLY;
	GAPBondMgr_SetParameter(GAPBOND_PERI_DEFAULT_PASSCODE, sizeof(uint32), &passkey);
	GAPBondMgr_SetParameter(GAPBOND_PERI_PAIRING_MODE, sizeof(uint8), &pairMode);
	GAPBondMgr_SetParameter(GAPBOND_PERI_MITM_PROTECTION, sizeof(uint8), &mitm);
	GAPBondMgr_SetParameter(GAPBOND_PERI_IO_CAPABILITIES, sizeof(uint8), &ioCap);
	GAPBondMgr_SetParameter(GAPBOND_PERI_BONDING_ENABLED, sizeof(uint8), &bonding);

	GAPRole_BroadcasterSetCB(&broadcast_handlers);

	GGS_AddService(GATT_ALL_SERVICES);
	GATTServApp_AddService(GATT_ALL_SERVICES);
}

void peripheral_init()
{
	taskid = TMOS_ProcessEventRegister(peripheral_task);

	initConn(&conn_list);
	gap_init();

	GAPRole_PeripheralStartDevice(taskid, &bond_managers, &gap_handlers);
}

/* ------------------------------------------------------------------------- */
/* Badge-to-badge BLE beacon TX + passive observer scan (ARC / KOI POND)     */
/* ------------------------------------------------------------------------- */
static uint8 link_central_taskid = INVALID_TASK_ID;
static ble_link_rx_cb_t link_rx_cb = NULL;
static uint32_t link_rx_all_cnt = 0;
static uint32_t link_rx_bl_cnt = 0;
static uint8_t link_last_disc_rc = 0xFF;
static uint8_t link_last_adv_rc = 0xFF;

static void link_central_event_cb(gapRoleEvent_t *pEvent)
{
	if (!pEvent)
		return;

	if (pEvent->gap.opcode == GAP_DEVICE_INFO_EVENT) {
		link_rx_all_cnt++;
		const uint8_t *d = pEvent->deviceInfo.pEvtData;
		uint8_t dlen = pEvent->deviceInfo.dataLen;
		uint8_t i = 0;
		while (i + 1 < dlen) {
			uint8_t ad_len = d[i];
			if (ad_len == 0 || (uint16_t)i + 1u + ad_len > dlen)
				break;
			uint8_t ad_type = d[i + 1];
			if (ad_type == GAP_ADTYPE_MANUFACTURER_SPECIFIC && ad_len >= 5) {
				const uint8_t *m = d + i + 2;
				if (m[0] == 0xFF && m[1] == 0xFF && m[2] == 'B' && m[3] == 'L') {
					link_rx_bl_cnt++;
					if (link_rx_cb)
						link_rx_cb(pEvent->deviceInfo.addr,
						           pEvent->deviceInfo.rssi,
						           m + 2,
						           (uint8_t)(ad_len - 3));
				}
			}
			i += (uint8_t)(1 + ad_len);
		}
	} else if (pEvent->gap.opcode == GAP_DEVICE_DISCOVERY_EVENT) {
		if (link_scanning)
			link_last_disc_rc = GAPRole_CentralStartDiscovery(DEVDISC_MODE_ALL, FALSE, FALSE);
	}
}

static gapCentralRoleCB_t link_central_cbs = {
	NULL,
	link_central_event_cb,
	NULL,
};

#define RF_EVT_RX        (1 << 0)
#define RF_EVT_TX        (1 << 1)
#define RF_EVT_WALL_NEXT (1 << 2)

#define WALL_RF_CHANNEL     (23)          /* 2452 MHz (between Wi-Fi ch 6 & 11; isolated from ARC ch 17) */
#define WALL_RF_ACCESS_ADDR (0x5246574Cu) /* "RFWL" */
#define WALL_RF_HDR_BYTES   (5)
#define WALL_RF_HALF0_BYTES (182)
#define WALL_RF_HALF1_BYTES (181)         /* 182 + 181 = 363 B (6bpp frame in 2 packets) */
#define WALL_RF_4BPP_BYTES  (242)         /* 5 + 242 = 247 B <= 251 (4bpp frame in 1 packet) */
#define WALL_RF_HALF0_LEN   (WALL_RF_HDR_BYTES + WALL_RF_HALF0_BYTES) /* 187 B */
#define WALL_RF_HALF1_LEN   (WALL_RF_HDR_BYTES + WALL_RF_HALF1_BYTES) /* 186 B */
#define WALL_RF_4BPP_LEN    (WALL_RF_HDR_BYTES + WALL_RF_4BPP_BYTES)  /* 247 B */

static uint8_t rf_tx_buf[252];
static uint8_t rf_tx_len = 0;
static ble_wall_rx_cb_t wall_rx_cb = NULL;
static uint8_t wall_tx_half1[WALL_RF_HALF1_BYTES];
static uint8_t wall_tx_slot = 0;
static uint8_t wall_tx_seq = 0;
static uint8_t wall_tx_half1_pending = 0;
static uint8_t wall_tx_busy = 0;
static uint8_t wall_rf_phy = 3; /* 0=1M, 1=2M, 2=Coded S8, 3=Coded S2 (default: Coded S2 FEC) */
static uint8_t wall_rf_channel = WALL_RF_CHANNEL;
static uint8_t wall_rf_gap_ticks = 2;

static void wall_send_half1(void)
{
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = (uint8_t)((1u << 6) | (wall_tx_slot & 0x0Fu));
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
			tmos_set_event(link_central_taskid, RF_EVT_RX);
		}
		return;
	}

	if (rf_mode == RF_MODE_WALL_TX) {
		if (sta == TX_MODE_TX_FINISH || sta == TX_MODE_TX_FAIL) {
			if (wall_tx_half1_pending)
				/* wall_rf_gap_ticks TMOS ticks guarantees RX re-arm gap */
				tmos_start_task(link_central_taskid, RF_EVT_WALL_NEXT, wall_rf_gap_ticks);
			else
				wall_tx_busy = 0;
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
		tmos_set_event(link_central_taskid, RF_EVT_RX);
	} else if (sta == TX_MODE_TX_FINISH || sta == TX_MODE_TX_FAIL) {
		tmos_set_event(link_central_taskid, RF_EVT_RX);
	}
}

static uint16 link_central_task(uint8 task_id, uint16 events)
{
	(void)task_id;
	if (events & SYS_EVENT_MSG) {
		uint8 *pMsg = tmos_msg_receive(link_central_taskid);
		if (pMsg)
			tmos_msg_deallocate(pMsg);
		return events ^ SYS_EVENT_MSG;
	}
	if (events & RF_EVT_RX) {
		if (rf_mode == RF_MODE_LINK || rf_mode == RF_MODE_WALL_RX) {
			RF_Shut();
			link_last_disc_rc = RF_Rx(NULL, 0, 0xFF, 0xFF);
			if (link_last_disc_rc != 0)
				tmos_start_task(link_central_taskid, RF_EVT_RX, 8);
		}
		return events ^ RF_EVT_RX;
	}
	if (events & RF_EVT_TX) {
		if (rf_mode == RF_MODE_LINK) {
			RF_Shut();
			link_last_adv_rc = RF_Tx(rf_tx_buf, rf_tx_len, 0xAA, 0xFF);
			if (link_last_adv_rc != 0)
				tmos_set_event(link_central_taskid, RF_EVT_RX);
			tmos_start_task(link_central_taskid, RF_EVT_TX, 40 + (tmos_rand() & 0x1F));
		}
		return events ^ RF_EVT_TX;
	}
	if (events & RF_EVT_WALL_NEXT) {
		if (rf_mode == RF_MODE_WALL_TX) {
			if (wall_tx_half1_pending) {
				wall_tx_half1_pending = 0;
				wall_send_half1();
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
	link_central_taskid = TMOS_ProcessEventRegister(link_central_task);

	GAP_SetParamValue(TGAP_DISC_SCAN, 0);          /* continuous scanning */
	GAP_SetParamValue(TGAP_DISC_SCAN_INT, 48);     /* 30 ms */
	GAP_SetParamValue(TGAP_DISC_SCAN_WIND, 32);    /* 20 ms */
	GAP_SetParamValue(TGAP_FILTER_ADV_REPORTS, FALSE);

	GAPRole_CentralStartDevice(link_central_taskid, NULL, &link_central_cbs);
}

static uint8_t link_set_adv_payload(const uint8_t *payload, uint8_t len)
{
	uint8_t buf[31];
	if (len > 24)
		len = 24;
	buf[0] = 0x02;
	buf[1] = GAP_ADTYPE_FLAGS;
	buf[2] = GAP_ADTYPE_FLAGS_GENERAL | GAP_ADTYPE_FLAGS_BREDR_NOT_SUPPORTED;
	buf[3] = (uint8_t)(len + 3);
	buf[4] = GAP_ADTYPE_MANUFACTURER_SPECIFIC;
	buf[5] = 0xFF;
	buf[6] = 0xFF;
	tmos_memcpy(buf + 7, payload, len);
	return GAPRole_SetParameter(GAPROLE_ADVERT_DATA, (uint8_t)(7 + len), buf);
}

void ble_link_radio_start(const uint8_t *payload, uint8_t len)
{
	uint8 en = TRUE;

	if (rf_mode == RF_MODE_LINK)
		ble_rf_link_stop();
	else if (rf_mode >= RF_MODE_WALL_RX)
		ble_rf_wall_stop();

	link_rx_all_cnt = 0;
	link_rx_bl_cnt = 0;
	GAP_SetParamValue(TGAP_DISC_ADV_INT_MIN, 48); /* 30 ms */
	GAP_SetParamValue(TGAP_DISC_ADV_INT_MAX, 64); /* 40 ms */
	link_last_adv_rc = link_set_adv_payload(payload, len);
	GAPRole_SetParameter(GAPROLE_ADVERT_ENABLED, sizeof(uint8), &en);

	link_scanning = 1;
	link_last_disc_rc = GAPRole_CentralStartDiscovery(DEVDISC_MODE_ALL, FALSE, FALSE);
}

void ble_link_radio_update(const uint8_t *payload, uint8_t len)
{
	if (!link_scanning)
		return;
	link_last_adv_rc = link_set_adv_payload(payload, len);
}

void ble_link_radio_stop(void)
{
	uint8 e = ble_adv_allowed ? TRUE : FALSE;

	link_scanning = 0;
	GAPRole_CentralCancelDiscovery();
	GAP_SetParamValue(TGAP_DISC_ADV_INT_MIN, MIN_ADV_INTERVAL);
	GAP_SetParamValue(TGAP_DISC_ADV_INT_MAX, MAX_ADV_INTERVAL);
	GAPRole_SetParameter(GAPROLE_ADVERT_DATA, sizeof(advertData), advertData);
	GAPRole_SetParameter(GAPROLE_ADVERT_ENABLED, sizeof(uint8), &e);
}

void ble_rf_link_start(const uint8_t *payload, uint8_t len)
{
	rfConfig_t rf_cfg;

	if (len > (uint8_t)(sizeof(rf_tx_buf) - 6))
		len = (uint8_t)(sizeof(rf_tx_buf) - 6);

	if (rf_mode >= RF_MODE_WALL_RX)
		ble_rf_wall_stop();

	link_scanning = 0;
	GAPRole_CentralCancelDiscovery();
	enable_advertising(FALSE);
	if (conn_list.connHandle != GAP_CONNHANDLE_INIT)
		GAPRole_TerminateLink(conn_list.connHandle);

	link_rx_all_cnt = 0;
	link_rx_bl_cnt = 0;

	GetMACAddress(rf_tx_buf);
	tmos_memcpy(rf_tx_buf + 6, payload, len);
	rf_tx_len = (uint8_t)(6 + len);

	tmos_memset(&rf_cfg, 0, sizeof(rf_cfg));
	rf_cfg.LLEMode = LLE_MODE_BASIC | LLE_WHITENING_ON | LLE_MODE_PHY_2M;
	rf_cfg.Channel = 17; /* 2440 MHz fixed channel */
	rf_cfg.accessAddress = 0x52464152u; /* "RFAR" */
	rf_cfg.CRCInit = 0x555555u;
	rf_cfg.rfStatusCB = rf_status_cb;
	rf_cfg.RxMaxlen = 64;
	rf_cfg.TxMaxlen = 64;

	RF_Shut();
	link_last_adv_rc = RF_Config(&rf_cfg);
	link_last_disc_rc = 0xFF;
	rf_mode = RF_MODE_LINK;

	if (link_central_taskid != INVALID_TASK_ID) {
		tmos_set_event(link_central_taskid, RF_EVT_RX);
		tmos_start_task(link_central_taskid, RF_EVT_TX, 16 + (tmos_rand() & 0x1F));
	}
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
	if (link_central_taskid != INVALID_TASK_ID) {
		tmos_stop_task(link_central_taskid, RF_EVT_RX);
		tmos_stop_task(link_central_taskid, RF_EVT_TX);
	}
	RF_Shut();
}

void ble_rf_wall_init(ble_wall_rx_cb_t cb)
{
	wall_rx_cb = cb;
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

	link_scanning = 0;
	GAPRole_CentralCancelDiscovery();
	enable_advertising(FALSE);
	if (conn_list.connHandle != GAP_CONNHANDLE_INIT)
		GAPRole_TerminateLink(conn_list.connHandle);

	link_rx_all_cnt = 0;
	link_rx_bl_cnt = 0;
	wall_tx_half1_pending = 0;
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

	if (!is_tx && link_central_taskid != INVALID_TASK_ID)
		tmos_set_event(link_central_taskid, RF_EVT_RX);
}

void ble_rf_wall_stop(void)
{
	if (rf_mode < RF_MODE_WALL_RX)
		return;
	rf_mode = RF_MODE_OFF;
	wall_tx_half1_pending = 0;
	wall_tx_busy = 0;
	if (link_central_taskid != INVALID_TASK_ID) {
		tmos_stop_task(link_central_taskid, RF_EVT_RX);
		tmos_stop_task(link_central_taskid, RF_EVT_TX);
		tmos_stop_task(link_central_taskid, RF_EVT_WALL_NEXT);
	}
	RF_Shut();
}

void ble_rf_wall_tx_frame(uint8_t slot, uint8_t seq, const uint8_t *px363)
{
	if (rf_mode != RF_MODE_WALL_TX || !px363)
		return;
	tmos_memcpy(wall_tx_half1, px363 + WALL_RF_HALF0_BYTES, WALL_RF_HALF1_BYTES);
	wall_tx_slot = (uint8_t)(slot & 0x0Fu);
	wall_tx_seq = seq;
	wall_tx_half1_pending = 1;
	wall_tx_busy = 1;
	if (link_central_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_central_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = (uint8_t)(slot & 0x0Fu); /* kind = 0 */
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
	if (rf_mode != RF_MODE_WALL_TX || !px242)
		return;
	wall_tx_half1_pending = 0;
	wall_tx_busy = 1;
	if (link_central_taskid != INVALID_TASK_ID)
		tmos_stop_task(link_central_taskid, RF_EVT_WALL_NEXT);
	rf_tx_buf[0] = 'W';
	rf_tx_buf[1] = 'L';
	rf_tx_buf[2] = (uint8_t)((2u << 6) | (slot & 0x0Fu)); /* kind = 2: 1-pkt 4bpp */
	rf_tx_buf[3] = seq;
	rf_tx_buf[4] = 0;
	tmos_memcpy(rf_tx_buf + WALL_RF_HDR_BYTES, px242, WALL_RF_4BPP_BYTES);
	RF_Shut();
	link_last_adv_rc = RF_Tx(rf_tx_buf, WALL_RF_4BPP_LEN, 0xAA, 0xFF);
	if (link_last_adv_rc != 0)
		wall_tx_busy = 0;
}

void ble_rf_wall_tx_commit(uint8_t seq)
{
	/* Receivers commit immediately on final chunk/packet; no extra packet needed. */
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
