"""Bounded FFmpeg pipe capture with serialized process cleanup."""

import subprocess
import threading
from collections.abc import Iterator

from ..domain.errors import SetupRequired
from ..domain.model import Rect, Video
from ..i18n import _
from ..protocol.h264 import AnnexB


class FfmpegCapture:
    """Captures a Windows desktop rectangle with gdigrab and encodes low-latency Annex-B H.264."""

    def __init__(self, ffmpeg: str, video: Video, rect: Rect, stop: threading.Event, *, wifi=False):
        self.interval = 1 if wifi else 2
        self.ffmpeg = ffmpeg
        self.video = video
        self.rect = rect
        self.stop = stop
        self.process: subprocess.Popen[bytes] | None = None
        self.stderr_tail: list[str] = []
        self._capture_lock = threading.Lock()

    def _build_args(self) -> list[str]:
        v, r = self.video, self.rect
        return [
            self.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "warning",
            "-nostdin",
            "-f",
            "gdigrab",
            "-framerate",
            str(v.fps),
            "-draw_mouse",
            "1",
            "-offset_x",
            str(r.x),
            "-offset_y",
            str(r.y),
            "-video_size",
            f"{r.width}x{r.height}",
            "-i",
            "desktop",
            "-an",
            "-vf",
            f"scale={v.width}:{v.height}:out_color_matrix=bt709:out_range=tv,"
            "format=yuv420p,setparams=range=tv:color_primaries=bt709:"
            "color_trc=bt709:colorspace=bt709",
            "-fps_mode",
            "passthrough",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-b:v",
            f"{v.bitrate}M",
            "-maxrate",
            f"{v.bitrate}M",
            "-bufsize",
            f"{v.bitrate * 600}k",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{self.interval})",
            "-forced-idr",
            "1",
            "-g",
            str(v.fps * 4),
            "-bf",
            "0",
            "-x264-params",
            "aud=1:repeat-headers=1:scenecut=0",
            "-flush_packets",
            "1",
            "-f",
            "h264",
            "pipe:1",
        ]

    def frames(self) -> Iterator[list[bytes]]:
        self.process = subprocess.Popen(
            self._build_args(),
            stdin=subprocess.DEVNULL,  # The host's stdin carries the app's commands.
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        permanent = False
        received = False

        def collect_stderr() -> None:
            nonlocal permanent
            assert self.process is not None and self.process.stderr is not None
            for line in iter(self.process.stderr.readline, b""):
                message = line.decode(errors="replace").strip()
                permanent |= any(
                    marker in message.lower()
                    for marker in (
                        "unknown encoder",
                        "unknown input format",
                        "unrecognized option",
                        "option not found",
                        "no such filter",
                        "encoder not found",
                    )
                )
                self.stderr_tail.append(message)
                self.stderr_tail[:] = self.stderr_tail[-8:]

        reader = threading.Thread(target=collect_stderr, daemon=True)
        reader.start()
        parser = AnnexB()
        try:
            assert self.process.stdout is not None
            while not self.stop.is_set():
                chunk = self.process.stdout.read1(65536)
                if not chunk:
                    break
                for unit in parser.feed(chunk):
                    received = True
                    yield unit
            if not self.stop.is_set():
                reader.join(timeout=1)
                error = SetupRequired if permanent and not received else RuntimeError
                raise error(
                    _("Screen capture ended. {detail}").format(
                        detail=" ".join(self.stderr_tail)[-1200:]
                    )
                )
        finally:
            self.interrupt()
            reader.join(timeout=1)

    def interrupt(self) -> None:
        with self._capture_lock:
            if not self.process:
                return
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            for stream in (self.process.stdout, self.process.stderr):
                if stream:
                    stream.close()
