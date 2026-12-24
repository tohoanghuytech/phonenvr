#!/usr/bin/env python3
"""Bước 1 sự kiện chuyển động: đối chiếu báo chuyển động của camera (ONVIF, /srv/phonenvr-motion) với kết quả
phát hiện người của worker (/srv/phonenvr-meta). CHỈ ĐỌC. Chạy trên PhoneNVR:

    python3 ops/motion_report.py [NGÀY ...] [--margin 10] [--cam ID]

Mặc định: hôm qua và hôm nay. Với từng camera có file chuyển động:
  - độ phủ : % thời gian có đoạn ghi đã quét mà PhoneNVR đang nghe được camera (cần ≥ 98%)
  - độ sót : trong các lần "có người" worker thấy (nằm trong lúc đang nghe), bao nhiêu lần camera KHÔNG báo
             chuyển động trong khoảng ±margin giây (mục tiêu gần 0)
  - tiết kiệm: % thời gian đã ghi mà worker có thể bỏ qua (không có chuyển động ±margin, và đang nghe được)
"""
import json, os, re, sys, time
from datetime import date, timedelta

META = "/srv/phonenvr-meta"
MOTION = "/srv/phonenvr-motion"
SEG_RE = re.compile(r"^(\d\d)-(\d\d)-(\d\d)-(\d+)\.mp4$")
SEG_MAX = 15 * 60


def load(p, default):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def merge(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def total(iv):
    return sum(b - a for a, b in iv)


def inter(x, y):
    """Giao của hai danh sách khoảng (đã gộp)."""
    out, i, j = [], 0, 0
    while i < len(x) and j < len(y):
        a, b = max(x[i][0], y[j][0]), min(x[i][1], y[j][1])
        if b > a:
            out.append([a, b])
        if x[i][1] < y[j][1]:
            i += 1
        else:
            j += 1
    return out


def overlaps(iv, a, b):
    return any(x < b and y > a for x, y in iv)


def motion_of(d):
    """File chuyển động -> (on, cov) đã gộp; khoảng đang mở ("now") tính tới mốc cuối."""
    on, cov, now = list(d.get("on", [])), list(d.get("cov", [])), d.get("now") or {}
    if now.get("cov"):
        cov.append(now["cov"])
    if now.get("on"):
        on.append(now["on"])
    return merge([list(x) for x in on]), merge([list(x) for x in cov])


def worker_of(meta, day):
    """meta worker -> (các khoảng đã quét, các lần có người) theo giây epoch giờ máy."""
    y, m, d = map(int, day.split("-"))
    segs = []
    for name, r in meta.items():
        g = SEG_RE.match(name)
        if not g or not isinstance(r, dict) or r.get("error"):
            continue
        t = time.mktime((y, m, d, int(g[1]), int(g[2]), int(g[3]), 0, 0, -1)) + int(g[4]) / 1e6
        segs.append((t, r))
    segs.sort(key=lambda s: s[0])
    scanned, people = [], []
    for k, (t, r) in enumerate(segs):
        dur = min(SEG_MAX, (r.get("frames") or 0) * 2.0 or SEG_MAX)     # worker lấy ~1 khung mỗi 2 giây
        if k + 1 < len(segs):
            dur = min(dur, max(0.0, segs[k + 1][0] - t))
        scanned.append([t, t + dur])
        people += [[t + a, t + b] for a, b in r.get("people", [])]
    return merge(scanned), people


def report(mot, meta, day, margin=10.0):
    on, cov = motion_of(mot)
    scanned, people = worker_of(meta, day)
    sc = total(scanned)
    cov_sc = total(inter(scanned, cov))
    wide = merge([[a - margin, b + margin] for a, b in on])
    keep = inter(inter(scanned, cov), wide)                  # phần worker vẫn phải quét khi lọc
    unk = total(scanned) - cov_sc                            # lúc không nghe được: worker quét đủ
    seen = [p for p in people if overlaps(cov, *p)]
    miss = [p for p in seen if not overlaps(wide, *p)]
    return {"day": day, "scanned_h": round(sc / 3600, 2), "cover": round(100 * cov_sc / sc, 1) if sc else None,
            "motion_pct": round(100 * total(inter(on, cov)) / total(cov), 1) if total(cov) else None,
            "people": len(people), "people_seen": len(seen), "miss": len(miss),
            "miss_at": [time.strftime("%H:%M:%S", time.localtime(a)) for a, _ in miss[:10]],
            "save_pct": round(100 * (sc - total(keep) - unk) / sc, 1) if sc else None}


def main(argv):
    margin, only, days = 10.0, None, []
    it = iter(argv)
    for a in it:
        if a == "--margin":
            margin = float(next(it))
        elif a == "--cam":
            only = next(it)
        else:
            days.append(a)
    if not days:
        t = date.today()
        days = [(t - timedelta(days=1)).isoformat(), t.isoformat()]
    cams = sorted(c for c in (os.listdir(MOTION) if os.path.isdir(MOTION) else []) if not only or c == only)
    if not cams:
        print("Chưa có dữ liệu chuyển động ở", MOTION)
        return 1
    print(f"margin ±{margin:g} giây")
    for c in cams:
        for day in days:
            mf = os.path.join(MOTION, c, day + ".json")
            if not os.path.exists(mf):
                continue
            r = report(load(mf, {}), load(os.path.join(META, c, day + ".json"), {}), day, margin)
            print(f"{c} {day}: đã quét {r['scanned_h']} giờ · độ phủ {r['cover']}% · có chuyển động {r['motion_pct']}% thời gian"
                  f" · người: {r['people']} lần ({r['people_seen']} lúc đang nghe), sót {r['miss']}"
                  f"{' (' + ', '.join(r['miss_at']) + ')' if r['miss_at'] else ''} · worker bỏ qua được {r['save_pct']}%")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
