# ImageTwins

**Find images that *look* the same – no matter their name, file size, format or resolution.**
Works with photos and with the first frame of videos. Bilingual (English / Deutsch). Runs 100 % locally.

![ImageTwins screenshot](docs/screenshot.jpg)

## What it does

- **Drop a search image** into the window → it instantly lists every file in your folders that looks like it.
- **Or find all duplicates** in one or more folders, grouped side by side.
- Matches across formats and sizes: a 6000 px PNG, a 1500 px JPG export and an MP4 whose first frame is that image all count as twins.
- **Optional "similar" mode** also finds retouched, colour-graded or slightly cropped versions, with a strict ↔ loose slider.
- For every hit: reveal in Finder / Explorer, open, or move to the Trash / Recycle Bin (never deleted for good).
- Several search images at once: drop or choose 5, 10 or more images – each one gets its own list of twins.
- Clean up in one go: tick the hits, then **Delete all** (to the Trash) or **Move all …** to a folder you choose. In duplicate mode the largest version of each group stays unticked, so one copy is always kept.
- Nothing is uploaded anywhere: a tiny web server listens on `127.0.0.1` only and the UI opens in your browser.

## Quick start

You need **Python 3.9+** with **Pillow** and **numpy**. Videos additionally need **ffmpeg** (optional).

### macOS
```bash
pip3 install pillow numpy
brew install ffmpeg        # optional, for videos
```
Then double-click **`ImageTwins.app`** (or run `./launch-mac.sh`).
On first launch macOS may say the app is from an unidentified developer: right-click → *Open* once.
HEIC and most RAW formats are read through macOS's built-in `sips`.

### Windows
1. Install Python from [python.org](https://www.python.org/downloads/) and tick **"Add python.exe to PATH"**.
2. Double-click **`ImageTwins.bat`** – it installs Pillow and numpy on first run if they are missing.
3. Optional: `winget install ffmpeg` for videos, `py -m pip install pillow-heif` for HEIC photos.

### Linux / any platform
```bash
pip3 install -r requirements.txt
python3 imagetwins.py
```

## How it works

Every image (or video start frame) gets a small visual fingerprint:

1. **Perceptual hash (pHash)** – the image is shrunk to 32 × 32 grey pixels, a 2-D DCT keeps the 8 × 8 lowest frequencies, and each is compared with their median → 64 bits that describe the *structure* of the picture, independent of size, compression or format.
2. **16 × 16 colour thumbnail** – to tell genuinely identical images apart from merely similar ones (e.g. a colour-graded version).

| Mode | Rule |
|------|------|
| Identical (default) | pHash differs in ≤ 4 of 64 bits **and** the colour thumbnails match (mean difference ≤ 6/255) **and** the aspect ratio matches |
| Similar (opt-in) | pHash differs in ≤ *n* bits, *n* set by the slider (6–20) |

Comparisons are vectorised with numpy (XOR + popcount over all pairs), groups are built with union-find.
Fingerprints are cached per file path + size + modification time, so a second search of the same folders takes seconds.
EXIF rotation is respected, transparent images are placed on white, and fully black opening frames of videos are skipped.

Skipped while scanning: hidden folders, `Library`, `AppData`, system folders, `node_modules`, app bundles and the Photos library package (it contains its own internal copies).

## Files

| File | Purpose |
|------|---------|
| `imagetwins.py` | Scanner + local web server (Python standard library + Pillow + numpy) |
| `ui.html` | The whole user interface, English & German |
| `ImageTwins.app`, `launch-mac.sh` | macOS launcher |
| `ImageTwins.bat` | Windows launcher |

Cache and thumbnails live in `~/Library/Application Support/ImageTwins` (macOS), `%APPDATA%\ImageTwins` (Windows) or `~/.cache/imagetwins` (Linux). Delete that folder to reset.

The server quits by itself 10 minutes after the browser window is closed, or via *Quit ImageTwins* at the bottom of the page.

## Deutsch

Eine Kurzanleitung auf Deutsch steht in [LIESMICH.md](LIESMICH.md). Die Oberfläche schaltet oben rechts zwischen EN und DE um.

## License

MIT – see [LICENSE](LICENSE).
