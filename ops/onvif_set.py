#!/usr/bin/env python3
"""Đổi bitrate / GOP / fps của MỘT cấu hình mã hoá camera qua ONVIF (Media2 cho H.265; camera chỉ có Media1 thì dùng Media1), giữ nguyên mọi trường khác.
Chạy TRÊN MÁY CHỦ:  python3 onvif_set.py /opt/phonenvr/cameras.json <id> <token> [bitrate=KBPS] [gop=N] [fps=N] [--dry]
Ví dụ:            python3 onvif_set.py /opt/phonenvr/cameras.json incam V_ENC_000 bitrate=1280 gop=60
In cấu hình trước/sau, không in mật khẩu. --dry: chỉ in sẽ đổi gì.
CHỈ chạy khi chủ camera đã đồng ý đổi camera đó."""
import json, re, sys, urllib.parse, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from onvif_enc import soap, find_onvif, media_urls  # noqa: E402

NS2 = 'xmlns="http://www.onvif.org/ver20/media/wsdl"'


def get_cfg(m2, u, pw, token):
    st, x = soap(m2, f'<GetVideoEncoderConfigurations {NS2}><ConfigurationToken>{token}</ConfigurationToken></GetVideoEncoderConfigurations>', u, pw)
    m = re.search(r"<(?:\w+:)?Configurations\b.*?</(?:\w+:)?Configurations>", x, re.S)
    if not m:
        raise SystemExit(f"không đọc được cấu hình {token}: {st} {x[:300]}")
    c = m.group(0)
    g = lambda n: (re.findall(rf"<(?:\w+:)?{n}>([^<]*)<", c) or [None])[0]
    a = lambda n: (re.findall(rf'\b{n}="([^"]*)"', c) or [None])[0]
    return {"token": a("token"), "gop": a("GovLength"), "profile": a("Profile"), "name": g("Name"), "use": g("UseCount"),
            "enc": g("Encoding"), "w": g("Width"), "h": g("Height"), "fps": g("FrameRateLimit"), "bitrate": g("BitrateLimit"),
            "quality": g("Quality")}


NS1 = "http://www.onvif.org/ver10/media/wsdl"


def set_media1(m1, u, pw, token, ch, dry):
    """Media1 (camera chỉ có H.264, vd Garden): lấy nguyên XML cấu hình camera trả về, chỉ sửa
    BitrateLimit / GovLength / FrameRateLimit, gửi lại với ForcePersistence. Không dựng lại trường nào khác."""
    st, x = soap(m1, f'<GetVideoEncoderConfiguration xmlns="{NS1}"><ConfigurationToken>{token}</ConfigurationToken></GetVideoEncoderConfiguration>', u, pw)
    m = re.search(r"<(\w+:)?Configuration\b([^>]*)>(.*?)</\1?Configuration>", x, re.S)
    if not m:
        raise SystemExit(f"không đọc được cấu hình {token}: {st} {x[:300]}")
    attrs, inner = m.group(2), m.group(3)
    nss = dict(re.findall(r'xmlns:(\w+)="([^"]+)"', x))
    g = lambda n, t=inner: (re.findall(rf"<(?:\w+:)?{n}>([^<]*)<", t) or [None])[0]
    show1 = lambda t: (f"{g('Encoding', t)} {g('Width', t)}x{g('Height', t)} fps {g('FrameRateLimit', t)} bitrate {g('BitrateLimit', t)} kbps"
                       f" GOP {g('GovLength', t)} chất lượng {g('Quality', t)}")
    print("trước:", show1(inner))
    new = inner
    for k, tag_ in (("bitrate", "BitrateLimit"), ("gop", "GovLength"), ("fps", "FrameRateLimit")):
        if k in ch:
            new, n = re.subn(rf"(<(?:\w+:)?{tag_}>)[^<]*(<)", rf"\g<1>{ch[k]}\2", new)
            if n != 1:
                raise SystemExit(f"không tìm thấy đúng 1 trường {tag_} (thấy {n})")
    print("sẽ đặt:", show1(new))
    if dry:
        return
    decl = " ".join(f'xmlns:{k}="{v}"' for k, v in nss.items() if k not in ("s", "SOAP-ENV", "env", "soap"))
    body = (f'<trt:SetVideoEncoderConfiguration xmlns:trt="{NS1}" {decl}><trt:Configuration{attrs}>{new}</trt:Configuration>'
            '<trt:ForcePersistence>true</trt:ForcePersistence></trt:SetVideoEncoderConfiguration>')
    st, y = soap(m1, body, u, pw, timeout=15)
    if st != 200:
        raise SystemExit(f"camera từ chối: {st} {re.sub(r'<[^>]+>', ' ', y)[:300]}")
    st, x2 = soap(m1, f'<GetVideoEncoderConfiguration xmlns="{NS1}"><ConfigurationToken>{token}</ConfigurationToken></GetVideoEncoderConfiguration>', u, pw)
    after = re.search(r"<(\w+:)?Configuration\b[^>]*>(.*?)</\1?Configuration>", x2, re.S).group(2)
    print("sau:  ", show1(after))
    tags = {"bitrate": "BitrateLimit", "gop": "GovLength", "fps": "FrameRateLimit"}
    ok = all(str(g(tags[k], after)).split(".")[0] == v for k, v in ch.items())
    print("ĐÃ ĐỔI ĐÚNG" if ok else "CẢNH BÁO: đọc lại không khớp giá trị mới")


