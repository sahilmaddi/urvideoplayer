# URVideoPlayer

A Windows media player that plays almost anything, sharpens it to your screen with AI as it plays, converts videos to 4K, and saves videos from links.

**[Download for Windows](https://github.com/sahilmaddi/urvideoplayer/releases/latest/download/URVideoPlayer-Setup.exe)** (64-bit Windows 10 or 11)

- **Play**: drop files or folders on the window, or paste a link and press Play.
- **Live upscaling**: always on. The button on the control bar shows what is happening (for example `720p → 4K`) and lets you choose the method. In Auto, URVideoPlayer starts with the best method for your GPU and steps down if frames start dropping.
- **Download**: paste a link (Ctrl+V), pick a quality, press Download.
- **Convert**: makes a new, permanently upscaled `.mkv` next to the original.

On laptops with an NVIDIA RTX card, RTX Super Resolution must also be switched on in the NVIDIA app, under video settings.

## Keys

| Key | Action | Key | Action |
|---|---|---|---|
| Space | Play or pause | F | Full screen |
| ← → | 5 seconds | J / L | 10 seconds |
| ↑ ↓ | Volume, up to 200% | M | Mute |
| [ ] | Speed | Backspace | Normal speed |
| , . | One frame back or forward | A | Repeat a section |
| V / B | Next subtitle / audio track | Z / X | Subtitle timing |
| S | Screenshot | P | Mini player |
| U | Upscaling on or off | I | Statistics |
| Q | Queue and downloads | Ctrl+V | Paste a link |

## If a site stops downloading

Sites change often. Settings (gear on the start screen) > Update the downloader, then restart.
Streaming services with DRM, such as Netflix or Prime Video, cannot be downloaded.
Only download what you have the right to save.

## Code

- `app/main.py` interface, `player.py` playback and upscaling, `jobs.py` downloads and conversion, `core.py` settings and GPU detection
- `packaging/assemble.py` builds the complete app folder from official sources
- `packaging/installer.nsi` and `packaging/msix.py` make the installer and the Microsoft Store package
- `tests/smoke.py` plays, converts and downloads on a real Windows machine; GitHub Actions runs it on every build

To release, change `VERSION` in `app/core.py` and push to `main`. The build tests the app and publishes the new version.

Settings and the log are in `%LOCALAPPDATA%\URVideoPlayer`.

## License

GPL-3.0-or-later. Built on mpv, FFmpeg, yt-dlp, Deno, Qt, ArtCNN, RAVU, Anime4K and Lucide; see [THIRD-PARTY.md](THIRD-PARTY.md).
