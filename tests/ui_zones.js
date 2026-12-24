// Vùng nhận diện người: nút trong Sửa camera, màn vẽ vùng trên ảnh camera (chuột + cảm ứng), lưu, vẽ mờ trên ảnh sự kiện.
// Chạy trên server giả (mock/server.py). node tests/ui_zones.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const lastBody = async k => ((await log()).filter(x => x.startsWith('BODY ' + k + ' ')).pop() || '').slice(k.length + 6);
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null);
const txt = (pg, s) => pg.$eval(s, e => e.textContent);
const Z = pg => pg.evaluate(() => ({ p: ZP, cur: ZCUR, sel: ZSEL, dirty: ZDIRTY }));

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const touch = W <= 720;
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: touch, isMobile: touch });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  let dialogs = 0;
  pg.on('dialog', d => { dialogs++; d.accept(); });
  await pg.goto(BASE); await pg.evaluate(() => localStorage.clear()); await pg.reload(); await sleep(2000);
  const cdp = touch ? await ctx.newCDPSession(pg) : null;
  // chạm/bấm tại vị trí (tỉ lệ 0–1) trên ảnh; kéo từ điểm này sang điểm khác
  const box = async () => pg.$eval('#zimg', e => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
  const at = async (fx, fy) => { const r = await box(); return [r.x + fx * r.w, r.y + fy * r.h]; };
  const tap = async (fx, fy) => {
    const [x, y] = await at(fx, fy);
    if (touch) await pg.touchscreen.tap(x, y); else await pg.mouse.click(x, y);
    await sleep(80);
  };
  const drag = async (f0, f1) => {
    const [x0, y0] = await at(...f0), [x1, y1] = await at(...f1);
    if (touch) {
      const tp = (x, y) => [{ x, y, id: 1, radiusX: 4, radiusY: 4, force: 1 }];
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: tp(x0, y0) });
      for (let i = 1; i <= 6; i++) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: tp(x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6) });
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    } else {
      await pg.mouse.move(x0, y0); await pg.mouse.down();
      for (let i = 1; i <= 6; i++) await pg.mouse.move(x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6);
      await pg.mouse.up();
    }
    await sleep(100);
  };
  const near = (a, b, e = 0.02) => Math.abs(a[0] - b[0]) < e && Math.abs(a[1] - b[1]) < e;

  // ---- nút trong trang sửa camera ----
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  ok(await vis(pg, '#f_zone') && /Cả khung/.test(await txt(pg, '#f_zonesum')), 'Sửa camera: có nút Vùng nhận diện, đang "Cả khung"');
  ok(/chân người nằm trong vùng/.test(await txt(pg, '#f_zonebox')), 'có chú thích chân người trong vùng');
  await pg.evaluate(() => { $('#dlg').close(); editCam('solo'); }); await sleep(300);
  ok(!(await vis(pg, '#f_zone')), 'camera Chỉ xem (không ghi): ẩn nút vùng');
  await pg.evaluate(() => { $('#dlg').close(); editCam(null); }); await sleep(300);
  await pg.click('#pk_ip'); await sleep(200);
  ok(!(await vis(pg, '#f_zone')), 'thêm camera mới (chưa lưu): ẩn nút vùng');
  await pg.evaluate(() => { $('#dlg').close(); editCam('shopcam'); }); await sleep(300);

  // ---- mở màn vẽ ----
  await pg.click('#f_zone'); await sleep(600);
  ok(await pg.$eval('#zdlg', e => e.open), 'mở màn vẽ vùng');
  ok((await log()).some(x => /^GET \/api\/cameras\/shopcam\/zoneimg\.jpg\?t=\d+/.test(x)), 'lấy ảnh mới nhất của camera (không dùng bộ nhớ đệm)');
  ok(await pg.$eval('#zimg', e => e.naturalWidth) === 64 && (await txt(pg, '#zmsg')) === '', 'ảnh đã hiện, không còn chữ "Đang lấy"');
  ok(/Cả khung hình/.test(await txt(pg, '#zst')) && /Chỉ báo người khi chân người nằm trong vùng/.test(await txt(pg, '#zdlg')), 'trạng thái Cả khung + chú thích');
  const r0 = await box();
  ok(r0.w > 100 && r0.x >= 0 && r0.x + r0.w <= W + 1 && r0.y + r0.h <= H, `ảnh vừa màn hình (${Math.round(r0.w)}x${Math.round(r0.h)})`);
  if (touch) {
    const dw = await pg.$eval('#zdlg', e => e.getBoundingClientRect().width);
    ok(dw >= W - 1 && r0.w >= W - 40, `điện thoại: màn vẽ rộng hết màn hình (${dw}), ảnh gần hết bề ngang (${Math.round(r0.w)})`);
  } else ok(r0.w >= 600, `máy tính: ảnh đủ to để vẽ (${Math.round(r0.w)} px)`);
  ok(await pg.$eval('#zstage', e => getComputedStyle(e).touchAction) === 'none', 'vùng vẽ chặn cuộn/phóng to của trình duyệt (touch-action:none)');
  ok(await pg.$eval('#z_close', e => e.disabled) && await pg.$eval('#z_undo', e => e.disabled) && await pg.$eval('#z_del', e => e.disabled), 'chưa có điểm: Đóng vùng / Bỏ điểm cuối / Xoá vùng mờ');

  // ---- vẽ vùng 1: 4 điểm, khép bằng chạm điểm đầu ----
  await tap(0.1, 0.5); await tap(0.6, 0.5); await tap(0.6, 0.95);
  let z = await Z(pg);
  ok(z.cur.length === 3 && near(z.cur[0], [0.1, 0.5]) && near(z.cur[2], [0.6, 0.95]), 'chạm 3 lần: 3 điểm đúng chỗ (toạ độ 0–1)');
  ok(/3 điểm/.test(await txt(pg, '#zst')) && !(await pg.$eval('#z_close', e => e.disabled)), 'đủ 3 điểm: bật Đóng vùng');
  ok(await pg.$$eval('#zsvg rect[mask]', e => e.length) === 0 && await pg.$$eval('#zsvg polyline', e => e.length) === 1, 'đang vẽ: chưa làm tối, có đường nét đứt');
  await tap(0.1, 0.95);
  await pg.click('#z_undo'); await sleep(80);
  ok((await Z(pg)).cur.length === 3, 'Bỏ điểm cuối: còn 3 điểm');
  await tap(0.1, 0.95);
  await tap(0.1, 0.5);                                    // chạm lại điểm đầu: khép vùng
  z = await Z(pg);
  ok(z.p.length === 1 && z.p[0].length === 4 && z.cur.length === 0 && z.sel === 0, 'chạm điểm đầu: khép thành vùng 4 điểm (đang chọn)');
  ok(await pg.$$eval('#zsvg rect[mask]', e => e.length) === 1 && await pg.$$eval('#zmask polygon', e => e.length) === 1, 'phần ngoài vùng tối đi (mặt nạ)');
  ok(/1 vùng/.test(await txt(pg, '#zst')), 'trạng thái: 1 vùng');

  // ---- kéo điểm để chỉnh ----
  await drag([0.6, 0.5], [0.8, 0.4]);
  z = await Z(pg);
  ok(near(z.p[0][1], [0.8, 0.4], 0.03) && z.p[0].length === 4, `kéo điểm: điểm 2 sang (0,8; 0,4) (${z.p[0][1].map(v => v.toFixed(2))})`);

  // ---- vùng 2 bằng nút Đóng vùng, chọn + xoá ----
  await pg.click('#z_new'); await sleep(80);
  await tap(0.7, 0.05); await tap(0.95, 0.05); await tap(0.95, 0.3);
  await pg.click('#z_close'); await sleep(80);
  z = await Z(pg);
  ok(z.p.length === 2 && z.sel === 1, 'vùng 2: khép bằng nút Đóng vùng');
  ok(await pg.$$eval('#zmask polygon', e => e.length) === 2, 'mặt nạ có cả 2 vùng');
  await tap(0.3, 0.7);                                    // chạm trong vùng 1: chọn
  ok((await Z(pg)).sel === 0 && /đang chọn vùng 1/.test(await txt(pg, '#zst')), 'chạm trong vùng 1: chọn vùng 1');
  await tap(0.3, 0.7);
  ok((await Z(pg)).cur.length === 1, 'chạm tiếp trong vùng đang chọn: bắt đầu vẽ vùng mới');
  await pg.click('#z_del'); await sleep(80);
  ok((await Z(pg)).cur.length === 0 && (await Z(pg)).p.length === 2, 'Xoá vùng khi đang vẽ: bỏ vùng đang vẽ, giữ 2 vùng');
  await tap(0.85, 0.12); await pg.click('#z_del'); await sleep(80);
  z = await Z(pg);
  ok(z.p.length === 1 && z.p[0].length === 4, 'chọn vùng 2 rồi Xoá vùng: còn 1 vùng');

  // ---- lưu ----
  await tap(0.3, 0.1); await tap(0.4, 0.1);
  await pg.click('#z_save'); await sleep(300);
  ok(/chưa đủ 3 điểm/.test(await txt(pg, '#zst')) && !(await lastBody('/api/cameras/shopcam/zones')), 'Lưu khi vùng đang vẽ < 3 điểm: báo, không gửi');
  await pg.click('#z_del'); await sleep(80);
  await pg.click('#z_save'); await sleep(600);
  const sent = JSON.parse(await lastBody('/api/cameras/shopcam/zones') || '{}');
  ok(Array.isArray(sent.zones) && sent.zones.length === 1 && sent.zones[0].length === 4 && sent.zones[0].flat().every(v => v >= 0 && v <= 1 && String(v).length <= 6),
    'gửi 1 vùng 4 điểm, toạ độ 0–1 làm tròn 4 chữ số');
  ok(!(await pg.$eval('#zdlg', e => e.open)) && /1 vùng/.test(await txt(pg, '#f_zonesum')), 'lưu xong: đóng màn vẽ, Sửa camera ghi "1 vùng"');
  ok(!(await log()).some(x => x === 'POST /api/cameras'), 'lưu vùng không gửi lại cả camera');
  ok(await pg.$eval('#dlg', e => e.open), 'vẫn ở trang Sửa camera');

  // ---- mở lại: thấy vùng đã lưu; đóng khi chưa đổi: không hỏi; đổi rồi đóng: hỏi ----
  await pg.click('#f_zone'); await sleep(500);
  z = await Z(pg);
  ok(z.p.length === 1 && near(z.p[0][1], [0.8, 0.4], 0.03), 'mở lại: hiện vùng đã lưu');
  const d0 = dialogs;
  await pg.click('#z_x'); await sleep(100);
  ok(dialogs === d0 && !(await pg.$eval('#zdlg', e => e.open)), 'chưa đổi gì: Đóng không hỏi');
  await pg.click('#f_zone'); await sleep(500);
  await tap(0.3, 0.2);
  await pg.click('#z_x'); await sleep(100);
  ok(dialogs === d0 + 1 && !(await pg.$eval('#zdlg', e => e.open)), 'có thay đổi chưa lưu: hỏi trước khi đóng');

  // ---- xoá hết = cả khung ----
  await pg.click('#f_zone'); await sleep(500);
  await tap(0.3, 0.7); await pg.click('#z_del'); await sleep(80);
  ok(/Cả khung hình/.test(await txt(pg, '#zst')) && await pg.$$eval('#zsvg rect[mask]', e => e.length) === 0, 'xoá vùng cuối: về cả khung, hết tối');
  await pg.click('#z_save'); await sleep(500);
  ok(JSON.parse(await lastBody('/api/cameras/shopcam/zones')).zones.length === 0 && /Cả khung/.test(await txt(pg, '#f_zonesum')), 'lưu không vùng: gửi [], hiện "Cả khung"');

  // ---- camera nhiều góc: vạch ranh giới các góc ----
  await pg.evaluate(() => { $('#dlg').close(); editCam('tri'); }); await sleep(300);
  await pg.click('#f_zone'); await sleep(500);
  ok(await pg.$$eval('#zsvg line', e => e.length) === 2, 'camera 3 góc: 2 vạch ranh giới các góc');
  await pg.click('#z_x'); await sleep(100);

  // ---- camera không trả ảnh: vẫn vẽ được trên khung 16:9 ----
  await fetch(BASE + '_zonebad');
  await pg.evaluate(() => { $('#dlg').close(); editCam('nha4'); }); await sleep(300);
  await pg.click('#f_zone'); await sleep(700);
  ok(/Không lấy được ảnh camera/.test(await txt(pg, '#zmsg')), 'không lấy được ảnh: báo');
  const rb = await box();
  ok(rb.w > 100 && Math.abs(rb.w / rb.h - 16 / 9) < 0.05, 'dùng khung 16:9 thay ảnh');
  await tap(0.2, 0.2); await tap(0.5, 0.2); await tap(0.5, 0.6); await pg.click('#z_save'); await sleep(500);
  ok(JSON.parse(await lastBody('/api/cameras/nha4/zones')).zones[0].length === 3, 'vẫn vẽ + lưu được (Lưu tự khép vùng đang vẽ đủ 3 điểm)');

  // ---- ảnh sự kiện: vẽ mờ vùng ----
  const lb = await pg.evaluate(() => new Promise(res => { const c = ST.cams.find(x => x.id === 'nha4');
    $('#lbimg').src = '/thumb/nha4/2026-01-01/10-00-00-0-s20.jpg'; lbZone({ cam: 'nha4', img: '' });
    setTimeout(() => res({ hid: $('#lbzone').classList.contains('hidden'), n: $$('#lbzone polygon').length, vb: $('#lbzone').getAttribute('viewBox'), z: c.zones.length }), 500); }));
  ok(!lb.hid && lb.n === 1 && lb.z === 1 && /^0 0 \d+ \d+$/.test(lb.vb || ''), `ảnh sự kiện: vẽ mờ vùng theo cỡ ảnh (${lb.vb})`);
  const lb2 = await pg.evaluate(() => { lbZone({ cam: 'shopcam', img: '' }); return $('#lbzone').classList.contains('hidden'); });
  ok(lb2, 'camera không có vùng: không vẽ gì');

  ok(!errs.length, 'không lỗi JS ' + errs.join(' | '));
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  await run(b, 1280, 860, 'máy tính (chuột)');
  await run(b, 390, 844, 'iPhone (cảm ứng)');
  await b.close();
  console.log(fails ? `${fails} lỗi` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
