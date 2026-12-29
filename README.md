<p align="center">
    <img src="app.ico" alt="GifForge Icon" width="110" height="110">
</p>

<h1 align="center">GifForge</h1>

<p align="center">
    <a href="https://github.com/Yehor4k/GifForge/releases/latest"><img src="https://img.shields.io/github/v/release/Yehor4k/GifForge" alt="Release"></a>
    <a href="https://github.com/Yehor4k/GifForge/releases"><img src="https://img.shields.io/github/downloads/Yehor4k/GifForge/total" alt="Downloads"></a>
    <a href="https://github.com/Yehor4k/GifForge/actions"><img src="https://img.shields.io/github/actions/workflow/status/Yehor4k/GifForge/release.yml" alt="Build"></a>
    <a><img src="https://img.shields.io/badge/Windows-10%20%7C%2011-blue" alt="Windows"></a>
    <a href="https://ko-fi.com/yehor4k"><img src="https://img.shields.io/badge/Ko--fi-Yehor4k-FF5E5B?logo=kofi&logoColor=white" alt="KO-FI"></a>
    <a><img src="https://img.shields.io/github/license/yehor4k/GifForge" alt="License"></a>
    <a><img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python"></a>
</p>

<div align="center">
    <h3>Batch video/photo to GIF or animated WebP, with crop, timeline trim and file size limits.</h3>
    <p><em>I use it myself for Fluxer/Discord sticker/emoji creation</em></p>
</div>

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

## Disclaimer
Not affiliated with, endorsed by, or sponsored by Discord or Fluxer. Mentioned solely to describe compatibility and personal sticker/emoji workflows.

---

<div align="center">

If you find this project useful, consider giving it a ⭐ on GitHub!

**[⬇️ Download latest release](https://github.com/Yehor4k/GifForge/releases/latest)** · **[🐛 Report an issue](https://github.com/Yehor4k/GifForge/issues)**

</div>
