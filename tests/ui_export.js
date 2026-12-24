// Tải một đoạn video (trang Xem lại): nút Tải đoạn, hộp chọn giờ, nút nhanh 1/5 phút, ước lượng dung lượng, kiểm lỗi,
// "đang chuẩn bị…", máy tính tự tải, điện thoại Lưu vào Ảnh / Chia sẻ, người xem không có nút.
// Chạy trên server giả (mock/server.py). MOCK_PORT=8784 node tests/ui_export.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null);
const txt = (pg, s) => pg.$eval(s, e => e.textContent);
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1';

async function setTimes(pg, a, b) {
  await pg.$eval('#x_a', (e, v) => { e.value = v; e.dispatchEvent(new Event('input')); }, a);
  await pg.$eval('#x_b', (e, v) => { e.value = v; e.dispatchEvent(new Event('input')); }, b);
}

async function run(b, W, H, tag, mobile) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  await fetch(BASE + '_exp?size=90000000');      // mỗi đoạn 15 phút 90 MB
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: mobile, acceptDownloads: true,
    ...(mobile ? { userAgent: IPHONE } : {}) });
  const pg = await ctx.newPage();
  if (mobile) await pg.addInitScript(() => {     // Safari iPhone có bảng Chia sẻ; Chromium thử thì giả
    navigator.canShare = () => true;
    navigator.share = async d => { window.SHARED = d.files.map(f => f.name + ':' + f.size + ':' + f.type).join(','); };
  });
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|429|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  await pg.goto(BASE); await pg.evaluate(() => localStorage.clear()); await pg.reload(); await sleep(1800);
  await pg.evaluate(() => go('play')); await sleep(1200);
  const Y2 = await pg.evaluate(() => { const d = new Date(); d.setDate(d.getDate() - 2); return dstr(d); });
  await pg.evaluate(d => { resetPlayer(); return setDay(d); }, Y2); await sleep(500);
  await pg.evaluate(() => { CT = dayStart + (8 * 3600 + 5 * 60) * 1000; draw(); });

  ok(await vis(pg, '#pexp'), 'có nút Tải đoạn video ở thanh điều khiển');
  if (mobile) {
    ok(await pg.$eval('.pctl', e => e.scrollWidth <= e.clientWidth + 1), 'điện thoại: thanh điều khiển không tràn');
    ok(!(await vis(pg, '#dl')), 'điện thoại: ẩn nút tải nguyên file 15 phút (đã có Tải đoạn)');
  }
  await pg.click('#pexp'); await sleep(300);
  ok(await pg.$eval('#xdlg', e => e.open), 'bấm: mở hộp Tải đoạn video');
  ok(/Tiệm · ngày/.test(await txt(pg, '#x_cam')), 'ghi tên camera + ngày: ' + await txt(pg, '#x_cam'));
  ok(await pg.$eval('#x_a', e => e.value) === '08:04:00' && await pg.$eval('#x_b', e => e.value) === '08:06:00', 'mặc định ±1 phút quanh vị trí đang xem (08:05:00)');
  let p = await txt(pg, '#x_p');
  ok(/Dài 2 phút/.test(p) && /khoảng 12 MB/.test(p), 'ước lượng: 2 phút ≈ 12 MB (90 MB/15 phút): ' + p);
  ok(!(await pg.$eval('#x_go', e => e.disabled)), 'nút Tải về bật');
  ok(/lệch vài giây/.test(await txt(pg, '#xdlg')), 'nói rõ đầu/cuối có thể lệch vài giây');

  await pg.click('#x_q [data-d="300"]'); await sleep(100);
  ok(await pg.$eval('#x_a', e => e.value) === '08:02:30' && await pg.$eval('#x_b', e => e.value) === '08:07:30', 'nút 5 phút: 08:02:30–08:07:30 (giữ điểm giữa)');
  ok(await pg.$eval('#x_q [data-d="300"]', e => e.classList.contains('on')) && /khoảng 30 MB/.test(await txt(pg, '#x_p')), 'nút 5 phút sáng, ~30 MB');
  await pg.click('#x_q [data-d="60"]'); await sleep(100);
  ok(await pg.$eval('#x_a', e => e.value) === '08:04:30' && await pg.$eval('#x_b', e => e.value) === '08:05:30', 'nút 1 phút: 08:04:30–08:05:30');

  await setTimes(pg, '08:10:00', '08:09:00');
  ok(/phải sau giờ bắt đầu/.test(await txt(pg, '#x_p')) && await pg.$eval('#x_go', e => e.disabled), 'kết thúc trước bắt đầu: báo lỗi, tắt nút');
  await setTimes(pg, '08:00:00', '08:31:00');
  ok(/tối đa 30 phút/.test(await txt(pg, '#x_p')) && await pg.$eval('#x_go', e => e.disabled), 'dài hơn 30 phút: báo lỗi, tắt nút');
  await setTimes(pg, '08:40:00', '08:45:00');
  ok(/Không có bản ghi/.test(await txt(pg, '#x_p')) && await pg.$eval('#x_go', e => e.disabled), 'khoảng không có bản ghi: báo, tắt nút');
  await setTimes(pg, '08:28:00', '08:33:00');
  ok(/chỉ có 2 phút/.test(await txt(pg, '#x_p')) && !(await pg.$eval('#x_go', e => e.disabled)), 'một phần không ghi: cảnh báo độ dài thật, vẫn tải được');

  // lỗi từ PhoneNVR
  await setTimes(pg, '08:04:00', '08:06:00');
  await fetch(BASE + '_exp?err=429');
  await pg.click('#x_go'); await sleep(700);
  ok(/thử lại sau/.test(await txt(pg, '#x_p')) && !(await pg.$eval('#x_go', e => e.disabled)) && !(await vis(pg, '#x_done')), 'PhoneNVR báo bận: hiện lỗi tiếng Việt, cho bấm lại');
  await fetch(BASE + '_exp?err=0&delay=1.2');

  // tải thật (giả)
  const dl = mobile ? null : pg.waitForEvent('download', { timeout: 6000 }).catch(() => null);
  await pg.click('#x_go'); await sleep(300);
  ok(await vis(pg, '#x_st') && /Đang chuẩn bị/.test(await txt(pg, '#x_stt')) && await pg.$eval('#x_go', e => e.disabled), 'đang làm: "Đang chuẩn bị…", khoá nút');
  await sleep(2000);
  const q = (await log()).filter(x => x.startsWith('GET /api/export?') && x.includes('prep=1')).pop() || '';
  ok(q === `GET /api/export?cam=shopcam&day=${Y2}&start=${8 * 3600 + 240}&end=${8 * 3600 + 360}&prep=1`, 'gọi API đúng camera/ngày/giây: ' + q);
  ok(!(await vis(pg, '#x_st')) && await vis(pg, '#x_done') && /id=abc123/.test(await pg.$eval('#x_link', e => e.href)), 'xong: hiện link Tải file về máy');
  ok(await pg.$eval('#x_link', e => e.getAttribute('download')) === `Tiem_${Y2}_08-04-00.mp4`, 'link có tên file');
  if (!mobile) {
    const d = await dl;
    ok(d && /\.mp4$/.test(d.suggestedFilename()), 'máy tính: tự tải file (' + (d && d.suggestedFilename()) + ')');
    ok(!(await vis(pg, '#x_share')), 'máy tính: không có nút Chia sẻ');
  } else {
    ok(await vis(pg, '#x_share'), 'điện thoại: có nút Lưu vào Ảnh / Chia sẻ');
    ok((await log()).includes('GET /api/export?cam=shopcam&id=abc123'), 'điện thoại: đã tải file về trang trước khi chia sẻ');
    await pg.click('#x_share'); await sleep(300);
    ok(await pg.evaluate(() => window.SHARED) === `Tiem_${Y2}_08-04-00.mp4:2012:video/mp4`, 'bấm: mở bảng Chia sẻ với file mp4: ' + await pg.evaluate(() => window.SHARED));
  }
  // đổi giờ: bỏ kết quả cũ
  await setTimes(pg, '08:04:00', '08:07:00');
  ok(!(await vis(pg, '#x_done')), 'đổi giờ: ẩn link của lần trước');
  await pg.click('#x_x'); await sleep(200);
  ok(!(await pg.$eval('#xdlg', e => e.open)), 'Đóng');

  // người xem không tải file: không có nút
  await fetch(BASE + '_role?viewer');
  await pg.reload(); await sleep(1800);
  await pg.evaluate(() => go('play')); await sleep(1200);
  ok(!(await vis(pg, '#pexp')), 'người xem: không có nút Tải đoạn');
  ok(errs.length === 0, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'máy tính', false);
    await run(b, 390, 844, 'iPhone', true);
  } finally { await b.close(); }
  console.log(fails ? `\n${fails} FAIL` : '\nTẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
