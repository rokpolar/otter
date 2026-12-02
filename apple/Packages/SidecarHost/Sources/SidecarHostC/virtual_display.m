#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import "virtual_display.h"

// CoreGraphics exposes runtime objects, not CGVirtualDisplayCreate C functions.
// Keep the SPI behind a nullable bridge for OS compatibility.
@interface NSObject (OtterVirtualDisplaySPI)
- (id)initWithDescriptor:(id)descriptor;
- (id)initWithWidth:(unsigned int)width height:(unsigned int)height refreshRate:(double)rate;
- (BOOL)applySettings:(id)settings;
- (unsigned int)displayID;
- (void)setName:(NSString *)name;
- (void)setQueue:(dispatch_queue_t)queue;
- (void)setMaxPixelsWide:(unsigned int)value;
- (void)setMaxPixelsHigh:(unsigned int)value;
- (void)setSizeInMillimeters:(CGSize)value;
- (void)setVendorID:(unsigned int)value;
- (void)setProductID:(unsigned int)value;
- (void)setSerialNum:(unsigned int)value;
- (void)setSerialNumber:(unsigned int)value;
- (void)setRedPrimary:(CGPoint)value;
- (void)setGreenPrimary:(CGPoint)value;
- (void)setBluePrimary:(CGPoint)value;
- (void)setWhitePoint:(CGPoint)value;
- (void)setHiDPI:(unsigned int)value;
- (void)setModes:(NSArray *)modes;
@end

bool otter_virtual_display_supported(void) {
    return NSClassFromString(@"CGVirtualDisplay") && NSClassFromString(@"CGVirtualDisplayDescriptor") &&
           NSClassFromString(@"CGVirtualDisplaySettings") && NSClassFromString(@"CGVirtualDisplayMode");
}

bool otter_virtual_display_configure(void *display, uint32_t width, uint32_t height, bool hiDPI) {
    @autoreleasepool {
        Class modeClass = NSClassFromString(@"CGVirtualDisplayMode");
        Class settingsClass = NSClassFromString(@"CGVirtualDisplaySettings");
        if (!display || !modeClass || !settingsClass) return false;
        @try {
            id mode = [[modeClass alloc] initWithWidth:width height:height refreshRate:60.0];
            if (!mode) return false;
            id settings = [[settingsClass alloc] init];
            [settings setHiDPI:hiDPI];
            [settings setModes:@[mode]];
            return [(__bridge id)display applySettings:settings];
        } @catch (NSException *exception) {
            fprintf(stderr, "Otter: virtual display mode unavailable: %s\n", exception.reason.UTF8String);
            return false;
        }
    }
}

void *otter_virtual_display_create(uint32_t width, uint32_t height, uint32_t logicalWidth,
                                   uint32_t logicalHeight, bool hiDPI, const char *name) {
    @autoreleasepool {
        Class displayClass = NSClassFromString(@"CGVirtualDisplay");
        Class descriptorClass = NSClassFromString(@"CGVirtualDisplayDescriptor");
        if (!displayClass || !descriptorClass) return NULL;
        id display = nil;
        @try {
            id descriptor = [[descriptorClass alloc] init];
            [descriptor setName:[NSString stringWithUTF8String:name]];
            [descriptor setQueue:dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0)];
            // HiDPI renders two backing pixels per logical point before capture resizes the full display.
            [descriptor setMaxPixelsWide:logicalWidth * (hiDPI ? 2 : 1)];
            [descriptor setMaxPixelsHigh:logicalHeight * (hiDPI ? 2 : 1)];
            [descriptor setSizeInMillimeters:CGSizeMake(width * 25.4 / 160.0, height * 25.4 / 160.0)];
            [descriptor setVendorID:0xFACE];
            [descriptor setProductID:1];
            // Keep WindowServer from restoring a mode from a different scaled workspace.
            uint32_t serial = hiDPI ? (logicalWidth << 16) | logicalHeight : 1;
            [descriptor setSerialNum:serial];
            if ([descriptor respondsToSelector:@selector(setSerialNumber:)]) {
                [descriptor setSerialNumber:serial];
            }
            [descriptor setRedPrimary:CGPointMake(0.64, 0.33)];
            [descriptor setGreenPrimary:CGPointMake(0.30, 0.60)];
            [descriptor setBluePrimary:CGPointMake(0.15, 0.06)];
            [descriptor setWhitePoint:CGPointMake(0.3127, 0.3290)];
            display = [[displayClass alloc] initWithDescriptor:descriptor];
            if (!display) return NULL;
            if (!otter_virtual_display_configure((__bridge void *)display, logicalWidth,
                                                  logicalHeight, hiDPI) || [display displayID] == 0) {
                return NULL;
            }
            return (__bridge_retained void *)display;
        } @catch (NSException *exception) {
            fprintf(stderr, "Otter: virtual display unavailable: %s\n", exception.reason.UTF8String);
            return NULL;
        }
    }
}

uint32_t otter_virtual_display_id(void *display) {
    return display ? [(__bridge id)display displayID] : 0;
}

void otter_virtual_display_destroy(void *display) {
    if (display) CFRelease(display);
}
