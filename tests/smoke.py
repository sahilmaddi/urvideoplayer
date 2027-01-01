"""Runs the assembled app with its own Python on a real Windows machine: interface, playback, conversion, download.

    dist/URVideoPlayer/runtime/python.exe tests/smoke.py dist/URVideoPlayer
"""
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
root = Path(sys.argv[1]).resolve()
tmp = Path(tempfile.mkdtemp())
os.environ["URVP_DATA"] = str(tmp / "data")
for d in ("runtime/Scripts", "runtime/Library/bin", "runtime", "engine"):
    os.environ["PATH"] = str(root / d) + os.pathsep + os.environ["PATH"]
sys.path.insert(0, str(root / "app"))
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
import locale  # noqa: E402
locale.setlocale(locale.LC_NUMERIC, "C")
import core  # noqa: E402
import main  # noqa: E402
errors = []
sys.excepthook = lambda t, v, tb: (errors.append(v), sys.__excepthook__(t, v, tb))


def until(what, cond, limit=60):
    end = time.monotonic() + limit
    while not cond():
        if time.monotonic() > end:
            print((tmp / "data/urvideoplayer.log").read_text("utf-8")[-6000:])
            raise SystemExit(f"FAILED: {what}")
        app.processEvents()
        time.sleep(.02)
    print("ok:", what, flush=True)


media = tmp / "media"
media.mkdir()
clip = media / "clip.mp4"
subprocess.run([core.FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=8", "-f", "lavfi", "-i",
                "sine=440:d=8", "-c:v", "libx264", "-c:a", "aac", str(clip)], check=True)
w = main.Window()
w.settings["folder"] = str(tmp / "out")
w.show()
w.player.set("ao", "null")
w.open_paths([str(clip)])
until("plays video", lambda: w.player.get("time-pos", 0) > 1)
print("   ", w.player.describe(), w.player.tier, "GPUs", [g.name for g in w.gpus])
w.settings["target"] = "1080"
w.converter.add(str(clip))
until("converts to 1080p", lambda: w.converter.jobs[0].state not in ("running", "waiting"), 600)
j = w.converter.jobs[0]
assert j.state == "done", j.note
print("   ", j.note)
os.chdir(media)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
link = f"http://127.0.0.1:{srv.server_port}/clip.mp4"
w.download(link, "best")
w.download(link, "mp3")
until("downloads from a link", lambda: all(d.state not in ("running", "waiting") for d in w.downloads.jobs), 120)
for d in w.downloads.jobs:
    assert d.state == "done" and os.path.exists(d.path), d.note
v = subprocess.run([str(core.DENO), "--version"], capture_output=True, text=True).stdout.split("\n")[0]
print("ok:", v)
assert not errors, errors
print("ALL PASSED", flush=True)
w.close()
