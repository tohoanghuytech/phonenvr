# Security

**Please report vulnerabilities privately**, not in a public issue: on GitHub open the **Security** tab and choose **Report a vulnerability**. You may write in English or Vietnamese. / Xin báo riêng qua tab **Security** › **Report a vulnerability**, viết tiếng Việt cũng được.

Only the latest version on `main` is supported.

## What to expect from PhoneNVR

- It is built for a private network or VPN. It serves plain HTTP; do not expose it to the internet.
- Services run as root, because they need access to storage, network rules and phone sensors. Use a device that does nothing sensitive.
- Camera passwords are stored in readable form in `/opt/phonenvr/cameras.json` (mode 600), since cameras need them. Anyone with root on the device can read them.
- The administrator password is stored as a salted hash. Repeated wrong logins are blocked for a few minutes.
