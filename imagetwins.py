#!/usr/bin/env python3
"""ImageTwins – finds images and video start frames that look the same.

Starts a small local web server (127.0.0.1 only) and opens the UI in the
browser. Works on macOS and Windows (Linux should work too).
Needs Pillow + numpy; videos via ffmpeg (optional); HEIC/RAW via macOS `sips`
or, on other systems, the optional `pillow-heif` package.
The UI is bilingual (English / German); the server sends language-neutral status codes.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None

try:  # optional: HEIC/HEIF support on Windows/Linux
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"

HERE = os.path.dirname(os.path.abspath(__file__))
if IS_MAC:
    SUPPORT = os.path.expanduser("~/Library/Application Support/ImageTwins")
elif IS_WIN:
    SUPPORT = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "ImageTwins")
else:
    SUPPORT = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "imagetwins")
THUMBS = os.path.join(SUPPORT, "thumbs")
CACHE_FILE = os.path.join(SUPPORT, "cache.json")
PORT_FILE = os.path.join(SUPPORT, "port")
os.makedirs(THUMBS, exist_ok=True)

IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp",
           ".heic", ".heif", ".avif", ".jp2", ".psd",
           ".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2"}
VID_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mpg", ".mpeg", ".3gp", ".wmv"}
SKIP_DIRS = {"node_modules", "__pycache__", "Library",                       # macOS / dev
             "AppData", "$Recycle.Bin", "Windows", "Program Files",           # Windows
             "Program Files (x86)", "ProgramData", "System Volume Information"}
BUNDLE_EXT = (".app", ".photoslibrary", ".fcpbundle", ".lrdata", ".framework")


def _find_tool(name):
    """ffmpeg/ffprobe on PATH, or in the usual Homebrew locations (an .app has no shell PATH)."""
    found = shutil.which(name)
    if found:
        return found
    for d in ("/opt/homebrew/bin", "/usr/local/bin"):
        if os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    return None


FFMPEG = _find_tool("ffmpeg")
FFPROBE = _find_tool("ffprobe")
SIPS = "/usr/bin/sips" if IS_MAC else None
# don't flash a console window for every ffmpeg call on Windows
_NOWIN = {"creationflags": 0x08000000} if IS_WIN else {}


def run(cmd, **kw):
    return subprocess.run(cmd, **_NOWIN, **kw)


def popcount(x):
    """Number of set bits per element (numpy >= 2 has a fast built-in)."""
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x)
    x = np.asarray(x, dtype=np.uint64)
    return np.unpackbits(x.view(np.uint8).reshape(*x.shape, 8), axis=-1).sum(axis=-1)

# ---------------------------------------------------------------- hashing
_N = 32
_k = np.arange(_N)
DCT = np.sqrt(2 / _N) * np.cos(np.pi * (2 * _k[None, :] + 1) * _k[:, None] / (2 * _N))
DCT[0] /= np.sqrt(2)


def phash(gray32):
    d = DCT @ gray32 @ DCT.T
    low = d[:8, :8].flatten()
    med = np.median(low[1:])
    bits = low > med
    return int("".join("1" if b else "0" for b in bits), 2)


def load_image(path):
    """Return an RGB PIL image (EXIF rotation applied)."""
    try:
        im = Image.open(path)
        w, h = im.size
        try:
            if im.getexif().get(0x0112, 1) in (5, 6, 7, 8):
                w, h = h, w
        except Exception:
            pass
        im.draft("RGB", (512, 512))
        im = ImageOps.exif_transpose(im)
        im.info["real_size"] = (w, h)
    except Exception:
        if not SIPS:
            raise
        # HEIC, RAW, … converted to JPEG via macOS sips
        tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        tmp.close()
        try:
            run([SIPS, "-s", "format", "jpeg", "-Z", "1024", path, "--out", tmp.name],
                           capture_output=True, timeout=60, check=True)
            im = Image.open(tmp.name)
            im.load()
            r = run([SIPS, "-g", "pixelWidth", "-g", "pixelHeight", path],
                               capture_output=True, text=True, timeout=30).stdout
            vals = [int(l.split()[-1]) for l in r.splitlines() if "pixel" in l]
            if len(vals) == 2:
                im.info["real_size"] = tuple(vals)
        finally:
            os.unlink(tmp.name)
    real = im.info.get("real_size", im.size)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    im = im.convert("RGB")
    im.info["real_size"] = real
    return im


def video_size(path):
    try:
        r = run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height:stream_side_data=rotation",
                            "-of", "json", path], capture_output=True, text=True, timeout=30)
        st = json.loads(r.stdout)["streams"][0]
        w, h = st["width"], st["height"]
        rot = abs(int(next((d.get("rotation", 0) for d in st.get("side_data_list", [])), 0)))
        return (h, w) if rot in (90, 270) else (w, h)
    except Exception:
        return None


def video_frame(path):
    """First visible frame of a video (skips fully black opening frames)."""
    if not FFMPEG:
        raise RuntimeError("ffmpeg not installed")
    for ss in ("0", "0.5", "1.5"):
        r = run([FFMPEG, "-v", "error", "-ss", ss, "-i", path, "-frames:v", "1",
                            "-vf", "scale='min(1024,iw)':-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True, timeout=60)
        if r.returncode != 0 or not r.stdout:
            continue
        im = Image.open(BytesIO(r.stdout)).convert("RGB")
        if ss == "1.5" or np.asarray(im.convert("L")).mean() > 6:
            return im
    raise RuntimeError("no readable video frame")


def fingerprint(path, kind):
    if kind == "video":
        im = video_frame(path)
        w, h = video_size(path) or im.size
    else:
        im = load_image(path)
        w, h = im.info.get("real_size", im.size)
    gray = np.asarray(im.convert("L").resize((_N, _N), Image.LANCZOS), dtype=np.float64)
    tiny = np.asarray(im.resize((16, 16), Image.BOX), dtype=np.uint8)
    th = im.copy()
    th.thumbnail((360, 360))
    key = hashlib.sha1(path.encode()).hexdigest()
    th.save(os.path.join(THUMBS, key + ".jpg"), quality=82)
    return {"ph": phash(gray), "tiny": tiny.flatten().tolist(), "w": w, "h": h, "thumb": key}


# ---------------------------------------------------------------- cache
_cache_lock = threading.Lock()
try:
    with open(CACHE_FILE, encoding="utf-8") as f:
        CACHE = json.load(f)
except Exception:
    CACHE = {}


def save_cache():
    with _cache_lock:
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(CACHE, f)
        os.replace(tmp, CACHE_FILE)


# ---------------------------------------------------------------- scan
STATE = {"running": False, "phase": "", "done": 0, "total": 0, "result": None, "errors": 0,
         "cancel": False, "videosSkipped": 0}
LAST_PING = time.time()


def collect(folders, include_video, min_kb):
    files = []
    for root in folders:
        root = os.path.expanduser(root)
        for dp, dns, fns in os.walk(root):
            if STATE["cancel"]:
                return files
            dns[:] = [d for d in dns if not d.startswith(".") and d not in SKIP_DIRS
                      and not d.lower().endswith(BUNDLE_EXT)]
            for fn in fns:
                if fn.startswith("."):
                    continue
                ext = os.path.splitext(fn)[1].lower()
                kind = "image" if ext in IMG_EXT else "video" if (include_video and ext in VID_EXT) else None
                if not kind:
                    continue
                if kind == "video" and not FFMPEG:
                    STATE["videosSkipped"] += 1
                    continue
                p = os.path.join(dp, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if kind == "image" and st.st_size < min_kb * 1024:
                    continue
                files.append((p, kind, st.st_size, st.st_mtime))
            STATE["phase"] = f"collect:{len(files)}"
    return files


class UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[b] = a


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    return "video" if ext in VID_EXT else "image"


def run_scan(folders, include_video, similar, threshold, min_kb, refs=None):
    STATE.update(running=True, done=0, total=0, result=None, errors=0, cancel=False, videosSkipped=0)
    try:
        ref_items = []
        if refs:
            STATE["phase"] = "ref"
            for ref in refs:   # one or several search images
                try:
                    st = os.stat(ref)
                    ref_items.append({"path": ref, "kind": kind_of(ref), "size": st.st_size,
                                      "mtime": st.st_mtime, **fingerprint(ref, kind_of(ref))})
                except Exception:
                    STATE["errors"] += 1
            if not ref_items:
                STATE["phase"] = "error:search image unreadable"
                return
        files = collect(folders, include_video, min_kb)
        # same file reached via several chosen folders counts once
        seen, uniq = set(), []
        for f in files:
            rp = os.path.realpath(f[0])
            if rp not in seen:
                seen.add(rp)
                uniq.append(f)
        files = uniq
        STATE.update(total=len(files), phase="look")

        items = [None] * len(files)

        def work(i):
            if STATE["cancel"]:
                return
            p, kind, size, mtime = files[i]
            ck = f"{p}|{size}|{int(mtime)}"
            fp = CACHE.get(ck)
            if fp is None or not os.path.exists(os.path.join(THUMBS, fp["thumb"] + ".jpg")):
                try:
                    fp = fingerprint(p, kind)
                    with _cache_lock:
                        CACHE[ck] = fp
                except Exception:
                    STATE["errors"] += 1
                    fp = None
            if fp:
                items[i] = {"path": p, "kind": kind, "size": size, "mtime": mtime, **fp}
            STATE["done"] += 1

        with ThreadPoolExecutor(max_workers=max(4, (os.cpu_count() or 4))) as ex:
            list(ex.map(work, range(len(files))))
        save_cache()
        if STATE["cancel"]:
            STATE["phase"] = "cancelled"
            return

        items = [it for it in items if it]
        STATE["phase"] = "compare"
        if refs:
            return finish_refs(ref_items, items, similar, threshold)
        n = len(items)
        uf = UF(n)
        if n > 1:
            ph = np.array([it["ph"] for it in items], dtype=np.uint64)
            tiny = np.array([it["tiny"] for it in items], dtype=np.int16)
            aspect = np.array([it["w"] / max(1, it["h"]) for it in items])
            limit = threshold if similar else 4
            B = 2048
            for s in range(0, n, B):
                block = ph[s:s + B]
                dist = popcount(block[:, None] ^ ph[None, :])
                ii, jj = np.nonzero(dist <= limit)
                for a, b in zip(ii + s, jj):
                    if b <= a:
                        continue
                    if not similar:
                        # "identical": the tiny colour thumbnail must match too
                        if abs(aspect[a] - aspect[b]) > 0.03:
                            continue
                        if np.abs(tiny[a] - tiny[b]).mean() > 6:
                            continue
                    uf.union(a, int(b))

        groups = {}
        for i in range(n):
            groups.setdefault(uf.find(i), []).append(i)
        out = []
        for g in groups.values():
            if len(g) < 2:
                continue
            members = []
            order = sorted(g, key=lambda i: -(items[i]["w"] * items[i]["h"]))
            base = items[order[0]]
            for i in order:
                it = items[i]
                d = int(popcount(np.uint64(it["ph"]) ^ np.uint64(base["ph"])))
                td = float(np.abs(np.array(it["tiny"], dtype=np.int16) - np.array(base["tiny"], dtype=np.int16)).mean())
                same = d <= 4 and td <= 6
                members.append({"path": it["path"], "kind": it["kind"], "size": it["size"],
                                "mtime": it["mtime"], "w": it["w"], "h": it["h"],
                                "thumb": it["thumb"], "dist": d, "same": same})
            out.append(members)
        out.sort(key=lambda m: (-len(m), -max(x["size"] for x in m)))
        STATE["result"] = {"groups": out, "scanned": n, "similar": similar}
        STATE["phase"] = "done"
    except Exception as e:  # noqa
        STATE["phase"] = f"error:{e}"
    finally:
        STATE["running"] = False


def card(it, base):
    d = int(popcount(np.uint64(it["ph"]) ^ np.uint64(base["ph"])))
    td = float(np.abs(np.array(it["tiny"], dtype=np.int16) - np.array(base["tiny"], dtype=np.int16)).mean())
    return {"path": it["path"], "kind": it["kind"], "size": it["size"], "mtime": it["mtime"],
            "w": it["w"], "h": it["h"], "thumb": it["thumb"], "dist": d, "same": d <= 4 and td <= 6}


def finish_refs(refs, items, similar, threshold):
    """Matches for one or several search images: one hit list per search image."""
    STATE["result"] = {"refs": [card(r, r) for r in refs],
                       "groups": [match_ref(r, items, similar, threshold) for r in refs],
                       "scanned": len(items), "similar": similar}
    STATE["phase"] = "done"


def match_ref(ref, items, similar, threshold):
    limit = threshold if similar else 4
    ref_real = os.path.realpath(ref["path"])
    ra = ref["w"] / max(1, ref["h"])
    hits = []
    for it in items:
        if os.path.realpath(it["path"]) == ref_real:
            continue
        c = card(it, ref)
        if c["dist"] > limit:
            continue
        if not similar and (not c["same"] or abs(it["w"] / max(1, it["h"]) - ra) > 0.03):
            continue
        hits.append(c)
    hits.sort(key=lambda c: (c["dist"], -(c["w"] * c["h"])))
    return hits


# ---------------------------------------------------------------- platform helpers
def osa(script):
    r = run(["osascript", "-e", script], capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def as_str(p):
    return '"' + p.replace("\\", "\\\\").replace('"', '\\"') + '"'


_TK_DIALOG = r"""
import sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
if sys.argv[1] == "folder":
    p = filedialog.askdirectory(title=sys.argv[2])
