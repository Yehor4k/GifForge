#!/usr/bin/env python3
"""GifForge - batch video/photo -> GIF/WebP with timeline trim, interactive crop, render queue and KB-limit fitting.

Requires: Python 3.9+, `pip install PySide6 Pillow`, and ffmpeg + ffprobe in PATH.
Optional: gifski in PATH (best GIF quality). "Replace" deletes the source permanently.
"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time
import urllib.request, webbrowser
from dataclasses import dataclass, replace
from pathlib import Path
from subprocess import PIPE, Popen

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QThread, QTimer, Signal, QRectF
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImageReader, QMovie, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QInputDialog,
    QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget)


import hashlib
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTextEdit, QVBoxLayout
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit
UR = Qt.UserRole
VERSION = "1.4.0"                                       # the release build overwrites this with the tag
REPO = "Yehor4k/GifForge"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
APP = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
os.environ["PATH"] = str(APP / "bin") + os.pathsep + str(Path(getattr(sys, "_MEIPASS", APP)) / "bin") + os.pathsep + os.environ.get("PATH", "")   # bundled tools first
CONFIG = APP / "settings.json"


def use_local_temp():
    """Keep all scratch files inside the app folder; sweep leftovers of crashed sessions."""
    try:
        root = APP / "temp"
        root.mkdir(exist_ok=True)
        for d in root.iterdir():
            if time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
        (root / str(os.getpid())).mkdir(exist_ok=True)
        tempfile.tempdir = str(root / str(os.getpid()))
    except OSError:
        pass                                  # read-only folder: fall back to the system temp


def load_settings():
    d = clean(read_config())
    if d.get("engine") == "gifski" and not HAVE_GIFSKI:
        d["engine"] = "ffmpeg"
    return d


HAVE_GIFSKI = shutil.which("gifski") is not None
# crop aspect lock: None = free, 0 = same as source, else width/height
ASPECTS = {"Free": None, "Original": 0, "1:1": 1, "16:9": 16 / 9, "9:16": 9 / 16,
           "4:3": 4 / 3, "3:4": 3 / 4, "21:9": 21 / 9, "4:5": 4 / 5, "3:2": 3 / 2, "2:3": 2 / 3, "2:1": 2}
SETTINGS = ("fmt", "engine", "fps", "width", "aspect", "limit_kb", "quality", "min_quality", "min_width", "min_fps")
BUILTIN_PRESETS = {
    "High quality (no limit)": dict(limit_kb=0, width=960, fps=15, min_fps=15, quality=95, min_quality=80, min_width=480),
    "Discord 512 KB": dict(limit_kb=512, width=320, fps=24, min_fps=18, quality=90, min_quality=50, min_width=128),
    "Small 256 KB": dict(limit_kb=256, width=160, fps=20, min_fps=15, quality=90, min_quality=45, min_width=96),
    "Large 10 MB": dict(limit_kb=10240, width=720, fps=30, min_fps=20, quality=95, min_quality=70, min_width=320),
}


def clean(d):
    """Keep only known settings of the right type."""
    base = Job("")
    return {k: v for k, v in d.items() if k in SETTINGS and type(v) is type(getattr(base, k))}


def read_config():
    try:
        d = json.loads(CONFIG.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def set_theme(name):
    hints = QGuiApplication.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme({"Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}.get(name, Qt.ColorScheme.Unknown))


def ratio_of(name, W, H):
    v = ASPECTS.get(name)
    if name not in ASPECTS:
        m = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", name)
        v = int(m[1]) / int(m[2]) if m and int(m[1]) and int(m[2]) else None
    return (W / H if H else None) if v == 0 else v


@dataclass
class Job:
    src: str
    fmt: str = "Auto"                                     # Auto | GIF | WebP
    engine: str = "gifski" if HAVE_GIFSKI else "ffmpeg"  # GIF only
    fps: int = 24
    width: int = 480                                     # 0 = original
    aspect: str = "1:1"
    cx: float = 0.0                                      # crop rectangle as fractions of the source
    cy: float = 0.0
    cw: float = 1.0
    ch: float = 1.0
    start: float = 0.0
    end: float = 0.0                                     # 0 = until the end
    pos: float = 0.0                                     # playhead (preview frame)
    media: str = ""                                      # decoded proxy clip (animated WebP), else src is used
    limit_kb: int = 512                                  # 0 = no limit
    quality: int = 90                                    # max quality
    min_fps: int = 18
    min_quality: int = 40                                # floor: shrink dimensions before going below this
    min_width: int = 128                                 # smallest width the size fitter may shrink to
    status: str = "Ready"
    out: str = ""
    note: str = ""                                       # what the size fitter settled on
    info: tuple = (0, 0, 0.0, 0.0, "")                   # w, h, fps, duration, codec


def run(cmd):
    return subprocess.run(cmd, capture_output=True, creationflags=NOWIN)


def probe(path):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,avg_frame_rate,duration,codec_name:format=duration", "-of", "json", str(path)])
    d = json.loads(r.stdout or b"{}")
    s = d["streams"][0]
    n, m = (s.get("avg_frame_rate") or "0/1").split("/")
    fps = float(n) / float(m) if float(m) else 0.0
    try:
        dur = float(s.get("duration") or d.get("format", {}).get("duration") or 0)
    except ValueError:
        dur = 0.0
    return s["width"], s["height"], fps, dur, s.get("codec_name", "?")


def tfmt(t):
    m, s = divmod(max(t, 0), 60)
    return f"{int(m)}:{s:05.2f}"


def human(n):
    return f"{n / 1024:.0f} KB" if n < 1 << 20 else f"{n / (1 << 20):.2f} MB"


def mpath(j):
    return j.media or j.src


def is_anim_webp(path):
    """Animated WebP = RIFF/WEBP with a VP8X chunk whose animation flag is set."""
    try:
        with open(path, "rb") as f:
            h = f.read(32)
    except OSError:
        return False
    return len(h) >= 21 and h[:4] == b"RIFF" and h[8:12] == b"WEBP" and h[12:16] == b"VP8X" and bool(h[20] & 2)


def decode_webp_frames(path, d, log):
    """Decode every frame of an animated WebP into PNGs in d. Qt first, Pillow as a fallback.
    Returns (names, delays_ms, decoder_name)."""
    names, delays = [], []
    rd = QImageReader(path)
    log(f"  Qt reader: canRead={rd.canRead()}, reported frames={rd.imageCount()}")
    for i in range(10000):                      # read until Qt runs out; do not trust imageCount()
        dl = rd.nextImageDelay()
        img = rd.read()
        if img.isNull():
            break
        names.append(f"{i:05d}.png")
        delays.append(dl)
        img.save(os.path.join(d, names[-1]))
    if len(names) >= 2:
        if delays[0] == 0 and any(delays[1:]):  # Qt reports the delay one frame late for WebP
            delays = delays[1:] + delays[-1:]
        return names, delays, "Qt"
    log(f"  Qt decoded {len(names)} frame(s) ({rd.errorString()}); trying Pillow")
    try:
        from PIL import Image, ImageSequence
    except ImportError:
        log("  Pillow is not installed - run: pip install Pillow")
        return [], [], ""
    names, delays = [], []
    try:
        with Image.open(path) as im:
            for i, fr in enumerate(ImageSequence.Iterator(im)):
                names.append(f"{i:05d}.png")
                delays.append(int(fr.info.get("duration", 100)))
                fr.convert("RGBA").save(os.path.join(d, names[-1]))
    except Exception as e:
        log(f"  Pillow failed: {e}")
        return [], [], ""
    return names, delays, "Pillow"


def webp_proxy(path, log):
    """ffmpeg cannot reliably decode animated WebP, so decode the frames ourselves and build a lossless
    proxy clip. Returns (proxy path, real fps), or ("", 0) if not animated / could not be decoded."""
    if not is_anim_webp(path):
        return "", 0.0
    log(f"Animated WebP detected: {Path(path).name}")
    d = tempfile.mkdtemp(prefix="gifforge_webp_")
    names, delays, how = decode_webp_frames(path, d, log)
    if len(names) < 2:
        shutil.rmtree(d, ignore_errors=True)
        log("  ERROR: could not decode the animation - preview/timeline unavailable for this file.")
        return "", 0.0
    lst = os.path.join(d, "list.txt")
    with open(lst, "w") as f:
        for nm, dl in zip(names, delays):
            f.write(f"file '{nm}'\noption framerate 1000\nduration {max(dl, 20) / 1000}\n")
        f.write(f"file '{names[-1]}'\noption framerate 1000\n")
    out, err = os.path.join(d, "proxy.mkv"), b""
    for flag in (["-fps_mode", "vfr"], ["-vsync", "vfr"]):
        r = run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, *flag,
                 "-c:v", "png", "-pix_fmt", "rgba", out])
        if r.returncode == 0:
            fps = len(names) / (sum(max(x, 20) for x in delays) / 1000)
            log(f"  Decoded {len(names)} frames with {how} ({fps:.1f} fps).")
            return out, fps
        err = r.stderr
    shutil.rmtree(d, ignore_errors=True)
    log(f"  ERROR: ffmpeg could not build the proxy clip: {err.decode(errors='replace')[-300:]}")
    return "", 0.0


def cropped(j):
    return j.cw < 0.999 or j.ch < 0.999


def vf(j, w, fps):
    f = [f"fps={fps}"]
    if cropped(j):
        f.append(f"crop=w='max(2,trunc(iw*{j.cw:.5f}/2)*2)':h='max(2,trunc(ih*{j.ch:.5f}/2)*2)':"
                 f"x='trunc(iw*{j.cx:.5f})':y='trunc(ih*{j.cy:.5f})'")
    if w:
        f.append(f"scale='min({w},iw)':-2:flags=lanczos")
    return ",".join(f)


def render(j, out, q, w, fps, procs):
    pre = []
    if j.start:
        pre += ["-ss", str(j.start)]
    if j.end > j.start:
        pre += ["-t", str(j.end - j.start)]
    base = ["ffmpeg", "-v", "error", "-y", *pre, "-i", mpath(j), "-an", "-sn"]
    f = vf(j, w, fps)
    kw = dict(creationflags=NOWIN)
    if j.fmt == "GIF" and j.engine == "gifski":
        p1 = Popen(base + ["-vf", f, "-pix_fmt", "yuv444p", "-f", "yuv4mpegpipe", "-strict", "-1", "-"],
                   stdout=PIPE, stderr=PIPE, **kw)
        p2 = Popen(["gifski", "--quiet", "--quality", str(q), "--fps", str(fps), "--width", "7680", "-o", out, "-"], stdin=p1.stdout, stderr=PIPE, **kw)
        p1.stdout.close()
        procs += [p1, p2]
        err = p2.communicate()[1] + p1.stderr.read()
        p1.wait()
        rc = p2.returncode or p1.returncode
    else:
        if j.fmt == "GIF":   # ffmpeg palette route: quality -> number of colours
            colors = 16 + 240 * q // 100
            fc = (f"{f},split[a][b];[a]palettegen=max_colors={colors}:stats_mode=diff[p];"
                  f"[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
            cmd = base + ["-filter_complex", fc, "-loop", "0", out]
        else:
            mode = ["-lossless", "1", "-q:v", "100", "-pix_fmt", "bgra"] if q > 100 else ["-q:v", str(q)]
            cmd = base + ["-vf", f, "-c:v", "libwebp_anim", *mode, "-compression_level", "4",
                          "-loop", "0", out]
        p = Popen(cmd, stderr=PIPE, **kw)
        procs.append(p)
        err = p.communicate()[1]
        rc = p.returncode
    if rc:
        raise RuntimeError(err.decode(errors="replace")[-400:] or f"exit code {rc}")


def out_path(j):
    p, ext = Path(j.src), "." + j.fmt.lower()
    o, n = p.with_suffix(ext), 1
    while o.exists():
        o = p.with_name(f"{p.stem}_{n}{ext}")
        n += 1
    return str(o)


def size_ladder(j, w0, fps0):
    """(width, fps) steps: fps drops to the minimum first, then dimensions shrink down to the minimum width."""
    min_w = min(max(j.min_width, 16), w0)
    low = min(max(j.min_fps, 1), fps0)
    steps = [(w0, fps0), (w0, (fps0 + low + 1) // 2), (w0, low)]
    steps += [(max(min_w, int(w0 * r)), low) for r in (.85, .7, .6, .5, .42, .35, .3)] + [(min_w, low)]
    return list(dict.fromkeys(steps))


def fit(j, log, cancel, procs):
    """Fit the output under the KB limit. Quality is held at its floor while the size ladder is searched
    (binary search, so only a few renders); once something fits, quality is raised as far as the limit
    allows. Quality only goes below the floor as a last resort. Returns (path, over_limit, note)."""
    tmp = tempfile.mkdtemp(prefix="gifforge_")
    ext, limit = j.fmt.lower(), j.limit_kb * 1024
    w0 = min(j.width or j.info[0], max(int(j.info[0] * j.cw), 2))      # never upscale
    fps0 = min(j.fps, max(1, round(j.info[2]))) if j.info[2] >= 1 else j.fps   # never above the source fps
    qmax = j.quality
    qmin = min(j.min_quality, qmax)
    smallest, cfg, count = [None, None], {}, [0]
    name = Path(j.src).name

    def attempt(q, w, fps):
        count[0] += 1
        out = os.path.join(tmp, f"{count[0]}.{ext}")
        render(j, out, q, w, fps, procs)
        size = os.path.getsize(out)
        cfg[out] = f"{'lossless' if q > 100 else f'q{q}'} · {w}px · {fps} fps"
        log(f"  {name}: q={q} {w}px {fps}fps -> {size // 1024} KB")
        if smallest[0] is None or size < smallest[0]:
            smallest[:] = [size, out]
        return out, size

    def raise_quality(best, w, fps, lo, hi):
        while lo <= hi and not cancel.is_set():
            mid = (lo + hi) // 2
            out, size = attempt(mid, w, fps)
            if size <= limit:
                best, lo = out, mid + 1
                if size >= 0.9 * limit or hi - lo < 4:     # close enough: skip the last renders
                    break
            else:
                hi = mid - 1
        return best

    try:
        best = None
        if not limit:
            best = attempt(qmax, w0, fps0)[0]
        elif (j.fmt == "WebP" and qmax >= 90 and j.info[4] in ("png", "bmp", "gif", "tiff", "webp (animated)")
              and attempt(101, w0, fps0)[1] <= limit):
            best, idx = list(cfg)[-1], 0                  # lossless fits: nothing can beat it
        else:
            ladder = size_ladder(j, w0, fps0)
            idx = None
            out, size = attempt(qmin, *ladder[0])
            if size <= limit:
                idx, best = 0, out
            else:                                         # find the largest ladder step that fits
                lo, hi = 1, len(ladder) - 1
                while lo <= hi and not cancel.is_set():
                    mid = (lo + hi) // 2
                    out, size = attempt(qmin, *ladder[mid])
                    if size <= limit:
                        idx, best, hi = mid, out, mid - 1
                    else:
                        lo = mid + 1
            if best:
                w, fps = ladder[idx]
                if idx == 0 and qmax > qmin:              # lots of headroom: try max quality directly
                    out, size = attempt(qmax, w, fps)
                    best = out if size <= limit else raise_quality(best, w, fps, qmin + 1, qmax - 1)
                else:
                    best = raise_quality(best, w, fps, qmin + 1, qmax)
            elif not cancel.is_set():                     # last resort: smallest step, quality below the floor
                best = raise_quality(None, *ladder[-1], 3, qmin - 1)
        over = best is None
        final = out_path(j)
        pick = smallest[1] if over else best
        shutil.move(pick, final)
        return final, over, cfg.get(pick, "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def score(j, out, log):
    """SSIM (1.0 = identical) of an output against the untouched clip at full target size and fps."""
    W, H = j.info[0], j.info[1]
    w = min(j.width or W, max(int(W * j.cw), 2)) // 2 * 2
    h = max(round(w * H * j.ch / (W * j.cw) / 2) * 2, 2)
    fps = min(j.fps, max(1, round(j.info[2]))) if j.info[2] >= 1 else j.fps
    proxy = webp_proxy(out, log)[0]
    pre = (["-ss", str(j.start)] if j.start else []) + (["-t", str(j.end - j.start)] if j.end > j.start else [])
    norm = f"scale={w}:{h}:flags=lanczos,format=yuv444p,setpts=PTS-STARTPTS"
    r = run(["ffmpeg", "-hide_banner", *pre, "-i", mpath(j), "-i", proxy or out, "-filter_complex",
             f"[0:v]{vf(j, 0, fps)},{norm}[a];[1:v]fps={fps},{norm}[b];[b][a]ssim", "-an", "-f", "null", "-"])
    if proxy:
        shutil.rmtree(os.path.dirname(proxy), ignore_errors=True)
    m = re.findall(rb"All:([0-9.]+)", r.stderr)
    return float(m[-1]) if m else 0.0


def auto_fit(j, log, cancel, procs):
    """Encode both formats, keep the one that fits the limit and looks closest to the source."""
    made, keep = [], None
    try:
        for fmt in ("WebP", "GIF"):
            c = replace(j, fmt=fmt)
            path, over, note = fit(c, log, cancel, procs)
            made.append([not over, 0.0, path, over, note, fmt])
            if fmt == "WebP" and not over and j.info[4] not in ("png", "bmp", "gif", "tiff", "webp (animated)"):
                m = re.match(r"q(\d+) · (\d+)px · (\d+) fps", note)
                full = min(j.width or j.info[0], int(j.info[0] * j.cw))
                if m and int(m[1]) >= 75 and int(m[2]) >= full - 1 and int(m[3]) >= min(j.fps, round(j.info[2])):
                    keep, j.fmt = made[-1], fmt
                    return path, over, note
            made[-1][1] = score(c, path, log)
            log(f"  {fmt}: similarity {made[-1][1]:.4f}" + (" (over limit)" if over else ""))
        keep = max(made, key=lambda r: r[:2])
        j.fmt = keep[5]
        return keep[2], keep[3], keep[4]
    finally:
        for r in made:
            if r is not keep:
                os.remove(r[2])


class Worker(QThread):
    status = Signal(object, str)
    log = Signal(str)

    def __init__(self, jobs):
        super().__init__()
        self.jobs, self.cancel, self.procs = jobs, threading.Event(), []
        self.resume = threading.Event()
        self.resume.set()

    def step(self, msg):
        self.log.emit(msg)
        self.resume.wait()

    def stop(self):
        self.cancel.set()
        self.resume.set()
        for p in self.procs:
            try:
                p.kill()
            except Exception:
                pass

    def run(self):
        for j in self.jobs:
            self.resume.wait()
            if self.cancel.is_set():
                self.status.emit(j, "Cancelled")
                continue
            self.status.emit(j, "Rendering...")
            try:
                j.out, over, j.note = (auto_fit if j.fmt == "Auto" else fit)(j, self.step, self.cancel, self.procs)
                kb = os.path.getsize(j.out) // 1024
                self.status.emit(j, f"Done {kb} KB" + (" - OVER LIMIT" if over else ""))
            except Exception as e:
                self.status.emit(j, "Cancelled" if self.cancel.is_set() else "Failed")
                self.log.emit(f"{Path(j.src).name}: {e}")


class Strip(QThread):
    """Builds the filmstrip image for the timeline in the background."""
    done = Signal(str, bytes)

    def __init__(self, src, media, dur):
        super().__init__()
        self.src, self.media, self.dur = src, media, dur

    def run(self):
        n = 24
        skip = ["-skip_frame", "nokey"] if self.dur > 60 else []   # long files: keyframes only (fast)
        r = run(["ffmpeg", "-v", "error", *skip, "-i", self.media, "-an", "-vf",
                 f"fps={n}/{max(self.dur, 0.1)},scale=-2:52,tile={n}x1", "-frames:v", "1",
                 "-f", "image2pipe", "-c:v", "png", "-"])
        self.done.emit(self.src, r.stdout)


class UpdateCheck(QThread):
    """Asks GitHub for the newest release. Runs only when the button is clicked."""
    done = Signal(str, object)  # latest version ("" on failure), release data or error text

    def run(self):
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                         headers={"User-Agent": "GifForge"})
            with urllib.request.urlopen(req, timeout=3) as r:
                d = json.load(r)
            self.done.emit(d["tag_name"].lstrip("v"), d)
        except Exception as e:
            self.done.emit("", str(e))


def update_asset():
    """Which release file can replace this copy, or None (source code, portable zip)."""
    if not getattr(sys, "frozen", False):
        return None
    if (APP / "unins000.exe").exists():
        return "GifForge-Setup.exe"
    return "GifForge.exe" if Path(sys._MEIPASS).parent != APP else None


class Download(QThread):
    done = Signal(str, str)      # downloaded file, error text

    def __init__(self, asset):
        super().__init__()
        self.asset = asset

    def run(self):
        try:
            folder = APP / "temp" / "update"
            folder.mkdir(parents=True, exist_ok=True)
            path, sha = folder / self.asset["name"], hashlib.sha256()
            with urllib.request.urlopen(self.asset["browser_download_url"], timeout=30) as r, open(path, "wb") as f:
                while chunk := r.read(1 << 20):
                    if self.isInterruptionRequested():
                        return
                    sha.update(chunk)
                    f.write(chunk)
            want = self.asset.get("digest") or ""
            if want.startswith("sha256:") and want[7:] != sha.hexdigest():
                raise OSError("The download is damaged (checksum mismatch).")
            self.done.emit(str(path), "")
        except Exception as e:
            self.done.emit("", str(e))


class Grab(QThread):
    """Extracts one preview frame in the background so dragging the timeline never blocks the UI."""
    done = Signal(tuple, bytes)

    def __init__(self, media, pos, key):
        super().__init__()
        self.media, self.pos, self.key = media, pos, key

    def run(self):
        r = run(["ffmpeg", "-v", "error", "-ss", str(max(self.pos, 0)), "-i", self.media, "-frames:v", "1",
                 "-vf", "scale=640:-2", "-f", "image2pipe", "-c:v", "png", "-"])
        self.done.emit(self.key, r.stdout)


# ---------------------------------------------------------------- crop geometry
def resize_rect(rect, hd, p, ratio, W, H, m=8):
    """Photoshop-style resize of rect (l,t,r,b in source px) by handle `hd` (letters l/r/t/b) toward point p."""
    l, t, rr, b = rect
    px, py = min(max(p[0], 0), W), min(max(p[1], 0), H)
    if "l" in hd:
        l = min(px, rr - m)
    if "r" in hd:
        rr = max(px, l + m)
    if "t" in hd:
        t = min(py, b - m)
    if "b" in hd:
        b = max(py, t + m)
    if ratio:
        w, h = rr - l, b - t
        hx, vy = ("l" in hd or "r" in hd), ("t" in hd or "b" in hd)
        room_w = rr if "l" in hd else W - l
        room_h = b if "t" in hd else H - t
        if hx and vy:                                  # corner: opposite corner stays put
            w = min(max(w, h * ratio), room_w, room_h * ratio)
            h = w / ratio
            l, rr = (rr - w, rr) if "l" in hd else (l, l + w)
            t, b = (b - h, b) if "t" in hd else (t, t + h)
        elif hx:                                       # side handle: grow/shrink height around centre
            cy = (rect[1] + rect[3]) / 2
            w = min(w, 2 * min(cy, H - cy) * ratio, room_w)
            h = w / ratio
            l, rr = (rr - w, rr) if "l" in hd else (l, l + w)
            t, b = cy - h / 2, cy + h / 2
        else:
            cx = (rect[0] + rect[2]) / 2
            h = min(h, 2 * min(cx, W - cx) / ratio, room_h)
            w = h * ratio
            t, b = (b - h, b) if "t" in hd else (t, t + h)
            l, rr = cx - w / 2, cx + w / 2
    return (l, t, rr, b)


class Preview(QWidget):
    """Frame preview with a Photoshop-like crop box: drag inside to move, drag handles to resize,
    drag outside to draw a new box. Respects the aspect lock."""
    cropped = Signal(tuple)   # (cx, cy, cw, ch) as fractions

    def __init__(self):
        super().__init__()
        self.setMinimumSize(380, 220)
        self.setMouseTracking(True)
        self.pm, self.W, self.H, self.box, self.ratio = None, 0, 0, (0, 0, 0, 0), None
        self.mode, self.last, self.anchor = None, None, None

    def set(self, pm, W, H, norm, ratio):
        self.pm, self.W, self.H, self.ratio = pm, W, H, ratio
        self.box = (norm[0] * W, norm[1] * H, (norm[0] + norm[2]) * W, (norm[1] + norm[3]) * H)
        self.update()

    def geom(self):
        k = min(self.width() / self.W, self.height() / self.H) if self.W else 1
        return (self.width() - self.W * k) / 2, (self.height() - self.H * k) / 2, k

    def wrect(self):
        ox, oy, k = self.geom()
        l, t, r, b = self.box
        return ox + l * k, oy + t * k, ox + r * k, oy + b * k

    def src_pt(self, pos):
        ox, oy, k = self.geom()
        return (pos.x() - ox) / k, (pos.y() - oy) / k

    def hit(self, pos):
        L, T, R, B = self.wrect()
        x, y, g = pos.x(), pos.y(), 9
        inx, iny = L - g <= x <= R + g, T - g <= y <= B + g
        h = ""
        if iny and abs(y - T) <= g:
            h += "t"
        elif iny and abs(y - B) <= g:
            h += "b"
        if inx and abs(x - L) <= g:
            h += "l"
        elif inx and abs(x - R) <= g:
            h += "r"
        if h:
            return h
        return "move" if L < x < R and T < y < B else None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(24, 24, 28))
        if not self.pm or self.pm.isNull() or not self.W:
            return
        ox, oy, k = self.geom()
        img = QRectF(ox, oy, self.W * k, self.H * k)
        p.drawPixmap(img, self.pm, QRectF(self.pm.rect()))
        L, T, R, B = self.wrect()
        box = QRectF(L, T, R - L, B - T)
        full, hole = QPainterPath(), QPainterPath()
        full.addRect(img)
        hole.addRect(box)
        p.fillPath(full.subtracted(hole), QColor(0, 0, 0, 150))
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        for i in (1, 2):                                   # rule-of-thirds guides
            p.drawLine(int(L + box.width() * i / 3), int(T), int(L + box.width() * i / 3), int(B))
            p.drawLine(int(L), int(T + box.height() * i / 3), int(R), int(T + box.height() * i / 3))
        p.setPen(QPen(QColor("#44aaff"), 2))
        p.drawRect(box)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor("#44aaff"), 1))
        for x in (L, (L + R) / 2, R):
            for y in (T, (T + B) / 2, B):
                if (x, y) != ((L + R) / 2, (T + B) / 2):
                    p.drawRect(QRectF(x - 4, y - 4, 8, 8))
        l, t, r, b = self.box
        p.setPen(QColor("white"))
        p.drawText(QRectF(L + 8, T + 6, 200, 18), Qt.AlignLeft, f"{r - l:.0f} x {b - t:.0f} px")

    def mousePressEvent(self, e):
        if not self.W or e.button() != Qt.LeftButton:
            return
        h, p = self.hit(e.position()), self.src_pt(e.position())
        if h == "move":
            self.mode, self.last = "move", p
        elif h:
            self.mode = h
        else:
            self.mode = "new"
            self.anchor = (min(max(p[0], 0), self.W), min(max(p[1], 0), self.H))

    def mouseMoveEvent(self, e):
        if not self.W:
            return
        p = self.src_pt(e.position())
        if not (e.buttons() & Qt.LeftButton) or not self.mode:
            h = self.hit(e.position())
            key = "".join(sorted(h)) if h and h != "move" else h
            cur = {"lt": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "rt": Qt.SizeBDiagCursor,
                   "bl": Qt.SizeBDiagCursor, "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
                   "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor, "move": Qt.SizeAllCursor}.get(key, Qt.CrossCursor)
            self.setCursor(cur)
            return
        W, H = self.W, self.H
        if self.mode == "move":
            l, t, r, b = self.box
            dx = min(max(p[0] - self.last[0], -l), W - r)
            dy = min(max(p[1] - self.last[1], -t), H - b)
            self.box, self.last = (l + dx, t + dy, r + dx, b + dy), p
        elif self.mode == "new":
            ax, ay = self.anchor
            hd = ("r" if p[0] >= ax else "l") + ("b" if p[1] >= ay else "t")
            self.box = resize_rect((ax, ay, ax, ay), hd, p, self.ratio, W, H)
        else:
            self.box = resize_rect(self.box, self.mode, p, self.ratio, W, H)
        l, t, r, b = self.box
        self.cropped.emit((l / W, t / H, (r - l) / W, (b - t) / H))
        self.update()

    def mouseReleaseEvent(self, _):
        self.mode = None


# ---------------------------------------------------------------- timeline
class Timeline(QWidget):
    """Filmstrip timeline: drag the yellow handles to trim, click/drag the bar to scrub the preview."""
    trimmed = Signal(float, float)
    scrub = Signal(float)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(92)
        self.setMouseTracking(True)
        self.dur = self.a = self.b = self.pos = 0.0
        self.strip, self.drag, self.step = None, None, 0.04   # step = one source frame

    def set(self, dur, a, b, pos, strip=None):
        self.dur, self.a, self.b, self.pos, self.strip = dur, a, b, pos, strip
        self.update()

    def bar(self):
        return QRectF(14, 8, max(self.width() - 28, 10), 52)

    def x(self, t):
        r = self.bar()
        return r.left() + (r.width() * t / self.dur if self.dur else 0)

    def t(self, x):
        r = self.bar()
        return min(max((x - r.left()) / r.width(), 0), 1) * self.dur

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.bar()
        if not self.dur:
            p.setPen(self.palette().windowText().color())
            p.drawText(self.rect(), Qt.AlignCenter, "Still image - no timeline")
            return
        p.fillRect(r, QColor(40, 40, 48))
        if self.strip and not self.strip.isNull():
            p.drawPixmap(r, self.strip, QRectF(self.strip.rect()))
        xa, xb = self.x(self.a), self.x(self.b)
        p.fillRect(QRectF(r.left(), r.top(), xa - r.left(), r.height()), QColor(0, 0, 0, 170))
        p.fillRect(QRectF(xb, r.top(), r.right() - xb, r.height()), QColor(0, 0, 0, 170))
        gold = QColor("#ffc233")
        p.setPen(QPen(gold, 3))
        p.drawLine(int(xa), int(r.top()), int(xb), int(r.top()))
        p.drawLine(int(xa), int(r.bottom()), int(xb), int(r.bottom()))
        p.fillRect(QRectF(xa - 8, r.top() - 3, 8, r.height() + 6), gold)       # start handle
        p.fillRect(QRectF(xb, r.top() - 3, 8, r.height() + 6), gold)           # end handle
        p.setPen(QPen(QColor("white"), 2))
        px = self.x(self.pos)
        p.drawLine(int(px), int(r.top() - 4), int(px), int(r.bottom() + 4))   # playhead
        p.setPen(self.palette().windowText().color())
        y = QRectF(r.left(), r.bottom() + 12, r.width(), 18)
        p.drawText(y, Qt.AlignLeft, f"Start {tfmt(self.a)}")
        p.drawText(y, Qt.AlignHCenter, f"Length {self.b - self.a:.2f}s of {self.dur:.2f}s   |   playhead {tfmt(self.pos)}")
        p.drawText(y, Qt.AlignRight, f"End {tfmt(self.b)}")

    def near(self, x):
        da, db = abs(x - (self.x(self.a) - 4)), abs(x - (self.x(self.b) + 4))
        return ("a" if da <= db else "b") if min(da, db) <= 12 else None

    def mousePressEvent(self, e):
        if self.dur:
            self.drag = self.near(e.position().x()) or "head"
            self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if not self.dur:
            return
        x = e.position().x()
        if not self.drag:
            self.setCursor(Qt.SizeHorCursor if self.near(x) else Qt.ArrowCursor)
            return
        t = self.t(x)
        if self.drag == "a":
            self.a = max(min(t, self.b - 0.1), 0)
            self.pos = self.a
            self.trimmed.emit(self.a, self.b)
        elif self.drag == "b":
            self.b = min(max(t, self.a + 0.1), self.dur)
            self.pos = max(self.b - self.step, self.a)
            self.trimmed.emit(self.a, self.b)
        else:
            self.pos = t
        self.scrub.emit(self.pos)
        self.update()

    def mouseReleaseEvent(self, _):
        self.drag = None


# ---------------------------------------------------------------- review dialog
def movie_from_file(path):
    """QMovie that reads from memory, so the file on disk is never held open (Windows refuses to
    delete/rename a file another handle has open)."""
    buf = QBuffer()
    buf.setData(QByteArray(Path(path).read_bytes()))
    buf.open(QIODevice.ReadOnly)
    mv = QMovie(buf)
    buf.setParent(mv)
    return mv


def delete_file(path):
    last = None
    for _ in range(8):                 # tolerate a short-lived lock (antivirus, indexer, a finishing ffmpeg)
        try:
            os.remove(path)
            return
        except OSError as e:
            last = e
            QApplication.processEvents()
            time.sleep(0.3)
    raise last


class EndSpin(QDoubleSpinBox):
    """Trim end: 0.00 ... video length, then "To end" as the last step."""

    def textFromValue(self, v):
        return "To end" if v >= self.maximum() - 0.005 else self.locale().toString(v, "f", 2) + " s"

    def valueFromText(self, text):
        t = text.replace("s", "").strip()
        return self.maximum() if t == "To end" else self.locale().toDouble(t)[0]

    def validate(self, text, pos):
        t = text.replace("s", "").strip()
        if t == "To end" or self.locale().toDouble(t)[1]:
            return QValidator.Acceptable, text, pos
        return (QValidator.Intermediate if not t or t in "To end" else QValidator.Invalid), text, pos


class Scrub(QObject):
    def __init__(self, spin):
        super().__init__(spin)
        self.spin, self.x, self.base, self.drag = spin, 0, 0, False
        spin.lineEdit().setCursor(Qt.SizeHorCursor)
        spin.lineEdit().installEventFilter(self)

    def eventFilter(self, le, e):
        s = self.spin
        if e.type() == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
            self.x, self.base, self.drag = e.globalPosition().x(), s.value(), False
        elif e.type() == QEvent.MouseMove and e.buttons() & Qt.LeftButton:
            dx = e.globalPosition().x() - self.x
            if self.drag or abs(dx) > 5:
                self.drag = True
                step = max(s.singleStep(), self.base // 100) if isinstance(self.base, int) else s.singleStep()
                s.setValue(self.base + int(dx / 4) * step)
                return True
        elif e.type() == QEvent.MouseButtonRelease and self.drag:
            self.drag = False
            le.deselect()
            return True
        elif e.type() == QEvent.MouseButtonRelease and e.button() == Qt.LeftButton:
            QTimer.singleShot(0, s.selectAll)
        return False


class Review(QDialog):
    """Original vs converted, side by side with a stats table, before the source file is deleted."""
    BOX = (440, 330)

    def __init__(self, jobs, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Review & replace source files")
        self.jobs, self.i, self.mo, self.mc = jobs, -1, None, None
        self.vo, self.vc = QLabel(alignment=Qt.AlignCenter), QLabel(alignment=Qt.AlignCenter)
        self.cap_o, self.cap_c = QLabel(alignment=Qt.AlignCenter), QLabel(alignment=Qt.AlignCenter)
        for v in (self.vo, self.vc):
            v.setFixedSize(*self.BOX)
        self.stats = QLabel(textFormat=Qt.RichText)
        self.info = QLabel(wordWrap=True)
        lay = QVBoxLayout(self)
        grid = QHBoxLayout()
        for cap, view in ((self.cap_o, self.vo), (self.cap_c, self.vc)):
            col = QVBoxLayout()
            col.addWidget(cap)
            col.addWidget(view)
            grid.addLayout(col)
        lay.addLayout(grid)
        lay.addWidget(self.stats, alignment=Qt.AlignHCenter)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        for text, fn in (("Replace source (delete original)", self.replace), ("Keep both", self.next),
                         ("Stop review", self.accept)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.next()

    def release(self):
        for mv, view in ((self.mo, self.vo), (self.mc, self.vc)):
            if mv:
                mv.stop()
                view.clear()
                mv.deleteLater()
        self.mo = self.mc = None
        QApplication.processEvents()

    def show_movie(self, mv, label):
        mv.jumpToFrame(0)
        if not mv.isValid():
            return None
        def paint(*_):
            pm = mv.currentPixmap()
            if pm.width() > self.BOX[0] or pm.height() > self.BOX[1]:
                pm = pm.scaled(*self.BOX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            label.setPixmap(pm)

        size = mv.currentPixmap().size()
        mv.frameChanged.connect(paint)
        mv.start()
        paint()
        return size

    def next(self):
        self.release()
        self.i += 1
        if self.i >= len(self.jobs):
            return self.accept()
        j = self.jobs[self.i]
        ow, oh, ofps, odur, codec = j.info
        # converted (animated)
        self.mc = movie_from_file(j.out)
        csize = self.show_movie(self.mc, self.vc)
        if csize is None:
            self.vc.setText("Preview not available")
        frames = self.mc.frameCount() if csize else 0
        # original: animate it if Qt can (gif/webp/apng), else show a still frame at the trim start
        self.mo = movie_from_file(j.src)
        if self.mo.isValid() and self.mo.frameCount() > 1 and self.show_movie(self.mo, self.vo):
            self.cap_o.setText("<b>Original</b>")
        else:
            self.mo.deleteLater()
            self.mo = None
            r = run(["ffmpeg", "-v", "error", "-ss", str(j.start), "-i", mpath(j), "-frames:v", "1",
                     "-vf", "scale='min(880,iw)':-2", "-f", "image2pipe", "-c:v", "png", "-"])
            pm = QPixmap()
            pm.loadFromData(r.stdout)
            if pm.isNull():
                pm = QPixmap(j.src)
            big = pm.width() > self.BOX[0] or pm.height() > self.BOX[1]
            self.vo.setPixmap(pm.scaled(*self.BOX, Qt.KeepAspectRatio, Qt.SmoothTransformation) if big else pm)
            self.cap_o.setText("<b>Original</b> (still frame, uncropped)")
            if odur >= 0.2:                      # video: play a small temporary copy of the trimmed part
                tmp = os.path.join(tempfile.gettempdir(), f"review_{self.i}.gif")
                run(["ffmpeg", "-v", "error", "-y", "-ss", str(j.start), "-t", str(min((j.end or odur) - j.start, 15)),
                     "-i", mpath(j), "-vf", "fps=15,scale='min(440,iw)':'min(330,ih)':force_original_aspect_ratio=decrease,"
                     "split[a][b];[a]palettegen[p];[b][p]paletteuse", "-loop", "0", tmp])
                if os.path.exists(tmp):
                    self.mo = movie_from_file(tmp)
                    if self.show_movie(self.mo, self.vo):
                        self.cap_o.setText("<b>Original</b> (uncropped preview)")
        self.cap_c.setText("<b>Converted</b>")
        # stats table
        a, b = os.path.getsize(j.src), os.path.getsize(j.out)
        clip = ((j.end or odur) - j.start) if odur >= 0.2 else 0
        cw, chh = (csize.width(), csize.height()) if csize else (0, 0)
        cfps = f"{frames / clip:.1f} fps" if frames > 1 and clip else "?"
        pix = f"{cw * chh / (ow * oh) * 100:.0f}% of the pixels" if csize and ow and oh else ""
        good = "#3fb950" if b < a else "#e5534b"
        rows = [
            ("File size", human(a), human(b), f"<span style='color:{good}'>{(b / a - 1) * 100:+.1f}%</span>"),
            ("Dimensions", f"{ow} x {oh}", f"{cw} x {chh}" if csize else "?", pix),
            ("Frame rate", f"{ofps:.2f} fps" if odur >= 0.2 else "-", cfps, ""),
            ("Duration", tfmt(odur) if odur >= 0.2 else "still image", tfmt(clip) if clip else "-",
             "trimmed" if clip and abs(clip - odur) > 0.05 else ""),
            ("Frames", f"~{round(ofps * odur)}" if odur >= 0.2 else "1", str(frames or "?"), ""),
            ("Format", codec, f"{j.fmt}" + (f" ({j.engine})" if j.fmt == "GIF" else ""), j.note),
        ]
        td = "<td style='padding:3px 14px'>"
        html = ("<table cellspacing='0'><tr><th></th><th style='padding:3px 14px'>Original</th>"
                "<th style='padding:3px 14px'>Converted</th><th style='padding:3px 14px'>Change</th></tr>"
                + "".join(f"<tr>{td}<b>{k}</b></td>{td}{x}</td>{td}{y}</td>{td}{z}</td></tr>" for k, x, y, z in rows)
                + "</table>")
        self.stats.setText(html)
        self.info.setText(f"<b>{Path(j.src).name}</b> &rarr; <b>{Path(j.out).name}</b>. Replacing deletes "
                          f"the original permanently.  [{self.i + 1}/{len(self.jobs)}]")

    def replace(self):
        j = self.jobs[self.i]
        self.release()
        try:
            delete_file(j.src)
            target = Path(j.src).with_suffix(Path(j.out).suffix)
            if str(target) != j.out and not target.exists():
                os.replace(j.out, target)
                j.out = str(target)
            j.status = "Replaced"
        except Exception as e:
            QMessageBox.warning(self, "GifForge", f"Could not replace the source:\n{e}\n\nThe converted file was kept; close any program that has the original open and try again.")
        self.next()


# ---------------------------------------------------------------- main window
class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("GifForge")
        self.resize(1280, 900)
        self.setAcceptDrops(True)
        self.worker, self.loading, self.pm, self.pm_key = None, False, None, None
        self.strips, self.threads, self.proxies = {}, [], []
        self.scrub_timer = QTimer(singleShot=True, interval=50)
        self.grabber = None
        self.scrub_timer.timeout.connect(self.update_preview)

        self.files, self.queue = QListWidget(), QListWidget()
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.queue.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.files.currentItemChanged.connect(lambda *_: self.load(self.cur()))

        def btn(text, fn):
            b = QPushButton(text)
            b.clicked.connect(fn)
            return b

        def row(*bs):
            h = QHBoxLayout()
            for b in bs:
                h.addWidget(b)
            return h

        self.start_btn = btn("Start queue", self.start)
        self.stop_btn = btn("Stop", lambda: self.worker and self.worker.stop())
        self.chk = QCheckBox("Review && replace source files when the queue finishes")
        self.last = load_settings()
        self.chk.setChecked(True)
        self.play_timer = QTimer(interval=80)
        self.play_timer.timeout.connect(self.tick)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(QLabel("Files (drop files/folders anywhere)"))
        lv.addWidget(self.files, 3)
        lv.addLayout(row(btn("Add files", self.add_dialog), btn("Add folder", self.add_folder),
                         btn("Remove", self.remove_files)))
        lv.addLayout(row(btn("Queue selected", lambda: self.enqueue(False)),
                         btn("Queue all", lambda: self.enqueue(True))))
        lv.addWidget(QLabel("Render queue"))
        lv.addWidget(self.queue, 2)
        lv.addLayout(row(self.start_btn, self.stop_btn, btn("Remove", self.remove_queue),
                         btn("Remove all", self.remove_all)))
        self.pause_btn = btn("Pause", self.toggle_pause)
        lv.addWidget(self.pause_btn)
        lv.addWidget(self.chk)
        self.upd_btn = btn(f"Check for updates (v{VERSION})", self.check_updates)
        lv.addWidget(self.upd_btn)
        self.w_theme = QComboBox()
        self.w_theme.addItems(["System", "Light", "Dark"])
        self.w_theme.setCurrentText(read_config().get("theme", "System"))
        set_theme(self.w_theme.currentText())
        self.w_theme.currentTextChanged.connect(lambda t: (set_theme(t), self.save_settings()))
        self.hidden = set(read_config().get("hidden") or [])
        lv.addWidget(btn("Settings", lambda: self.settings_dlg.show()))

        # settings widgets
        def spin(lo, hi, suf="", special=None):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setSuffix(suf)
            if special:
                s.setSpecialValueText(special)
            return s

        self.w_fmt, self.w_eng, self.w_aspect = QComboBox(), QComboBox(), QComboBox()
        self.w_fmt.addItems(["Auto", "GIF", "WebP"])
        self.w_eng.addItems((["gifski"] if HAVE_GIFSKI else []) + ["ffmpeg"])
        self.w_aspect.addItems(ASPECTS)
        self.w_aspect.setEditable(True)
        self.w_aspect.setToolTip("Pick a ratio or type your own, e.g. 5:7, then press Enter")
        self.w_fps, self.w_width = spin(1, 60, " fps"), spin(0, 7680, " px", "Original")
        self.w_limit, self.w_q = spin(0, 2_000_000, " KB", "No limit"), spin(1, 100)
        self.w_qmin = spin(1, 100)
        self.w_minw = spin(16, 7680, " px")
        self.w_minfps = spin(1, 50, " fps")
        self.w_minfps.setToolTip("Over the size limit, fps drops to this before the picture shrinks.")
        self.w_minw.setToolTip("The size fitter never shrinks the width below this\n(it lowers fps instead, then quality as a last resort).")
        self.w_qmin.setToolTip("When the size limit is exceeded, dimensions (then fps) shrink first;\n"
                               "quality only drops below this as a last resort.")
        self.w_start, self.w_end = QDoubleSpinBox(), EndSpin()
        for s in (self.w_start, self.w_end):
            s.setRange(0, 86400)
            s.setDecimals(2)
            s.setSuffix(" s")
        self.w_end.setSuffix("")
        conf = read_config()
        self.presets = {n: clean(p) for n, p in (conf.get("presets") or {}).items() if isinstance(p, dict)}
        self.w_preset = QComboBox()
        self.w_preset.setPlaceholderText("Choose a preset")
        self.fill_presets()
        self.w_preset.activated.connect(self.apply_preset)
        f1, f2 = QFormLayout(), QFormLayout()
        f1.addRow("Format", self.w_fmt)
        f1.addRow("GIF engine", self.w_eng)
        f1.addRow("FPS", self.w_fps)
        f1.addRow("Min FPS", self.w_minfps)
        f1.addRow("Width (no upscaling)", self.w_width)
        f1.addRow("Max quality", self.w_q)
        f1.addRow("Min quality (shrink first)", self.w_qmin)
        f1.addRow("Min width when shrinking", self.w_minw)
        f2.addRow("Crop aspect lock", self.w_aspect)
        f2.addRow("Trim start", self.w_start)
        f2.addRow("Trim end", self.w_end)
        f2.addRow("Size limit", self.w_limit)
        f2.addRow("Preset", self.w_preset)
        f2.addRow("", row(btn("Save preset", self.save_preset), btn("Delete preset", self.delete_preset)))
        self.ws = [self.w_fmt, self.w_eng, self.w_aspect, self.w_fps, self.w_width, self.w_limit, self.w_q,
                   self.w_qmin, self.w_minw, self.w_start, self.w_end, self.w_minfps]
        for w in self.ws:
            (w.currentIndexChanged if isinstance(w, QComboBox) else w.valueChanged).connect(self.changed)

        self.info = QLabel(wordWrap=True, textFormat=Qt.RichText)
        self.prev, self.tl = Preview(), Timeline()
        for w in (self.prev, self.tl):
            w.setFocusPolicy(Qt.ClickFocus)      # clicking them hands the arrow keys back to the timeline
        self.prev.cropped.connect(self.on_crop)
        self.tl.trimmed.connect(self.on_trim)
        self.tl.scrub.connect(self.on_scrub)
        self.logbox = QPlainTextEdit(readOnly=True)
        self.logbox.setMaximumHeight(80)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.addWidget(self.info)
        rv.addWidget(self.prev, 1)
        rv.addWidget(self.tl)
        rv.addLayout(row(btn("Set start at playhead", lambda: self.set_trim("start")),
                         btn("Set end at playhead", lambda: self.set_trim("end")),
                         btn("Play / pause", self.play), btn("Save frame", self.save_frame), btn("Reset trim", self.reset_trim), btn("Reset crop", self.reset_crop)))
        fl = QHBoxLayout()
        fl.addLayout(f1)
        fl.addLayout(f2)
        rv.addLayout(fl)
        rv.addWidget(btn("Apply format/fps/width/aspect/limit/quality to all files", self.apply_all))
        rv.addWidget(self.logbox)
        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([400, 880])
        self.setCentralWidget(sp)
        if not HAVE_GIFSKI:
            self.log("gifski not found in PATH - using ffmpeg palette engine for GIF.")

    # ---- helpers
    def log(self, t):
        self.logbox.appendPlainText(t)

    def check_updates(self):
        self.upd_btn.setEnabled(False)
        t = UpdateCheck()
        t.done.connect(self.on_update)
        self.upd_btn.setText("Checking...")
        self.threads.append(t)
        t.start()

    def on_update(self, latest, info):
        self.upd_btn.setEnabled(True)
        self.upd_btn.setText(f"Check for updates (v{VERSION})")
        num = lambda v: [int(x) for x in re.findall(r"\d+", v)]
        if not latest:
            QMessageBox.warning(self, "GifForge", f"Could not check for updates:\n{info}")
        elif num(latest) <= num(VERSION):
            QMessageBox.information(self, "GifForge", f"You have the latest version ({VERSION}).")
        else:
            name = update_asset()
            asset = next((a for a in info["assets"] if a["name"] == name), None)
            busy = self.worker and self.worker.isRunning()
            ask = "Install it now? GifForge will restart." if asset else "Open the download page?"
            if busy:
                QMessageBox.information(self, "GifForge", f"Version {latest} is available. Update after the queue finishes.")
            elif QMessageBox.question(self, "GifForge", f"Version {latest} is available. {ask}") == QMessageBox.Yes:
                if not asset:
                    return webbrowser.open(info["html_url"])
                self.upd_btn.setEnabled(False)
                self.upd_btn.setText("Downloading update...")
                t = Download(asset)
                t.done.connect(self.install_update)
                self.threads.append(t)
                t.start()

    def install_update(self, path, error):
        try:
            if error:
                raise OSError(error)
            if path.endswith("Setup.exe"):
                subprocess.Popen([path, "/SILENT", "/CLOSEAPPLICATIONS"])
            else:                        # single exe: Windows allows renaming a running program
                exe, old = Path(sys.executable), Path(sys.executable + ".old")
                old.unlink(missing_ok=True)
                exe.rename(old)
                try:
                    shutil.move(path, exe)
                except OSError:
                    old.rename(exe)
                    raise
                subprocess.Popen([str(exe)], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
            self.close()
        except OSError as e:
            self.upd_btn.setEnabled(True)
            self.upd_btn.setText(f"Check for updates (v{VERSION})")
            QMessageBox.warning(self, "GifForge", f"Update failed:\n{e}")

    def toggle_pause(self):
        w = self.worker
        if not (w and w.isRunning()):
            return
        if w.resume.is_set():
            w.resume.clear()
            self.log("Pausing after the current encoding step.")
        else:
            w.resume.set()
        self.pause_btn.setText("Pause" if w.resume.is_set() else "Resume")

    def remove_all(self):
        if self.worker:
            self.worker.stop()
        self.pause_btn.setText("Pause")
        self.queue.clear()

    def save_frame(self):
        j = self.cur()
        if not j:
            return
        dur, fps = j.info[3], j.info[2] or 25
        pos = max(min(j.pos, dur - 1 / fps), 0) if dur >= 0.2 else 0
        crop = vf(j, 0, 1).split(",")[1:]
        full = max(2, int(j.info[0] * j.cw / 2) * 2) if cropped(j) else j.info[0]
        low = min(128, full)
        widths = [full]
        while widths[-1] > low:
            widths.append(max(low, int(widths[-1] * 0.85)))
        steps = [(full, 101)] + [(w, 90) for w in widths] + [(low, q) for q in (75, 60, 45, 30, 15, 5)]
        out = out_path(replace(j, fmt="WebP"))
        for w, q in steps:                      # 101 = lossless
            f = ",".join(crop + ([f"scale={w}:-1:flags=lanczos"] if w < full else [])) or "null"
            mode = ["-lossless", "1", "-pix_fmt", "bgra"] if q > 100 else ["-q:v", str(q)]
            r = run(["ffmpeg", "-v", "error", "-y", "-ss", str(pos), "-i", mpath(j), "-frames:v", "1", "-vf", f, "-c:v", "libwebp", *mode, out])
            if r.returncode or not os.path.exists(out):
                return self.log("Could not save the frame.")
            over = j.limit_kb and os.path.getsize(out) > j.limit_kb * 1024
            if not over:
                break
        self.log(f"Frame saved: {Path(out).name} ({w}px wide, {os.path.getsize(out) // 1024} KB)" + (" - OVER LIMIT" if over else ""))

    def eventFilter(self, obj, e):
        keys = (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down)
        if e.type() == QEvent.KeyPress and e.key() in keys and QApplication.activeWindow() is self \
                and not isinstance(QApplication.focusWidget(), (QAbstractSpinBox, QLineEdit, QComboBox)):
            self.step_frame(e.key())
            return True
        return super().eventFilter(obj, e)

    def step_frame(self, key):
        j = self.cur()
        if not j or j.info[3] < 0.2:
            return
        frame = 1 / (j.info[2] or 25)
        last = j.info[3] - frame
        pos = {Qt.Key_Left: j.pos - frame, Qt.Key_Right: j.pos + frame, Qt.Key_Up: 0, Qt.Key_Down: last}[key]
        self.play_timer.stop()
        j.pos = max(0, min(pos, last))
        self.sync(j)

    def save_settings(self):
        try:
            data = {**self.last, "theme": self.w_theme.currentText(), "presets": self.presets, "hidden": sorted(self.hidden)}
            CONFIG.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as e:
            self.log(f"Could not save settings: {e}")

    def spins(self):
        return ((self.w_fps, "fps"), (self.w_width, "width"), (self.w_limit, "limit_kb"), (self.w_q, "quality"),
                (self.w_qmin, "min_quality"), (self.w_minw, "min_width"), (self.w_minfps, "min_fps"))

    def show_settings(self):
        """Put the remembered values into the controls while no file is selected."""
        j = Job("", **self.last)
        self.loading = True
        for w, v in ((self.w_fmt, j.fmt), (self.w_eng, j.engine), (self.w_aspect, j.aspect)):
            w.setCurrentText(v)
        for w, k in self.spins():
            w.setValue(getattr(j, k))
        self.loading = False

    def features(self):
        """Name -> form labels, button texts or widgets that the switch shows and hides."""
        return {
            "Save frame": ["Save frame"], "Play / pause": ["Play / pause"], "Timeline": [self.tl],
            "Trim controls": ["Set start at playhead", "Set end at playhead", "Reset trim", "Trim start", "Trim end"],
            "Crop controls": ["Reset crop", "Crop aspect lock"], "GIF engine": ["GIF engine"],
            "Frame rate": ["FPS", "Min FPS"], "Width": ["Width (no upscaling)", "Min width when shrinking"],
            "Quality": ["Max quality", "Min quality (shrink first)"], "Size limit": ["Size limit"],
            "Presets": ["Preset", "Save preset", "Delete preset"], "Apply to all": ["Apply "],
            "Add folder": ["Add folder"], "Pause / Resume": [self.pause_btn], "Update check": [self.upd_btn],
            "Log": self.findChildren(QPlainTextEdit) + self.findChildren(QTextEdit),
        }

    def set_shown(self, targets, on):
        for t in targets:
            if not isinstance(t, str):
                t.setVisible(on)
                continue
            for form in self.findChildren(QFormLayout):
                for r in range(form.rowCount()):
                    item = form.itemAt(r, QFormLayout.LabelRole)
                    if item and isinstance(item.widget(), QLabel) and item.widget().text() == t:
                        form.setRowVisible(r, on)
            for b in self.findChildren(QPushButton):
                if b.text().startswith(t):
                    b.setVisible(on)

    def toggle_feature(self, name, targets, on):
        self.set_shown(targets, on)
        self.hidden.discard(name) if on else self.hidden.add(name)
        self.save_settings()

    def finish_ui(self):
        self.show_settings()
        features = self.features()
        self.settings_dlg = QDialog(self)
        self.settings_dlg.setWindowTitle("Settings")
        lay = QVBoxLayout(self.settings_dlg)
        theme = QHBoxLayout()
        theme.addWidget(QLabel("Theme"))
        theme.addWidget(self.w_theme)
        lay.addLayout(theme)
        lay.addWidget(QLabel("Show these controls (hidden values still apply):"))
        for name, targets in features.items():
            box = QCheckBox(name)
            box.setChecked(name not in self.hidden)
            box.toggled.connect(lambda on, n=name, t=targets: self.toggle_feature(n, t, on))
            lay.addWidget(box)
            if name in self.hidden:
                self.set_shown(targets, False)

    def fill_presets(self, select=""):
        self.w_preset.clear()
        self.w_preset.addItems([*{**BUILTIN_PRESETS, **self.presets}, "Custom"])
        self.w_preset.setCurrentText(select) if select else self.w_preset.setCurrentIndex(-1)

    def apply_preset(self, _):
        if self.w_preset.currentText() == "Custom":       # type your own size limit
            self.w_limit.setFocus()
            self.w_limit.selectAll()
            return
        p = {**BUILTIN_PRESETS, **self.presets}.get(self.w_preset.currentText(), {})
        self.last.update(p)
        j = self.cur()
        if j:
            for k, v in p.items():
                if k != "engine" or v != "gifski" or HAVE_GIFSKI:
                    setattr(j, k, v)
            self.load(j)
        else:
            self.show_settings()

    def save_preset(self):
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        if not ok or name.strip() in ("", "Custom"):
            return
        if name.strip() in {**BUILTIN_PRESETS, **self.presets} and QMessageBox.question(
                self, "Save preset", f'"{name.strip()}" already exists. Overwrite it?') != QMessageBox.Yes:
            return
        j = self.cur() or Job("", **self.last)
        self.presets[name.strip()] = {k: getattr(j, k) for k in SETTINGS if k != "aspect"}
        self.fill_presets(name.strip())
        self.save_settings()

    def delete_preset(self):
        if self.presets.pop(self.w_preset.currentText(), None) is not None:
            self.fill_presets()
            self.save_settings()

    def play(self):
        if self.play_timer.isActive():
            self.play_timer.stop()
        else:
            self.clock = time.monotonic()
            self.play_timer.start()

    def tick(self):
        j = self.cur()
        now = time.monotonic()
        step, self.clock = now - self.clock, now
        if not j or j.info[3] < 0.2:
            return self.play_timer.stop()
        j.pos += step
        if not j.start <= j.pos < (j.end or j.info[3]) - 0.05:
            j.pos = j.start                       # loop the trimmed part
        self.sync(j)

    def closeEvent(self, e):
        self.save_settings()
        self.play_timer.stop()
        for t in self.threads:
            t.requestInterruption()
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(5000)
        for t in [*self.threads, self.grabber]:
            if t:
                t.wait(3000)
        for d in self.proxies:
            shutil.rmtree(d, ignore_errors=True)
        super().closeEvent(e)

    def cur(self):
        it = self.files.currentItem()
        return it.data(UR) if it else None

    @staticmethod
    def label(it):
        j = it.data(UR)
        it.setText(f"{Path(j.src).name}  ->  {j.fmt}   [{j.status}]")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls()])

    # ---- files
    def add_dialog(self):
        ps, _ = QFileDialog.getOpenFileNames(self, "Add media files")
        self.add_paths(ps)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add folder")
        if d:
            self.add_paths([d])

    def add_paths(self, paths):
        tpl = self.cur() or Job("", **self.last)
        flat = []
        for p in paths:
            if os.path.isdir(p):
                flat += [os.path.join(r, f) for r, _, fs in os.walk(p) for f in sorted(fs)]
            else:
                flat.append(p)
        for p in flat:
            media, mfps = webp_proxy(p, self.log)
            if media:
                self.proxies.append(os.path.dirname(media))
            try:
                info = probe(media or p)
                if media:
                    info = (info[0], info[1], mfps, info[3], "webp (animated)")
            except Exception:
                self.log(f"Skipped (not readable media): {p}")
                continue
            j = replace(tpl, src=p, start=0.0, end=0.0, pos=0.0, cx=0.0, cy=0.0, cw=1.0, ch=1.0,
                        status="Ready", out="", info=info, media=media)
            self.refit(j)                       # honour an aspect lock inherited from the template
            it = QListWidgetItem()
            it.setData(UR, j)
            self.label(it)
            self.files.addItem(it)
        if self.files.currentRow() < 0 and self.files.count():
            self.files.setCurrentRow(0)

    def remove_files(self):
        for it in self.files.selectedItems():
            self.files.takeItem(self.files.row(it))

    def remove_queue(self):
        for it in self.queue.selectedItems():
            self.queue.takeItem(self.queue.row(it))

    # ---- crop / trim logic
    @staticmethod
    def refit(j):
        """Fit the crop box to the aspect lock, centred inside the current box."""
        W, H = j.info[0], j.info[1]
        r = ratio_of(j.aspect, W, H)
        if not r or not W:
            return
        x, y, w, h = j.cx * W, j.cy * H, j.cw * W, j.ch * H
        nw = min(w, h * r)
        nh = nw / r
        mx, my = x + w / 2, y + h / 2
        j.cx, j.cy, j.cw, j.ch = (mx - nw / 2) / W, (my - nh / 2) / H, nw / W, nh / H

    def on_crop(self, norm):
        j = self.cur()
        if j:
            j.cx, j.cy, j.cw, j.ch = norm
            self.update_info(j)

    def on_trim(self, a, b):
        j = self.cur()
        if not j:
            return
        j.start, j.end = a, (0.0 if b >= j.info[3] - 0.02 else b)
        self.loading = True
        self.w_start.setValue(j.start)
        self.w_end.setValue(j.end or self.w_end.maximum())
        self.loading = False
        self.update_info(j)

    def on_scrub(self, t):
        j = self.cur()
        if j:
            j.pos = t
            if not self.scrub_timer.isActive():     # throttle: follow the handle while dragging
                self.scrub_timer.start()

    def set_trim(self, which):
        j = self.cur()
        d = j.info[3] if j else 0
        if not j or d < 0.2:
            return
        if which == "start":
            j.start = max(min(j.pos, (j.end or d) - 0.1), 0)
        elif j.pos > j.start + 0.1:
            j.end = 0.0 if j.pos >= d - 0.02 else j.pos
        self.load(j)

    def reset_trim(self):
        j = self.cur()
        if j:
            j.start = j.end = j.pos = 0.0
            self.load(j)

    def reset_crop(self):
        j = self.cur()
        if j:
            j.cx, j.cy, j.cw, j.ch = 0.0, 0.0, 1.0, 1.0
            self.refit(j)
            self.load(j)

    # ---- settings <-> job
    def load(self, j):
        if not j:
            return
        self.loading = True
        length = round(j.info[3], 2) if j.info[3] > 0 else 86400
        self.w_start.setMaximum(length)
        self.w_end.setMaximum(length + 0.01)        # the extra step is "To end"
        self.w_fmt.setCurrentText(j.fmt)
        self.w_eng.setCurrentText(j.engine)
        self.w_aspect.setCurrentText(j.aspect)
        for w, v in ((self.w_fps, j.fps), (self.w_width, j.width), (self.w_limit, j.limit_kb),
                     (self.w_q, j.quality), (self.w_qmin, j.min_quality), (self.w_minw, j.min_width), (self.w_minfps, j.min_fps), (self.w_start, j.start), (self.w_end, j.end or self.w_end.maximum())):
            w.setValue(v)
        self.w_eng.setEnabled(j.fmt != "WebP")
        self.loading = False
        self.sync(j)

    def changed(self, *_):
        j = self.cur()
        if self.loading:
            return
        if not j:                                  # no file yet: remember what was typed
            if self.sender() is self.w_limit:
                self.w_preset.setCurrentText("Custom")
            self.last.update(fmt=self.w_fmt.currentText(), engine=self.w_eng.currentText(), aspect=self.w_aspect.currentText(),
                             **{k: w.value() for w, k in self.spins()})
            return
        j.fmt, j.engine, j.aspect = self.w_fmt.currentText(), self.w_eng.currentText(), self.w_aspect.currentText()
        j.fps, j.width = self.w_fps.value(), self.w_width.value()
        j.limit_kb, j.quality, j.min_quality = self.w_limit.value(), self.w_q.value(), self.w_qmin.value()
        j.min_width = self.w_minw.value()
        j.min_fps = self.w_minfps.value()
        if self.sender() is self.w_limit:
            self.w_preset.setCurrentText("Custom")
        end = self.w_end.value()
        j.start, j.end = self.w_start.value(), 0.0 if end >= self.w_end.maximum() - 0.005 else max(end, 0.01)
        if self.sender() is self.w_aspect:
            self.refit(j)
        if self.sender() in (self.w_start, self.w_end):
            j.pos = j.start if self.sender() is self.w_start else self.last_frame(j)
        self.w_eng.setEnabled(j.fmt != "WebP")
        self.last = {k: getattr(j, k) for k in SETTINGS}
        self.sync(j)

    @staticmethod
    def last_frame(j):
        return max((j.end or j.info[3]) - 1 / max(j.info[2], 1), j.start)

    def sync(self, j):
        dur = j.info[3] if j.info[3] >= 0.2 else 0.0
        self.tl.step = 1 / max(j.info[2], 1)
        self.ensure_strip(j)
        self.tl.set(dur, j.start, j.end or dur, min(j.pos, dur) if dur else 0.0, self.strips.get(j.src))
        self.label(self.files.currentItem())
        self.update_preview()
        self.update_info(j)

    def ensure_strip(self, j):
        if j.info[3] < 0.2 or j.src in self.strips:
            return
        self.strips[j.src] = None
        t = Strip(j.src, mpath(j), j.info[3])
        t.done.connect(self.on_strip)
        self.threads.append(t)
        t.start()

    def on_strip(self, src, data):
        pm = QPixmap()
        pm.loadFromData(data)
        self.strips[src] = pm
        j = self.cur()
        if j and j.src == src:
            self.tl.strip = pm
            self.tl.update()

    def update_preview(self):
        j = self.cur()
        if not j:
            return
        if self.pm_key and self.pm_key[0] != j.src:
            self.pm = None                                   # another file: drop the old frame
        W, H = j.info[0], j.info[1]
        self.prev.set(self.pm, W, H, (j.cx, j.cy, j.cw, j.ch), ratio_of(j.aspect, W, H))
        key = (j.src, round(j.pos, 2))
        if key == self.pm_key or (self.grabber and self.grabber.isRunning()):
            return                                           # up to date, or `finished` will call us again
        self.grabber = Grab(mpath(j), j.pos, key)
        self.grabber.done.connect(self.on_frame)
        self.grabber.finished.connect(self.update_preview)  # picks up a newer playhead position
        self.grabber.start()

    def on_frame(self, key, data):
        pm = QPixmap()
        pm.loadFromData(data)
        if pm.isNull():                                      # ffmpeg could not decode it: let Qt try
            pm = QPixmap(key[0])
        self.pm, self.pm_key = pm, key

    def update_info(self, j):
        W, H, fps, dur, codec = j.info
        size = human(os.path.getsize(j.src)) if os.path.exists(j.src) else "?"
        length = tfmt(dur) if dur >= 0.2 else "still image"
        lines = [f"<b>{Path(j.src).name}</b><br>{W} x {H} px &middot; {fps:.2f} fps &middot; {length} "
                 f"&middot; {codec} &middot; {size}"]
        parts = []
        if dur >= 0.2:
            s = (j.end or dur) - j.start
            parts.append(f"Clip {tfmt(s)} (~{int(s * j.fps)} frames at {j.fps} fps)")
        cw, chh = max(int(W * j.cw), 1), max(int(H * j.ch), 1)
        parts.append(f"Crop {cw} x {chh}" if cropped(j) else "No crop")
        ow = min(j.width or cw, cw)
        parts.append(f"Output {ow} x {round(chh * ow / cw)}")
        lines.append(" &middot; ".join(parts))
        self.info.setText("<br>".join(lines))

    def apply_all(self):
        c = self.cur()
        for i in range(self.files.count()):
            it = self.files.item(i)
            j = it.data(UR)
            for k in SETTINGS:
                setattr(j, k, getattr(c, k))
            if j is not c:
                j.cx, j.cy, j.cw, j.ch = 0.0, 0.0, 1.0, 1.0
                self.refit(j)
            self.label(it)

    # ---- queue
    def enqueue(self, everything):
        items = [self.files.item(i) for i in range(self.files.count())] if everything \
            else self.files.selectedItems()
        for it in items:
            j = replace(it.data(UR), status="Queued", out="")   # snapshot of settings, like a render queue
            q = QListWidgetItem()
            q.setData(UR, j)
            self.label(q)
            self.queue.addItem(q)

    def start(self):
        jobs = [self.queue.item(i).data(UR) for i in range(self.queue.count())
                if self.queue.item(i).data(UR).status == "Queued"]
        if not jobs or (self.worker and self.worker.isRunning()):
            return
        self.save_settings()
        self.pause_btn.setText("Pause")
        self.start_btn.setEnabled(False)
        self.worker = Worker(jobs)
        self.worker.status.connect(self.on_status)
        self.worker.log.connect(self.log)
        self.worker.finished.connect(self.on_finished)
        self.worker.start()

    def on_status(self, j, text):
        j.status = text
        for i in range(self.queue.count()):
            if self.queue.item(i).data(UR) is j:
                self.label(self.queue.item(i))

    def on_finished(self):
        self.start_btn.setEnabled(True)
        done = [self.queue.item(i).data(UR) for i in range(self.queue.count())
                if self.queue.item(i).data(UR).status.startswith("Done")]
        if self.chk.isChecked() and done:
            Review(done, self).exec()
            for i in range(self.queue.count()):
                self.label(self.queue.item(i))
            for i in reversed(range(self.files.count())):
                if not os.path.exists(self.files.item(i).data(UR).src):
                    self.files.takeItem(i)


def main():
    use_local_temp()
    if getattr(sys, "frozen", False):
        try:
            Path(sys.executable + ".old").unlink(missing_ok=True)      # left by a self-update
        except OSError:
            pass
    if os.name == "nt":                       # own taskbar icon, also when run from source
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GifForge")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(Path(getattr(sys, "_MEIPASS", APP)) / "app.ico")))
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        QMessageBox.critical(None, "GifForge", "ffmpeg / ffprobe were not found in PATH.")
        return 1
    w = Main()
    w.finish_ui()
    app.installEventFilter(w)
    for s in w.findChildren(QAbstractSpinBox):
        Scrub(s)
    w.show()
    code = app.exec()
    if tempfile.tempdir:
        shutil.rmtree(tempfile.tempdir, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())