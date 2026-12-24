// Cài đặt > Sao lưu cấu hình (22/12): mật khẩu sao lưu (không bao giờ hiện lại), nhắc ghi lại, Sao lưu ngay, trạng thái/lỗi,
// chưa kết nối Drive, người xem không thấy. Server giả (mock/server.py, khối "Sao lưu cấu hình giả"). node tests/ui_backup.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const bodies = async k => (await log()).filter(x => x.startsWith('BODY ' + k + ' ')).map(x => JSON.parse(x.slice(k.length + 6)));
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null).catch(() => false);
const txt = (pg, s) => pg.$eval(s, e => e.textContent);
const KEY = 'Mat-khau-gia-2026!';

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: W <= 720 });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|400|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  const dialogs = [];
  pg.on('dialog', d => { dialogs.push(d.message()); d.accept(); });
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'live'; }); await pg.reload(); await sleep(1500);
  const toastTxt = () => pg.$eval('#toast', e => e.textContent);

  // ---- danh sách mục: có "Sao lưu cấu hình", tóm tắt nhắc chưa đặt mật khẩu ----
  await pg.evaluate(() => { go('set'); spShow('', false); }); await sleep(700);
  ok(await pg.$('#smenu [data-sp="bk"]') !== null && /Sao lưu cấu hình/.test(await txt(pg, '#smenu [data-sp="bk"]')), 'menu Cài đặt có mục Sao lưu cấu hình');
  ok(/Chưa đặt mật khẩu/.test(await txt(pg, '#sm_bk')) && await pg.$eval('#sm_bk', e => e.classList.contains('warn')), 'tóm tắt: chưa đặt mật khẩu (màu cảnh báo): ' + await txt(pg, '#sm_bk'));

  // ---- mở mục ----
  await pg.evaluate(() => spShow('bk', false)); await sleep(600);
  ok(await vis(pg, '#bk_need') && /chưa sao lưu/.test(await txt(pg, '#bk_need')), 'nhắc: chưa đặt mật khẩu thì chưa sao lưu');
  ok(/Ghi lại mật khẩu này ở nơi khác: PhoneNVR hỏng thì cần nó để khôi phục/.test(await pg.$eval('[data-sp="bk"].spane', e => e.textContent)), 'nói rõ phải ghi lại mật khẩu ở nơi khác');
  ok(await pg.$eval('#bk_now', e => e.disabled), 'chưa có mật khẩu: nút Sao lưu ngay bị khoá');
  ok(await pg.$eval('#bk_on', e => e.checked) && (await pg.$eval('#bk_at', e => e.value)) === '03:00', 'mặc định: bật, 03:00');
  ok(/PhoneNVR\/_config/.test(await txt(pg, '#bk_dir')) && (await txt(pg, '#bk_keep')) === '14', 'ghi rõ thư mục Drive và số bản giữ');
  ok(await pg.$eval('#bk_key', e => e.type === 'password') && await pg.$eval('#bk_key2', e => e.type === 'password'), 'ô mật khẩu dạng password');

  // ---- mật khẩu sai ----
  await pg.fill('#bk_key', KEY); await pg.fill('#bk_key2', KEY + 'x');
  await pg.click('#bk_save'); await sleep(300);
  ok(/không giống/.test(await toastTxt()) && (await bodies('/api/backup')).length === 0, 'hai ô khác nhau: báo, không gửi');
  await pg.fill('#bk_key', 'ngan'); await pg.fill('#bk_key2', 'ngan');
  await pg.click('#bk_save'); await sleep(300);
  ok(/ít nhất 10/.test(await toastTxt()) && (await bodies('/api/backup')).length === 0, 'mật khẩu ngắn: báo, không gửi');

  // ---- đặt mật khẩu ----
  await pg.fill('#bk_key', KEY); await pg.fill('#bk_key2', KEY);
  await pg.click('#bk_save'); await sleep(600);
  const sb = (await bodies('/api/backup')).pop() || {};
  ok(sb.key === KEY && sb.on === true && sb.at === '03:00', 'Lưu gửi mật khẩu + bật + giờ');
  ok(/ghi lại/.test(await toastTxt()), 'đặt xong nhắc ghi lại: ' + await toastTxt());
  ok((await pg.$eval('#bk_key', e => e.value)) === '' && (await pg.$eval('#bk_key2', e => e.value)) === '', 'xoá ô mật khẩu sau khi lưu');
  ok(!(await pg.content()).includes(KEY), 'mật khẩu không còn trong trang');
  ok(!(await vis(pg, '#bk_need')) && /Đổi mật khẩu/.test(await txt(pg, '#bk_kl')) && await vis(pg, '#bk_keyold'), 'đã đặt: hết nhắc, ô chuyển thành "Đổi mật khẩu", báo bản cũ vẫn dùng mật khẩu cũ');
  ok(!(await pg.$eval('#bk_now', e => e.disabled)), 'nút Sao lưu ngay mở');
  ok(/Chưa có bản nào/.test(await txt(pg, '#sm_bk')), 'tóm tắt: chưa có bản nào: ' + await txt(pg, '#sm_bk'));

  // ---- Sao lưu ngay ----
  await pg.click('#bk_now'); await sleep(300);
  ok(await vis(pg, '#bk_busy') && await pg.$eval('#bk_now', e => e.disabled), 'đang sao lưu: hiện trạng thái, khoá nút');
  await sleep(3500);
  ok(!(await vis(pg, '#bk_busy')) && (await txt(pg, '#bk_last')) !== 'Chưa có' && /18 KB · 17 file/.test(await txt(pg, '#bk_size')), 'xong: lần gần nhất + kích thước: ' + await txt(pg, '#bk_size'));
  ok(/Đã sao lưu/.test(await toastTxt()), 'báo đã sao lưu');
  ok(/Lần cuối .* · 1 bản trên Drive/.test(await txt(pg, '#sm_bk')), 'tóm tắt: lần cuối + số bản: ' + await txt(pg, '#sm_bk'));

  // ---- lỗi ----
  await fetch(BASE + '_bkfail');
  await pg.click('#bk_now'); await sleep(4000);
  ok(await vis(pg, '#bk_err') && /Lỗi lúc .*Error 403/.test(await txt(pg, '#bk_err')), 'lỗi lần gần nhất hiện rõ: ' + await txt(pg, '#bk_err').catch(() => ''));
  ok(/Sao lưu lỗi/.test(await toastTxt()) && await pg.$eval('#sm_bk', e => e.classList.contains('warn')), 'báo lỗi + tóm tắt màu cảnh báo');

  // ---- đổi giờ, tắt (không gửi mật khẩu khi để trống) ----
  await pg.fill('#bk_at', '02:15'); await pg.$eval('#bk_on', e => e.click());
  await pg.click('#bk_save'); await sleep(500);
  const sb2 = (await bodies('/api/backup')).pop() || {};
  ok(sb2.at === '02:15' && sb2.on === false && !('key' in sb2), 'Lưu: giờ mới, tắt, không gửi mật khẩu khi để trống');
  ok(/Đang tắt/.test(await txt(pg, '#sm_bk')), 'tóm tắt: đang tắt');

  // ---- đổi mật khẩu: hỏi lại ----
  await pg.fill('#bk_key', KEY + '2'); await pg.fill('#bk_key2', KEY + '2');
  await pg.click('#bk_save'); await sleep(500);
  ok(dialogs.some(d => /mật khẩu cũ/.test(d)) && ((await bodies('/api/backup')).pop() || {}).key === KEY + '2', 'đổi mật khẩu: hỏi xác nhận (bản cũ dùng mật khẩu cũ) rồi gửi');

  // ---- chưa kết nối Drive ----
  await fetch(BASE + '_bkdrive?0');
  await pg.evaluate(() => loadBk()); await sleep(500);
  ok(await vis(pg, '#bk_need') && /Chưa kết nối Google Drive/.test(await txt(pg, '#bk_need')) && await pg.$eval('#bk_now', e => e.disabled), 'chưa kết nối Drive: nhắc, khoá nút');
  ok(errs.length === 0, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();

  // ---- người xem: không thấy mục ----
  await fetch(BASE + '_role?viewer');
  const n0 = (await log()).length;
  const c2 = await b.newContext({ viewport: { width: W, height: H } }); const p2 = await c2.newPage();
  await p2.goto(BASE); await sleep(1200);
  await p2.evaluate(() => { go('set'); spShow('bk', false); }); await sleep(500);
  ok(!(await vis(p2, '#smenu [data-sp="bk"]')) && !(await vis(p2, '#bk_save')), 'người xem: không thấy Sao lưu cấu hình');
  ok(!(await log()).slice(n0).some(x => x.startsWith('GET /api/backup')), 'người xem: không gọi /api/backup');
  await c2.close();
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
