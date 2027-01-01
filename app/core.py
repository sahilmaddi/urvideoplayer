"""Shared bits: paths, settings, GPU detection, helpers."""
import ctypes
import json
import logging
import os
import re
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

WIN = sys.platform == "win32"
APP = Path(__file__).resolve().parent
ROOT = APP.parent
VERSION = "1.0.0"
REPO = "https://github.com/sahilmaddi/urvideoplayer"
STORE = (ROOT / "store.txt").exists()       # Microsoft Store build: read-only install, updated by the Store


def _data_dir():
    """Beside the app for a portable copy that already has one, otherwise the user's own app data."""
    if os.environ.get("URVP_DATA"):
        return Path(os.environ["URVP_DATA"])
    if (ROOT / "data").is_dir() and not STORE or not WIN:
        return ROOT / "data"
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "URVideoPlayer"


DATA = _data_dir()
ENGINE = ROOT / "engine"
DATA.mkdir(parents=True, exist_ok=True)

FFMPEG = str(ENGINE / "ffmpeg.exe") if WIN else "ffmpeg"
DENO = ROOT / "runtime" / "Scripts" / "deno.exe"

log = logging.getLogger("urvideoplayer")
log.setLevel(logging.INFO)
_h = RotatingFileHandler(DATA / "urvideoplayer.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8")
_h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
log.addHandler(_h)

VIDEO_EXT = set("""mp4 mkv webm avi mov wmv flv f4v m4v mpg mpeg mpe m1v m2v mpv ts m2ts mts vob ogv ogm
3gp 3g2 asf rm rmvb divx dv mxf nut y4m ivf h264 h265 hevc 264 265 av1 obu wtv dvr-ms amv bik roq nsv
mjpeg mj2 mk3d evo tod trp tp""".split())
AUDIO_EXT = set("""mp3 flac wav aac m4a m4b ogg oga opus wma ape alac aiff aif aifc ac3 eac3 dts dtshd thd
mka mpc wv tta tak amr awb au snd ra caf dsf dff spx mp2 mp1 w64 gsm voc xm mod it s3m""".split())
SUB_EXT = set("srt ass ssa sub vtt idx sup smi lrc ttml".split())
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT


def ext(p):
    return os.path.splitext(str(p).split("?")[0])[1].lower().lstrip(".")


def is_url(s):
    return bool(re.match(r"https?://\S+$", s.strip(), re.I))


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def fmt(sec):
    sec = max(0, int(sec or 0))
    h, m, s = sec // 3600, sec // 60 % 60, sec % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def res_name(w, h):
    """Name a frame size the way people say it, whatever the aspect ratio."""
    big, small = max(w, h), min(w, h)
    for edge, name in ((7600, "8K"), (3800, "4K"), (2500, "1440p"), (1900, "1080p"),
                       (1270, "720p"), (1010, "576p"), (845, "480p"), (630, "360p")):
        if big >= edge:
            return name
    return f"{small}p"


class Settings(dict):
    DEFAULTS = dict(volume=100, upscale="auto", quality="best", autoconvert=False, target="auto",
                    look="film", resume=True, loudness=False, recent=[], geometry="",
                    folder=str(Path.home() / "Videos" / "URVideoPlayer"))

    def __init__(self):
        super().__init__(json.loads(json.dumps(self.DEFAULTS)))
        self.path = DATA / "settings.json"
        try:
            self.update(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("settings unreadable, using defaults: %s", e)
        old = Path.home() / "Videos" / "Upreel"         # default folder before the app was renamed
        if Path(self["folder"]) == old and not old.exists():
            self["folder"] = self.DEFAULTS["folder"]

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self, indent=1, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)

    def position(self, key):
        for r in self["recent"]:
            if r["path"] == key:
                return r.get("pos", 0)
        return 0

    def remember(self, key, title, pos, dur):
        self["recent"] = [r for r in self["recent"] if r["path"] != key]
        self["recent"].insert(0, dict(path=key, title=title, pos=pos, dur=dur))
        del self["recent"][60:]


class GPU:
    def __init__(self, name, vendor, vram):
        self.name, self.vendor, self.vram = name, vendor, vram

    @property
    def rtx(self):
        return self.vendor == 0x10DE and bool(re.search(r"\bRTX\b", self.name))

    @property
    def brand(self):
        return {0x10DE: "NVIDIA", 0x1002: "AMD", 0x8086: "Intel"}.get(self.vendor, "")


def list_gpus():
    """Ask DXGI which graphics adapters exist, strongest first."""
    if not WIN:
        return []
    out = []
    try:
        class Desc(ctypes.Structure):
            _fields_ = [("name", ctypes.c_wchar * 128), ("vendor", ctypes.c_uint), ("device", ctypes.c_uint),
                        ("subsys", ctypes.c_uint), ("rev", ctypes.c_uint), ("vram", ctypes.c_size_t),
                        ("sysram", ctypes.c_size_t), ("shared", ctypes.c_size_t),
                        ("luid", ctypes.c_longlong), ("flags", ctypes.c_uint)]
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(
            bytes.fromhex("78ae0a77 6ff2 ba4d a829 253c83d1b387".replace(" ", "")))
        factory = ctypes.c_void_p()
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(guid), ctypes.byref(factory)) != 0:
            return []

        def method(obj, idx, *types):
            table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[idx])
        i = 0
        while i < 16:
            ad = ctypes.c_void_p()
            if method(factory, 12, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))(factory, i, ctypes.byref(ad)) != 0:
                break
            d = Desc()
            method(ad, 10, ctypes.POINTER(Desc))(ad, ctypes.byref(d))
            method(ad, 2)(ad)
            if not d.flags & 2 and d.vendor != 0x1414:
                out.append(GPU(d.name.strip(), d.vendor, d.vram))
            i += 1
        method(factory, 2)(factory)
    except Exception:
        log.exception("GPU detection failed")
    return sorted(out, key=lambda g: g.vram, reverse=True)


def spawn(fn, *a):
    def run():
        try:
            fn(*a)
        except Exception:
            log.exception("worker failed")
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def no_window():
    return {"creationflags": 0x08000000} if WIN else {}
