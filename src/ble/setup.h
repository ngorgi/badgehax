#ifndef __BLE_SETUP_H__
#define __BLE_SETUP_H__

#include <stdint.h>

typedef void (*ble_link_rx_cb_t)(const uint8_t addr[6], int8_t rssi,
                                 const uint8_t *payload, uint8_t len);

void tmos_clockInit(void);
void ble_hardwareInit(void);
void peripheral_init(void);

void ble_enable_advertise();
void ble_disable_advertise();

void ble_link_radio_init(ble_link_rx_cb_t cb);
void ble_link_radio_start(const uint8_t *payload, uint8_t len);
void ble_link_radio_update(const uint8_t *payload, uint8_t len);
void ble_link_radio_stop(void);
void ble_rf_link_start(const uint8_t *payload, uint8_t len);
void ble_rf_link_update(const uint8_t *payload, uint8_t len);
void ble_rf_link_stop(void);
typedef void (*ble_wall_rx_cb_t)(int8_t rssi, const uint8_t *payload, uint8_t len);
void ble_rf_wall_init(ble_wall_rx_cb_t cb);
void ble_rf_wall_config(uint8_t phy, uint8_t channel, uint8_t gap_ticks);
void ble_rf_wall_start(uint8_t is_tx);
void ble_rf_wall_stop(void);
void ble_rf_wall_tx_frame(uint8_t slot, uint8_t seq, const uint8_t *px363);
void ble_rf_wall_tx_frame4(uint8_t slot, uint8_t seq, const uint8_t *px242);
void ble_rf_wall_tx_commit(uint8_t seq);
uint8_t ble_rf_wall_tx_busy(void);
void ble_link_radio_stats(uint32_t *all_rx, uint32_t *bl_rx, uint8_t *disc_rc, uint8_t *adv_rc);
void ble_link_get_mac(uint8_t mac[6]);

#endif /* __BLE_SETUP_H__ */
