#!/usr/bin/env python3
"""Đọc (CHỈ ĐỌC) cấu hình mã hoá video của camera qua ONVIF: codec, độ phân giải, fps, bitrate, GOP.
Chạy TRÊN MÁY CHỦ (có cameras.json + nằm trong LAN):  python3 onvif_enc.py /opt/phonenvr/cameras.json [id ...]
Không in mật khẩu. Không gọi lệnh Set* nào."""
import base64, hashlib, json, os, re, socket, sys, urllib.parse, urllib.request
from datetime import datetime, timezone

PORTS = [80, 8000, 8080, 2020, 5000, 6688, 8899, 10080]
# camera ở xa (chuyển cổng qua router): thêm cổng ONVIF bằng biến môi trường, vd ONVIF_PORTS=33500,33501
PORTS = [int(x) for x in os.environ.get("ONVIF_PORTS", "").split(",") if x.strip()] + PORTS


def fix_addr(xaddr, dev):
    """Camera sau NAT trả XAddr bằng IP:cổng nội bộ -> thay bằng host:cổng đã dùng để với tới device_service."""
    if not xaddr or not dev:
        return xaddr
    a, d = urllib.parse.urlsplit(xaddr), urllib.parse.urlsplit(dev)
    return urllib.parse.urlunsplit((d.scheme, d.netloc, a.path, a.query, ""))


