"""Link downloads (yt-dlp) and permanent 4K conversion (ffmpeg)."""
import itertools
import os
import re
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal

from core import APP, DENO, ENGINE, FFMPEG, WIN, ext, log, no_window, spawn, MEDIA_EXT

QUALITIES = [("best", "Best available"), ("2160", "Up to 4K"), ("1440", "Up to 1440p"), ("1080", "Up to 1080p"),
             ("720", "Up to 720p"), ("480", "Up to 480p"), ("mp3", "Audio only, MP3"), ("audio", "Audio only, original")]
_ids = itertools.count(1)


class Job:
    def __init__(self, kind, title, **kw):
        self.id, self.kind, self.title = next(_ids), kind, title
        self.state, self.pct, self.note, self.path = "waiting", 0.0, "Waiting", ""
        self.cancel = False
        self.__dict__.update(kw)


def video_format(q):
    if q.isdigit():
        return f"bv*[height<=?{q}]+ba/b[height<=?{q}]/bv*+ba/b"
    return "ba/b" if q in ("mp3", "audio") else "bv*+ba/b"


def ydl_base():
    o = dict(quiet=True, no_warnings=True, noprogress=True, noplaylist=True, windowsfilenames=True,
             retries=10, fragment_retries=10, concurrent_fragment_downloads=4, color="never")
    if WIN:
        o["ffmpeg_location"] = str(ENGINE)
        if DENO.exists():
            o["js_runtimes"] = {"deno": {"path": str(DENO)}}
    return o


class _Quiet:
    def debug(self, m): pass
    info = debug
    def warning(self, m): log.info("yt-dlp: %s", m)
    error = warning


def explain(e):
    s = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
    low = s.lower()
    if "drm" in low:
        return "This video is DRM protected, so it can't be downloaded."
    if "unsupported url" in low:
        return "No video found on that page."
    if "sign in" in low or "log in" in low or "login" in low or "cookies" in low:
        return "The site wants a signed-in account for this video."
    if "private" in low:
        return "This video is private."
    if "getaddrinfo" in low or "timed out" in low or "connection" in low:
        return "Couldn't reach the site. Check your connection and retry."
    s = re.sub(r"^\[[^\]]+\]\s*(\S+:\s*)?", "", s).split("; please report")[0]
    return s[:180]


class Resolver(QObject):
    """Turns a page link into something the player can stream right away."""
    ready = Signal(int, object)
    failed = Signal(int, str)

    def resolve(self, token, url, quality="best"):
        if ext(url) in MEDIA_EXT or ext(url) in ("m3u8", "mpd"):
            self.ready.emit(token, dict(src=url, title=os.path.basename(url.split("?")[0])))
            return
        spawn(self._run, token, url, quality)

    def _run(self, token, url, quality):
        try:
            import yt_dlp
            q = quality if quality.isdigit() else "best"
            with yt_dlp.YoutubeDL({**ydl_base(), "format": video_format(q), "extract_flat": "in_playlist",
                                   "logger": _Quiet()}) as y:
                info = y.extract_info(url, download=False)
            if info.get("_type") == "playlist":
                items = [dict(url=e.get("webpage_url") or e.get("url"), title=e.get("title") or e.get("url"))
                         for e in info.get("entries") or [] if e and (e.get("url") or e.get("webpage_url"))]
                if not items:
                    raise RuntimeError("No video found on that page.")
                self.ready.emit(token, dict(entries=items))
                return
            fs = info.get("requested_formats") or [info]
            v = next((f for f in fs if f.get("vcodec") not in (None, "none")), fs[0])
            a = next((f for f in fs if f is not v), None)
            self.ready.emit(token, dict(src=v["url"], audio=a["url"] if a else None, title=info.get("title") or url,
                                        headers=v.get("http_headers") or {}))
        except Exception as e:
            log.info("resolve failed: %s", e)
            self.failed.emit(token, explain(e))


