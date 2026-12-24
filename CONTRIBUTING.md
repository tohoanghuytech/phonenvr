# Contributing / Đóng góp

English and Vietnamese are both fine. / Viết tiếng Anh hay tiếng Việt đều được.

## No code needed / Không cần biết lập trình

- **Phone report:** model, Android version, which steps worked, temperature after a day. / Thử trên điện thoại của bạn và báo kết quả.
- **Camera report:** see [docs/cameras.md](docs/cameras.md). / Báo camera nào dùng được.
- **Documentation and translation.** / Tài liệu và bản dịch.

**Never post / Đừng bao giờ đăng:** passwords, Telegram tokens, `cameras.json`, `mediamtx.yml`, your public IP address, or pictures from real cameras. / mật khẩu, token, địa chỉ IP công khai, ảnh camera thật.

## Where help is wanted / Đang cần

1. More interface languages, and corrections to the English one: one JSON file per language, no programming needed. See [docs/translating.md](docs/translating.md). / Thêm ngôn ngữ giao diện, sửa bản tiếng Anh.
2. Installation without root (Termux with proot).
3. Pan/tilt for cameras without ONVIF, such as Dahua/Imou.
4. Splitting `src/cctv.py` into modules, in small steps with tests.

## Code

```sh
python3 mock/server.py src/index.html     # interface with fake cameras: http://127.0.0.1:8765
bash ops/run_tests.sh py                  # Python tests; needs Python 3.12+ and ffmpeg 6+; run as a normal user, not root
npm ci && npx playwright install --with-deps chromium
bash ops/run_tests.sh ui                  # interface tests
```

- New text on screen: write it in Vietnamese in the code and add the English to `src/static/lang-en.json`; `node tools/i18n-extract.js` lists what is missing.
- Keep `cctv.py` free of dependencies outside the standard library.
- Add a test for a bug you fix. Tests use fake cameras, a fake Drive and a fake `hikd`; no hardware is needed.
- `main` is protected: open a pull request from your fork or branch. It is merged after the tests pass and the maintainer approves it. / Nhánh `main` được khoá: hãy mở pull request, test đạt và được duyệt thì mới gộp.
- One topic per pull request. Say what you tested and on which device.
- Only submit code you may publish under the MIT license. No proprietary SDK files.
- Be kind and assume good intentions. Maintainers may remove abusive content.
