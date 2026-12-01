#include "aoa_usb.h"

#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOCFPlugIn.h>
#include <IOKit/IOKitLib.h>
#include <IOKit/usb/IOUSBLib.h>
#include <pthread.h>
#include <stdatomic.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define AOA_VENDOR_ID 0x18D1
#define AOA_GET_PROTOCOL 51
#define AOA_SEND_STRING 52
#define AOA_START 53

typedef struct {
    IOUSBDeviceInterface **device;
    IOUSBInterfaceInterface182 **interface;
    UInt8 inPipe;
    UInt8 outPipe;
    int readFd[2];
    pthread_t readThread;
    atomic_int running;
    atomic_int closed;
    int activeIO;
} AoaContext;

static AoaContext *g_ctx = NULL;
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_idle = PTHREAD_COND_INITIALIZER;

static AoaContext *retainContext(int fd) {
    pthread_mutex_lock(&g_lock);
    AoaContext *ctx = g_ctx;
    if (!ctx || atomic_load(&ctx->closed) || (fd >= 0 && fd != ctx->readFd[0])) ctx = NULL;
    if (ctx) ctx->activeIO++;
    pthread_mutex_unlock(&g_lock);
    return ctx;
}

static void releaseContext(AoaContext *ctx) {
    pthread_mutex_lock(&g_lock);
    ctx->activeIO--;
    pthread_cond_broadcast(&g_idle);
    pthread_mutex_unlock(&g_lock);
}

static kern_return_t controlRead(IOUSBDeviceInterface **dev, UInt8 request, UInt16 value, UInt16 index,
                               void *buffer, UInt16 length) {
    IOUSBDevRequest req;
    req.bmRequestType = 0xC0;
    req.bRequest = request;
    req.wValue = value;
    req.wIndex = index;
    req.wLength = length;
    req.pData = buffer;
    req.wLenDone = 0;
    return (*dev)->DeviceRequest(dev, &req);
}

static kern_return_t controlWrite(IOUSBDeviceInterface **dev, UInt8 request, UInt16 value, UInt16 index,
                                  void *buffer, UInt16 length) {
    IOUSBDevRequest req;
    req.bmRequestType = 0x40;
    req.bRequest = request;
    req.wValue = value;
    req.wIndex = index;
    req.wLength = length;
    req.pData = buffer;
    req.wLenDone = 0;
    return (*dev)->DeviceRequest(dev, &req);
}

static int isAccessory(UInt16 vid, UInt16 pid) {
    if (vid != AOA_VENDOR_ID) return 0;
    return pid == 0x2D00 || pid == 0x2D01 || pid == 0x2D04 || pid == 0x2D05;
}

// Vendors whose Android devices are asked for AOA support. A device that does not speak AOA
// just fails the GET_PROTOCOL request, so a wider list costs one control transfer per device.
static const UInt16 kAndroidVendors[] = {
    0x18D1,  // Google
    0x04E8,  // Samsung
    0x22B8,  // Motorola
    0x2717,  // Xiaomi
    0x2A45,  // Meizu
    0x0E8D,  // MediaTek
    0x17EF,  // Lenovo (Yoga Tab, Tab P series)
    0x12D1,  // Huawei
    0x0B05,  // ASUS
    0x0FCE,  // Sony
    0x1004,  // LG
    0x2A70,  // OnePlus
    0x22D9,  // OPPO / realme
    0x2D95,  // vivo
    0x1949,  // Amazon
};

static int isAndroidCandidate(UInt16 vid) {
    for (size_t i = 0; i < sizeof(kAndroidVendors) / sizeof(kAndroidVendors[0]); i++) {
        if (kAndroidVendors[i] == vid) return 1;
    }
    return 0;
}

static int isCancelled(const int *cancel) { return __atomic_load_n(cancel, __ATOMIC_RELAXED) != 0; }

void aoa_usb_cancel(int *cancel) { __atomic_store_n(cancel, 1, __ATOMIC_RELAXED); }

/// Sleeps in 50 ms steps; returns 0 as soon as the search is cancelled.
static int waitUnlessCancelled(const int *cancel, useconds_t micros) {
    for (useconds_t slept = 0; slept < micros; slept += 50000) {
        if (isCancelled(cancel)) return 0;
        usleep(50000);
    }
    return !isCancelled(cancel);
}

