# Pan/tilt for Hikvision and EZVIZ cameras without ONVIF (optional)

Some EZVIZ models only accept pan/tilt commands on Hikvision's own port 8000. PhoneNVR can use it through `hikd`, a small program in `ops/hikd/`. It also receives the camera's motion alarms.

**Hikvision's HCNetSDK is proprietary. It is not part of this repository, and please do not add it to issues or pull requests.** Get it from Hikvision and follow its license.

## Android phone (arm64)

You need a Linux PC with Android NDK r27c, the arm64 `.so` files of the Android HCNetSDK and `HCNetSDK.h`.

```sh
NDK=... SDK_LIB=... SDK_INC=... ops/hikd/build-android.sh
```

Copy into `/data/local/phonenvr-hik/` on the Android side, all in one folder:

- `hikd-android`, renamed to `hikd` (executable)
- `libhikcrypto-android.so`, renamed to `libhikcrypto.so`
- every `.so` file of the SDK

Then run `pnvr restart web`.

## x86-64 build

`ops/hikd/build.sh` builds against the Linux x86-64 SDK. PhoneNVR starts this version with `qemu-x86_64`, from `/opt/hiksdk` (`hikd`, `libhikcrypto.so`, `lib/`, `x86libs/`). On a phone it is only a slower fallback for the Android build.

## Use

In the camera's advanced settings, leave control on "Tự động" (automatic) or choose the SDK, and set the SDK port (normally 8000).

`hikd` reads and writes one JSON object per line on stdin/stdout. `tests/fake_hikd.py` implements the same protocol without a camera or SDK. `libhikcrypto` keeps the RSA key that the SDK would otherwise generate again every minute or two, which uses noticeable CPU on a phone.
