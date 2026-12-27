# Build and install from source (Windows 10/11)

## 1. Get the tools
1. Install Python 3.12 from https://python.org (keep the "py launcher" option on).
2. Download this repository (Code > Download ZIP) and unzip it.
3. Create a `bin` folder inside it and copy in:
   - `ffmpeg.exe` and `ffprobe.exe` from https://github.com/BtbN/FFmpeg-Builds/releases (`win64-gpl` zip)
   - `gifski.exe` from https://gif.ski (optional, better GIFs)
4. Only for an installer: install Inno Setup from https://jrsoftware.org/isdl.php

## 2. Build
Open PowerShell in the project folder and run one of these:

    powershell -ExecutionPolicy Bypass -File .\build.ps1              # single exe: dist\GifForge.exe
    powershell -ExecutionPolicy Bypass -File .\build.ps1 -Installer   # installer: Output\GifForge-Setup.exe

## 3. Install
- **Single exe:** move `GifForge.exe` to any folder you can write to and double-click it.
- **Installer:** run `GifForge-Setup.exe`. No admin rights are needed.

The files are unsigned, so Windows may show SmartScreen: More info > Run anyway.

## 4. Remove
- **Single exe:** delete the exe, `settings.json` and `temp` next to it.
- **Installer:** Settings > Apps > Installed apps > GifForge > Uninstall.

The single exe unpacks itself into `%TEMP%\_MEI...` on each start and removes it on a normal exit.
After a crash that folder can stay behind. The installed version does not do this.