static IOUSBDeviceInterface **openDevice(io_service_t service) {
    IOCFPlugInInterface **plugin = NULL;
    SInt32 score = 0;
    IOUSBDeviceInterface **device = NULL;
    kern_return_t kr = IOCreatePlugInInterfaceForService(
        service, kIOUSBDeviceUserClientTypeID, kIOCFPlugInInterfaceID, &plugin, &score);
    if (kr != KERN_SUCCESS || plugin == NULL) return NULL;

    HRESULT res = (*plugin)->QueryInterface(plugin, CFUUIDGetUUIDBytes(kIOUSBDeviceInterfaceID),
                                            (LPVOID *)&device);
    (*plugin)->Release(plugin);
    if (res != 0 || device == NULL) return NULL;
    return device;
}

static int getDeviceIds(io_service_t service, UInt16 *vid, UInt16 *pid) {
    CFMutableDictionaryRef props = NULL;
    if (IORegistryEntryCreateCFProperties(service, &props, kCFAllocatorDefault, 0) != KERN_SUCCESS ||
        !props) {
        return 0;
    }
    CFTypeRef vidRef = CFDictionaryGetValue(props, CFSTR(kUSBVendorID));
    CFTypeRef pidRef = CFDictionaryGetValue(props, CFSTR(kUSBProductID));
    int ok = 0;
    if (vidRef && pidRef && CFGetTypeID(vidRef) == CFNumberGetTypeID() &&
        CFGetTypeID(pidRef) == CFNumberGetTypeID()) {
        int v = 0, p = 0;
        CFNumberGetValue((CFNumberRef)vidRef, kCFNumberIntType, &v);
        CFNumberGetValue((CFNumberRef)pidRef, kCFNumberIntType, &p);
        *vid = (UInt16)v;
        *pid = (UInt16)p;
        ok = 1;
    }
    CFRelease(props);
    return ok;
}

static int openAccessoryInterface(IOUSBDeviceInterface **device, IOUSBInterfaceInterface182 ***ifaceOut,
                                  UInt8 *inPipe, UInt8 *outPipe) {
    IOUSBFindInterfaceRequest request;
    request.bInterfaceClass = kIOUSBFindInterfaceDontCare;
    request.bInterfaceSubClass = kIOUSBFindInterfaceDontCare;
    request.bInterfaceProtocol = kIOUSBFindInterfaceDontCare;
    request.bAlternateSetting = kIOUSBFindInterfaceDontCare;

    io_iterator_t iterator = 0;
    if ((*device)->CreateInterfaceIterator(device, &request, &iterator) != KERN_SUCCESS) return 0;

    io_service_t usbInterface;
    while ((usbInterface = IOIteratorNext(iterator))) {

        IOCFPlugInInterface **plugin = NULL;
        SInt32 score = 0;
        IOUSBInterfaceInterface182 **iface = NULL;
        if (IOCreatePlugInInterfaceForService(usbInterface, kIOUSBInterfaceUserClientTypeID,
                                              kIOCFPlugInInterfaceID, &plugin,
                                              &score) != KERN_SUCCESS) {
            IOObjectRelease(usbInterface);
            continue;
        }
        IOObjectRelease(usbInterface);

        if ((*plugin)->QueryInterface(plugin, CFUUIDGetUUIDBytes(kIOUSBInterfaceInterfaceID182),
                                      (LPVOID *)&iface) != 0) {
            (*plugin)->Release(plugin);
            continue;
        }
        (*plugin)->Release(plugin);

        UInt8 numEndpoints = 0;
        (*iface)->GetNumEndpoints(iface, &numEndpoints);
        UInt8 inP = 0, outP = 0;
        for (UInt8 ep = 1; ep <= numEndpoints; ep++) {
            UInt8 direction = 0, number = 0, transferType = 0, interval = 0;
            UInt16 maxPacketSize = 0;
            if ((*iface)->GetPipeProperties(iface, ep, &direction, &number, &transferType,
                                            &maxPacketSize, &interval) != KERN_SUCCESS ||
                transferType != kUSBBulk) continue;
            if (direction == kUSBIn) inP = ep;
            else if (direction == kUSBOut) outP = ep;
        }
        if (inP && outP) {
            if ((*device)->USBDeviceOpen(device) == KERN_SUCCESS) {
                if ((*iface)->USBInterfaceOpen(iface) == KERN_SUCCESS) {
                    *ifaceOut = iface;
                    *inPipe = inP;
                    *outPipe = outP;
                    IOObjectRelease(iterator);
                    return 1;
                }
                (*device)->USBDeviceClose(device);
            }
            (*iface)->Release(iface);
        } else {
            (*iface)->Release(iface);
        }
    }
    IOObjectRelease(iterator);
    return 0;
}