else:
    p = "\n".join(filedialog.askopenfilenames(title=sys.argv[2], filetypes=[
        ("Images & videos", "*.jpg *.jpeg *.png *.gif *.bmp *.tif *.tiff *.webp *.heic *.heif *.avif "
                            "*.mp4 *.mov *.m4v *.avi *.mkv *.webm"), ("All files", "*.*")]) or ())
print(p or "")
"""


def pick(kind, de):
    """Native dialog to choose a folder ('folder' / 'target': path or None) or files ('file': list of paths)."""""
    if kind == "target":
        title = "Zielordner wählen – dorthin werden die Dateien verschoben" if de \
            else "Choose the destination folder for the files"
    elif kind == "folder":
        title = "Ordner zum Durchsuchen wählen" if de else "Choose a folder to search"
    else:
        title = "Welche Bilder suchst du? (mehrere möglich)" if de \
            else "Which images are you looking for? (you can pick several)"
    if IS_MAC:
        if kind in ("folder", "target"):
            prompt = title
            code, out, _ = osa(f'POSIX path of (choose folder with prompt "{prompt}")')
            return out.rstrip("/") if code == 0 and out else None
        code, out, _ = osa(f'set fs to (choose file with prompt "{title}" '
                           'of type {"public.image", "public.movie"} with multiple selections allowed)\n'
                           'set out to ""\n'
                           'repeat with f in fs\n set out to out & POSIX path of f & linefeed\nend repeat\n'
                           'return out')
        return [x for x in out.splitlines() if x] if code == 0 else []
    # Windows / Linux: tkinter dialog in its own process (Tk wants the main thread)
    exe = sys.executable
    if IS_WIN and exe.lower().endswith("pythonw.exe"):
        exe = exe[:-5] + ".exe"   # need stdout
        exe = exe if os.path.exists(exe) else sys.executable
    r = run([exe, "-c", _TK_DIALOG, "file" if kind == "file" else "folder", title], capture_output=True, text=True)
    out = r.stdout.strip()
    if kind == "file":
        return [os.path.normpath(x) for x in out.splitlines() if x.strip()]
    return os.path.normpath(out) if out else None


def reveal(path):
    if IS_MAC:
        run(["open", "-R", path])
    elif IS_WIN:
        subprocess.run(f'explorer /select,"{path}"')
    else:
        run(["xdg-open", os.path.dirname(path)])


def open_file(path):
    if IS_MAC:
        run(["open", path])
    elif IS_WIN:
        os.startfile(path)  # noqa
    else:
        run(["xdg-open", path])


def to_trash(path):
    """Move to Trash / Recycle Bin (never deletes for good). Returns an error string or None."""
    try:
        from send2trash import send2trash   # optional, if installed
        send2trash(path)
        return None
    except ImportError:
        pass
    except Exception as e:
        return str(e)
    if IS_MAC:
        code, _, err = osa(f'tell application "Finder" to delete (POSIX file {as_str(path)} as alias)')
        return err if code else None
    if IS_WIN:
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
              "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($env:IT_PATH, "
              "'OnlyErrorDialogs', 'SendToRecycleBin')")
        r = run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                env={**os.environ, "IT_PATH": path})
        return r.stderr.strip() or None if r.returncode else None
    r = run(["gio", "trash", path], capture_output=True, text=True)
    return r.stderr.strip() or "trash failed" if r.returncode else None


def move_to(path, target):
    """Move a file into target; adds " (2)", " (3)" … if the name is taken. Returns the new path."""
    base, ext = os.path.splitext(os.path.basename(path))
    dest, i = os.path.join(target, base + ext), 2
    while os.path.exists(dest):
        dest, i = os.path.join(target, f"{base} ({i}){ext}"), i + 1
    shutil.move(path, dest)
    return dest


def result_cards():
    """All file cards of the current result, keyed by path (only these may be bulk-changed).
    A file can show up under several search images, so each path maps to a list of cards."""
    res, out = STATE["result"] or {}, {}
    for g in res.get("groups", []):
        for c in g:
            out.setdefault(c["path"], []).append(c)
    return out


# ---------------------------------------------------------------- http
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.host_ok():
            return self.send(403, "")
        global LAST_PING
        LAST_PING = time.time()
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            with open(os.path.join(HERE, "ui.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if u.path in ("/logo.png", "/favicon.ico"):
            with open(os.path.join(HERE, "docs", "icon.png"), "rb") as f:
                return self.send(200, f.read(), "image/png")
        if u.path == "/status":
            s = {k: STATE[k] for k in ("running", "phase", "done", "total", "errors", "videosSkipped")}
            s["platform"] = "mac" if IS_MAC else "win" if IS_WIN else "linux"
            s["hasResult"] = STATE["result"] is not None
            s["here"] = HERE
            return self.send(200, s)
        if u.path == "/result":
            return self.send(200, STATE["result"] or {})
        if u.path == "/thumb":
            key = q.get("k", [""])[0]
            if not key.isalnum():
                return self.send(404, "")
            p = os.path.join(THUMBS, key + ".jpg")
            if os.path.exists(p):
                with open(p, "rb") as f:
                    return self.send(200, f.read(), "image/jpeg")
            return self.send(404, "")
        return self.send(404, "")

    def do_POST(self):
        if not self.host_ok():
            return self.send(403, {"error": "forbidden"})
        global LAST_PING
        LAST_PING = time.time()
        # only accept requests from our own page
        origin = self.headers.get("Origin", "")
        if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
            return self.send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(n)
        p = self.path.split("?")[0]
        if p == "/upload":
            # search image dropped into the window
            name = os.path.basename(urllib.parse.unquote(self.headers.get("X-Filename", "image.jpg"))) or "image.jpg"
            # each upload gets its own sub folder, so several search images can coexist
            d = os.path.join(SUPPORT, "search-image", hashlib.sha1(os.urandom(16)).hexdigest()[:12])
            os.makedirs(d)
            dest = os.path.join(d, name)
            with open(dest, "wb") as f:
                f.write(raw)
            return self.send(200, {"path": dest, "uploaded": True})
        data = json.loads(raw or b"{}")
        if p == "/choosefile":
            return self.send(200, {"paths": pick("file", data.get("lang") == "de")})
        if p == "/clearrefs":
            shutil.rmtree(os.path.join(SUPPORT, "search-image"), ignore_errors=True)
            return self.send(200, {"ok": True})
        if p == "/choose":
            kind = "target" if data.get("target") else "folder"
            return self.send(200, {"path": pick(kind, data.get("lang") == "de")})
        if p == "/scan":
            if STATE["running"]:
                return self.send(409, {"error": "busy"})
            folders = [f for f in data.get("folders", []) if os.path.isdir(os.path.expanduser(f))]
            if not folders:
                return self.send(400, {"error": "nofolder"})
            threading.Thread(target=run_scan, daemon=True, args=(
                folders, bool(data.get("video", True)), bool(data.get("similar", False)),
                int(data.get("threshold", 10)), int(data.get("minkb", 0)),
                [r for r in (data.get("refs") or ([data["ref"]] if data.get("ref") else []))
                 if isinstance(r, str) and os.path.isfile(r)] or None)).start()
            return self.send(200, {"ok": True})
        if p == "/cancel":
            STATE["cancel"] = True
            return self.send(200, {"ok": True})
        if p in ("/reveal", "/open", "/trash"):
            path = data.get("path", "")
            if not os.path.exists(path):
                return self.send(404, {"error": "gone"})
            if p == "/reveal":
                reveal(path)
            elif p == "/open":
                open_file(path)
            else:
                err = to_trash(path)
                if err:
                    return self.send(500, {"error": err})
            return self.send(200, {"ok": True})
        if p == "/bulk":
            # trash or move several result files at once
            action, cards = data.get("action"), result_cards()
            paths = list(dict.fromkeys(x for x in data.get("paths", []) if x in cards))
            target = data.get("target") or ""
            if action == "move" and not os.path.isdir(target):
                return self.send(400, {"error": "nofolder"})
            done, failed = [], []
            for path in paths:
                if not os.path.exists(path):
                    failed.append({"path": path, "error": "gone"})
                    continue
                if action == "move" and os.path.dirname(os.path.realpath(path)) == os.path.realpath(target):
                    done.append({"path": path, "new": path})   # already there
                    continue
                try:
                    if action == "trash":
                        err = to_trash(path)
                        if err:
                            raise OSError(err)
                        done.append({"path": path})
                    elif action == "move":
                        new = move_to(path, target)
                        for c in cards[path]:
                            c["path"] = new
                        done.append({"path": path, "new": new})
                except Exception as e:  # noqa
                    failed.append({"path": path, "error": str(e)})
            return self.send(200, {"done": done, "failed": failed})
        if p == "/ping":
            return self.send(200, {"ok": True})
        if p == "/quit":
            self.send(200, {"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
            return
        return self.send(404, {})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer.server_bind calls socket.getfqdn(), which can hang for ages on some Macs
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def watchdog():
    # quit after 10 minutes without an open browser window
    while True:
        time.sleep(30)
        if not STATE["running"] and time.time() - LAST_PING > 600:
            os._exit(0)


def main():
    # already running? then just open the browser
    try:
        with open(PORT_FILE, encoding="utf-8") as f:
            port = int(f.read())
        import urllib.request
        st = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=1))
        if st.get("here") == HERE:
            if "--no-browser" not in sys.argv:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return
        # an older copy from another folder (e.g. moved or renamed) -> stop it, start fresh
        req = urllib.request.Request(f"http://127.0.0.1:{port}/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2)
        time.sleep(0.5)
    except Exception:
        pass
    shutil.rmtree(os.path.join(SUPPORT, "search-image"), ignore_errors=True)   # leftovers of last time
    srv = Server(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    with open(PORT_FILE, "w", encoding="utf-8") as f:
        f.write(str(port))
    threading.Thread(target=watchdog, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print("ImageTwins running at", url)
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    srv.serve_forever()


if __name__ == "__main__":
    main()
