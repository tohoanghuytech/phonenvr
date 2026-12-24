<img src="docs/img/logo.svg" width="96" alt="PhoneNVR logo">

# PhoneNVR

**Turn an old Android phone, even one with a broken screen, into a recorder for all your IP cameras.**

[Tiếng Việt](README.vi.md)

An old phone is a small, quiet, low-power computer with its own battery, Wi-Fi and storage. PhoneNVR uses it as an NVR (network video recorder): it shows, records and searches cameras of different brands from one web page, on your own network, without a subscription. The same software runs on a Raspberry Pi or a PC.

| Playback and events | System health |
|---|---|
| ![Playback page with a timeline and person events](docs/img/playback.png) | ![System page with storage, temperature and battery](docs/img/system.png) |

<sub>Screenshots use generated test pictures, not real cameras.</sub>

> **Project status: early.** It grew out of a system that watches nine cameras from one phone every day. The installer in this repository has been tested on a clean Ubuntu 24.04 PC. The Android scripts are adapted from that phone's setup but have not yet been run on other models. The web interface is in Vietnamese only for now. [Testers and translators are very welcome.](CONTRIBUTING.md)

## What it does

- **Many cameras, many brands.** Anything that offers RTSP works, and ONVIF cameras can be found automatically. See [camera compatibility](docs/cameras.md).
- **Live view** in the browser, with grids, camera groups, SD/HD and picture-in-picture where the browser supports it.
- **Recording on a schedule** for each camera, without re-encoding, so a phone can handle several cameras.
- **Playback** on a timeline that marks when people appeared, with clip download.
- **Person detection on the device.** No pictures are sent to a cloud service. You can draw detection zones and dismiss false alarms.
- **Pan, tilt and presets** through ONVIF, or through Hikvision's own SDK if you supply it.
- **Storage care.** Old recordings are removed before the disk fills up. Recordings can also go to an SD card or your own Google Drive.
- **Telegram alerts** for people, lost cameras, stopped recordings and low storage. All are off by default.
- **Viewer accounts** that only see the camera groups you choose.
- **Android TV app**, live view only. Source in `android-tv/`.
- **Made for phones.** Background work pauses when the CPU or battery gets hot.

## What you need

| | Rooted Android phone | Raspberry Pi or PC |
|---|---|---|
| Processor | 64-bit ARM (`aarch64`) | arm64 or amd64 |
| System | Android with Magisk root | Ubuntu 24.04+ or Debian 13+ |
| Free storage | 30 GB or more is comfortable | same |
| Network | On the same network as the cameras | same |

By default PhoneNVR always keeps at least 10 GB free. If your phone has little storage, lower this in [settings](#settings).

**Root is required on Android.** Rooting erases the phone and may void its warranty, so use a phone you no longer need. If the screen is broken, you can still control it from a PC over USB with [scrcpy](https://github.com/Genymobile/scrcpy), as long as USB debugging was already enabled.

## Install

### On an old Android phone

Follow the [Android guide](docs/android.md). In short: install Ubuntu next to Android, install PhoneNVR inside it, then turn on autostart.

### On a Raspberry Pi or PC

```bash
git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr
cd phonenvr
sudo bash install.sh
```

On a weak machine, `sudo bash install.sh --no-ai` leaves out person detection.

The installer prints the address of the web page and an activation code. To upgrade later, run `git pull` and the installer again. Cameras, settings and recordings are kept.

## First use

1. Open `http://<device-ip>:8090`, enter the activation code and choose an administrator password.
2. Go to **Cài đặt** (Settings) and press **Thêm camera** (Add camera). Pick a camera that was found, or type its address, user name and password.
3. Press **Thử kết nối** (Test connection), then save.
4. Watch under **Trực tiếp** (Live), **Xem lại** (Playback) and **Sự kiện** (Events). A recording is scanned for people after its 15-minute file is finished, so events and alerts arrive with that delay.

Give the device a fixed IP address in your router, so the web address does not change. On a phone you can add the page to the home screen and use it like an app.

## Settings

Almost everything is set on the web page. Options that belong to the machine are in `/etc/phonenvr.env`: allowed networks, free space to keep, time zone and SD card. Run `sudo pnvr restart` after a change.

```text
sudo pnvr                 status
sudo pnvr restart         restart both services
sudo pnvr logs            follow the log
sudo pnvr code            forgot the password: get a new activation code
```

## Watching from outside

**Do not forward PhoneNVR's ports on your router.** The page uses plain HTTP and is meant for a private network. Use a VPN such as [Tailscale](https://tailscale.com) or WireGuard. Tailscale addresses are accepted by default.

## Safety

- **Battery.** A phone that is always charging can swell, overheat or catch fire. Do not use a phone whose battery is already swollen. Limit charging to about 60% if your phone or a tool such as [ACC](https://github.com/VR-25/acc) allows it, keep it ventilated and away from anything flammable, and look at it regularly.
- **Privacy.** Only record places you are allowed to record, tell the people concerned, and follow your local law.
- **Not a certified alarm system.** Do not rely on it alone where safety is at stake.

## How it works

```text
cameras ──RTSP──> MediaMTX ──> 15-minute MP4 files ──> worker.py: finds people
                     │                                     │
                     └── WebRTC / HLS ──> cctv.py: web page, schedule, storage, alerts ──> browser, TV
```

More in [docs/architecture.md](docs/architecture.md).

## Contributing

The most useful contributions right now: reports from other phone models, camera compatibility, [interface translations](docs/translating.md), and installation without root. Start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems [privately](SECURITY.md).

## License

[MIT](LICENSE). Third-party parts are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
