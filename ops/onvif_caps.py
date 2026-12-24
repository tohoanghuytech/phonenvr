#!/usr/bin/env python3
"""Quét CHỈ ĐỌC khả năng ONVIF của camera: PTZ (trục, preset), sự kiện chuyển động (PullPoint, chủ đề), kênh tiếng ngược.
Chạy TRÊN MÁY CHỦ:  python3 onvif_caps.py /opt/phonenvr/cameras.json [id ...]   (cổng ONVIF thêm: ONVIF_PORTS=33500,33501)
Chỉ gọi lệnh Get*: không đổi gì trên camera. Không in mật khẩu."""
import json, os, re, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from onvif_enc import soap, tag, find_onvif, fix_addr  # noqa: E402

DEV = "http://www.onvif.org/ver10/device/wsdl"


def xaddrs(dev, u, pw):
    """Địa chỉ các dịch vụ (GetCapabilities, đủ cho camera đời cũ) + cờ PullPoint."""
    st, x = soap(dev, f'<GetCapabilities xmlns="{DEV}"><Category>All</Category></GetCapabilities>', u, pw)
    out = {"_st": st}
    for svc in ("Media", "PTZ", "Events", "Analytics", "Imaging", "DeviceIO"):
        mm = re.search(rf"<(?:\w+:)?{svc}>\s*<(?:\w+:)?XAddr>(.*?)</", x or "", re.S)
        if mm:
            out[svc] = fix_addr(mm.group(1).strip(), dev)
    out["pullpoint"] = bool(re.search(r"WSPullPointSupport>\s*true", x or "", re.I))
    out["audio_out"] = (re.search(r"AudioOutputs>\s*(\d+)", x or "") or [None, "0"])[1]
    return out


def probe(c):
    p = urllib.parse.urlsplit(c["url"])
    host, u, pw = p.hostname, urllib.parse.unquote(p.username or ""), urllib.parse.unquote(p.password or "")
    r = {"id": c["id"], "name": c["name"], "host": host}
    dev = find_onvif(host)
    if not dev:
        r["onvif"] = "không có/không với tới"
        return r
    r["onvif"] = dev.split("/onvif")[0].split("//")[1]
    xa = xaddrs(dev, u, pw)
    if xa["_st"] in (400, 401) and "Media" not in xa:
        r["onvif"] += " (từ chối đăng nhập)"
        return r
    r["events"] = {"pullpoint": xa["pullpoint"], "addr": bool(xa.get("Events"))}
    r["audio_out"] = xa["audio_out"]
    # hồ sơ media: token + có gắn cấu hình PTZ không
    prof = None
    if xa.get("Media"):
        st, x = soap(xa["Media"], '<GetProfiles xmlns="http://www.onvif.org/ver10/media/wsdl"/>', u, pw)
        profs = re.findall(r"<(?:\w+:)?Profiles\b[^>]*token=\"([^\"]+)\"(.*?)</(?:\w+:)?Profiles>", x or "", re.S)
        r["profiles"] = [t for t, _ in profs]
        withptz = [t for t, body in profs if re.search(r"PTZConfiguration\b", body)]
        prof = (withptz or r["profiles"] or [None])[0]
        r["ptz_profile"] = bool(withptz)
        r["audio_backchannel_cfg"] = any(re.search(r"AudioOutputConfiguration\b", b) for _, b in profs)
    if xa.get("PTZ"):
        st, x = soap(xa["PTZ"], '<GetNodes xmlns="http://www.onvif.org/ver20/ptz/wsdl"/>', u, pw)
        spaces = sorted(set(re.findall(r"<(?:\w+:)?(ContinuousPanTiltVelocitySpace|ContinuousZoomVelocitySpace|AbsolutePanTiltPositionSpace|"
                                       r"RelativePanTiltTranslationSpace|AbsoluteZoomPositionSpace)>", x or "")))
        r["ptz"] = {"spaces": [s.replace("Space", "") for s in spaces], "max_presets": (tag(x or "", "MaximumNumberOfPresets") or ["?"])[0],
                    "home": (tag(x or "", "HomeSupported") or ["?"])[0]}
        if prof:
            st, x = soap(xa["PTZ"], f'<GetPresets xmlns="http://www.onvif.org/ver20/ptz/wsdl"><ProfileToken>{prof}</ProfileToken></GetPresets>', u, pw)
            names = re.findall(r"<(?:\w+:)?Preset\b[^>]*token=\"([^\"]+)\"[^>]*>(?:.*?<(?:\w+:)?Name>(.*?)</)?", x or "", re.S)
            r["ptz"]["presets"] = [n or t for t, n in names][:20]
            if st not in (200, None) and not names:
                r["ptz"]["presets_err"] = st
    else:
        r["ptz"] = None
    if xa.get("Events"):
        st, x = soap(xa["Events"], '<GetEventProperties xmlns="http://www.onvif.org/ver10/events/wsdl"/>', u, pw)
        topics = sorted(set(m for m in re.findall(r"<(?:\w+:)?(\w*(?:Motion|Cell|Field|Line|Tamper|Human|Person|People)\w*)\b", x or "")
                            if not m.startswith(("Message", "Simple"))))
        r["events"]["topics"] = topics[:15]
    return r


def main():
    cams = json.load(open(sys.argv[1]))
    want = set(sys.argv[2:])
    for c in cams:
        if want and c["id"] not in want:
            continue
        try:
            print(json.dumps(probe(c), ensure_ascii=False))
        except Exception as e:  # noqa
            print(json.dumps({"id": c["id"], "lỗi": str(e)[:200]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
