#ifndef OTTER_VIRTUAL_DISPLAY_H
#define OTTER_VIRTUAL_DISPLAY_H
#include <stdint.h>
#include <stdbool.h>

// False when this macOS lacks the private CGVirtualDisplay classes, so no display can be made.
bool otter_virtual_display_supported(void);
// Retained until otter_virtual_display_destroy.
void *otter_virtual_display_create(uint32_t width, uint32_t height, uint32_t logicalWidth,
                                   uint32_t logicalHeight, bool hiDPI, const char *name);
bool otter_virtual_display_configure(void *display, uint32_t width, uint32_t height, bool hiDPI);
uint32_t otter_virtual_display_id(void *display);
void otter_virtual_display_destroy(void *display);
#endif
