# GifForge
Batch video/photo to GIF or animated WebP, with crop, timeline trim and file size limits.

- **Auto** format encodes both and keeps the one that fits and scores closest to the source (SSIM).
- Free crop, preset ratios, or type your own (e.g. `5:7`).
- Remembers your last settings.

## Download
From Releases: `GifForge-Setup.exe` (installer) or `GifForge-portable.zip` (unzip and run).
Settings and temp files stay in the app folder.

A single-file `GifForge.exe` is attached too. To build it yourself, see [BUILD.md](BUILD.md).

## Run from source
Needs Python 3.9+, ffmpeg and ffprobe in PATH (gifski optional).

    pip install -r requirements.txt
    python gifforge.py

## Third-party software
Releases bundle FFmpeg (GPL build, https://ffmpeg.org) and gifski (AGPL-3.0, https://gif.ski),
and use Qt via PySide6 (LGPL). Each stays under its own license.
