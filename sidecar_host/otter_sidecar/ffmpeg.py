"""Bounded FFmpeg pipe capture with serialized process cleanup."""

import subprocess
import threading

from .h264 import AnnexB
from .i18n import _


class FrameCapture:
    def __init__(self, ffmpeg, video, rect, stop):
        self.ffmpeg = ffmpeg
        self.video = video
        self.rect = rect
        self.stop = stop
        self.process = None
        self.stderr_tail = []
        self.capture_lock = threading.Lock()

    def frames(self):
        v, r = self.video, self.rect
        args = [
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
            f"scale={v.width}:{v.height},format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-b:v",
            f"{v.bitrate}M",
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
        self.process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

        def errors():
            for line in iter(self.process.stderr.readline, b""):
                self.stderr_tail.append(line.decode(errors="replace").strip())
                self.stderr_tail[:] = self.stderr_tail[-8:]

        reader = threading.Thread(target=errors, daemon=True)
        reader.start()
        parser = AnnexB()
        try:
            while not self.stop.is_set():
                chunk = self.process.stdout.read1(65536)
                if not chunk:
                    break
                for unit in parser.feed(chunk):
                    yield unit
            if not self.stop.is_set():
                raise RuntimeError(
                    _("Screen capture ended. {detail}").format(
                        detail=" ".join(self.stderr_tail)[-1200:]
                    )
                )
        finally:
            self._stop_capture()
            reader.join(timeout=1)

    def interrupt(self):
        self._stop_capture()

    def _stop_capture(self):
        with self.capture_lock:
            self._stop_capture_locked()

    def _stop_capture_locked(self):
        if self.process:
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