def soap(url, body, user=None, pw=None, timeout=4):
    sec = ""
    if user is not None:
        nonce = os.urandom(16)
        created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        dig = base64.b64encode(hashlib.sha1(nonce + created.encode() + pw.encode()).digest()).decode()
        sec = ('<s:Header><Security xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
               f'<UsernameToken><Username>{user}</Username>'
               '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
               f'{dig}</Password><Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-soap-message-security-1.0#Base64Binary">'
               f'{base64.b64encode(nonce).decode()}</Nonce>'
               f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>'
               '</UsernameToken></Security></s:Header>')
    env = f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">{sec}<s:Body>{body}</s:Body></s:Envelope>'
    req = urllib.request.Request(url, env.encode(), {"Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except Exception as e:  # noqa
        return None, str(e)


def tag(x, name):
    return re.findall(rf"<(?:\w+:)?{name}\b[^>]*>(.*?)</(?:\w+:)?{name}>", x, re.S)


def find_onvif(host):
    for p in PORTS:
        try:
            with socket.create_connection((host, p), timeout=1.5):
                pass
        except OSError:
            continue
        url = f"http://{host}:{p}/onvif/device_service"
        st, x = soap(url, '<GetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl"/>')
        if st == 200 and "SystemDateAndTime" in x:
            return url
    return None


def media_urls(dev, u, pw):
    st, x = soap(dev, '<GetCapabilities xmlns="http://www.onvif.org/ver10/device/wsdl"><Category>All</Category></GetCapabilities>', u, pw)
    m1 = re.search(r"<(?:\w+:)?Media>\s*<(?:\w+:)?XAddr>(.*?)</", x or "", re.S)
    st2, y = soap(dev, '<GetServices xmlns="http://www.onvif.org/ver10/device/wsdl"><IncludeCapability>false</IncludeCapability></GetServices>', u, pw)
    m2 = None
    for svc in tag(y or "", "Service"):
        if "ver20/media/wsdl" in svc:
            m2 = (tag(svc, "XAddr") or [None])[0]
    return fix_addr(m1.group(1).strip() if m1 else None, dev), fix_addr(m2.strip() if m2 else None, dev), st


def main():
    cams = json.load(open(sys.argv[1]))
    want = set(sys.argv[2:])
    for c in cams:
        if want and c["id"] not in want:
            continue
        p = urllib.parse.urlsplit(c["url"])
        host, u, pw = p.hostname, urllib.parse.unquote(p.username or ""), urllib.parse.unquote(p.password or "")
        print(f"== {c['id']} ({c['name']}) host {host}")
        dev = find_onvif(host)
        if not dev:
            print("   không tìm thấy ONVIF ở các cổng", PORTS)
            continue
        print("   ONVIF:", dev.split("/onvif")[0])
        m1, m2, st = media_urls(dev, u, pw)
        if st == 401 or st == 400 and not m1:
            print("   từ chối đăng nhập ONVIF (mã", st, ")")
        if m2:   # Media2: có H265
            st, x = soap(m2, '<GetVideoEncoderConfigurations xmlns="http://www.onvif.org/ver20/media/wsdl"/>', u, pw)
            for cfg in re.findall(r"<(?:\w+:)?Configurations\b.*?</(?:\w+:)?Configurations>", x, re.S):
                tok = re.search(r'token="([^"]+)"', cfg)
                rl = (tag(cfg, "RateControl") or [""])[0]
                gov = re.search(r'GovLength="(\d+)"', cfg) or re.search(r"GovLength>(\d+)<", cfg)
                prof = re.search(r'Profile="([^"]+)"', cfg)
                print(f"   [media2] {tok.group(1) if tok else '?'}: {(tag(cfg,'Encoding') or ['?'])[0]} {(tag(cfg,'Width') or ['?'])[0]}x{(tag(cfg,'Height') or ['?'])[0]}"
                      f" fps {(tag(rl,'FrameRateLimit') or ['?'])[0]} bitrate {(tag(rl,'BitrateLimit') or ['?'])[0]} kbps"
                      f" CBR={re.search(r'ConstantBitRate=.([a-z]+).', rl).group(1) if 'ConstantBitRate' in rl else '?'}"
                      f" GOP {gov.group(1) if gov else '?'} chất lượng {(tag(cfg,'Quality') or ['?'])[0]} profile {prof.group(1) if prof else '?'}")
            if "Configurations" not in x:
                print("   [media2] lỗi:", st, re.sub(r"\s+", " ", " ".join(tag(x, "Text")) or x[:200]))
        if m1:
            st, x = soap(m1, '<GetVideoEncoderConfigurations xmlns="http://www.onvif.org/ver10/media/wsdl"/>', u, pw)
            for cfg in re.findall(r"<(?:\w+:)?Configurations\b.*?</(?:\w+:)?Configurations>", x, re.S):
                tok = re.search(r'token="([^"]+)"', cfg)
                rl = (tag(cfg, "RateControl") or [""])[0]
                gov = tag(cfg, "GovLength")
                print(f"   [media1] {tok.group(1) if tok else '?'}: {(tag(cfg,'Encoding') or ['?'])[0]} {(tag(cfg,'Width') or ['?'])[0]}x{(tag(cfg,'Height') or ['?'])[0]}"
                      f" fps {(tag(rl,'FrameRateLimit') or ['?'])[0]} bitrate {(tag(rl,'BitrateLimit') or ['?'])[0]} kbps GOP {gov[0] if gov else '?'}"
                      f" chất lượng {(tag(cfg,'Quality') or ['?'])[0]}")
            if "Configurations" not in x:
                print("   [media1] lỗi:", st, re.sub(r"\s+", " ", " ".join(tag(x, "Text")) or x[:200]))



def options(cam_id, cams_file):
    """In thô (rút gọn) cấu hình + lựa chọn mã hoá của một camera: python3 onvif_enc.py --opt <file> <id>"""
    c = next(x for x in json.load(open(cams_file)) if x["id"] == cam_id)
    p = urllib.parse.urlsplit(c["url"])
    host, u, pw = p.hostname, urllib.parse.unquote(p.username or ""), urllib.parse.unquote(p.password or "")
    dev = find_onvif(host)
    m1, m2, _ = media_urls(dev, u, pw)
    clean = lambda x: re.sub(r"\s+", " ", re.sub(r"</?(?:s|SOAP-ENV|env):[^>]*>|<\?xml[^>]*>|xmlns(:\w+)?=\"[^\"]*\"", "", x)).replace("tt:", "").replace("tr2:", "").replace("trt:", "")
    if m2:
        print("--- media2 cấu hình:", clean(soap(m2, '<GetVideoEncoderConfigurations xmlns="http://www.onvif.org/ver20/media/wsdl"/>', u, pw)[1])[:1500])
        print("--- media2 lựa chọn:", clean(soap(m2, '<GetVideoEncoderConfigurationOptions xmlns="http://www.onvif.org/ver20/media/wsdl"/>', u, pw)[1])[:2500])
    if m1:
        print("--- media1 lựa chọn:", clean(soap(m1, '<GetVideoEncoderConfigurationOptions xmlns="http://www.onvif.org/ver10/media/wsdl"/>', u, pw)[1])[:2500])


if __name__ == "__main__" and len(sys.argv) > 2 and sys.argv[1] == "--opt":
    options(sys.argv[3], sys.argv[2])
elif __name__ == "__main__":
    main()
