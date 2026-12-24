"""External executable discovery and bounded subprocess execution."""

import os
import shutil
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from .domain.errors import SetupRequired
from .i18n import _


def executable(name: str) -> str:
    override = os.environ.get("OTTER_" + name.upper())
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path.resolve())
        raise SetupRequired(_("Check the path to the {name} executable.").format(name=name))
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
                candidate = (
                    Path(root) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
                )
                if candidate.is_file():
                    return str(candidate)
    raise SetupRequired(_("{name} is required. See the setup guide.").format(name=name))


def run_command(args: list[str], timeout: float = 8, check: bool = True):
    with ExitStack() as stack:
        # Windows communicate() starts one blocking reader per pipe. An inherited
        # file handle, unlike a pipe, never requires a grandchild to close it first.
        def output():
            if os.name == "nt":
                return stack.enter_context(
                    tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
                )
            return subprocess.PIPE

        stdout_file, stderr_file = output(), output()
        return _run(args, timeout, check, stdout_file, stderr_file)


def _run(args, timeout, check, stdout_file, stderr_file):
    process = subprocess.Popen(
        args,
        # Not the host's own stdin, which carries the app's commands: `adb shell` would read them,
        # and a Windows program can hang at startup while the host is waiting on that pipe.
        stdin=subprocess.DEVNULL,
        stdout=stdout_file,
        stderr=stderr_file,
        # adb writes UTF-8 even where the locale is cp949, as on a Korean Windows.
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    # Popen.__exit__ can block closing a pipe held by communicate's reader thread.
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        try:
            process.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            # POSIX descendants may retain pipe descriptors.
            for pipe in (process.stdout, process.stderr):
                if pipe:
                    pipe.close()
        raise
    if os.name == "nt":
        stdout_file.seek(0)
        stderr_file.seek(0)
        stdout, stderr = stdout_file.read(), stderr_file.read()
    result = subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result
