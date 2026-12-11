"""Immutable session configuration, video sizing, and display geometry models."""

from dataclasses import dataclass

from ..i18n import _

# fit1920 (the default): long side 1920 at the device's own aspect ratio, so no black bars and
# a phone held upright stays portrait. Full tablet resolution such as 3200x2000 holds macOS capture
# to about 41 fps (docs/BENCHMARKS.md section 8) and gives the software encoders on Windows and
# Ubuntu 2.8x the pixels. Same rule as ResolutionChoice.fit1920 on macOS.
RESOLUTIONS = ("fit1920", "followTablet", "1920x1200", "1600x1000", "1280x800")

MODES = ("extend", "mirror")
POSITIONS = ("left", "right", "above", "below")
VALID_FPS = (0, 30, 60)
VALID_BITRATES = (0, 8, 18, 30)
TRANSPORTS = ("usb", "wifi")
# Preferred Wi-Fi listener port (docs/WIFI-PROTOCOL.md); 0 lets the OS pick a free one.
WIFI_PORT = 27184

TITLES = {
    "waiting": "Waiting for tablet",
    "preparing": "Preparing screen sharing",
    "streaming": "Sharing screen",
    "error": "Check the connection",
    "paused": "Paused",
}


def even(value: float) -> int:
    return max(2, int(round(value)) & ~1)


def fit_to_encoder(width: float, height: float) -> tuple[int, int]:
    """Scale both sides together, keeping the ratio and orientation, until the long side is at
    most 3840 and the short side 640..2400. Same rule as StreamPreferences.fitToEncoder."""
    long, short = max(width, height), min(width, height)
    scale = min(1, 3840 / long, 2400 / short)
    if short * scale < 640:
        scale = 640 / short
    long, short = min(3840, even(long * scale)), even(short * scale)
    return (long, short) if width >= height else (short, long)


def fit_long_side(width: float, height: float, target: int) -> tuple[float, float]:
    """The long side scaled down to `target` at the same ratio; never scaled up."""
    scale = min(1, target / max(width, height))
    return width * scale, height * scale


@dataclass(frozen=True)
class Video:
    width: int
    height: int
    fps: int
    bitrate: int

    def fit(self, source_width: int, source_height: int) -> "Video":
        ratio = min(self.width / source_width, self.height / source_height)
        return Video(
            max(2, int(source_width * ratio) & ~1),
            max(2, int(source_height * ratio) & ~1),
            self.fps,
            self.bitrate,
        )


@dataclass(frozen=True)
class TransportConfig:
    """How the host reaches the tablet. Absent from older settings and IPC, which means USB.

    USB keeps using `Options.serial` to pick the tablet. Wi-Fi listens on `port`; pairing and
    the listener itself arrive in W2.
    """

    kind: str = "usb"
    port: int = WIFI_PORT

    @property
    def is_wifi(self) -> bool:
        return self.kind == "wifi"

    @classmethod
    def parse(cls, values: object) -> "TransportConfig":
        if values is None:
            return cls()
        if isinstance(values, cls):
            return values
        if not isinstance(values, dict):
            raise ValueError(_("Unsupported connection type."))
        result = cls(**{key: values[key] for key in cls.__dataclass_fields__ if key in values})
        if result.kind not in TRANSPORTS:
            raise ValueError(_("Unsupported connection type."))
        if type(result.port) is not int or not 0 <= result.port <= 65535:
            raise ValueError(_("Unsupported connection type."))
        return result

    def to_dict(self) -> dict:
        return {"kind": self.kind, "port": self.port}


@dataclass(frozen=True)
class Options:
    mode: str = "extend"
    position: str = "right"
    resolution: str = "fit1920"
    fps: int = 0
    bitrate: int = 0
    serial: str = ""
    input_enabled: bool = True
    virtual_display: str = ""
    transport: TransportConfig = TransportConfig()

    @classmethod
    def parse(cls, values: object) -> "Options":
        if not isinstance(values, dict):
            raise ValueError(_("Couldn't read the display settings."))
        known_fields = {key: values[key] for key in cls.__dataclass_fields__ if key in values}
        known_fields["transport"] = TransportConfig.parse(values.get("transport"))
        result = cls(**known_fields)
        result._validate()
        return result

    def _validate(self) -> None:
        if self.mode not in MODES or self.position not in POSITIONS:
            raise ValueError(_("Unsupported screen mode or position."))
        if self.resolution not in RESOLUTIONS:
            raise ValueError(_("Unsupported resolution."))
        if type(self.fps) is not int or self.fps not in VALID_FPS:
            raise ValueError(_("Choose Follow tablet, 30 or 60 fps for the frame rate."))
        if type(self.bitrate) is not int or self.bitrate not in VALID_BITRATES:
            raise ValueError(_("Unsupported bitrate."))
        if not isinstance(self.transport, TransportConfig):
            raise ValueError(_("Unsupported connection type."))
        if type(self.input_enabled) is not bool:
            raise ValueError(_("Check the input setting."))
        for value in (self.serial, self.virtual_display):
            if not isinstance(value, str) or len(value) > 256 or any(ord(c) < 32 for c in value):
                raise ValueError(_("Check the device name."))

    def resolve(self, hello) -> Video:
        # Orientation and ratio come from the device's own HELLO (1..8192 each); the encoder
        # limits are applied last, to both sides together.
        width, height = float(hello.width), float(hello.height)
        if self.resolution == "fit1920":
            width, height = fit_long_side(width, height, 1920)
        elif self.resolution != "followTablet":
            fixed_w, fixed_h = map(int, self.resolution.split("x"))
            # Fixed choices are landscape; a device connected in portrait gets them turned.
            width, height = (fixed_h, fixed_w) if height > width else (fixed_w, fixed_h)
        fitted_w, fitted_h = fit_to_encoder(width, height)
        return Video(
            fitted_w,
            fitted_h,
            self.fps or min(hello.fps, 60),
            self.bitrate or hello.bitrate,
        )


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    def point(self, normalized_x: int, normalized_y: int) -> tuple[int, int]:
        return (
            self.x + round((self.width - 1) * normalized_x / 65535),
            self.y + round((self.height - 1) * normalized_y / 65535),
        )

    def overlaps(self, other: "Rect") -> bool:
        return (
            self.x < other.x + other.width
            and other.x < self.x + self.width
            and self.y < other.y + other.height
            and other.y < self.y + self.height
        )


def adjacent(primary: Rect, width: int, height: int, position: str) -> Rect:
    if position == "left":
        return Rect(primary.x - width, primary.y, width, height)
    if position == "above":
        return Rect(primary.x, primary.y - height, width, height)
    if position == "below":
        return Rect(primary.x, primary.y + primary.height, width, height)
    return Rect(primary.x + primary.width, primary.y, width, height)
