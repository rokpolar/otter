"""Adds the sizes Otter asks for to the virtual display driver's default settings.

The driver only has 16:9 sizes by default, and Otter needs a mode of exactly the tablet's shape.
Run by build.ps1 with the bundled Python: make_vdd_settings.py DEFAULT.xml OUTPUT.xml
"""

import re
import sys
from pathlib import Path

from otter_sidecar.domain.model import FIT_LONG_SIDE, fit_long_side, fit_to_encoder

# The driver keeps the first 100 modes, counting every size once per refresh rate.
MAX_MODES = 100
FIXED = ((1920, 1200), (1600, 1000), (1280, 800), (1920, 1080), (2560, 1440))
# Common Android screens, one or more per shape. fit1920, the default, comes first below.
SCREENS = (
    (2560, 1600),
    (3200, 2000),
    (2880, 1800),
    (2800, 1752),
    (2960, 1848),
    (2000, 1200),
    (1340, 800),
    (2160, 1440),
    (2880, 1920),
    (3200, 2136),
    (2800, 2000),
    (3000, 2120),
    (2048, 1536),
    (1920, 1080),
    (2400, 1080),
    (2340, 1080),
    (3120, 1440),
)


def sizes() -> list[tuple[int, int]]:
    landscape = list(FIXED)
    for target in FIT_LONG_SIDE.values():
        landscape += [fit_to_encoder(*fit_long_side(*screen, target)) for screen in SCREENS]
    landscape += [fit_to_encoder(*screen) for screen in SCREENS]
    both = [size for w, h in landscape for size in ((w, h), (h, w))]
    return list(dict.fromkeys(both))


def build(default: str) -> str:
    modes = sizes()
    if len(modes) > MAX_MODES:
        raise SystemExit(f"{len(modes)} modes; the driver keeps only {MAX_MODES}")
    entries = "".join(
        f"        <resolution><width>{w}</width><height>{h}</height>"
        "<refresh_rate>60</refresh_rate></resolution>\n"
        for w, h in modes
    )
    text, globals_removed = re.subn(r"[ \t]*<g_refresh_rate>\d+</g_refresh_rate>\r?\n", "", default)
    text, replaced = re.subn(
        r"<resolutions>.*?</resolutions>",
        lambda _match: f"<resolutions>\n{entries}    </resolutions>",
        text,
        flags=re.S,
    )
    if not globals_removed or replaced != 1:
        raise SystemExit("The driver's settings file has a different layout")
    return text


if __name__ == "__main__":
    source, output = map(Path, sys.argv[1:])
    output.write_text(build(source.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"{len(sizes())} display modes")
