# Microsoft Store submission

## 1. Account and name
1. Register as an individual developer (free) at https://storedeveloper.microsoft.com with a personal Microsoft account.
2. In Partner Center, open Apps and games > New product > MSIX or PWA app, and reserve **URVideoPlayer**.
3. Open Product management > Product identity and copy the three values into GitHub: repository Settings > Secrets and variables > Actions > Variables.

| GitHub variable | Partner Center value |
|---|---|
| `STORE_NAME` | Package/Identity/Name |
| `STORE_PUBLISHER` | Package/Identity/Publisher |
| `STORE_PUBLISHER_DISPLAY` | Package/Properties/PublisherDisplayName |

4. Run Actions > Build Windows app > Run workflow. Download **store-package** from the finished run, unzip it, and upload `URVideoPlayer-Store.msix` in Partner Center. The Store signs it.

## 2. Form answers
- **Category:** Photo & video. **Price:** Free.
- **Privacy policy:** https://sahilmaddi.github.io/urvideoplayer/privacy.html
- **Website:** https://sahilmaddi.github.io/urvideoplayer/
- **Support:** https://github.com/sahilmaddi/urvideoplayer/issues
- **Why runFullTrust?** URVideoPlayer is a desktop (Win32) app. It needs full trust to run its bundled media engine (mpv and FFmpeg) as native code and to open and save media files in folders the user chooses. It does not ask for administrator rights.
- **Notes for certification:** No sign-in is needed. Open any video to see playback and live upscaling. The app is open source under GPL-3.0: https://github.com/sahilmaddi/urvideoplayer. Links are only used for content the user has the right to save. The app does not bypass DRM.

## 3. Listing text
**Short description:** Plays almost any video and sharpens it to your screen with AI as you watch.

**Description:**
URVideoPlayer opens almost any video or audio file and upscales it with AI while it plays. If your graphics chip can't keep up, it moves to a lighter method so playback stays smooth.

Convert a video to a new 4K file when you want one to keep. The original is never changed. You can also open a video link, or save it if you have the right to.

Free and open source, with no ads and no account.

**Features:**
- Live AI upscaling that adjusts to your PC
- Conversion to 4K using your graphics chip where possible
- Previews on the seek bar and resume where you left off
- Subtitle and audio track controls
- Mini player that stays on top
- Volume up to 200%

**Search terms:** video player, media player, upscale, 4K, mkv

**Images:** `screenshot-1-player.png`, `screenshot-2-convert.png`, `logo-300.png` in this folder.

## Known risk
Microsoft may object to the link-saving feature on copyright grounds. If it does, remove that feature from the Store build and resubmit.