static int sendAoaHandshake(IOUSBDeviceInterface **device) {
    UInt16 protocol = 0;
    if (controlRead(device, AOA_GET_PROTOCOL, 0, 0, &protocol, 2) != KERN_SUCCESS || protocol < 1) {
        return 0;
    }
    // Manufacturer, model and version must match android/.../xml/accessory_filter.xml; keep them
    // unchanged so installed tablet apps still match. Android shows the description and URI to the
    // user, so they must name Otter and never point at a site this project does not control.
    const char *strings[] = {"SubMonitor", "SubMonitor", "Otter USB Display", "1.0", "",
                             "serial-submonitor-001"};
    for (int i = 0; i < 6; i++) {
        char buf[256];
        strncpy(buf, strings[i], sizeof(buf) - 1);
        buf[sizeof(buf) - 1] = '\0';
        size_t len = strlen(buf) + 1;
        if (controlWrite(device, AOA_SEND_STRING, 0, (UInt16)i, buf, (UInt16)len) != KERN_SUCCESS) {
            return 0;
        }
    }
    return controlWrite(device, AOA_START, 0, 0, NULL, 0) == KERN_SUCCESS;
}

static int tryConnectAccessory(AoaContext *ctx) {
    io_iterator_t iter = 0;
    if (IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching(kIOUSBDeviceClassName),
                                     &iter) != KERN_SUCCESS) {
        return 0;
    }

    io_service_t service;
    while ((service = IOIteratorNext(iter))) {
        UInt16 vid = 0, pid = 0;
        if (!getDeviceIds(service, &vid, &pid)) {
            IOObjectRelease(service);
            continue;
        }

        IOUSBDeviceInterface **device = openDevice(service);
        IOObjectRelease(service);
        if (!device) continue;

        if (!isAccessory(vid, pid)) {
            (*device)->Release(device);
            continue;
        }

        IOUSBInterfaceInterface182 **iface = NULL;
        UInt8 inP = 0, outP = 0;
        if (openAccessoryInterface(device, &iface, &inP, &outP)) {
            ctx->device = device;
            ctx->interface = iface;
            ctx->inPipe = inP;
            ctx->outPipe = outP;
            IOObjectRelease(iter);
            return 1;
        }
        (*device)->Release(device);
    }
    IOObjectRelease(iter);
    return 0;
}

static int tryAoaHandshake(void) {
    io_iterator_t iter = 0;
    if (IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching(kIOUSBDeviceClassName),
                                     &iter) != KERN_SUCCESS) {
        return 0;
    }

    io_service_t service;
    while ((service = IOIteratorNext(iter))) {
        UInt16 vid = 0, pid = 0;
        if (!getDeviceIds(service, &vid, &pid)) {
            IOObjectRelease(service);
            continue;
        }

        IOUSBDeviceInterface **device = openDevice(service);
        IOObjectRelease(service);
        if (!device) continue;

        if (isAccessory(vid, pid) || !isAndroidCandidate(vid)) {
            (*device)->Release(device);
            continue;
        }

        if (sendAoaHandshake(device)) {
            (*device)->Release(device);
            IOObjectRelease(iter);
            return 1;
        }
        (*device)->Release(device);
    }
    IOObjectRelease(iter);
    return 0;
}

static void *readLoop(void *arg) {
    AoaContext *ctx = (AoaContext *)arg;
    UInt8 buffer[16384];
    while (atomic_load(&ctx->running) && !atomic_load(&ctx->closed)) {
        UInt32 readLen = sizeof(buffer);
        kern_return_t kr = (*ctx->interface)->ReadPipeTO(ctx->interface, ctx->inPipe, buffer, &readLen, 250, 250);
        if (kr == kIOUSBTransactionTimeout) continue;
        if (kr != KERN_SUCCESS) break;
        if (readLen == 0) continue;
        size_t offset = 0;
        while (offset < readLen && !atomic_load(&ctx->closed)) {
            ssize_t count = write(ctx->readFd[1], buffer + offset, readLen - offset);
            if (count > 0) { offset += (size_t)count; continue; }
            if (count < 0 && errno == EINTR) continue;
            if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                struct pollfd ready = {.fd = ctx->readFd[1], .events = POLLOUT};
                if (poll(&ready, 1, 100) >= 0 || errno == EINTR) continue;
            }
            atomic_store(&ctx->running, 0);
            break;
        }
    }
    atomic_store(&ctx->running, 0);
    // The writer belongs to this worker. EOF wakes every Swift reader on failure or stop.
    close(ctx->readFd[1]);
    ctx->readFd[1] = -1;
    return NULL;
}

