#ifndef MYAPP_VIRTUAL_DISPLAY_H
#define MYAPP_VIRTUAL_DISPLAY_H
#include <stdint.h>
#include <stdbool.h>

// Retained until myapp_virtual_display_destroy.
void *myapp_virtual_display_create(uint32_t width, uint32_t height, uint32_t logicalWidth,
                                   uint32_t logicalHeight, bool hiDPI, const char *name);
bool myapp_virtual_display_configure(void *display, uint32_t width, uint32_t height, bool hiDPI);
uint32_t myapp_virtual_display_id(void *display);
void myapp_virtual_display_destroy(void *display);
#endif
