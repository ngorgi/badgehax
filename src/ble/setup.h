#ifndef __BLE_SETUP_H__
#define __BLE_SETUP_H__

#include <stdint.h>

typedef void (*ble_link_rx_cb_t)(const uint8_t addr[6], int8_t rssi,
                                 const uint8_t *payload, uint8_t len);
typedef void (*ble_wall_rx_cb_t)(int8_t rssi, const uint8_t *payload, uint8_t len);
typedef void (*ble_wall_join_cb_t)(int8_t rssi, uint8_t epoch, const uint8_t mac[6]);

void tmos_clockInit(void);
void ble_hardwareInit(void);

void ble_link_radio_init(ble_link_rx_cb_t cb);
void ble_rf_link_start(const uint8_t *payload, uint8_t len);
void ble_rf_link_start_cfg(const uint8_t *payload, uint8_t len,
                           uint8_t phy, uint8_t channel,
                           uint32_t access_addr, uint16_t tx_period_ticks);
void ble_rf_link_update(const uint8_t *payload, uint8_t len);
void ble_rf_link_stop(void);

void ble_rf_wall_init(ble_wall_rx_cb_t cb);
void ble_rf_wall_set_join_cb(ble_wall_join_cb_t cb);
void ble_rf_wall_config(uint8_t phy, uint8_t channel, uint8_t gap_ticks);
void ble_rf_wall_start(uint8_t is_tx);
void ble_rf_wall_stop(void);
void ble_rf_wall_tx_frame(uint8_t slot, uint8_t seq, const uint8_t *px363);
void ble_rf_wall_tx_frame4(uint8_t slot, uint8_t seq, const uint8_t *px242);
void ble_rf_wall_tx_frame2(uint8_t seq, uint8_t s0, const uint8_t *px0_121,
                           uint8_t s1, const uint8_t *px1_121);
void ble_rf_wall_tx_frame_h4(uint8_t seq, uint8_t s0, const uint8_t *px0_121,
                             uint8_t s1, const uint8_t *px1_121);
void ble_rf_wall_tx_frame1(uint8_t seq, const uint8_t slots4[4], const uint8_t *bits242);
void ble_rf_wall_tx_cmd(uint8_t seq, uint8_t cmd, uint8_t arg,
                        uint8_t next_ch, uint8_t next_phy, uint8_t repeat);
void ble_rf_wall_tx_join_open(uint8_t seq, uint8_t epoch, uint8_t repeat);
void ble_rf_wall_tx_join_assign(uint8_t seq, uint8_t epoch, uint8_t slot,
                                const uint8_t mac[6], uint8_t repeat);
void ble_rf_wall_rx_send_join(uint8_t epoch, const uint8_t mac[6]);
void ble_rf_wall_tx_commit(uint8_t seq);
uint8_t ble_rf_wall_tx_busy(void);

void ble_link_radio_stats(uint32_t *all_rx, uint32_t *bl_rx, uint8_t *disc_rc, uint8_t *adv_rc);
void ble_link_get_mac(uint8_t mac[6]);

#endif /* __BLE_SETUP_H__ */