int aoa_usb_connect(int timeoutSeconds, const int *cancel) {
    pthread_mutex_lock(&g_lock);
    int connected = g_ctx != NULL;
    pthread_mutex_unlock(&g_lock);
    if (connected) return -1;
    AoaContext *ctx = calloc(1, sizeof(AoaContext));
    if (!ctx) return -1;

    for (int i = 0; i < timeoutSeconds * 2 && !isCancelled(cancel); i++) {
        if (tryConnectAccessory(ctx)) break;
        // The device re-enumerates as an accessory after the handshake.
        if (tryAoaHandshake()) {
            if (!waitUnlessCancelled(cancel, 1500000)) break;
            if (tryConnectAccessory(ctx)) break;
        }
        if (!waitUnlessCancelled(cancel, 500000)) break;
    }

    if (ctx->interface && isCancelled(cancel)) {
        (*ctx->interface)->USBInterfaceClose(ctx->interface);
        (*ctx->interface)->Release(ctx->interface);
        (*ctx->device)->USBDeviceClose(ctx->device);
        (*ctx->device)->Release(ctx->device);
        ctx->interface = NULL;
    }

    if (!ctx->interface) {
        free(ctx);
        return -1;
    }

    if (pipe(ctx->readFd) != 0) {
        (*ctx->interface)->USBInterfaceClose(ctx->interface);
        (*ctx->interface)->Release(ctx->interface);
        (*ctx->device)->USBDeviceClose(ctx->device);
        (*ctx->device)->Release(ctx->device);
        free(ctx);
        return -1;
    }

    if (fcntl(ctx->readFd[0], F_SETFD, FD_CLOEXEC) < 0 ||
        fcntl(ctx->readFd[1], F_SETFD, FD_CLOEXEC) < 0 ||
        fcntl(ctx->readFd[1], F_SETFL, O_NONBLOCK) < 0) {
        close(ctx->readFd[0]); close(ctx->readFd[1]);
        (*ctx->interface)->USBInterfaceClose(ctx->interface);
        (*ctx->interface)->Release(ctx->interface);
        (*ctx->device)->USBDeviceClose(ctx->device);
        (*ctx->device)->Release(ctx->device);
        free(ctx);
        return -1;
    }
    atomic_init(&ctx->running, 1);
    atomic_init(&ctx->closed, 0);
    if (pthread_create(&ctx->readThread, NULL, readLoop, ctx) != 0) {
        close(ctx->readFd[0]); close(ctx->readFd[1]);
        (*ctx->interface)->USBInterfaceClose(ctx->interface);
        (*ctx->interface)->Release(ctx->interface);
        (*ctx->device)->USBDeviceClose(ctx->device);
        (*ctx->device)->Release(ctx->device);
        free(ctx);
        return -1;
    }
    pthread_mutex_lock(&g_lock);
    g_ctx = ctx;
    pthread_mutex_unlock(&g_lock);
    return ctx->readFd[0];
}

ssize_t aoa_usb_read(int fd, void *buffer, size_t length) {
    AoaContext *ctx = retainContext(fd);
    if (!ctx) return -1;
    ssize_t count;
    do { count = read(fd, buffer, length); } while (count < 0 && errno == EINTR && !atomic_load(&ctx->closed));
    releaseContext(ctx);
    return count;
}

ssize_t aoa_usb_write(const void *buffer, size_t length) {
    if (length > UINT32_MAX) return -1;
    AoaContext *ctx = retainContext(-1);
    if (!ctx) return -1;
    kern_return_t kr = (*ctx->interface)->WritePipeTO(ctx->interface, ctx->outPipe, (void *)buffer, (UInt32)length, 1000, 1000);
    releaseContext(ctx);
    return kr == KERN_SUCCESS ? (ssize_t)length : -1;
}

void aoa_usb_close(void) {
    pthread_mutex_lock(&g_lock);
    AoaContext *ctx = g_ctx;
    g_ctx = NULL;
    if (ctx) { atomic_store(&ctx->closed, 1); atomic_store(&ctx->running, 0); }
    pthread_mutex_unlock(&g_lock);
    if (!ctx) return;
    (*ctx->interface)->AbortPipe(ctx->interface, ctx->inPipe);
    (*ctx->interface)->AbortPipe(ctx->interface, ctx->outPipe);
    pthread_join(ctx->readThread, NULL);
    pthread_mutex_lock(&g_lock);
    while (ctx->activeIO > 0) pthread_cond_wait(&g_idle, &g_lock);
    pthread_mutex_unlock(&g_lock);
    close(ctx->readFd[0]);
    if (ctx->interface) {
        (*ctx->interface)->USBInterfaceClose(ctx->interface);
        (*ctx->interface)->Release(ctx->interface);
    }
    if (ctx->device) {
        (*ctx->device)->USBDeviceClose(ctx->device);
        (*ctx->device)->Release(ctx->device);
    }
    free(ctx);
}
