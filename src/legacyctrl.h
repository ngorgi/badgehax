#ifndef __LEGACYCTRL_H__
#define __LEGACYCTRL_H__

#include <stdint.h>

void handle_after_rx(void);
void gs_notify_result(int ok);
void gs_live_frame_received(void);
int legacy_usb_rx(uint8_t *buf, uint16_t len);

#endif /* __LEGACYCTRL_H__ */
