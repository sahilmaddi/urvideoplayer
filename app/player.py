"""Playback engine (libmpv) plus the live upscaler that tunes itself to the GPU."""
import os
import time

from PySide6.QtCore import QObject, QTimer, Signal

from core import APP, DATA, ENGINE, WIN, log, res_name

if WIN:
    os.environ["PATH"] = str(ENGINE) + os.pathsep + os.environ["PATH"]
import mpv  # noqa: E402

SH = APP / "shaders"
SEP = ";" if WIN else ":"
TIERS = {
    "rtx": ("RTX Super Resolution", []),
    "max": ("AI upscale, large model", ["ArtCNN_C4F32_DS.glsl"]),
    "high": ("AI upscale", ["ArtCNN_C4F16_DS.glsl"]),
    "anime": ("Anime4K", ["Anime4K_Clamp_Highlights.glsl", "Anime4K_Restore_CNN_M.glsl",
                          "Anime4K_Upscale_CNN_x2_M.glsl", "Anime4K_AutoDownscalePre_x2.glsl",
                          "Anime4K_AutoDownscalePre_x4.glsl", "Anime4K_Upscale_CNN_x2_S.glsl"]),
    "fast": ("Fast AI upscale", ["ravu-lite-ar-r3.glsl"]),
    "light": ("Sharp scaling", []),
    "off": ("Off", []),
}


