# Architecture

| File | Role |
|---|---|
| `src/cctv.py` | Web server on port 8090, JSON API, recording schedule, storage, alerts, camera control. Python standard library only |
| `src/index.html` | The whole web interface, one file, no build step |
| `src/worker.py` | Scans finished recordings for people (NanoDet, uncertain cases checked with YOLOX-S), makes thumbnails and AAC audio |
| `src/livedet.py` | Optional: watches the sub stream live and saves a picture when someone appears |
| `src/detectors.py` | NanoDet wrapper |
| `src/mediamtx.base.yml` | Shared MediaMTX settings. `cctv.py` adds the cameras and writes `mediamtx.yml` |
| `pnvr` | Service control, systemd or its own supervisor |
| `mock/server.py` | Fake server for working on the interface without cameras |

Code comments and the source text of the interface are in Vietnamese for historical reasons. New comments may be in English. The page is translated in the browser by `src/static/i18n.js`, Telegram messages by `tr()` in `cctv.py`, both from `src/static/lang-<code>.json`: see [translating.md](translating.md).

## On the device

| Path | Content |
|---|---|
| `/opt/phonenvr` | Program and configuration. `cameras.json` and `mediamtx.yml` **contain camera passwords** (mode 600) |
| `/srv/phonenvr/<camera>/<date>/` | Recordings, 15 minutes per file |
| `/srv/phonenvr-meta` | Scan results and event pictures |
| `/srv/phonenvr-snaps` | Motion and live-detection pictures |
| `/srv/phonenvr-cache` | Files prepared for playback, max. 3 GB |
| `/etc/phonenvr.env` | Machine settings |

## Ports

| Port | Use | Open to |
|---|---|---|
| 8090 | Web page and API | Private networks and Tailscale (`PNVR_ALLOWED`) |
| 8189/udp | WebRTC video | Browsers |
| 8554 | RTSP for the TV app | Needs a logged-in session |
| 8888, 8889, 9996 | HLS, WebRTC signalling, playback | MediaMTX asks `cctv.py` for permission; other machines are refused |
| 9997 | MediaMTX API | This device only |

## Streams

Each camera has a path `<id>` (recorded) and, if there is a second stream, `<id>_alt` (opened on demand). Video is copied, never re-encoded. `<id>_aac` keeps the video and converts the audio for browsers that use HLS.

## Rules worth keeping

- Never print or return camera passwords; `mask()` hides them in URLs.
- Never let recordings use up the last free gigabytes (`GUARD_FLOOR_GB`).
- Do nothing heavy on the device: no video transcoding, and pause when it is hot.
- Do not hard-code cameras or brands; use configuration.
