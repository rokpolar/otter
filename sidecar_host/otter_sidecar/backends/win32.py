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


class POINT(C.Structure):
    _fields_ = [("x", W.LONG), ("y", W.LONG)]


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
