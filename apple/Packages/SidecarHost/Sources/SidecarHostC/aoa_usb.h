#ifndef aoa_usb_h
#define aoa_usb_h

#include <stddef.h>
#include <sys/types.h>

/// Connect to Android AOA accessory. Returns read pipe fd or -1.
int aoa_usb_connect(int timeoutSeconds);

ssize_t aoa_usb_read(int fd, void *buffer, size_t length);
ssize_t aoa_usb_write(const void *buffer, size_t length);

void aoa_usb_close(void);

#endif