class Player(QObject):
    prop = Signal(str, object)
    ended = Signal(int, str)        # reason, error text
    loaded = Signal()
    upscale_changed = Signal()

    OBSERVE = ("time-pos", "duration", "pause", "volume", "mute", "speed", "track-list", "chapter-list",
               "video-params", "video-out-params", "osd-dimensions", "demuxer-cache-time", "frame-drop-count",
               "paused-for-cache", "media-title", "hwdec-current", "container-fps", "seeking")

    def __init__(self, wid, gpus, settings):
        super().__init__()
        self.gpus, self.settings = gpus, settings
        self.state = {}
        self.screen = (1920, 1080)
        self.tier = "off"
        self.blocked = set()         # (tier, source height) pairs this machine could not keep up with
        self.applied = None
        opts = dict(
            wid=str(int(wid)), idle="yes", force_window="no", osc="no", ytdl="no", terminal="no",
            input_default_bindings="no", input_vo_keyboard="no", input_cursor="no", cursor_autohide="no",
            hwdec="auto-safe", sub_auto="fuzzy", hr_seek="yes", volume_max="200",
            volume=str(settings["volume"]), cache="yes", demuxer_max_bytes="400MiB",
            demuxer_max_back_bytes="150MiB", screenshot_format="png", config="no",
            osd_font_size="30", osd_bar="no", osd_duration="1200", keep_open="no", load_scripts="no",
            screenshot_directory=str(settings["folder"]))
        if WIN:
            # Vulkan compiles the AI shaders in well under a second; Direct3D needs many seconds per pass.
            # RTX Super Resolution only exists on Direct3D, so those machines use that instead.
            self.d3d = bool(gpus and gpus[0].rtx)
            opts.update(vo="gpu-next,gpu", gpu_context="d3d11" if self.d3d else "winvk,d3d11", osd_font="Segoe UI",
                        gpu_shader_cache="yes", gpu_shader_cache_dir=str(DATA / "shader-cache"),
                        background="color", background_color="#000000")
            if self.d3d:
                opts["d3d11_adapter"] = gpus[0].name
        else:
            opts["vo"] = os.environ.get("URVP_VO", "gpu,x11")
            opts["ao"] = os.environ.get("URVP_AO", "")
        self.m = mpv.MPV(log_handler=self._log, loglevel="warn", **opts)
        for o, v in (("input-cursor-passthrough", "yes"), ("drag-and-drop", "no"),
                     ("watch-later-directory", str(DATA))):
            try:
                self.m[o] = v
            except Exception:
                pass
        ver = str(self.m.mpv_version)
        log.info("engine %s, GPUs %s", ver, [(g.name, g.vram >> 20) for g in gpus])
        self.prop.connect(self._on_prop)
        self._drops = (0, 0.0)
        self._calm_until = 0
        self.watch = QTimer(self, interval=1000, timeout=self._watchdog)
        self.watch.start()

    def start(self):
        """Begin reporting state. Called once the window is listening."""
        for p in self.OBSERVE:
            self.m.observe_property(p, self._observed)
        self.m.register_event_callback(self._event)

    # --- engine plumbing. Commands are async: the video window belongs to another thread, and
    # blocking the interface thread on it could deadlock.
    def cmd(self, *args, done=None):
        def cb(err, _res):
            if err:
                log.info("command %s: %s", args[:3], err)
            if done:
                done(err)
        try:
            self.m.command_async(*[str(a) for a in args], callback=cb)
        except Exception as e:
            log.info("command %s rejected: %s", args[:3], e)
            if done:
                done(e)

    def set(self, name, value, done=None):
        self.cmd("set", name, value, done=done)

    def _log(self, level, comp, text):
        log.info("mpv[%s/%s] %s", comp, level, text.strip())

    def _observed(self, name, value):
        self.prop.emit(name, value)

    def _event(self, ev):
        try:
            d = ev.as_dict(decoder=mpv.lazy_decoder)
            n = d.get("event")
            n = n.decode() if isinstance(n, bytes) else n
            if n == "end-file":
                r = d.get("reason")
                r = r.decode() if isinstance(r, bytes) else r
                e = d.get("file_error") or ""
                e = e.decode() if isinstance(e, bytes) else str(e)
                code = {"eof": 0, "stop": 2, "quit": 3, "error": 4, "redirect": 5}.get(r, r)
                self.ended.emit(int(code) if code is not None else 2, e)
            elif n == "file-loaded":
                self.loaded.emit()
        except Exception:
            log.exception("event")

    def _on_prop(self, name, value):
        self.state[name] = value
        if name in ("video-params", "osd-dimensions"):
            self.refresh_upscale()

    def get(self, name, default=None):
        v = self.state.get(name)
        return default if v is None else v

    # --- loading
    def load(self, src, title="", start=0, audio=None, headers=None):
        self.cmd("change-list", "audio-files", "clr", "")
        self.cmd("change-list", "http-header-fields", "clr", "")
        if audio:
            self.cmd("change-list", "audio-files", "append", audio)
        for k, v in (headers or {}).items():
            self.cmd("change-list", "http-header-fields", "append", f"{k}: {v}")
        self.set("force-media-title", title or "")
        self.set("start", f"{start:.2f}" if start else "none")
        self.set("pause", "no")
        self.applied = None
        self._calm(4)
        self.cmd("loadfile", src, "replace")

    def seek(self, t, how="absolute"):
        self._calm(3)
        self.cmd("seek", f"{t:.3f}", how)

    def stop(self):
        self.cmd("stop")

    def text(self, s):
        self.cmd("show-text", s, 1200)

    def close(self):
        try:
            self.m.terminate()
        except Exception:
            pass

    # --- live upscaling
    def ladder(self):
        """Quality tiers to try, best first."""
        mode = self.settings["upscale"]
        if mode == "off":
            return ["off"]
        if mode != "auto":
            return list(dict.fromkeys([mode, "fast", "light"])) if mode != "light" else ["light"]
        g = self.gpus[0] if self.gpus else None
        if g and g.rtx:
            return ["rtx", "max", "high", "fast", "light"]
        if g and g.vram > 2.5 * 2 ** 30:
            return ["max", "high", "fast", "light"]
        return ["high", "fast", "light"]

    def source(self):
        v = self.get("video-params") or {}
        w, h = v.get("dw") or v.get("w"), v.get("dh") or v.get("h")
        if v.get("rotate") in (90, 270) and w:
            w, h = h, w
        return (w, h) if w and h else None

    def output(self):
        """Size of the picture as it is actually drawn on screen."""
        s, o = self.source(), self.get("osd-dimensions") or {}
        if not s or not o.get("w"):
            return None
        k = min(o["w"] / s[0], o["h"] / s[1])
        return round(s[0] * k), round(s[1] * k)

    def set_mode(self, mode):
        self.settings["upscale"] = mode
        self.blocked.clear()
        self.applied = None
        self.refresh_upscale()

    def refresh_upscale(self):
        src = self.source()
        if not src:
            return
        hdr = (self.get("video-params") or {}).get("gamma") in ("pq", "hlg")
        room = min(self.screen[0] / src[0], self.screen[1] / src[1])
        ladder = [t for t in self.ladder() if (t, src[1]) not in self.blocked]
        if "rtx" in ladder and (hdr or not WIN or room <= 1.05):
            ladder.remove("rtx")
        self.tier = ladder[0] if ladder else "light"
        want = (self.tier, src, self.screen if self.tier == "rtx" else None)
        if want != self.applied:
            self.applied = want
            self._apply(self.tier, room)
        self.upscale_changed.emit()

    def _apply(self, tier, room):
        self._calm(4)
        # Driver upscaling renders at the full panel size, so it is already sharp on entering fullscreen.
        vf = f"d3d11vpp=scale={min(room, 4):.4f}:scaling-mode=nvidia" if tier == "rtx" else ""
        self.set("vf", vf, done=(lambda e: e and self._block("rtx")) if vf else None)
        self.set("glsl-shaders", SEP.join(str(SH / f).replace("\\", "/").replace(":", "\\:") if not WIN
                                          else str(SH / f) for f in TIERS[tier][1]))
        sharp = tier != "off"
        self.set("scale", "ewa_lanczossharp" if sharp else "bilinear")
        self.set("cscale", "ewa_lanczossharp" if sharp else "bilinear")
        self.set("dscale", "mitchell" if sharp else "bilinear")
        self.set("deband", "yes" if sharp else "no")
        log.info("upscale: %s, source %s, screen %s", tier, self.source(), self.screen)

    def _block(self, tier):
        s = self.source()
        if s:
            self.blocked.add((tier, s[1]))
            QTimer.singleShot(0, self, self.refresh_upscale)

    def _calm(self, seconds):
        self._calm_until = time.monotonic() + seconds
        self._drops = None

    def _watchdog(self):
        """Step down one quality tier when the GPU drops frames, so the picture stays smooth."""
        now = time.monotonic()
        if self.get("pause", True) or self.get("seeking") or self.get("paused-for-cache") or not self.source() \
                or self.get("speed", 1) > 1.01 or self.tier in ("off", "light"):
            self._drops = None
            return
        if now < self._calm_until:
            return
        n = self.get("frame-drop-count", 0)
        if self._drops is None or n < self._drops[0]:
            self._drops = (n, now)
            return
        if self.tier == "rtx":
            out, src = self.get("video-out-params") or {}, self.source()
            if out.get("w") and out["w"] <= src[0] * 1.02 and out.get("h", 0) <= src[1] * 1.02:
                log.info("driver upscaling did not engage")
                self._block("rtx")
                return
        span = now - self._drops[1]
        if span >= 4:
            fps = self.get("container-fps", 25) or 25
            lost = (n - self._drops[0]) / (fps * span)
            self._drops = (n, now)
            if lost > 0.05:
                log.info("%.0f%% of frames dropped on %s, stepping down", lost * 100, self.tier)
                self._block(self.tier)

    def describe(self):
        """(chip text, tooltip)"""
        s, o = self.source(), self.output()
        if not s:
            return "", ""
        a = res_name(*s)
        if not o or o[1] <= s[1] * 1.05:
            return f"{a}", f"Source {s[0]}×{s[1]}. The picture is not being enlarged, so nothing to upscale."
        name = TIERS[self.tier][0]
        b = res_name(*o)
        label = f"{a} → {b}" if a != b else a
        if self.tier == "off":
            return a, f"Source {s[0]}×{s[1]}, upscaling is off."
        return label, f"{name}\n{s[0]}×{s[1]} → {o[0]}×{o[1]} on screen"
