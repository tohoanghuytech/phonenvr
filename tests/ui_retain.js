// Drive giữ lâu hơn (Sửa camera: "Giữ đầy đủ trên Drive N ngày, sau đó chỉ giữ đoạn có người"; Cài đặt › Ghi hình › Drive: ước lượng,
// đã dọn thưa; Xem lại ngày đã thưa có khoảng trống) + báo camera dừng ghi (dải cảnh báo, Cài đặt › Thông báo).
// Server giả (mock/server.py). node tests/ui_retain.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const lastBody = async k => ((await log()).filter(x => x.startsWith('BODY ' + k + ' ')).pop() || '').slice(k.length + 6);
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null);
const txt = (pg, s) => pg.$eval(s, e => e.textContent);

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: W <= 720 });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  pg.on('dialog', d => d.accept());
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'live'; }); await pg.reload(); await sleep(1500);

  // ---- chưa bật Drive cho camera nào: ô ẩn, gửi mặc định ----
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('cams', false)); await sleep(300);
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  ok(!(await vis(pg, '#f_drvfull')) && !(await vis(pg, '#f_drvpad')), 'camera chưa bật Drive: ẩn ô giữ đầy đủ');
  await pg.fill('#f_drv', '30'); await sleep(100);
  ok(await vis(pg, '#f_drvfull') && !(await vis(pg, '#f_drvpad')), 'bật Drive: hiện "Giữ đầy đủ", chưa hiện ô giữ đoạn liền kề (0 = đầy đủ)');
  ok(/sau đó chỉ giữ đoạn có người/.test(await pg.$eval('#f_drvfr', e => e.textContent)), 'chú thích: ' + (await pg.$eval('#f_drvfr', e => e.textContent)));
  await pg.click('#cform button[type=submit]'); await sleep(600);
  let cb = JSON.parse(await lastBody('/api/cameras') || '{}');
  ok(cb.drive_days === 30 && cb.drive_full_days === 0 && cb.drive_pad === true, 'mặc định gửi drive_full_days 0 (giữ đầy đủ như cũ), drive_pad true: ' + JSON.stringify({ d: cb.drive_days, f: cb.drive_full_days, p: cb.drive_pad }));

  // ---- đã kết nối Drive, Tiệm bật dọn thưa ----
  await fetch(BASE + '_retain');
  await pg.evaluate(() => refresh()); await sleep(500);
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  ok((await pg.$eval('#f_drv', e => e.value)) === '30' && (await pg.$eval('#f_drvfull', e => e.value)) === '3' && await pg.$eval('#f_drvpad', e => e.checked), 'mở lại: điền sẵn 30 / 3 / giữ liền kề');
  ok(await vis(pg, '#f_drvpad'), 'giữ đầy đủ 3 < 30 ngày: hiện ô giữ đoạn liền trước/sau');
  let hint = await txt(pg, '#f_drvhint');
  ok(await vis(pg, '#f_drvhint') && /15,0 GB/.test(hint) && /48%/.test(hint) && /239 GB/.test(hint) && /450 GB/.test(hint), 'ước lượng cho camera: ' + hint);
  await pg.fill('#f_drvfull', '30'); await sleep(100);
  ok(!(await vis(pg, '#f_drvpad')) && /như cũ/.test(await txt(pg, '#f_drvhint')), 'giữ đầy đủ >= số ngày: báo giữ đầy đủ như cũ');
  await pg.fill('#f_drvfull', '5'); await pg.$eval('#f_drvpad', e => e.click());
  ok(await pg.$eval('#dlg', d => d.scrollWidth <= d.clientWidth + 1), 'hộp sửa camera không tràn ngang');
  if (W <= 720) { await pg.$eval('#f_drvfull', e => e.scrollIntoView({ block: 'center' })); await pg.screenshot({ path: `${process.argv[2] || '/tmp'}/${tag}-retain-edit.png` }).catch(() => {}); }
  await pg.click('#cform button[type=submit]'); await sleep(600);
  cb = JSON.parse(await lastBody('/api/cameras') || '{}');
  ok(cb.drive_days === 30 && cb.drive_full_days === 5 && cb.drive_pad === false, 'lưu: ' + JSON.stringify({ d: cb.drive_days, f: cb.drive_full_days, p: cb.drive_pad }));
  // camera chưa bật: gợi ý 3 ngày
  await pg.evaluate(() => editCam('sidecam')); await sleep(300);
  hint = await txt(pg, '#f_drvhint');
  ok(/Nếu giữ đầy đủ 3 ngày/.test(hint) && /27,9 GB/.test(hint) && /30,0 GB/.test(hint), 'camera chưa bật: gợi ý nếu giữ đầy đủ 3 ngày: ' + hint);
  await pg.evaluate(() => $('#dlg').close());

  // ---- Cài đặt › Ghi hình › Drive: đã dọn thưa + ước lượng ----
  await pg.evaluate(() => { go('set'); spShow('rec', false); }); await sleep(500);
  ok(await vis(pg, '#drv_thin'), 'thẻ Drive có phần giữ lâu hơn');
  const dt = await txt(pg, '#drv_thin');
  ok(/Đã dọn thưa/.test(dt) && /312 đoạn/.test(dt) && /41,2 GB/.test(dt), 'đã dọn thưa: số đoạn, dung lượng bớt: ' + dt.slice(0, 80));
  ok(/Tiệm/.test(dt) && /đầy đủ 3\/30 ngày/.test(dt) && /239 GB thay vì 450 GB/.test(dt), 'camera đã bật: ước lượng 30 ngày');
  ok(/Tenda/.test(dt) && /chưa bật/.test(dt) && /27,9 GB thay vì 30,0 GB/.test(dt), 'camera chưa bật: ước lượng nếu bật');
  ok(await pg.$eval('#drv', d => d.scrollWidth <= d.clientWidth + 1), 'thẻ Drive không tràn ngang');
  if (W <= 720) { await pg.$eval('#drv_thin', e => e.scrollIntoView({ block: 'center' })); await pg.screenshot({ path: `${process.argv[2] || '/tmp'}/${tag}-retain-drive.png` }).catch(() => {}); }

  // ---- Xem lại ngày đã thưa trên Drive: 2 đoạn cách xa, dòng thời gian có khoảng trống ----
  await pg.evaluate(() => go('play')); await sleep(1500);
  const Y5 = await pg.evaluate(() => { const d = new Date(); d.setDate(d.getDate() - 5); return dstr(d); });
  await pg.evaluate(y => { const c = document.querySelector(`#days .chip[data-d="${y}"]`); if (c) c.click(); else { PDAY = y; loadSegs().then(() => { draw(); renderHours(); }); } }, Y5); await sleep(1500);
  ok(await pg.evaluate(y => PDAY === y && SEGS.length === 2 && SEGS.every(s => s.src === 'drive') && SEGS[1].t0 - SEGS[0].t1 > 3600e3, Y5), 'ngày đã thưa: 2 đoạn trên Drive, giữa là khoảng trống');
  ok(await pg.evaluate(() => EVENTS.length === 2), 'sự kiện có người của ngày đã thưa vẫn hiện');
  await pg.evaluate(() => playSeg(1, 5)); await sleep(1500);
  ok(await pg.evaluate(() => V.dataset.src.includes('14-15-00-000002')), 'phát được đoạn sau khoảng trống');

  // ---- báo camera dừng ghi ----
  await pg.evaluate(() => go('live')); await sleep(300);
  ok(!(await vis(pg, '#downlive')), 'bình thường: không có dải cảnh báo');
  await fetch(BASE + '_stall?shopcam');
  await pg.evaluate(() => refresh()); await sleep(500);
  const dl = await txt(pg, '#downlive');
  ok(await vis(pg, '#downlive') && /Dừng ghi hình/.test(dl) && /Tiệm/.test(dl) && /18\/12 08:10/.test(dl) && !/Mất kết nối/.test(dl), 'dải cảnh báo dừng ghi: ' + dl);
  await fetch(BASE + '_down?sidecam');
  await pg.evaluate(() => refresh()); await sleep(500);
  const dl2 = await txt(pg, '#downlive');
  ok(/Mất kết nối/.test(dl2) && /Tenda/.test(dl2) && /Dừng ghi hình/.test(dl2), 'cùng lúc mất kết nối + dừng ghi: hiện cả hai');
  await pg.evaluate(() => go('sys')); await sleep(400);
  ok(await vis(pg, '#downsys') && /Dừng ghi hình/.test(await txt(pg, '#downsys')), 'trang Hệ thống cũng hiện');

  // ---- Cài đặt › Thông báo: báo dừng ghi ----
  await pg.evaluate(() => { go('set'); spShow('alert', false); }); await sleep(600);
  ok(await vis(pg, '#al_rec'), 'có công tắc báo camera dừng ghi');
  ok(!(await pg.$eval('#al_rec', e => e.checked)), 'mặc định tắt');
  ok(/20 phút/.test(await pg.$eval('#al_rec', e => e.closest('label').textContent)), 'chú thích nói rõ 20 phút');
  await pg.$eval('#al_rec', e => e.click());
  await pg.click('#al_save'); await sleep(500);
  const ab = JSON.parse(await lastBody('/api/alerts') || '{}');
  ok(ab.rec_on === true, 'Lưu gửi rec_on: true');
  await pg.evaluate(() => go('set')); await sleep(300);
  ok(/dừng ghi/.test(await txt(pg, '#sm_alert')), 'tóm tắt có "dừng ghi": ' + await txt(pg, '#sm_alert'));
  ok(errs.length === 0, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();

  // ---- người xem: không thấy dải dừng ghi ----
  await fetch(BASE + '_role?viewer');
  const ctx2 = await b.newContext({ viewport: { width: W, height: H } });
  const pg2 = await ctx2.newPage();
  await pg2.goto(BASE); await pg2.evaluate(() => { localStorage.clear(); localStorage.tab = 'live'; }); await pg2.reload(); await sleep(1500);
  ok(!/Dừng ghi/.test(await pg2.$eval('#downlive', e => e.textContent)), 'người xem: không hiện dừng ghi');
  await ctx2.close();
  await fetch(BASE + '_role');
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'máy tính');
    await run(b, 390, 844, 'điện thoại');
  } finally { await b.close(); }
  console.log(fails ? `CÓ ${fails} TEST LỖI` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
