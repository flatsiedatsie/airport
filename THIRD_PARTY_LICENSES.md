# Third-party software in this add-on

The add-on's own code (`main.py`, `pkg/`, the build scripts) is licensed under MPL-2.0, see [LICENSE](LICENSE). The programs in `uxplay/` and `shairport64/` are separate programs that the add-on starts. They have their own licences, listed here. The licence texts are in the [licenses](licenses) folder.

## uxplay/ (wireless display)

| File | Project | Version | Licence | Source |
|---|---|---|---|---|
| `uxplay` | UxPlay | v1.73.7, commit `df67c212a433cf6dda3676dd40c097900d24e645` | GPL-3.0-or-later, with parts under LGPL-2.1-or-later and MIT (see below) | https://github.com/FDH2/UxPlay/tree/v1.73.7 |
| `lib/libdns_sd.so.1` | Avahi, from Debian package libavahi-compat-libdnssd1 | 0.8-16 | LGPL-2.1-or-later | [1] |
| `lib/libgstcodecparsers-1.0.so.0` | GStreamer Bad Plugins, from libgstreamer-plugins-bad1.0-0 | 1.26.2-3+rpt5+deb13u4 | LGPL-2.0-or-later | [2] |
| `gstreamer-1.0/libgstvideoparsersbad.so` | GStreamer Bad Plugins, from gstreamer1.0-plugins-bad | 1.26.2-3+rpt5+deb13u4 | LGPL-2.0-or-later | [2] |
| `gstreamer-1.0/libgstapp.so`, `libgstaudioconvert.so`, `libgstplayback.so`, `libgstvolume.so` | GStreamer Base Plugins, from gstreamer1.0-plugins-base | 1.26.2-1+rpt3+deb13u3 | LGPL-2.0-or-later | [3] |
| `gstreamer-1.0/libgstaudioresample.so` | GStreamer Base Plugins, from gstreamer1.0-plugins-base | 1.26.2-1+rpt3+deb13u3 | LGPL-2.0-or-later, with BSD 3-clause parts (Speex resampler) | [3] |
| `gstreamer-1.0/libgstvideoconvertscale.so` | GStreamer Base Plugins, from gstreamer1.0-plugins-base | 1.26.2-1+rpt3+deb13u3 | LGPL-2.0-or-later, with BSD 2-clause parts (scaler) | [3] |
| `gstreamer-1.0/libgstximagesink.so` | GStreamer Base Plugins, from gstreamer1.0-x | 1.26.2-1+rpt3+deb13u3 | LGPL-2.0-or-later | [3] |
| `gstreamer-1.0/libgstautodetect.so`, `libgstdebug.so`, `libgstlevel.so` | GStreamer Good Plugins, from gstreamer1.0-plugins-good | 1.26.2-1+deb13u3 | LGPL-2.0-or-later | [4] |
| `gstreamer-1.0/libgstlibav.so` | GStreamer libav plugin, from gstreamer1.0-libav | 1.26.2-1+deb13u1 | LGPL-2.0-or-later | [5] |

Source packages (choose the files with the version from the table):

1. https://packages.debian.org/source/trixie/avahi and https://deb.debian.org/debian/pool/main/a/avahi/
2. https://archive.raspberrypi.com/debian/pool/main/g/gst-plugins-bad1.0/ (Raspberry Pi's version of https://packages.debian.org/source/trixie/gst-plugins-bad1.0)
3. https://archive.raspberrypi.com/debian/pool/main/g/gst-plugins-base1.0/ (Raspberry Pi's version of https://packages.debian.org/source/trixie/gst-plugins-base1.0)
4. https://packages.debian.org/source/trixie/gst-plugins-good1.0 and https://deb.debian.org/debian/pool/main/g/gst-plugins-good1.0/
5. https://packages.debian.org/source/trixie/gst-libav1.0 and https://deb.debian.org/debian/pool/main/g/gst-libav1.0/

**How these files were made.** `uxplay` was built from the unmodified source of the tag above, on Debian 13 (arm64), with [build_uxplay.sh](build_uxplay.sh). The files in `lib/` and `gstreamer-1.0/` are unmodified copies from the Debian and Raspberry Pi OS packages. They are separate shared libraries, and can be replaced with your own versions.

**Parts of UxPlay.** The main program, the renderers, `lib/crypto.*` and `lib/playfair` are under the GPL-3.0 or later. Most other files in `lib/` are under the LGPL-2.1 or later. `lib/llhttp` (Fedor Indutny) and `lib/srp.*` (csrp by Tom Cocagne) are under the MIT licence.

**Licence texts.** GPL: [licenses/GPL-3.0.txt](licenses/GPL-3.0.txt). LGPL: [licenses/LGPL-2.1.txt](licenses/LGPL-2.1.txt), which the "or later" of LGPL-2.0 allows. MIT: [licenses/llhttp.txt](licenses/llhttp.txt) and [licenses/csrp.txt](licenses/csrp.txt). The copyright files of the Debian packages, with all authors, are in [licenses/debian](licenses/debian).

**Not included.** UxPlay and the plugins also use libraries of the operating system, such as GStreamer itself, FFmpeg, OpenSSL 3, libplist and X11.

## shairport64/ (audio streaming)

These files were added to this repository earlier, and it wasn't recorded how each of them was obtained. "Verified" says what the licence and version are based on.

### Used by the add-on

| File | Project | Version | Licence | Verified | Source |
|---|---|---|---|---|---|
| `shairport` | Shairport Sync | 5.0.1-1-gdc4c334a | MIT, with BSD parts | Version from the file, licence from the project | https://github.com/mikebrady/shairport-sync/tree/dc4c334a |
| `nqptp` | nqptp | 1.2.6 | GPL-2.0 | Version from the file, licence from the project | https://github.com/mikebrady/nqptp/tree/1.2.6 |
| `libswresample.so.5` | FFmpeg | 7.1.3-0+deb13u1+rpt1 | GPL-2.0-or-later | Both from the file | https://archive.raspberrypi.com/debian/pool/main/f/ffmpeg/ |
| `libconfig.so.11` | libconfig | unknown | LGPL-2.1 | Not verified | https://github.com/hyperrealm/libconfig |
| `libc.so.6`, `ld-linux-aarch64.so.1`, `libpthread.so.0`, `librt.so.1` | GNU C Library | 2.41-12+rpt1+deb13u1 (read from `libc.so.6`) | LGPL-2.1-or-later | Version from the file, licence not verified | https://archive.raspberrypi.com/debian/pool/main/g/glibc/ |
| `shairport_default.conf` | Shairport Sync | unknown | MIT | Not verified | https://github.com/mikebrady/shairport-sync |

### Not used by the add-on

| File | Project | Version | Licence | Verified | Source |
|---|---|---|---|---|---|
| `metadata_reader` | shairport-sync-metadata-reader | unknown | MIT | Licence from the project | https://github.com/mikebrady/shairport-sync-metadata-reader |

**Not included.** Shairport Sync also uses libraries of the operating system, such as FFmpeg, OpenSSL 3, libplist, PipeWire and Avahi.

**Licence texts.** [licenses/shairport-sync.txt](licenses/shairport-sync.txt), [licenses/shairport-sync-metadata-reader.txt](licenses/shairport-sync-metadata-reader.txt), [licenses/GPL-2.0.txt](licenses/GPL-2.0.txt), [licenses/LGPL-2.1.txt](licenses/LGPL-2.1.txt).
