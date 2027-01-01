#include "data.h"
#include "power.h"
#include "leddrv.h"
#include "debug.h"
#include "legacyctrl.h"
#include "gsanim.h"
#include "config.h"
#include "CH58x_common.h"
#include "usb/usb.h"

/* One fixed buffer for USB legacy wang messages coming in. */
#define RX_MAX_LEN (LEGACY_HEADER_SIZE + LED_ROWS * LEGACY_MAX_CHUNKS)
#define RX_BUF_LEN ((RX_MAX_LEN + MAX_PACKET_SIZE + 3) / 4 * 4)

static uint32_t rx_buf[RX_BUF_LEN / 4];
static uint16_t rx_len, rx_total; // received, and expected once that is known
static enum { RX_NONE, RX_USB } rx_from;

/* Adds a packet to the message. Returns 1 when the message is complete, 0 when
 * there is more to come and a negative value when the packet is rejected. */
static int rx_add(int from, uint8_t *val, uint16_t len)
{
	data_legacy_t *d = (data_legacy_t *)rx_buf;

	if (len >= 5 && !memcmp(val, "wang", 5)) {
		// a new message, whatever came before was cut off
		rx_from = from;
		rx_len = 0;
		rx_total = 0;
	} else if (rx_from != from) {
		return -2; // not the start of a message
	}

	if (rx_len + len > sizeof(rx_buf)) {
		rx_from = RX_NONE;
		return -3;
	}
	memcpy((uint8_t *)rx_buf + rx_len, val, len);
	rx_len += len;

	if (!rx_total && rx_len >= offsetof(data_legacy_t, pad6)) {
		uint32_t chunks = bigendian16_sum(d->sizes, 8);
		if (chunks > LEGACY_MAX_CHUNKS) {
			rx_from = RX_NONE;
			return -3; // does not fit into RAM
		}
		rx_total = LEGACY_HEADER_SIZE + LED_ROWS * chunks;
	}
	if (!rx_total || rx_len < rx_total)
		return 0;

	rx_from = RX_NONE; // the next packet has to start a new message
	return 1;
}

int legacy_usb_rx(uint8_t *buf, uint16_t len)
{
	PRINT("dump first 8 bytes: %02x %02x %02x %02x %02x %02x %02x %02x\n",
				buf[0], buf[1], buf[2], buf[3],
				buf[4], buf[5], buf[6], buf[7]);

	if (!gs_rx_is_active() && len == GS_BOOT_MAGIC_LEN &&
	    memcmp(buf, GS_BOOT_MAGIC, GS_BOOT_MAGIC_LEN) == 0) {
		gs_request_bootloader();
		return 0;
	}
	if (!gs_rx_is_active() && len == GS_STAT_MAGIC_LEN &&
	    memcmp(buf, GS_STAT_MAGIC, GS_STAT_MAGIC_LEN) == 0) {
		gs_request_stat();
		return 0;
	}
	if (!gs_rx_is_active() && len == GS_DECAY_REQ_LEN &&
	    memcmp(buf, GS_DECAY_MAGIC, 4) == 0) {
		uint32_t max_iters = (uint32_t)buf[6] |
		                     ((uint32_t)buf[7] << 8) |
		                     ((uint32_t)buf[8] << 16) |
		                     ((uint32_t)buf[9] << 24);
		gs_request_decay(buf[4], buf[5], max_iters);
		return 0;
	}
	if (!gs_rx_is_active() && len == GS_WALL_CTRL_LEN &&
	    memcmp(buf, GS_WALL_CTRL_MAGIC, 4) == 0) {
		gs_request_wall_ctrl(buf[4], buf[5], buf[6], buf[7]);
		return 0;
	}
	if (!gs_rx_is_active() && len == GS_WALL_CMD_LEN &&
	    memcmp(buf, GS_WALL_CMD_MAGIC, 4) == 0) {
		gs_request_wall_cmd(buf[4], buf[5], buf[6], buf[7], buf[8], buf[9]);
		return 0;
	}
	if (!gs_rx_is_active() && len == GS_WALL_ASSIGN_LEN &&
	    memcmp(buf, GS_WALL_ASSIGN_MAGIC, 4) == 0) {
		gs_request_wall_assign(buf[4], buf[5], buf[6], buf + 7);
		return 0;
	}

	int gs = gs_rx_feed(buf, len);
	if (gs != 0) {
		if (gs == 1) {
			gs_notify_result(1);
			handle_after_rx();
		} else if (gs == 3) {
			gs_live_frame_received();
		} else if (gs < 0) {
			gs_notify_result(0);
		}
		return gs < 0 ? gs : 0;
	}

	int ret = rx_add(RX_USB, buf, len);
	if (ret < 0)
		return ret;
	if (ret > 0) {
		data_flatSave((uint8_t *)rx_buf, rx_total);
		handle_after_rx();
	}
	return 0;
}