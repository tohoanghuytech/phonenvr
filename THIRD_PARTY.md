# Third-party software

| Component | License | How it is used |
|---|---|---|
| [hls.js](https://github.com/video-dev/hls.js) | Apache-2.0 | Included: `src/static/hls.min.js` |
| [MediaMTX](https://github.com/bluenviron/mediamtx) | MIT | Downloaded by `install.sh` |
| [NanoDet and YOLOX models, OpenCV Zoo](https://github.com/opencv/opencv_zoo) | Apache-2.0 | Downloaded by `install.sh`; `src/detectors.py` reimplements the NanoDet post-processing |
| [OpenCV](https://opencv.org), [NumPy](https://numpy.org) | Apache-2.0, BSD-3-Clause | Installed with pip |
| [FFmpeg](https://ffmpeg.org), [rclone](https://rclone.org) | LGPL/GPL, MIT | Installed with apt; `hw/ffmpeg-android.sh` builds FFmpeg from source |
| [AndroidX Media3](https://github.com/androidx/media) | Apache-2.0 | Dependency of the Android TV app |
| Hikvision HCNetSDK | Proprietary | **Not included and not downloaded.** Optional, see [docs/hikvision.md](docs/hikvision.md) |

Product and company names belong to their owners. PhoneNVR is not affiliated with or endorsed by any of them.
