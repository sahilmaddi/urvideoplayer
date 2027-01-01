"""Build the self-contained Windows app folder from official sources. Runs on Windows or Linux.

    python packaging/assemble.py dist/URVideoPlayer

Python and its libraries come from conda-forge, Qt and yt-dlp from PyPI, mpv and FFmpeg from
zhongfly/mpv-winbuild. Every download is checked against the SHA-256 its source publishes.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import zstandard

REPO = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve()
RT, SP = OUT / "runtime", OUT / "runtime/Lib/site-packages"
CONDA = "https://conda.anaconda.org/conda-forge/win-64/"
PY = "3.13"
DROP_CONDA = ("include/", "libs/", "Library/include", "Library/share", "Library/lib/", "share/", "Lib/test/",
              "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "etc/", "Tools/")
DROP_QT = re.compile(r"PySide6/(qml|translations|include|typesystems|glue|metatypes|scripts|lib|support|doc)/"
                     r"|PySide6/plugins/(designer|qmltooling|sqldrivers|platforminputcontexts|vectorimageformats)/"
                     r"|PySide6/[^/]*(Qml|Quick|Designer|Labs|avcodec|avformat|avutil|swscale|swresample|opengl32sw)"
                     r"|PySide6/[^/]*\.(pyi|exe|lib)$")


def get(url):
    h = {"User-Agent": "urvideoplayer-build"}
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=300) as r:
        return r.read()


def checked(url, sha):
    b = get(url)
    if hashlib.sha256(b).hexdigest() != sha:
        raise SystemExit(f"checksum mismatch: {url}")
    return b


def put(name, data):
    p = (OUT / name).resolve()
    if OUT not in p.parents:
        raise SystemExit(f"unsafe path {name}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def python_runtime(versions):
    index = json.load(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(get(CONDA + "repodata.json.zst"))))
    pk = index["packages.conda"]

    def num(s):
        return [int(x) if x.isdigit() else 0 for x in re.split(r"[._!]", s)]

    def pick(name, ok=lambda p: True):
        return max((num(p["version"]), p["build_number"], p["timestamp"], f) for f, p in pk.items()
                   if p["name"] == name and ok(p))[3]
    py = pick("python", lambda p: re.fullmatch(re.escape(PY) + r"\.\d+", p["version"]) and p["build"].endswith("cp313"))
    todo = [py]
    for d in pk[py]["depends"]:
        n = d.split()[0]
        if n in ("python_abi", "tk", "tzdata", "vc", "pip", "libpython"):
            continue
        todo.append(pick(n, (lambda p: p["version"].startswith("3.")) if n == "openssl" else (lambda p: True)))
    todo.append(pick("vcomp14"))
    for f in todo:
        z = zipfile.ZipFile(io.BytesIO(checked(CONDA + f, pk[f]["sha256"])))
        inner = next(n for n in z.namelist() if n.startswith("pkg-"))
        t = tarfile.open(fileobj=zstandard.ZstdDecompressor().stream_reader(z.read(inner)), mode="r|")
        for m in t:
            if m.isfile() and not m.name.startswith(DROP_CONDA) and not m.name.endswith(".pdb") \
                    and not m.name.startswith("Library/bin/api-ms"):
                put("runtime/" + m.name, t.extractfile(m).read())
        versions.append(f)
        print("conda", f)


def python_packages(versions):
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "pip", "download", "-q", "-d", tmp, "--platform", "win_amd64",
                        "--python-version", PY, "--implementation", "cp", "--abi", "cp313", "--abi", "abi3",
                        "--abi", "none", "--only-binary=:all:", "PySide6_Essentials", "mpv", "yt-dlp[default]",
                        "deno", "pip"], check=True)
        for w in sorted(Path(tmp).glob("*.whl")):
            z = zipfile.ZipFile(io.BytesIO(w.read_bytes()))     # keep no handle, or Windows can't delete it
            for n in z.namelist():
                if n.endswith("/") or DROP_QT.match(n):
                    continue
                t = "runtime/Lib/site-packages/" + n
                if ".data/" in n:
                    kind, rest = n.split(".data/", 1)[1].split("/", 1)
                    base = {"purelib": "runtime/Lib/site-packages/", "platlib": "runtime/Lib/site-packages/",
                            "scripts": "runtime/Scripts/", "data": "runtime/"}.get(kind)
                    if not base:
                        continue
                    t = base + rest
                put(t, z.read(n))
            versions.append(w.name)
            print("pypi", w.name)


def engine(versions):
    rel = json.loads(get("https://api.github.com/repos/zhongfly/mpv-winbuild/releases/latest"))
    versions.append(f"zhongfly/mpv-winbuild {rel['tag_name']}")
    for a in rel["assets"]:
        if not re.match(r"(mpv-dev-x86_64-\d|ffmpeg-x86_64-git)", a["name"]):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, a["name"])
            f.write_bytes(checked(a["browser_download_url"], a["digest"].removeprefix("sha256:")))
            subprocess.run([shutil.which("7z") or shutil.which("7za"), "x", "-y", f"-o{tmp}", str(f)], check=True,
                           stdout=subprocess.DEVNULL)
            for n in ("libmpv-2.dll", "ffmpeg.exe"):
                if Path(tmp, n).exists():
                    put("engine/" + n, Path(tmp, n).read_bytes())
        versions.append(a["name"])
        print("engine", a["name"])


def launcher():
    cc = shutil.which("x86_64-w64-mingw32-gcc") or shutil.which("gcc")
    rc = shutil.which("x86_64-w64-mingw32-windres") or shutil.which("windres")
    with tempfile.TemporaryDirectory() as tmp:
        res = str(Path(tmp, "r.o"))
        subprocess.run([rc, "launcher.rc", "-O", "coff", "-o", res], cwd=REPO / "launcher", check=True)
        subprocess.run([cc, "-O2", "-municode", "-mwindows", "-static", "-o", str(OUT / "URVideoPlayer.exe"),
                        "launcher.c", res], cwd=REPO / "launcher", check=True)


OUT.mkdir(parents=True, exist_ok=True)
v = []
python_runtime(v)
python_packages(v)
engine(v)
shutil.copytree(REPO / "app", OUT / "app", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
for n in ("README.md", "LICENSE", "THIRD-PARTY.md"):
    shutil.copy(REPO / n, OUT / n)
launcher()
(OUT / "BUILD.txt").write_text("Bundled components\n\n" + "\n".join(v) + "\n", "utf-8")
need = ["URVideoPlayer.exe", "engine/libmpv-2.dll", "engine/ffmpeg.exe", "runtime/pythonw.exe",
        "runtime/Scripts/deno.exe", "app/main.py"]
missing = [n for n in need if not (OUT / n).exists()]
if missing:
    raise SystemExit(f"incomplete build: {missing}")
print("built", OUT)