def show(c):
    return f"{c['enc']} {c['w']}x{c['h']} fps {c['fps']} bitrate {c['bitrate']} kbps GOP {c['gop']} chất lượng {c['quality']}"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry" in sys.argv
    cams_file, cid, token = args[:3]
    ch = dict(a.split("=", 1) for a in args[3:])
    bad = set(ch) - {"bitrate", "gop", "fps"}
    if bad or not ch:
        raise SystemExit(f"tham số sai: {bad or 'không có gì để đổi'}")
    c = next(x for x in json.load(open(cams_file)) if x["id"] == cid)
    p = urllib.parse.urlsplit(c["url"])
    host, u, pw = p.hostname, urllib.parse.unquote(p.username or ""), urllib.parse.unquote(p.password or "")
    dev = find_onvif(host)
    m1, m2, _ = media_urls(dev, u, pw)
    for v in ch.values():
        if not v.isdigit():
            raise SystemExit("giá trị phải là số")
    if not m2:
        if not m1:
            raise SystemExit("camera không có dịch vụ Media")
        return set_media1(m1, u, pw, token, ch, dry)
    cur = get_cfg(m2, u, pw, token)
    print("trước:", show(cur))
    new = dict(cur)
    for k, v in ch.items():
        if not v.isdigit():
            raise SystemExit(f"{k} phải là số")
        new[k] = v
    print("sẽ đặt:", show(new))
    if dry:
        return
    body = (f'<SetVideoEncoderConfiguration {NS2} xmlns:tt="http://www.onvif.org/ver10/schema">'
            f'<Configuration token="{new["token"]}" GovLength="{new["gop"]}"' + (f' Profile="{new["profile"]}"' if new["profile"] else "") + '>'
            f'<tt:Name>{new["name"]}</tt:Name><tt:UseCount>{new["use"]}</tt:UseCount><tt:Encoding>{new["enc"]}</tt:Encoding>'
            f'<tt:Resolution><tt:Width>{new["w"]}</tt:Width><tt:Height>{new["h"]}</tt:Height></tt:Resolution>'
            f'<tt:RateControl><tt:FrameRateLimit>{new["fps"]}</tt:FrameRateLimit><tt:BitrateLimit>{new["bitrate"]}</tt:BitrateLimit></tt:RateControl>'
            f'<tt:Quality>{new["quality"]}</tt:Quality></Configuration></SetVideoEncoderConfiguration>')
    st, x = soap(m2, body, u, pw, timeout=15)
    if st != 200:
        raise SystemExit(f"camera từ chối: {st} {re.sub(r'<[^>]+>', ' ', x)[:300]}")
    after = get_cfg(m2, u, pw, token)
    print("sau:  ", show(after))
    ok = all(str(after[k]).split(".")[0] == str(new[k]).split(".")[0] for k in ch)
    print("ĐÃ ĐỔI ĐÚNG" if ok else "CẢNH BÁO: đọc lại không khớp giá trị mới")


if __name__ == "__main__":
    main()
