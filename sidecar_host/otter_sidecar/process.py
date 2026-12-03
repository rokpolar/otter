"""External executable discovery and bounded subprocess execution."""

import os
import shutil
import subprocess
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
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
