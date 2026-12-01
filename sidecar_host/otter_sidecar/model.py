from dataclasses import dataclass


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
            raise ValueError("화면 설정을 읽을 수 없어요.")
        result = cls(**{key: values[key] for key in cls.__dataclass_fields__ if key in values})
        if result.mode not in ("extend", "mirror") or result.position not in (
            "left",
            "right",
            "above",
            "below",
        ):
            raise ValueError("지원하지 않는 화면 모드 또는 배치입니다.")
        if result.resolution not in ("followTablet", "1920x1200", "1600x1000", "1280x800"):
            raise ValueError("지원하지 않는 해상도입니다.")
        if type(result.fps) is not int or result.fps not in (0, 30, 60):
            raise ValueError("프레임은 태블릿 설정, 30 또는 60 fps를 선택하세요.")
        if type(result.bitrate) is not int or result.bitrate not in (0, 8, 18, 30):
            raise ValueError("지원하지 않는 화질입니다.")
        if type(result.input_enabled) is not bool:
            raise ValueError("입력 설정을 확인하세요.")
        for value in (result.serial, result.virtual_display):
            if not isinstance(value, str) or len(value) > 256 or any(ord(c) < 32 for c in value):
                raise ValueError("기기 이름을 확인하세요.")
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
    "waiting": "태블릿 연결 대기 중",
    "preparing": "화면 공유 준비 중",
    "streaming": "화면 공유 중",
    "error": "연결을 확인하세요",
    "paused": "일시 정지됨",
}
