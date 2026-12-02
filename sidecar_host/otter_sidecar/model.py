from dataclasses import dataclass

from .i18n import _

# fit1920 (the default): long side 1920 at the device's own aspect ratio, so no black bars and
# a phone held upright stays portrait. Full tablet resolution such as 3200x2000 holds macOS capture to about 41 fps (docs/BENCHMARKS.md
# section 8) and gives the software encoders on Windows and Ubuntu 2.8x the pixels.
# Same rule as ResolutionChoice.fit1920 on macOS.
RESOLUTIONS = ("fit1920", "followTablet", "1920x1200", "1600x1000", "1280x800")


def fit_long_side(width, height, target):
    """The long side scaled to `target`, never upscaled; short side even, 640..2400."""
    long, short = max(width, height), min(width, height)
    if long <= target:
        return width, height
    short = max(640, min(2400, round(short * target / long))) & ~1
    return (target, short) if width >= height else (short, target)


def clamp_to_encoder(width, height):
    """Long side 640..3840, short side 640..2400 in the device's orientation; below 640 takes
    the default for that side (1920 long, 1200 short). Same as StreamPreferences.clampToEncoder."""
    portrait = height > width

    def clamp(value, long):
        return (1920 if long else 1200) if value < 640 else min(value, 3840 if long else 2400)

    return clamp(width, not portrait), clamp(height, portrait)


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
        # The protocol accepts 1..8192; the encoder path supports 3840 x 2400 either way round.
        width, height = clamp_to_encoder(hello.width, hello.height)
        if self.resolution == "fit1920":
            width, height = fit_long_side(width, height, 1920)
        elif self.resolution != "followTablet":
            fixed_w, fixed_h = map(int, self.resolution.split("x"))
            # Fixed choices are landscape; a device connected in portrait gets them turned.
            width, height = (fixed_h, fixed_w) if height > width else (fixed_w, fixed_h)
        return Video(
            width & ~1, height & ~1, self.fps or min(hello.fps, 60), self.bitrate or hello.bitrate
        )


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
