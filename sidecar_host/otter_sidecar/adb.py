import os
import shutil
import socket
import subprocess
from pathlib import Path


class SetupRequired(RuntimeError):
    """Do not repeatedly retry a missing dependency or denied permission."""


def executable(name):
    override = os.environ.get("OTTER_" + name.upper())
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path.resolve())
        raise SetupRequired(f"{name} 실행 파일 경로를 확인하세요.")
    path = shutil.which(name)
    if path:
        return path
    if name == "adb":
        for root in (
            os.environ.get("ANDROID_HOME"),
            os.environ.get("ANDROID_SDK_ROOT"),
            str(Path.home() / "AppData/Local/Android/Sdk"),
        ):
            if root:
                path = Path(root) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
                if path.is_file():
                    return str(path)
    raise SetupRequired(f"{name}가 필요해요. 연결 방법의 설치 안내를 확인하세요.")


def run(args, timeout=8):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


class AdbConnection:
    def __init__(self, serial=""):
        self.adb = executable("adb")
        self.serial = serial
        self.port = None
        self.sock = None

    def connect(self, stop, emit):
        while not stop.is_set():
            result = run([self.adb, "devices", "-l"])
            rows = [
                line.split()
                for line in result.stdout.splitlines()[1:]
                if len(line.split()) >= 2 and not line.startswith("*")
            ]
            # Never connect to an arbitrary network adb target or emulator.
            rows = [row for row in rows if ":" not in row[0] and not row[0].startswith("emulator-")]
            if self.serial:
                rows = [row for row in rows if row[0] == self.serial]
            devices = [row[0] for row in rows if row[1] == "device"]
            if len(devices) > 1:
                raise SetupRequired(
                    "Android 기기가 여러 대 연결됐어요. 사용할 태블릿 한 대만 USB로 연결하세요."
                )
            if not devices:
                detail = (
                    "태블릿 잠금을 풀고 USB 디버깅을 허용하세요."
                    if any(r[1] == "unauthorized" for r in rows)
                    else "USB 케이블을 연결하고 Android에서 Otter의 사이드카 화면을 여세요."
                )
                emit("waiting", detail)
                stop.wait(1)
                continue
            self.serial = devices[0]
            port = run(
                [self.adb, "-s", self.serial, "forward", "tcp:0", "tcp:27183"]
            ).stdout.strip()
            if not port.isdigit() or not 1 <= int(port) <= 65535:
                raise RuntimeError("ADB의 USB 연결 포트를 읽을 수 없어요.")
            self.port = int(port)
            try:
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=2)
                self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.sock.settimeout(0.5)
                return self.sock
            except OSError:
                self.close()
                emit("waiting", "태블릿에서 Otter의 사이드카 화면을 여세요.")
                stop.wait(1)
        raise InterruptedError()

    def interrupt(self):
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        self.interrupt()
        if self.sock:
            self.sock.close()
            self.sock = None
        if self.port:
            try:
                run(
                    [self.adb, "-s", self.serial, "forward", "--remove", f"tcp:{self.port}"],
                    timeout=3,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            self.port = None
