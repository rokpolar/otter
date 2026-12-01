#!/usr/bin/env python3
"""Repeatable reconnect and frame-pacing runs, measured on the tablet.

Each run brings Otter to the front on the tablet, lets the computer's host connect and
stream for a while, then sends the app to the background, which ends the session. Every
number comes from the tablet's own logcat clock, so the computer and tablet clocks never
have to agree:

  connect -> first frame   "Computer connected over ADB" -> "First video frame rendered"
                           (host handshake, CAPS/CONFIG, encoder start, decode, display)
  decoder -> first frame   "Decoder configured" -> "First video frame rendered"
  frame intervals          the app's "Frame intervals: ..." summaries (every 10 s)
  decode                   from the same summaries: frame into the decoder -> decoded frame out

Frame intervals are gaps between decoded frames on the tablet clock. Qualcomm decoders
report the presentation time as the render time, so display timing is not available.

Start the host on the computer (Resume) before running. Example:

  python3 scripts/bench/tablet.py --runs 5 --seconds 25 > run.md
"""

import argparse
import re
import statistics
import subprocess
import sys
import time

PACKAGE = "com.rokpolar.otter"
ACTIVITY = f"{PACKAGE}/.sidecar.MainActivity"
TAGS = ["SubMonitor.Decoder:I", "SubMonitor.StreamServer:I", "Otter.VideoSession:I", "*:S"]
LINE = re.compile(r"^\s*(\d+\.\d+)\s+\d+\s+\d+\s+\w\s+(\S+)\s*:\s(.*)$")
INTERVALS = re.compile(
    r"Frame intervals: n=(\d+) median=([\d.]+)ms p95=([\d.]+)ms max=([\d.]+)ms over50ms=(\d+)"
    r"(?: latency median=([\d.]+)ms p95=([\d.]+)ms max=([\d.]+)ms)?"
)


def parse(logcat):
    """Measurements from `adb logcat -v epoch` text of one run."""
    connected = configured = first = None
    windows = []
    for raw in logcat.splitlines():
        match = LINE.match(raw)
        if not match:
            continue
        stamp, message = float(match[1]), match[3]
        if message.startswith("Computer connected") and connected is None:
            connected = stamp
        elif message.startswith("Decoder configured") and configured is None:
            configured = stamp
        elif message == "First video frame rendered" and first is None:
            first = stamp
        elif found := INTERVALS.search(message):
            windows.append(
                dict(
                    frames=int(found[1]),
                    median=float(found[2]),
                    p95=float(found[3]),
                    max=float(found[4]),
                    over50=int(found[5]),
                    latency=(float(found[6]), float(found[7]), float(found[8]))
                    if found[6]
                    else None,
                )
            )

    def gap(start):
        return round((first - start) * 1000) if first and start and first >= start else None

    return dict(connect_ms=gap(connected), decoder_ms=gap(configured), windows=windows)


def summarize(runs):
    """Markdown: one row per run, then median and max over the runs."""
    rows = [
        "| Run | Connect → first frame (ms) | Decoder → first frame (ms) | Frame interval median / p95 / max (ms) | Gaps > 50 ms | Decode (input → output) median / p95 / max (ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    def cell(value):
        return "—" if value is None else str(value)

    for number, run in enumerate(runs, 1):
        windows = run["windows"]
        if windows:
            pacing = "{:.1f} / {:.1f} / {:.1f}".format(
                statistics.median(w["median"] for w in windows),
                max(w["p95"] for w in windows),
                max(w["max"] for w in windows),
            )
            over = str(sum(w["over50"] for w in windows))
        else:
            pacing = over = "—"
        latencies = [w["latency"] for w in windows if w.get("latency")]
        latency = (
            "{:.1f} / {:.1f} / {:.1f}".format(
                statistics.median(value[0] for value in latencies),
                max(value[1] for value in latencies),
                max(value[2] for value in latencies),
            )
            if latencies
            else "—"
        )
        rows.append(
            f"| {number} | {cell(run['connect_ms'])} | {cell(run['decoder_ms'])} | {pacing} | {over} | {latency} |"
        )
    for name, pick in (("Median", statistics.median), ("Max", max)):
        values = []
        for key in ("connect_ms", "decoder_ms"):
            found = [run[key] for run in runs if run[key] is not None]
            values.append(cell(round(pick(found)) if found else None))
        rows.append(f"| {name} | {values[0]} | {values[1]} | | | |")
    return "\n".join(rows) + "\n"


def adb(serial, *args, check=True):
    command = ["adb"] + (["-s", serial] if serial else []) + list(args)
    return subprocess.run(command, capture_output=True, text=True, check=check).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--serial", default="", help="tablet serial when several are attached")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--seconds", type=float, default=25, help="streaming time per run")
    parser.add_argument("--pause", type=float, default=3, help="background time between runs")
    options = parser.parse_args()

    runs = []
    for number in range(1, options.runs + 1):
        adb(options.serial, "logcat", "-c")
        # A dozing or locked tablet never resumes Otter, so nothing would connect.
        adb(options.serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP")
        adb(options.serial, "shell", "wm", "dismiss-keyguard", check=False)
        adb(options.serial, "shell", "am", "start", "-W", "-n", ACTIVITY)
        time.sleep(options.seconds)
        text = adb(options.serial, "logcat", "-d", "-v", "epoch", *TAGS)
        adb(options.serial, "shell", "input", "keyevent", "KEYCODE_HOME")
        run = parse(text)
        runs.append(run)
        print(
            f"run {number}: {run['connect_ms']} ms, {len(run['windows'])} windows", file=sys.stderr
        )
        time.sleep(options.pause)
    sys.stdout.write(summarize(runs))


if __name__ == "__main__":
    main()
