# Third-party software

URVideoPlayer is free software under the GNU General Public License, version 3 or later (see `LICENSE`).
The Windows builds bundle these projects unmodified. `BUILD.txt` in each build, repeated in the release notes, lists the exact versions.

| Component | License | Source |
|---|---|---|
| mpv (libmpv) | GPL-2.0-or-later | https://github.com/mpv-player/mpv |
| FFmpeg | GPL-3.0 in this configuration | https://github.com/FFmpeg/FFmpeg |
| Windows builds of both, with build scripts | MIT (scripts) | https://github.com/zhongfly/mpv-winbuild, https://github.com/shinchiro/mpv-winbuild-cmake |
| yt-dlp, yt-dlp-ejs | Unlicense | https://github.com/yt-dlp/yt-dlp, https://github.com/yt-dlp/ejs |
| Deno | MIT | https://github.com/denoland/deno |
| Qt 6 and PySide6 | LGPL-3.0 | https://code.qt.io |
| python-mpv | GPL-2.0-or-later or LGPL-2.1-or-later | https://github.com/jaseg/python-mpv |
| Python and its libraries | PSF and others | https://github.com/conda-forge |
| mutagen | GPL-2.0-or-later | https://github.com/quodlibet/mutagen |
| ArtCNN shaders | MIT | https://github.com/Artoriuz/ArtCNN |
| Anime4K shaders | MIT | https://github.com/bloc97/Anime4K |
| RAVU shader | LGPL-3.0-or-later | https://github.com/bjin/mpv-prescalers |
| Lucide icons | ISC | https://github.com/lucide-icons/lucide |
| Archivo typeface (website only) | OFL-1.1 | https://github.com/Omnibus-Type/Archivo |

The name after each engine build in `BUILD.txt` carries the upstream commit it was built from. If you can't get the matching source from these links, open an issue and it will be provided.