class Downloads(QObject):
    changed = Signal(object)
    finished = Signal(object)
    LIMIT = 3

    def __init__(self, settings):
        super().__init__()
        self.settings, self.jobs = settings, []
        self.finished.connect(lambda _j: self._pump())

    def add(self, url, quality):
        j = Job("download", url, url=url, quality=quality)
        self.jobs.insert(0, j)
        self._pump()
        return j

    def retry(self, j):
        j.state, j.note, j.pct, j.cancel = "waiting", "Waiting", 0.0, False
        self._pump()

    def _pump(self):
        busy = sum(j.state == "running" for j in self.jobs)
        for j in reversed(self.jobs):
            if busy >= self.LIMIT:
                break
            twin = any(o.state == "running" and o.url == j.url for o in self.jobs)   # would share temp files
            if j.state == "waiting" and not twin:
                j.state, j.note = "running", "Finding the video"
                busy += 1
                self.changed.emit(j)
                spawn(self._run, j)

    def _run(self, j):
        last = [0.0]
        try:
            import yt_dlp
            from yt_dlp.utils import DownloadCancelled

            def hook(d):
                if j.cancel:
                    raise DownloadCancelled("cancelled")
                info = d.get("info_dict") or {}
                j.title = info.get("title") or j.title
                if d["status"] == "downloading" and time.monotonic() - last[0] > 0.2:
                    last[0] = time.monotonic()
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    got = d.get("downloaded_bytes") or 0
                    j.pct = min(100.0, 100 * got / total) if total else 0
                    part = "Sound" if info.get("vcodec") == "none" and j.quality not in ("mp3", "audio") else \
                        (f"{info['height']}p" if info.get("height") else "Audio")
                    n = info.get("playlist_index")
                    bits = [f"{n} of {info.get('n_entries') or '?'}"] if n else []
                    bits.append(part)
                    if total:
                        bits.append(f"{got / 1e6:.0f} of {total / 1e6:.0f} MB")
                    if d.get("speed"):
                        bits.append(f"{d['speed'] / 1e6:.1f} MB/s")
                    if d.get("eta"):
                        bits.append(f"{int(d['eta']) // 60}:{int(d['eta']) % 60:02} left")
                    j.note = "  ·  ".join(bits)
                    self.changed.emit(j)

            def post(d):
                if d["status"] == "started":
                    j.note = "Finishing up"
                    self.changed.emit(j)
            folder = Path(self.settings["folder"])
            folder.mkdir(parents=True, exist_ok=True)
            o = {**ydl_base(), "format": video_format(j.quality), "logger": _Quiet(),
                 "outtmpl": str(folder / ("%(title).150B [%(id)s]" + (" audio" if j.quality in ("mp3", "audio") else "")
                                         + ".%(ext)s")), "merge_output_format": "mp4/mkv",
                 "progress_hooks": [hook], "postprocessor_hooks": [post],
                 "postprocessors": [{"key": "FFmpegMetadata"}]}
            if j.quality == "mp3":
                o["postprocessors"].insert(0, {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                               "preferredquality": "0"})
            with yt_dlp.YoutubeDL(o) as y:
                info = y.extract_info(j.url)
            files = []
            for e in (info.get("entries") or [info]):
                for r in (e or {}).get("requested_downloads") or []:
                    if r.get("filepath"):
                        files.append(r["filepath"])
            if not files:
                raise RuntimeError("No video found on that page.")
            j.files, j.path, j.title = files, files[0], info.get("title") or j.title
            j.state, j.pct = "done", 100.0
            size = sum(os.path.getsize(f) for f in files if os.path.exists(f)) / 1e6
            j.note = f"Saved  ·  {size:.0f} MB" + (f"  ·  {len(files)} files" if len(files) > 1 else "")
        except Exception as e:
            if j.cancel:
                j.state, j.note = "cancelled", "Cancelled"
            else:
                log.warning("download failed: %s", e)
                j.state, j.note = "failed", explain(e)
        self.changed.emit(j)
        self.finished.emit(j)


