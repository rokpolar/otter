from dataclasses import dataclass

from .i18n import _

# fit1920 (the default): long side 1920 at the device's own aspect ratio, so no black bars and
# a phone held upright stays portrait. Full tablet resolution such as 3200x2000 holds macOS capture to about 41 fps (docs/BENCHMARKS.md
# section 8) and gives the software encoders on Windows and Ubuntu 2.8x the pixels.
# Same rule as ResolutionChoice.fit1920 on macOS.
RESOLUTIONS = ("fit1920", "followTablet", "1920x1200", "1600x1000", "1280x800")


def even(value):
    return max(2, int(round(value)) & ~1)


def fit_to_encoder(width, height):
    """Scale both sides together, keeping the ratio and orientation, until the long side is at
    most 3840 and the short side 640..2400. Same rule as StreamPreferences.fitToEncoder."""
    long, short = max(width, height), min(width, height)
    scale = min(1, 3840 / long, 2400 / short)
    if short * scale < 640:
        scale = 640 / short
    long, short = min(3840, even(long * scale)), even(short * scale)
    return (long, short) if width >= height else (short, long)


def fit_long_side(width, height, target):
    """The long side scaled down to `target` at the same ratio; never scaled up."""
    scale = min(1, target / max(width, height))
    return width * scale, height * scale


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

    @classmethod
    def parse(cls, values):
        if not isinstance(values, dict):
            raise ValueError(_("Couldn't read the display settings."))
        result = cls(**{key: values[key] for key in cls.__dataclass_fields__ if key in values})
        if result.mode not in ("extend", "mirror") or result.position not in (
            "left",
            "right",
            "above",
            "below",
        ):
            raise ValueError(_("Unsupported screen mode or position."))
        if result.resolution not in RESOLUTIONS:
            raise ValueError(_("Unsupported resolution."))
        if type(result.fps) is not int or result.fps not in (0, 30, 60):
            raise ValueError(_("Choose Follow tablet, 30 or 60 fps for the frame rate."))
        if type(result.bitrate) is not int or result.bitrate not in (0, 8, 18, 30):
            raise ValueError(_("Unsupported bitrate."))
        if type(result.input_enabled) is not bool:
            raise ValueError(_("Check the input setting."))
        for value in (result.serial, result.virtual_display):
            if not isinstance(value, str) or len(value) > 256 or any(ord(c) < 32 for c in value):
                raise ValueError(_("Check the device name."))
        return result

    def resolve(self, hello):
        # Orientation and ratio come from the device's own HELLO (1..8192 each); the encoder
        # limits are applied last, to both sides together.
        width, height = hello.width, hello.height
        if self.resolution == "fit1920":
            width, height = fit_long_side(width, height, 1920)
        elif self.resolution != "followTablet":
            fixed_w, fixed_h = map(int, self.resolution.split("x"))
            # Fixed choices are landscape; a device connected in portrait gets them turned.
            width, height = (fixed_h, fixed_w) if height > width else (fixed_w, fixed_h)
        width, height = fit_to_encoder(width, height)
        return Video(width, height, self.fps or min(hello.fps, 60), self.bitrate or hello.bitrate)


@dataclass(frozen=True)
class Video:
    width: int
    height: int
    fps: int
    bitrate: int

    def fit(self, width, height):
        ratio = min(self.width / width, self.height / height)
        return Video(
            max(2, int(width * ratio) & ~1),
            max(2, int(height * ratio) & ~1),
            self.fps,
            self.bitrate,
        )


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    def point(self, x, y):
        return (
            self.x + round((self.width - 1) * x / 65535),
            self.y + round((self.height - 1) * y / 65535),
        )


def adjacent(primary, width, height, position):
    if position == "left":
        return Rect(primary.x - width, primary.y, width, height)
    if position == "above":
        return Rect(primary.x, primary.y - height, width, height)
    if position == "below":
        return Rect(primary.x, primary.y + primary.height, width, height)
    return Rect(primary.x + primary.width, primary.y, width, height)


TITLES = {
    "waiting": "Waiting for tablet",
    "preparing": "Preparing screen sharing",
    "streaming": "Sharing screen",
    "error": "Check the connection",
    "paused": "Paused",
}
