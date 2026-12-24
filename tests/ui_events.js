// Trang Sự kiện: lọc camera (chọn nhiều, nhớ trên máy), khung giờ (Đêm 22–06, Ngày, tự chọn…), loại (có người / chuyển động / cả hai),
// số lượng sau khi lọc; gộp ảnh liên tiếp cùng camera cách nhau < 2 phút thành thẻ "×N", bấm xem lướt ảnh trong nhóm,
// "Không phải người" từng ảnh; ngày hàng nghìn ảnh không giật (đo thời gian vẽ, chỉ vẽ 120 thẻ đầu).
// Xem lại: dải "có người" trên thanh thời gian + nút lần có người trước / kế tiếp.
// Chạy trên server giả (mock/server.py, dữ liệu nhiều sự kiện bật bằng /_manyev): MOCK_PORT=8783 node tests/ui_events.js [thư mục ảnh]
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const get = async p => (await fetch(BASE + p)).json();
const log = async () => get('_log');
const bodies = async k => (await log()).filter(x => x.startsWith('BODY ' + k + ' ')).map(x => x.slice(k.length + 6));
const open = (pg, s) => pg.$eval(s, e => !e.classList.contains('hidden')).catch(() => false);   // lớp phủ position:fixed (không có offsetParent)
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null).catch(() => false);
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const SHOTS = process.argv[2];
const shot = async (pg, n) => { if (SHOTS) { require('fs').mkdirSync(SHOTS, { recursive: true }); await pg.screenshot({ path: `${SHOTS}/events-${n}.png` }); } };
const REC = ['shopcam', 'sidecam', 'nha4', 'nha5', 'dual', 'tri', 'auto'];
const cards = pg => pg.$$eval('#evlist .evc', es => es.length);

