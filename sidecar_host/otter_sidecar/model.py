from dataclasses import dataclass

from .i18n import _


@dataclass(frozen=True)
class Options:
    mode: str = "extend"
    position: str = "right"
    resolution: str = "followTablet"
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
        if result.resolution not in ("followTablet", "1920x1200", "1600x1000", "1280x800"):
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
        # Same fit as the macOS host (StreamSession.clampDimension): the protocol accepts
        # 1..8192, the encoder path supports 640..3840 x 640..2400.
        width = 1920 if hello.width < 640 else min(hello.width, 3840)
        height = 1200 if hello.height < 640 else min(hello.height, 2400)
        if self.resolution != "followTablet":
            width, height = map(int, self.resolution.split("x"))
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