TARGETS = [("auto", "Highest this laptop can do"), ("4320", "8K"), ("2160", "4K"), ("1440", "1440p"), ("1080", "1080p")]
LONG = {4320: 7680, 2160: 3840, 1440: 2560, 1080: 1920}
ENCODERS = [
    ("hevc_nvenc", "NVIDIA", ["-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "21", "-b:v", "0"]),
    ("hevc_amf", "AMD", ["-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]),
    ("hevc_qsv", "Intel", ["-preset", "medium", "-global_quality", "21"]),
    ("libx264", "", ["-preset", "veryfast", "-crf", "18"]),
]


class Converter(QObject):
    changed = Signal(object)
    finished = Signal(object)
    _go = Signal(object, object)

    def __init__(self, settings, gpus):
        super().__init__()
        self.settings, self.gpus, self.jobs, self.proc, self.active = settings, gpus, [], None, None
        self.cache = {}
        self._go.connect(self._start)

    def add(self, path):
        j = Job("convert", os.path.basename(path), src=path)
        self.jobs.insert(0, j)
        self._pump()
        return j

    def retry(self, j):
        j.state, j.note, j.pct, j.cancel = "waiting", "Waiting", 0.0, False
        self._pump()

    def stop(self, j):
        j.cancel = True
        if j is self.active and self.proc:
            self.proc.kill()
        elif j.state == "waiting":
            j.state, j.note = "cancelled", "Cancelled"
            self.changed.emit(j)

    def _pump(self):
        if self.active:
            return
        j = next((x for x in reversed(self.jobs) if x.state == "waiting"), None)
        if j:
            self.active = j
            j.state, j.note = "running", "Checking what your hardware can do"
            self.changed.emit(j)
            spawn(self._plan, j)

    # --- probing (worker thread)
    def _ff(self, *args, timeout=60):
        return subprocess.run([FFMPEG, "-hide_banner", "-nostdin", *args], cwd=APP, capture_output=True,
                              timeout=timeout, **no_window())

    def _encoder(self, height):
        """First encoder that really encodes at this size here, hardware before CPU."""
        if height not in self.cache:
            self.cache[height] = None
            brands = {g.brand for g in self.gpus}
            for name, brand, opts in ENCODERS:
                if brand and brand not in brands or name == "libx264" and height > 2160:
                    continue
                try:
                    r = self._ff("-loglevel", "error", "-f", "lavfi", "-i",
                                 f"color=c=gray:s={LONG[height]}x{height}:r=30", "-frames:v", "6",
                                 "-pix_fmt", "nv12" if brand else "yuv420p", "-c:v", name, *opts, "-f", "null", "-")
                    log.info("encoder %s at %s: %s %s", name, height, r.returncode, r.stderr[-200:])
                    if r.returncode == 0:
                        self.cache[height] = (name, opts)
                        break
                except Exception as e:
                    log.info("encoder %s: %s", name, e)
        return self.cache[height]

    def _ai(self):
        """ffmpeg arguments that open a Vulkan device able to run the AI model, or None."""
        if "ai" not in self.cache:
            self.cache["ai"] = None
            names = [f"vulkan=vk:{g.brand}" for g in self.gpus if g.brand] + ["vulkan=vk"]
            for n in names:
                a = ["-init_hw_device", n, "-filter_hw_device", "vk"]
                try:
                    r = self._ff("-loglevel", "error", *a, "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24",
                                 "-frames:v", "3", "-vf", self._filter(2160, "film", True, "yuv420p"), "-f", "null", "-")
                    log.info("AI filter on %s: %s %s", n, r.returncode, r.stderr[-300:])
                    if r.returncode == 0:
                        self.cache["ai"] = a
                        break
                except Exception as e:
                    log.info("AI filter on %s: %s", n, e)
        return self.cache["ai"]

    def _filter(self, height, look, ai, pix):
        k = f"min({LONG[height]}/max(iw,ih),{height}/min(iw,ih))"
        w, h = f"'trunc(iw*{k}/2)*2'", f"'trunc(ih*{k}/2)*2'"
        if ai:
            sh = {"film": "ArtCNN_C4F32_DS.glsl", "anime": "Anime4K_Upscale_CNN_x2_M.glsl"}[look]
            return (f"libplacebo=w={w}:h={h}:custom_shader_path=shaders/{sh}:upscaler=ewa_lanczossharp"
                    f":deband=true:format={pix}")
        return f"scale=w={w}:h={h}:flags=lanczos+accurate_rnd,cas=strength=0.35,format={pix}"

    def _plan(self, j):
        try:
            if not os.path.exists(j.src):
                raise RuntimeError("That file is no longer there.")
            info = self._ff("-i", j.src).stderr.decode("utf-8", "replace")
            vids = [l for l in info.splitlines() if "Video:" in l and "attached pic" not in l]
            m = re.search(r"[ ,](\d{2,5})x(\d{2,5})", vids[0]) if vids else None
            if not m:
                raise RuntimeError("There is no video in this file to upscale.")
            w, h = int(m[1]), int(m[2])
            d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
            j.dur = int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]) if d else 0
            t = self.settings["target"]
            height = next((x for x in (2160, 1440, 1080) if self._encoder(x)), 1080) if t == "auto" else int(t)
            enc = self._encoder(height)
            if not enc:
                raise RuntimeError("This laptop's encoder can't handle that size. Pick a lower one.")
            if max(w, h) >= LONG[height] * .98 or min(w, h) >= height * .98:
                raise RuntimeError(f"Already {w}×{h}, which is as large as the target.")
            ten = bool(re.search(r"yuv4\d\dp1[02]|p010", vids[0])) and enc[0] != "libx264"
            hw = enc[0] != "libx264"
            pix = "p010le" if ten else ("nv12" if hw else "yuv420p")
            ai = self._ai()
            label = {4320: "8K", 2160: "4K"}.get(height, f"{height}p")
            stem = Path(j.src).with_suffix("")
            out, n = Path(f"{stem} [{label}].mkv"), 2
            while out.exists():
                out, n = Path(f"{stem} [{label}] {n}.mkv"), n + 1
            j.path, j.tmp = str(out), str(out) + ".part"
            j.what = f"{min(w, h)}p to {label}" + ("" if ai else ", no AI model (GPU lacks Vulkan)")
            args = ["-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1", *(ai or []),
                    "-i", j.src, "-map", "0:V:0", "-map", "0:a?", "-map", "0:s?", "-map", "0:t?",
                    "-vf", self._filter(height, self.settings["look"], bool(ai), pix),
                    "-c:v", enc[0], *enc[1], *(["-profile:v", "main10"] if ten else []),
                    "-c:a", "copy", "-c:s", "srt" if "mov_text" in info else "copy", "-c:t", "copy",
                    "-max_muxing_queue_size", "4096", "-f", "matroska", j.tmp]
            self._go.emit(j, args)
        except Exception as e:
            self._go.emit(j, str(e))

    # --- running (interface thread)
    def _start(self, j, args):
        if j.cancel or isinstance(args, str):
            return self._end(j, False, args if isinstance(args, str) else "")
        log.info("convert %s", args)
        p = self.proc = QProcess(self)
        p.setWorkingDirectory(str(APP))
        tail, kv = [], {}

        def out():
            for l in bytes(p.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
                k, _, v = l.partition("=")
                kv[k.strip()] = v.strip()
                if k == "progress" and kv.get("out_time_us", "").lstrip("-").isdigit():
                    done = max(0, int(kv["out_time_us"]) / 1e6)
                    sp = re.match(r"[\d.]+", kv.get("speed", ""))
                    sp = float(sp[0]) if sp else 0
                    j.pct = min(99.9, 100 * done / j.dur) if j.dur else 0
                    bits = [j.what]
                    if sp:
                        bits.append(f"{sp:.2f}× speed")
                        if j.dur:
                            left = int((j.dur - done) / sp)
                            bits.append(f"{left // 3600}h {left // 60 % 60}m left" if left >= 3600
                                        else f"{left // 60}:{left % 60:02} left")
                    j.note = "  ·  ".join(bits)
                    self.changed.emit(j)

        def err():
            tail.append(bytes(p.readAllStandardError()).decode("utf-8", "replace"))
            del tail[:-20]
        p.readyReadStandardOutput.connect(out)
        p.readyReadStandardError.connect(err)
        p.finished.connect(lambda code, _s: self._end(j, code == 0, "".join(tail)))
        p.errorOccurred.connect(lambda e: self._end(j, False, "The converter could not start.")
                                if e == QProcess.ProcessError.FailedToStart else None)
        j.note = j.what
        self.changed.emit(j)
        p.start(FFMPEG, args)

    def _end(self, j, ok, err):
        if self.active is not j:
            return
        tmp = getattr(j, "tmp", "")
        if ok and not j.cancel:
            try:
                os.replace(tmp, j.path)
                j.state, j.pct = "done", 100.0
                j.note = f"{j.what}  ·  {os.path.getsize(j.path) / 1e6:.0f} MB"
            except OSError as e:
                j.state, j.note = "failed", str(e)
        else:
            j.state = "cancelled" if j.cancel else "failed"
            if not j.cancel:
                log.warning("convert failed: %s", err)
            lines = [l for l in err.strip().splitlines() if l.strip()]
            j.note = "Cancelled" if j.cancel else (lines[-1][:180] if lines else "Conversion failed.")
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        if self.proc:
            self.proc.deleteLater()
        self.proc = self.active = None
        self.changed.emit(j)
        self.finished.emit(j)
        self._pump()
