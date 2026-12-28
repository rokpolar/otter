"""Windows ABI declarations and named flags used by display and pointer I/O."""

import ctypes as C
import sys
from ctypes import wintypes as W

ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
ENUM_REGISTRY_SETTINGS = 0xFFFFFFFE
DISPLAY_ATTACHED = 1
DISPLAY_PRIMARY = 4
DISPLAY_MIRROR = 8
DM_DISPLAY_GEOMETRY = 0x20 | 0x80000 | 0x100000
CDS_UPDATEREGISTRY = 1
CDS_TEST = 2
CDS_NORESET = 0x10000000
EDD_GET_DEVICE_INTERFACE_NAME = 1
SM_SWAPBUTTON = 23

INPUT_MOUSE = 0
MOUSE_MOVE = 1
MOUSE_LEFT_DOWN = 2
MOUSE_LEFT_UP = 4
MOUSE_RIGHT_DOWN = 8
MOUSE_RIGHT_UP = 0x10
MOUSE_WHEEL = 0x800
MOUSE_HWHEEL = 0x1000
MOUSE_VIRTUAL_DESKTOP = 0x4000
MOUSE_ABSOLUTE = 0x8000

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ERROR_ACCESS_DENIED = 5
ERROR_NOT_READY = 21

PT_PEN = 3
POINTER_FEEDBACK_DEFAULT = 1

POINTER_FLAG_NONE = 0
POINTER_FLAG_NEW = 1
POINTER_FLAG_INRANGE = 2
POINTER_FLAG_INCONTACT = 4
POINTER_FLAG_FIRSTBUTTON = 0x10
POINTER_FLAG_PRIMARY = 0x2000
POINTER_FLAG_CANCELED = 0x8000
POINTER_FLAG_DOWN = 0x10000
POINTER_FLAG_UPDATE = 0x20000
POINTER_FLAG_UP = 0x40000

PEN_FLAG_NONE = 0
PEN_FLAG_BARREL = 1
PEN_FLAG_INVERTED = 2
PEN_FLAG_ERASER = 4

PEN_MASK_NONE = 0
PEN_MASK_PRESSURE = 1
PEN_MASK_ROTATION = 2
PEN_MASK_TILT_X = 4
PEN_MASK_TILT_Y = 8

# LONG and DWORD are 32-bit on Windows, but wintypes maps them to the platform's long, which is
# 64-bit on macOS and Linux. The pointer structures use fixed widths so that their layout is the
# same, and can be tested, everywhere.
LONG = C.c_int32
DWORD = C.c_uint32


class POINT(C.Structure):
    _fields_ = [("x", LONG), ("y", LONG)]


class RECT(C.Structure):
    _fields_ = [("left", LONG), ("top", LONG), ("right", LONG), ("bottom", LONG)]


class DEVMODE(C.Structure):
    _fields_ = [
        ("name", W.WCHAR * 32),
        ("spec", W.WORD),
        ("driver", W.WORD),
        ("size", W.WORD),
        ("extra", W.WORD),
        ("fields", W.DWORD),
        ("position", POINT),
        ("orientation", W.DWORD),
        ("fixed", W.DWORD),
        ("color", W.SHORT),
        ("duplex", W.SHORT),
        ("y_resolution", W.SHORT),
        ("tt", W.SHORT),
        ("collate", W.SHORT),
        ("form", W.WCHAR * 32),
        ("dpi", W.WORD),
        ("bits", W.DWORD),
        ("width", W.DWORD),
        ("height", W.DWORD),
        ("flags", W.DWORD),
        ("frequency", W.DWORD),
        ("icm", W.DWORD),
        ("intent", W.DWORD),
        ("media", W.DWORD),
        ("dither", W.DWORD),
        ("reserved1", W.DWORD),
        ("reserved2", W.DWORD),
        ("pan_width", W.DWORD),
        ("pan_height", W.DWORD),
    ]


class DEVICE(C.Structure):
    _fields_ = [
        ("size", W.DWORD),
        ("name", W.WCHAR * 32),
        ("description", W.WCHAR * 128),
        ("flags", W.DWORD),
        ("id", W.WCHAR * 128),
        ("key", W.WCHAR * 128),
    ]


