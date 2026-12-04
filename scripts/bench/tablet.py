#!/usr/bin/env python3
"""Repeatable reconnect and frame-pacing runs, measured on the tablet.

Each run brings Otter to the front on the tablet, lets the computer's host connect and
stream for a while, then sends the app to the background, which ends the session. Every
number comes from the tablet's own logcat clock, so the computer and tablet clocks never
have to agree:

  connect -> first frame   "Computer connected over ADB" -> "First video frame rendered",
                           within the attempt that produced the frame (host handshake,
                           CAPS/CONFIG, encoder start, decode, display)
  wait / attempts          first "Computer connected" of the run -> first frame, retries
                           included, and how many connections that took
  decoder -> first frame   "Decoder configured" -> "First video frame rendered", same attempt
  frame intervals          the app's "Frame intervals: ..." summaries (every 10 s)
  decode                   from the same summaries: frame into the decoder -> decoded frame out

The app summarizes each 10 s window and keeps no full distribution, so a run's interval and
decode columns are the median of the window medians, the highest window p95 and the highest
max. The highest window p95 is not the run's own p95; it is the worst 10 s stretch.

The logcat buffer is never cleared: each run reads only lines stamped after it started.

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
TAGS = ["Otter.Decoder:I", "Otter.StreamServer:I", "Otter.VideoSession:I", "*:S"]
LINE = re.compile(r"^\s*(\d+\.\d+)\s+\d+\s+\d+\s+\w\s+(\S+)\s*:\s(.*)$")
INTERVALS = re.compile(
    r"Frame intervals: n=(\d+) median=([\d.]+)ms p95=([\d.]+)ms max=([\d.]+)ms over50ms=(\d+)"
    r"(?: latency median=([\d.]+)ms p95=([\d.]+)ms max=([\d.]+)ms)?"
)


def parse(logcat, since=None):
    """Measurements from `adb logcat -v epoch` text of one run; lines before `since` are older
    runs or other activity. Each "Computer connected" starts a new attempt, and the decoder and
    first-frame events count only for the attempt they follow."""
    attempts = []  # [connected, configured, first]
    windows = []
    for raw in logcat.splitlines():
        match = LINE.match(raw)
        if not match:
            continue
        stamp, message = float(match[1]), match[3]
        if since is not None and stamp < since:
            continue
        if message.startswith("Computer connected"):
            attempts.append([stamp, None, None])
        elif message.startswith("Decoder configured") and attempts and attempts[-1][1] is None:
            attempts[-1][1] = stamp
        elif message == "First video frame rendered" and attempts and attempts[-1][2] is None:
            attempts[-1][2] = stamp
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

    def gap(start, end):
        return round((end - start) * 1000) if start and end and end >= start else None

    shown = next((a for a in attempts if a[2] is not None), None)
    return dict(
        connect_ms=gap(shown[0], shown[2]) if shown else None,
        decoder_ms=gap(shown[1], shown[2]) if shown else None,
        wait_ms=gap(attempts[0][0], shown[2]) if shown else None,
        attempts=attempts.index(shown) + 1 if shown else len(attempts),
        windows=windows,
    )


def summarize(runs):
    """Markdown: one row per run, then median and max over the runs."""
    rows = [
        "| Run | Connect → first frame (ms) | Wait incl. retries (ms) / attempts | Decoder → first frame (ms) | Frame interval: median of windows / worst window p95 / max (ms) | Gaps > 50 ms | Decode (input → output): median of windows / worst window p95 / max (ms) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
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
        wait = f"{cell(run['wait_ms'])} / {run['attempts']}"
        rows.append(
            f"| {number} | {cell(run['connect_ms'])} | {wait} | {cell(run['decoder_ms'])} | {pacing} | {over} | {latency} |"
        )
    for name, pick in (("Median", statistics.median), ("Max", max)):
        values = []
        for key in ("connect_ms", "decoder_ms"):
            found = [run[key] for run in runs if run[key] is not None]
            values.append(cell(round(pick(found)) if found else None))
        rows.append(f"| {name} | {values[0]} | | {values[1]} | | | |")
    return "\n".join(rows) + "\n"


def silent(runs):
    """True when no run logged a single Otter connection or frame summary: the host was not
    running, or the installed app predates the Otter.* log tags (builds before PR #62 log as
    SubMonitor.*). An all-blank table would read as a measurement, so the caller stops instead."""
    return not any(run["attempts"] or run["windows"] for run in runs)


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

    # Otter left open is already connected, so the first run would see no new connection.
    adb(options.serial, "shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(options.pause)
    runs = []
    for number in range(1, options.runs + 1):
        # Other apps' logs stay; this run only reads lines stamped after this moment.
        # Toybox date prints nanoseconds; an older one may leave "%N", so keep the leading number.
        since = float(re.match(r"\d+(?:\.\d+)?", adb(options.serial, "shell", "date", "+%s.%N"))[0])
        # A dozing or locked tablet never resumes Otter, so nothing would connect.
        adb(options.serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP")
        adb(options.serial, "shell", "wm", "dismiss-keyguard", check=False)
        adb(options.serial, "shell", "am", "start", "-W", "-n", ACTIVITY)
        time.sleep(options.seconds)
        text = adb(options.serial, "logcat", "-d", "-v", "epoch", *TAGS)
        adb(options.serial, "shell", "input", "keyevent", "KEYCODE_HOME")
        run = parse(text, since)
        runs.append(run)
        print(
            f"run {number}: {run['connect_ms']} ms, {len(run['windows'])} windows", file=sys.stderr
        )
        time.sleep(options.pause)
    if silent(runs):
        sys.exit(
            f"No {', '.join(tag.split(':')[0] for tag in TAGS[:-1])} lines in any run. Press Resume on the computer's host, "
            "and install the current app (cd android && ./gradlew :app:installDebug): "
            "builds before PR #62 log as SubMonitor.*."
        )
    sys.stdout.write(summarize(runs))


if __name__ == "__main__":
    main()
