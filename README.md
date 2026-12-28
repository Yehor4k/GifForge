# GifForge

[![Release](https://img.shields.io/github/v/release/Yehor4k/GifForge?style=for-the-badge)](https://github.com/Yehor4k/GifForge/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/Yehor4k/GifForge/total?style=for-the-badge)](https://github.com/Yehor4k/GifForge/releases)
[![Build](https://img.shields.io/github/actions/workflow/status/Yehor4k/GifForge/release.yml?style=for-the-badge)](https://github.com/Yehor4k/GifForge/actions)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-blue?style=for-the-badge)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Support-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white)](https://ko-fi.com/yehor4k)

Batch video/photo to GIF or animated WebP, with crop, timeline trim and file size limits.

- **Auto** format encodes both and keeps the one that fits and scores closest to the source (SSIM).
- Free crop, preset ratios, or type your own (e.g. `5:7`).
- Remembers your last settings, with your own presets.

## Demo
![Demo of GifForge](docs/demo.webp)

| Editor | Review before replacing |
| --- | --- |
| ![Editor](docs/main.png) | ![Review dialog](docs/review.png) |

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
