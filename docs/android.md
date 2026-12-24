# Install on an old Android phone

[Tiếng Việt](android.vi.md)

You need a rooted 64-bit phone with Magisk, [Termux](https://f-droid.org/packages/com.termux/) and Wi-Fi. Rooting differs per model; look for a guide for yours on [XDA](https://xdaforums.com). **Rooting erases the phone.**

These scripts are adapted from a working Tecno Spark 10 Pro (Android 13, 8 GB RAM). Other models are untested, so [please report how it went](../CONTRIBUTING.md).

## 1. Install Ubuntu

In Termux:

```sh
pkg install git tsu curl tar
git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr
tsu
sh phonenvr/android/1-install-ubuntu.sh
```

This puts Ubuntu 24.04 in `/data/local/ubuntu`. Android keeps working as before.

## 2. Install PhoneNVR inside Ubuntu

```sh
sh /data/local/phonenvr/ubuntu.sh          # now you are in Ubuntu
git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr
bash phonenvr/install.sh
```

Write down the web address and activation code. Set your time zone in `/etc/phonenvr.env` (for example `TZ=Europe/Paris`) and run `pnvr restart`; recording schedules depend on it. Then type `exit`.

## 3. Start at boot

```sh
sh /data/local/phonenvr/2-autostart.sh
```

Reboot, wait a minute, and open `http://<phone-ip>:8090`. The script also keeps the CPU awake and lifts Android's limit on background processes.

## Good to know

- **Broken screen:** use [scrcpy](https://github.com/Genymobile/scrcpy) from a PC. USB debugging must already be on. A phone with a USB-C video output can also use a monitor and mouse.
- **Heat:** remove the case, and do not put the phone in a closed box or in the sun. Person detection pauses at 65 °C (CPU) or 42 °C (battery).
- **Charging:** see the battery warning in the [README](../README.md#safety).
- **SD card:** an exFAT card in the phone's slot can hold older recordings. If it is not found, set `PNVR_SD_DEV` in `/etc/phonenvr.env`.
- **Hardware video decoding:** optional, cuts the CPU used by person detection to about a third on the original phone. Run the `ffmpeg-android` workflow of this repository in GitHub Actions (or `hw/ffmpeg-android.sh` on a Linux PC), then copy the resulting `ffmpeg` to `/data/local/phonenvr-hw/ffmpeg` on the Android side and make it executable. It is picked up at the next `pnvr restart`.

## Uninstall

Run `sh /data/local/phonenvr/2-autostart.sh remove` and reboot. After the reboot nothing is mounted into `/data/local/ubuntu`, so that folder, which includes **all recordings**, can be deleted. Never delete it while PhoneNVR is running: Android's `/dev` is mounted inside it.