/* tính độc lập (không dùng code của trang) số nhóm từ dữ liệu server giả: cùng camera + cùng loại, cách lần trước < 2 phút */
async function expected(day) {
  const items = [];
  for (const c of REC) {
    for (const s of await get(`api/segments?cam=${c}&date=${day}`)) {
      const t0 = new Date(s.start).getTime();
      (s.people || []).forEach(([a, b]) => items.push({ cam: c, k: 'ppl', a: t0 + a * 1000, b: Math.min(t0 + s.dur * 1000, t0 + b * 1000) }));
    }
  }
  for (const x of (await get(`api/snaps?cam=yoo1&day=${day}`)).items || []) items.push({ cam: 'yoo1', k: x.p ? 'live' : 'mot', a: x.t * 1000, b: x.t * 1000 });
  items.sort((p, q) => p.a - q.a);
  const G = [], open = {};
  for (const e of items) { const k = e.cam + '|' + e.k, g = open[k]; if (g && e.a - g.b < 120000) { g.n++; g.b = Math.max(g.b, e.b); } else { const n = { cam: e.cam, k: e.k, a: e.a, b: e.b, n: 1 }; open[k] = n; G.push(n); } }
  return { items, G };
}

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  const phone = W <= 720;
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: phone });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  pg.on('dialog', d => d.accept());
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'ev'; }); await pg.reload(); await sleep(1800);

  // ---- 1. dữ liệu thường: không gộp gì, số lượng ----
  ok(await cards(pg) === 28 && (await pg.$$('#evlist .evc.evg')).length === 0, 'mọi camera: 28 thẻ, các lần cách nhau > 2 phút nên không gộp');
  ok(await vis(pg, '#evhrs') && (await pg.$$eval('#evhrs [data-h]', bs => bs.map(b => b.textContent))).join('|') === 'Cả ngày|Ngày 06–18|Tối 18–22|Đêm 22–06|Tự chọn', 'hàng chọn khung giờ: Cả ngày / Ngày / Tối / Đêm / Tự chọn');
  if (!phone) ok(/28 sự kiện · 28 ảnh/.test(await pg.$eval('#evfn', e => e.textContent)) && await vis(pg, '#evfn'), 'máy tính: số lượng "28 sự kiện · 28 ảnh"');
  else ok(!(await vis(pg, '#evfn')) && /Hôm nay · 28/.test(await pg.$eval('#evdaylab', e => e.textContent)), 'điện thoại: số lượng trên nút ngày, dòng số lượng ẩn khi không lọc giờ');

  // ---- 2. camera: chọn nhiều, nhớ ----
  if (!phone) {
    await pg.click('#evcams [data-c="shopcam"]'); await sleep(250);
    ok(await cards(pg) === 4 && await pg.evaluate(() => EVCAM === 'shopcam'), 'đang "Tất cả", bấm 1 camera: chỉ camera đó (4)');
    await pg.click('#evcams [data-c="sidecam"]'); await sleep(250);
    const on = await pg.$$eval('#evcams .chip.on', bs => bs.map(b => b.dataset.c));
    ok(await cards(pg) === 8 && on.join() === 'shopcam,sidecam', 'bấm camera thứ 2: thêm vào (8 thẻ, 2 chip sáng): ' + on);
    ok(await pg.$$eval('#evlist .enm', es => es.every(e => /^(Tiệm|Tenda)$/.test(e.textContent))), 'chỉ ảnh của 2 camera đã chọn');
    await pg.click('#evcams [data-c="shopcam"]'); await sleep(250);
    ok(await cards(pg) === 4 && await pg.evaluate(() => EVCAM === 'sidecam'), 'bấm lại camera đang chọn: bỏ ra');
    await pg.click('#evcams [data-c="shopcam"]'); await sleep(250);
  } else {
    ok((await pg.$$eval('#evcamsel option', os => os.map(o => o.value))).includes('*'), 'điện thoại: danh sách thả có "Chọn nhiều camera…"');
    await pg.selectOption('#evcamsel', '*'); await sleep(300);
    ok(await vis(pg, '#evcams') && await vis(pg, '#evcams .evcx'), 'chọn "Chọn nhiều camera…": hiện hàng chip camera + nút Xong');
    await shot(pg, tag + '-1-chon-nhieu');
    await pg.click('#evcams [data-c="shopcam"]'); await sleep(250);
    await pg.click('#evcams [data-c="sidecam"]'); await sleep(250);
    ok(await cards(pg) === 8 && await pg.$eval('#evcamsel', e => e.value === '+' && /2 camera đã chọn/.test(e.selectedOptions[0].textContent)), 'chọn 2 camera: 8 thẻ, danh sách thả ghi "2 camera đã chọn"');
    await pg.click('#evcams .evcx'); await sleep(200);
    ok(!(await vis(pg, '#evcams')), 'bấm Xong: gập hàng chip');
    ok(await pg.$eval('#t-ev .hdr', e => e.getBoundingClientRect().height < 64), 'đầu trang vẫn 1 hàng');
  }
  ok(await pg.evaluate(() => JSON.parse(localStorage.evcams).sort().join()) === 'shopcam,sidecam' && await pg.evaluate(() => EVCAM) === '', 'nhớ lựa chọn trong localStorage.evcams');
  await pg.reload(); await sleep(1800);
  ok(await cards(pg) === 8 && await pg.evaluate(() => EVCAMS.slice().sort().join()) === 'shopcam,sidecam', 'tải lại trang: vẫn 2 camera đã chọn');
  if (phone) await pg.selectOption('#evcamsel', ''); else await pg.click('#evcams [data-c=""]');
  await sleep(250);
  ok(await cards(pg) === 28 && await pg.evaluate(() => localStorage.evcams) === '[]', 'chọn "Tất cả camera": 28');
  await pg.evaluate(() => { EVCAM = 'sidecam'; go('live'); go('ev'); }); await sleep(800);
  ok(await cards(pg) === 4 && await pg.evaluate(() => EVCAMS.join()) === 'sidecam', 'chỗ khác đặt thẳng EVCAM (nút "Tất cả" màn 1 camera): lọc đúng camera đó');
  await pg.evaluate(() => { EVCAM = ''; renderEvHead(); renderEv(); }); await sleep(200);

  // ---- 3. khung giờ ----
  await pg.click('#evhrs [data-h="night"]'); await sleep(250);
  ok(await cards(pg) === 0 && await vis(pg, '#evhrall') && /khung giờ Đêm 22–06/.test(await pg.$eval('#evlist', e => e.textContent)), 'Đêm 22–06: không có (sự kiện giả lúc 8 giờ), báo rõ + nút xem cả ngày');
  ok(/Đêm 22–06: 0\/28 sự kiện/.test(await pg.$eval('#evfn', e => e.textContent)) && await vis(pg, '#evfn'), 'dòng số lượng khi lọc: "Đêm 22–06: 0/28 sự kiện" (cả điện thoại)');
  await shot(pg, tag + '-2-dem-trong');
  await pg.click('#evhrall'); await sleep(250);
  ok(await cards(pg) === 28 && await pg.$eval('#evhrs [data-h="all"]', e => e.classList.contains('on')), 'bấm "Xem cả ngày": về 28');
  await pg.click('#evhrs [data-h="day"]'); await sleep(250);
  ok(await cards(pg) === 28, 'Ngày 06–18: 28');
  await pg.click('#evhrs [data-h="c"]'); await sleep(250);
  ok(await vis(pg, '#evcus'), 'Tự chọn: hiện 2 ô giờ');
  await pg.selectOption('#evh1', '9'); await pg.selectOption('#evh2', '10'); await sleep(250);
  ok(await cards(pg) === 0, 'tự chọn 09–10: không có');
  await pg.selectOption('#evh1', '8'); await sleep(250);
  ok(await cards(pg) === 28 && /08–10: 28\/28/.test(await pg.$eval('#evfn', e => e.textContent)), 'tự chọn 08–10: 28');
  await pg.reload(); await sleep(1800);
  ok(await pg.evaluate(() => EVHR === 'c' && EVH1 === 8 && EVH2 === 10) && await vis(pg, '#evcus') && await cards(pg) === 28, 'tải lại trang: nhớ khung giờ tự chọn');
  if (phone) ok(await pg.$eval('#evhrs [data-h="c"]', e => { const r = e.getBoundingClientRect(), q = e.parentNode.getBoundingClientRect(); return r.right <= q.right + 1 && r.left >= q.left - 1; }), 'điện thoại: chip "Tự chọn" đang chọn được cuộn vào tầm nhìn');
  await pg.click('#evhrs [data-h="all"]'); await sleep(200);

  // ---- 4. loại: có người / ảnh chuyển động / cả hai ----
  await fetch(BASE + '_hik'); await pg.reload(); await sleep(1800);
  ok(await vis(pg, '#evkind') && (await pg.$$('#evkind [data-k]')).length === 3, 'có camera ảnh chuyển động: hiện chọn loại (3 nút)');
  await pg.click('#evkind [data-k="snap"]'); await sleep(250);
  ok(await pg.$$eval('#evlist .evc', es => es.length === 37 && es.every(e => e.dataset.i != null)), 'Ảnh chuyển động: 37 ảnh, không có ảnh người');
  ok(await pg.$eval('#evlist .ek', e => e.textContent === 'Chuyển động' && e.classList.contains('mot')), 'nhãn "Chuyển động" màu xanh');
  await pg.click('#evkind [data-k="all"]'); await sleep(250);
  ok(await cards(pg) === 65 && await pg.evaluate(() => localStorage.evkind) === 'all', 'Cả hai: 28 + 37 = 65, nhớ lựa chọn');
  await pg.click('#evlist .evc[data-i="0"]'); await sleep(300);
  ok(/Chuyển động · 1\/37/.test(await pg.$eval('#lbt', e => e.textContent)), 'Cả hai: bấm ảnh chuyển động vẫn xem lướt các ảnh chuyển động');
  await pg.keyboard.press('Escape'); await sleep(150);
  await pg.click('#evkind [data-k="ppl"]'); await sleep(250);
  ok(await cards(pg) === 28, 'Có người: 28');

  // ---- 5. nhiều sự kiện: gộp, số lượng, hiệu năng ----
  await fetch(BASE + '_clear'); await fetch(BASE + '_manyev');
  await pg.evaluate(() => { localStorage.evhr = 'all'; localStorage.evcams = '[]'; localStorage.evcam = ''; }); await pg.reload(); await sleep(2500);
  const X = await expected(today());
  const pg1 = await pg.evaluate(() => ({ it: EVIT.length, g: EVGRP.length, lab: $('#evdaylab').textContent }));
  ok(pg1.it === X.items.length && pg1.g === X.G.length, `gộp đúng: ${X.items.length} ảnh -> ${X.G.length} thẻ (trang: ${pg1.it} -> ${pg1.g})`);
  ok(X.G.some(g => g.n > 1) && X.G.length < X.items.length / 3, `dữ liệu giả có nhiều nhóm "×N" (${X.G.filter(g => g.n > 1).length} nhóm)`);
  ok(new RegExp('· ' + X.G.length + '$').test(pg1.lab), 'số sự kiện sau khi gộp trên nút ngày: ' + pg1.lab);
  ok(await cards(pg) === 120 && /Xem thêm 240 sự kiện \(còn \d+\)/.test(await pg.$eval('#evmore', e => e.textContent)), 'chỉ vẽ 120 thẻ đầu + nút "Xem thêm"');
  const g0 = await pg.$eval('#evlist .evc.evg', e => ({ i: +e.dataset.g, n: e.querySelector('.ecnt').textContent, t: e.querySelector('.etm').textContent }));
  const g0n = await pg.evaluate(i => EVGRP[i].it.length, g0.i);
  ok(g0.n === '×' + g0n && g0n > 1 && /^\d\d:\d\d:\d\d–\d\d:\d\d$/.test(g0.t), `thẻ gộp: "${g0.n}", giờ "${g0.t}"`);
  const perf = await pg.evaluate(() => { const r = []; for (let i = 0; i < 5; i++) { EVHTML = ''; const t = performance.now(); renderEv(); r.push(performance.now() - t); } return r.sort((a, b) => a - b)[2]; });
  ok(perf < 200, `vẽ lại trang ${await pg.evaluate(() => EVIT.length)} ảnh: ${perf.toFixed(1)} ms (giữa 5 lần, < 200 ms)`);
  const pf2 = await pg.evaluate(async () => { const t = performance.now(); document.querySelector('#evhrs [data-h="night"]').click(); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; });
  ok(pf2 < 400, `đổi khung giờ tới khi vẽ xong: ${pf2.toFixed(0)} ms`);
  const hs = await pg.$$eval('#evlist .evh', es => es.map(e => +e.textContent.slice(0, 2)));
  ok(hs.length > 0 && hs.every(h => h >= 22 || h < 6), 'Đêm 22–06: chỉ còn các giờ đêm: ' + hs.join(','));
  const nn = X.G.filter(g => { const h = new Date(g.a).getHours(); return h >= 22 || h < 6; }).length;
  ok(await pg.evaluate(() => EVGRP.length) <= nn + 7 && await pg.evaluate(() => EVGRP.length) >= nn - 7, `số nhóm ban đêm khớp (${await pg.evaluate(() => EVGRP.length)} ~ ${nn})`);
  await pg.click('#evhrs [data-h="all"]'); await sleep(300);
  await pg.click('#evmore'); await sleep(300);
  ok(await cards(pg) === Math.min(360, X.G.length), 'bấm "Xem thêm": thêm 240 thẻ');
  await pg.evaluate(() => toTop()); await sleep(200);
  await shot(pg, tag + '-3-nhieu');

  // ---- 6. hộp xem ảnh của thẻ gộp ----
  const gi = await pg.evaluate(() => EVGRP.findIndex((g, i) => i < 120 && g.cam === 'shopcam' && g.it.length >= 3));
  ok(gi >= 0, 'có nhóm shopcam từ 3 ảnh trở lên');
  const G = await pg.evaluate(i => ({ n: EVGRP[i].it.length, a0: EVGRP[i].a, a1: EVGRP[i].b }), gi);
  await pg.$eval(`#evlist .evc[data-g="${gi}"]`, e => e.scrollIntoView({ block: 'center' })); await sleep(200);
  await pg.click(`#evlist .evc[data-g="${gi}"]`); await sleep(500);
  const lbt = () => pg.$eval('#lbt', e => e.textContent);
  ok(await open(pg, '#lbox') && new RegExp(`^Tiệm · .* · Có người · 1/${G.n}$`).test(await lbt()), 'bấm thẻ gộp: mở hộp xem ảnh, ảnh 1/N, đúng tên camera: ' + await lbt());
  ok(await pg.evaluate(g => LBL.length === g.n && LBL.every((e, k) => e.cam === 'shopcam' && e.a >= g.a0 && e.a <= g.a1 && (!k || e.a > LBL[k - 1].a)), G), 'chỉ các ảnh trong nhóm, cũ -> mới');
  ok(await pg.$eval('#lbprev', e => e.disabled), 'ảnh đầu: nút trước mờ');
  await pg.keyboard.press('ArrowRight'); await sleep(200);
  ok(new RegExp(`2/${G.n}$`).test(await lbt()), 'phím →: ảnh 2');
  await shot(pg, tag + '-4-hop-anh');
  // "Không phải người" cho ảnh đang xem (ảnh 2)
  const np0 = await pg.evaluate(() => ({ ...LBL[LBI].np, img: LBL[LBI].img }));
  ok(await vis(pg, '#lbnp'), 'quản trị: có nút "Không phải người" trong hộp xem ảnh');
  await pg.click('#lbnp'); await sleep(1200);
  const bd = JSON.parse((await bodies('/api/notperson')).pop() || '{}');
  ok(bd.cam === 'shopcam' && bd.seg === np0.seg && bd.k === np0.k && bd.day === today(), `gửi đúng ảnh đang xem (${np0.seg} #${np0.k})`);
  ok(await open(pg, '#lbox') && new RegExp(`2/${G.n - 1}$`).test(await lbt()), `hộp xem ảnh còn ${G.n - 1} ảnh, đứng ở ảnh kế: ` + await lbt());
  ok(await pg.evaluate(() => LBL.every(e => e.evp && e.cam === 'shopcam')), 'vẫn là ảnh của nhóm');
  // bỏ 1 ảnh giữa nhóm có thể tách nhóm làm 2 (2 ảnh còn lại cách nhau > 2 phút): đếm ảnh của các nhóm trong khoảng cũ
  const nb = await pg.evaluate(g0 => EVGRP.filter(g => g.cam === 'shopcam' && g.a >= g0.a0 && g.a <= g0.a1).reduce((s, g) => s + g.it.length, 0), G);
  ok(nb === G.n - 1, `thẻ gộp cập nhật ngay: còn ${nb} ảnh`);
  // xem đoạn ghi
  ok(await vis(pg, '#lbgo'), 'có nút "Xem đoạn này"');
  const at = await pg.evaluate(() => { window.__sk = []; const o = seekTo; window.seekTo = t => { __sk.push(t); return o(t); }; return evAt(LBL[LBI]); });
  await pg.click('#lbgo'); await sleep(2200);
  ok(await pg.evaluate(() => TAB === 'play' && PCAM === 'shopcam' && PDAY === todayStr()), '"Xem đoạn này": sang Xem lại đúng camera, đúng ngày');
  ok(await pg.evaluate(() => __sk[0]) === at, 'tua tới đúng lúc chụp ảnh');

  // ---- 7. Xem lại: dải có người + nút lần trước / kế tiếp ----
  const B = X.G.filter(g => g.cam === 'shopcam');   // cùng luật gộp 2 phút (lúc này đã bớt 1 ảnh: số dải có thể lệch 1)
  const nb2 = await pg.evaluate(() => pbands().length);
  ok(Math.abs(nb2 - B.length) <= 1 && nb2 > 10, `dải có người: ${nb2} dải (từ ${await pg.evaluate(() => PSPANS.length)} lần có người)`);
  ok(await vis(pg, '#pnav') && await vis(pg, '#pbprev') && await vis(pg, '#pbnext'), 'có nút lần có người trước / kế tiếp');
  await pg.evaluate(() => { V.pause(); window.__sk = []; window.seekTo = t => { __sk.push(t); CT = t; follow(); draw(); }; CT = dayStart; VSPAN = 864e5; VW0 = dayStart; draw(); });
  ok(new RegExp(`^${nb2} lần$`).test(await pg.$eval('#pbcnt b', e => e.textContent)), 'trước lần đầu: ghi tổng số lần: ' + await pg.$eval('#pbcnt b', e => e.textContent));
  await pg.click('#pbnext'); await sleep(150);
  const s1 = await pg.evaluate(() => [__sk[0], Math.max(pbands()[0].a - 2000, dayStart), $('#pbcnt b').textContent]);
  ok(s1[0] === s1[1] && s1[2] === `1/${nb2}`, 'kế tiếp: tới đầu dải 1 (lùi 2 giây), ghi 1/N');
  await pg.click('#pbnext'); await sleep(150);
  ok(await pg.evaluate(() => __sk[1] === pbands()[1].a - 2000 && $('#pbcnt b').textContent.startsWith('2/')), 'kế tiếp lần nữa: dải 2');
  await pg.click('#pbprev'); await sleep(150);
  ok(await pg.evaluate(() => __sk[2] === Math.max(pbands()[0].a - 2000, dayStart)), 'trước: về dải 1');
  // dải vẽ trên thanh: vạch vàng đậm ở đáy + nền vàng mờ
  const px = await pg.evaluate(() => { const B = pbands(), p = B[Math.floor(B.length / 2)], W = SC.clientWidth, x = Math.round((p.a - VW0) / VSPAN * W) + 1, d = devicePixelRatio || 1;
    const g = CV.getContext('2d'), q = y => [...g.getImageData(Math.round(x * d), Math.round(y * d), 1, 1).data];
    const nx = B.find((b, k) => k && (B[k].a - B[k - 1].b) / VSPAN * W > 12); const gx = nx ? Math.round((nx.a - VSPAN / W * 6 - VW0) / VSPAN * W) : -1;
    return { strip: q(TH - 1.5), gap: gx >= 0 ? [...g.getImageData(Math.round(gx * d), Math.round((TH - 1.5) * d), 1, 1).data] : null }; });
  ok(px.strip[0] > 200 && px.strip[1] > 120 && px.strip[2] < 80, 'vạch vàng ở đáy thanh tại dải: rgb ' + px.strip.slice(0, 3));
  ok(!px.gap || px.gap[0] < 120, 'giữa 2 dải không tô vàng: rgb ' + (px.gap || []).slice(0, 3));
  // bấm vào dải (thanh 24 giờ, dải hẹp): nhảy tới dải đó
  const tgt = await pg.evaluate(() => { const B = pbands(), W = SC.clientWidth, r = SC.getBoundingClientRect(); let k = -1, best = 0; B.forEach((p, i) => { if (!i) return; const m = Math.min(p.a - B[i - 1].b, B[i + 1] ? B[i + 1].a - p.b : 864e5); if (m > best) { best = m; k = i; } });   // dải cách xa 2 bên nhất
    const p = B[k]; return { k, a: p.a, b: p.b, x: r.left + ((p.a + p.b) / 2 - VW0) / VSPAN * W, y: r.top + TH - 2 }; });
  await pg.evaluate(() => { __sk = []; });
  await pg.mouse.click(tgt.x, tgt.y); await sleep(200);
  const sk = await pg.evaluate(() => __sk[0]);
  ok(tgt.k > 0 && sk >= tgt.a - 2000 && sk <= tgt.b, `bấm vào dải ${tgt.k + 1}: nhảy tới dải đó (${new Date(sk).toTimeString().slice(0, 8)})`);
  if (phone) {
    const th = await pg.$eval('.tlhead', e => ({ h: e.getBoundingClientRect().height, sw: e.scrollWidth, cw: e.clientWidth }));
    ok(th.h < 40 && th.sw <= th.cw + 1, 'iPhone: hàng giờ + nút lần có người + phóng to vẫn 1 hàng: ' + JSON.stringify(th));
    ok(!(await vis(pg, '#pbcnt em')), 'iPhone: ẩn chữ "Có người", giữ số');
  }
  await pg.$eval('#scrub', e => e.scrollIntoView({ block: 'center' })); await sleep(200);
  await shot(pg, tag + '-5-thanh-thoi-gian');

  // ---- 8. ảnh có người của PhoneNVR (camera chỉ xem, livedet) ----
  await pg.evaluate(() => { EVCAM = 'yoo1'; EVHR = 'all'; go('ev'); }); await sleep(1200);
  ok(!(await vis(pg, '#evkind')) && await pg.evaluate(() => evKind()) === 'ppl', 'camera PhoneNVR tự phát hiện: chỉ có loại "Có người"');
  ok(/Ảnh PhoneNVR chụp khi thấy người/.test(await pg.$eval('#evlist .snaph', e => e.textContent)) && await vis(pg, '#snapdel'), 'dòng giải thích ảnh PhoneNVR + nút xoá ảnh ngày này (quản trị)');
  ok(await pg.$$eval('#evlist .ek', es => es.length > 0 && es.every(e => /^Có người/.test(e.textContent) && !e.classList.contains('mot'))), 'nhãn "Có người" (màu vàng)');
  const lg = await pg.evaluate(() => EVGRP.findIndex(g => g.it.length > 1));
  if (lg >= 0) {
    await pg.click(`#evlist .evc[data-g="${lg}"]`); await sleep(300);
    ok(/^Cổng Yoosee · .* · Có người · 1\/\d+$/.test(await lbt()) && !(await vis(pg, '#lbmode')) && !(await vis(pg, '#lbgo')) && !(await vis(pg, '#lbnp')), 'thẻ gộp ảnh PhoneNVR: hộp xem ảnh "Có người", không có khung HD / xem đoạn (camera không ghi): ' + await lbt());
    await pg.keyboard.press('Escape'); await sleep(150);
  } else ok(false, 'có nhóm ảnh PhoneNVR');
  const sg = await pg.$('#evlist .evc[data-i]');
  if (sg) { await sg.click(); await sleep(300); ok(/· Có người · \d+\/\d+$/.test(await lbt()), 'ảnh PhoneNVR lẻ: hộp xem ảnh ghi "Có người"'); await pg.keyboard.press('Escape'); await sleep(150); }
  // trang không tràn ngang
  ok(await pg.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1) && await pg.$eval('main', m => m.scrollWidth <= m.clientWidth + 1), 'trang Sự kiện không tràn ngang');
  ok(!errs.length, 'không lỗi trang' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await ctx.close();
}

async function viewer(b) {
  console.log('--- người xem ---');
  await fetch(BASE + '_clear'); await fetch(BASE + '_manyev'); await fetch(BASE + '_role?viewer');
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, hasTouch: true });
  const pg = await ctx.newPage();
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'ev'; }); await pg.reload(); await sleep(2200);
  ok(await pg.evaluate(() => EVIT.every(e => ['shopcam', 'sidecam'].includes(e.cam)) && EVIT.length > 0), 'người xem: chỉ ảnh của camera được xem');
  ok((await pg.$$eval('#evcamsel option', os => os.map(o => o.value))).join() === ',shopcam,sidecam', 'người xem: 2 camera, không có "Chọn nhiều…" (chỉ 2 camera)');
  await pg.click('#evlist .evc.evg'); await sleep(400);
  ok(await open(pg, '#lbox') && !(await vis(pg, '#lbnp')), 'người xem: hộp xem ảnh của nhóm không có "Không phải người"');
  await fetch(BASE + '_role');
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'máy tính');
    await run(b, 390, 844, 'iPhone');
    await viewer(b);
  } finally { await b.close(); }
  await fetch(BASE + '_clear');
  process.exit(fails ? 1 : 0);
})();