class MOUSE(C.Structure):
    _fields_ = [
        ("dx", W.LONG),
        ("dy", W.LONG),
        ("data", W.DWORD),
        ("flags", W.DWORD),
        ("time", W.DWORD),
        ("extra", C.c_size_t),
    ]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("mouse", MOUSE)]


class POINTER_INFO(C.Structure):
    _fields_ = [
        ("pointerType", DWORD),
        ("pointerId", C.c_uint32),
        ("frameId", C.c_uint32),
        ("pointerFlags", DWORD),
        ("sourceDevice", W.HANDLE),
        ("hwndTarget", W.HWND),
        ("ptPixelLocation", POINT),
        ("ptHimetricLocation", POINT),
        ("ptPixelLocationRaw", POINT),
        ("ptHimetricLocationRaw", POINT),
        ("dwTime", DWORD),
        ("historyCount", C.c_uint32),
        ("InputData", C.c_int32),
        ("dwKeyStates", DWORD),
        ("PerformanceCount", C.c_uint64),
        ("ButtonChangeType", C.c_int32),
    ]


class POINTER_TOUCH_INFO(C.Structure):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("touchFlags", DWORD),
        ("touchMask", DWORD),
        ("rcContact", RECT),
        ("rcContactRaw", RECT),
        ("orientation", C.c_uint32),
        ("pressure", C.c_uint32),
    ]


class POINTER_PEN_INFO(C.Structure):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("penFlags", DWORD),
        ("penMask", DWORD),
        ("pressure", C.c_uint32),
        ("rotation", C.c_uint32),
        ("tiltX", C.c_int32),
        ("tiltY", C.c_int32),
    ]


class POINTER_TYPE_INFO_UNION(C.Union):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("touchInfo", POINTER_TOUCH_INFO),
        ("penInfo", POINTER_PEN_INFO),
    ]


class POINTER_TYPE_INFO(C.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [("type", DWORD), ("_union", POINTER_TYPE_INFO_UNION)]


def bind_synthetic_pointer(user) -> None:
    """Declare the synthetic pointer functions, which exist from Windows 10 1809."""
    try:
        user.CreateSyntheticPointerDevice.argtypes = [DWORD, C.c_uint32, DWORD]
        user.CreateSyntheticPointerDevice.restype = W.HANDLE
        user.InjectSyntheticPointerInput.argtypes = [
            W.HANDLE,
            C.POINTER(POINTER_TYPE_INFO),
            C.c_uint32,
        ]
        user.InjectSyntheticPointerInput.restype = W.BOOL
        user.DestroySyntheticPointerDevice.argtypes = [W.HANDLE]
        user.DestroySyntheticPointerDevice.restype = None
    except AttributeError:
        pass


def load_user32():
    user = C.WinDLL("user32", use_last_error=True)
    user.EnumDisplayDevicesW.argtypes = [W.LPCWSTR, W.DWORD, C.POINTER(DEVICE), W.DWORD]
    user.EnumDisplaySettingsW.argtypes = [W.LPCWSTR, W.DWORD, C.POINTER(DEVMODE)]
    user.ChangeDisplaySettingsExW.argtypes = [
        W.LPCWSTR,
        C.POINTER(DEVMODE),
        W.HWND,
        W.DWORD,
        C.c_void_p,
    ]
    user.ChangeDisplaySettingsExW.restype = W.LONG
    user.SendInput.argtypes = [W.UINT, C.POINTER(INPUT), C.c_int]
    bind_synthetic_pointer(user)
    try:
        C.set_last_error(0)
        if not user.SetProcessDpiAwarenessContext(C.c_void_p(-4)):
            error = C.get_last_error()
            if error != 5:  # ERROR_ACCESS_DENIED when already set by manifest or host.
                print(
                    f"SetProcessDpiAwarenessContext failed, GetLastError={error}", file=sys.stderr
                )
    except AttributeError:
        pass
    return user
