// Dự phòng Google Drive: ô "Dự phòng Google Drive" trong Sửa camera, mục Drive trong Cài đặt > Ghi hình (kết nối, trạng thái, lưu).
// Chạy trên server giả (mock/server.py). node tests/ui_drive.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';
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
  await pg.goto(BASE); await pg.evaluate(() => localStorage.clear()); await pg.reload(); await sleep(2000);

  // ---- Cài đặt > Ghi hình: chưa kết nối ----
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('rec', false)); await sleep(400);
  ok(await vis(pg, '#drv'), 'có mục Dự phòng Google Drive');
  // công tắc Dùng thẻ nhớ
  ok(await pg.$eval('#s_sdon', e => e.checked) && await vis(pg, '#s_now'), 'mặc định: dùng thẻ nhớ, có nút Chuyển sang thẻ ngay');
  await pg.$eval('#s_sdon', e => e.click()); await sleep(800);
  ok(JSON.parse(await lastBody('/api/settings') || '{}').sd_on === false, 'tắt: gửi sd_on=false');
  ok(!(await pg.$eval('#s_sdon', e => e.checked)) && !(await vis(pg, '#s_now')) && /xoá ngày quá hạn/.test(await txt(pg, '#s_atl')), 'tắt: ẩn Chuyển sang thẻ ngay, đổi nhãn giờ dọn');
  ok(/không dùng thẻ/.test(await txt(pg, '#sm_rec')) && /Thẻ đã tắt/.test(await txt(pg, '#sm_store')) && /đã tắt dùng thẻ/.test(await txt(pg, '#storage')), 'tóm tắt + Lưu trữ: đã tắt thẻ');
  await pg.$eval('#s_sdon', e => e.click()); await sleep(800);
  ok(JSON.parse(await lastBody('/api/settings') || '{}').sd_on === true && await vis(pg, '#s_now'), 'bật lại: sd_on=true, hiện lại nút');
  ok(/Chưa kết nối/.test(await txt(pg, '#drv_st')), 'trạng thái: chưa kết nối');
  ok(await pg.$eval('#drv_how', e => e.open), 'chưa kết nối: mở sẵn hướng dẫn kết nối');
  ok(/rclone authorize "drive" "eyJzY29wZSI6ImRyaXZlLmZpbGUifQ"/.test(await txt(pg, '#drv_pc')), 'cách dùng máy tính: có lệnh rclone authorize (quyền drive.file)');
  ok(!(await vis(pg, '#drv_now')) && !(await vis(pg, '#drv_off')), 'chưa kết nối: ẩn nút Tải lên ngay / Ngắt kết nối');
  ok(await pg.$eval('#s_dmax', e => e.value) === '300' && await pg.$eval('#s_dbw', e => e.value) === '40', 'mặc định: tối đa 300 GB, 40 Mbit/s');
  // kết nối bằng điện thoại: link Google + dán địa chỉ 127.0.0.1
  ok(await vis(pg, '#drv_auth') && !(await vis(pg, '#drv_link')), 'có nút Mở trang Google, chưa có link');
  ok(!(await pg.$eval('#drv_pc', e => e.open)), 'cách dùng máy tính: thu gọn');
  await pg.click('#drv_fin'); await sleep(200);
  ok(!(await log()).includes('POST /api/drive/auth/finish'), 'ô trống: không gửi');
  // mã ứng dụng riêng: sai thì báo, đúng thì gửi kèm + lệnh cho máy tính đổi theo
  ok(await vis(pg, '#drv_cid') && await pg.$eval('#drv_sec', e => e.type) === 'password', 'có ô Client ID + Client secret (ẩn ký tự)');
  const cmd0 = await txt(pg, '#drv_cmd');
  await pg.fill('#drv_cid', 'sai'); await pg.fill('#drv_sec', 'GOCSPX-x'); await pg.click('#drv_auth'); await sleep(500);
  ok(!(await vis(pg, '#drv_link')), 'Client ID sai: không ra link');
  await pg.fill('#drv_cid', '123-abc.apps.googleusercontent.com'); await pg.fill('#drv_sec', 'GOCSPX-x'); await sleep(100);
  const cmd1 = await txt(pg, '#drv_cmd');
  const b64 = cmd1.match(/"drive" "([^"]+)"/)[1];
  ok(cmd1 !== cmd0 && !/=/.test(b64) && JSON.parse(Buffer.from(b64.replace(/-/g, '+').replace(/_/g, '/'), 'base64').toString()).client_id === '123-abc.apps.googleusercontent.com', 'lệnh cho máy tính đổi theo mã riêng (base64 URL, không "=")');
  await pg.click('#drv_auth'); await sleep(500);
  ok(JSON.parse(await lastBody('/api/drive/auth') || '{}').client_secret === 'GOCSPX-x', 'gửi kèm mã riêng khi tạo link');
  ok(await vis(pg, '#drv_link') && (await pg.$eval('#drv_link', e => e.href)).startsWith('https://accounts.google.com/') && await pg.$eval('#drv_link', e => e.target) === '_blank', 'hiện link đăng nhập Google (mở tab mới)');
  await pg.fill('#drv_url', 'http://127.0.0.1:53682/?state=st123'); await pg.click('#drv_fin'); await sleep(500);
  ok(/Chưa kết nối/.test(await txt(pg, '#drv_st')) && await pg.$eval('#drv_url', e => e.value) !== '', 'dán thiếu code: vẫn chưa kết nối, giữ ô để sửa');
  await pg.fill('#drv_url', 'http://127.0.0.1:53682/?state=st123&code=4/abc&scope=x'); await pg.click('#drv_fin'); await sleep(1200);
  ok(/Đã kết nối/.test(await txt(pg, '#drv_st')) && await pg.$eval('#drv_url', e => e.value) === '' && !(await vis(pg, '#drv_link')), 'dán đủ: đã kết nối, xoá ô, ẩn link');
  ok(/Mã ứng dụng Google\s*riêng/.test(await txt(pg, '#drv_st')) && await pg.$eval('#drv_sec', e => e.value) === '', 'trạng thái: mã riêng; xoá ô secret');
  await pg.$eval('#drv_cid', e => { e.value = ''; e.dispatchEvent(new Event('input')); });
  await pg.click('#drv_off'); await sleep(800);
  ok(/Chưa kết nối/.test(await txt(pg, '#drv_st')), 'ngắt để thử cách dùng máy tính');
  await pg.$eval('#drv_how', e => e.open = true); await pg.$eval('#drv_pc', e => e.open = true); await sleep(100);
  // mã sai
  await pg.fill('#drv_tok', 'abc'); await pg.click('#drv_con'); await sleep(500);
  ok(/Chưa kết nối/.test(await txt(pg, '#drv_st')), 'mã sai: vẫn chưa kết nối');
  // mã đúng
  await pg.fill('#drv_tok', '{"access_token":"ya29.x","refresh_token":"1//y"}'); await pg.click('#drv_con'); await sleep(1200);
  ok(/Đã kết nối/.test(await txt(pg, '#drv_st')), 'kết nối xong: trạng thái Đã kết nối');
  ok(/52,3 GB \/ 300 GB/.test(await txt(pg, '#drv_st')), 'hiện dung lượng đang dùng / trần');
  ok(/chung của rclone – tải rất chậm/.test(await txt(pg, '#drv_st')), 'kết nối bằng mã chung: cảnh báo chậm');
  ok(/2 đoạn trên thẻ nhớ đọc lỗi/.test(await txt(pg, '#drv_st')), 'báo số đoạn thẻ nhớ đọc lỗi');
  ok(/1 ngày chỉ còn trên Drive/.test(await txt(pg, '#drv_st')) && /08-00-00-000001\.mp4/.test(await txt(pg, '#drv_st')), 'hiện số ngày trên Drive, file đang tải');
  ok(await pg.$eval('#drv_tok', e => e.value) === '' && !(await pg.$eval('#drv_how', e => e.open)), 'xoá ô mã, đóng hướng dẫn');
  ok(await vis(pg, '#drv_now') && await vis(pg, '#drv_off'), 'đã kết nối: hiện Tải lên ngay / Ngắt kết nối');
  // lưu cài đặt Drive
  ok(await pg.$eval('#s_droot', e => e.value) === 'PhoneNVR' && /Thư mục\s*PhoneNVR/.test(await txt(pg, '#drv_st')), 'thư mục mặc định: PhoneNVR (ô + trạng thái)');
  await pg.fill('#s_dmax', '250'); await pg.fill('#s_dbw', '2000'); await pg.fill('#s_droot', ' Camera/Nhà '); await pg.click('#s_dsave'); await sleep(700);
  const sb = JSON.parse(await lastBody('/api/settings') || '{}');
  ok(sb.drive_max_gb === 250 && sb.drive_bw === 1000 && sb.drive_root === 'Camera/Nhà', `lưu: 250 GB, tốc độ kẹp 1000, thư mục Camera/Nhà (${JSON.stringify(sb)})`);
  ok(/Thư mục\s*Camera\/Nhà/.test(await txt(pg, '#drv_st')), 'trạng thái hiện thư mục mới');
  await pg.fill('#s_droot', 'a:b'); await pg.click('#s_dsave'); await sleep(500);
  ok(/Thư mục\s*Camera\/Nhà/.test(await txt(pg, '#drv_st')), 'tên sai: máy chủ từ chối, giữ thư mục cũ');
  await pg.fill('#s_droot', 'Camera/Nhà');
  await pg.click('#drv_now'); await sleep(300);
  ok((await log()).includes('POST /api/drive/now'), 'Tải lên ngay: gọi /api/drive/now');
  // thanh tiến trình: chung + từng file, tự cập nhật 2 giây/lần
  ok(await vis(pg, '#drv_q') && await vis(pg, '#drv_c'), 'có thanh tiến trình chung + từng file');
  ok(/1\/4 đoạn/.test(await txt(pg, '#drv_q')) && /còn 3 đoạn/.test(await txt(pg, '#drv_q')) && /\/ 400 MB/.test(await txt(pg, '#drv_q')), 'tiến trình chung: đã/tổng đoạn, còn lại, tổng dung lượng: ' + (await txt(pg, '#drv_q')));
  ok(/08-15-00-000002\.mp4/.test(await txt(pg, '#drv_c')) && /24,0 Mbit\/s/.test(await txt(pg, '#drv_c')) && /\/ 100 MB/.test(await txt(pg, '#drv_c')), 'tiến trình file: tên, tốc độ, dung lượng: ' + (await txt(pg, '#drv_c')));
  const w0 = await pg.$eval('#drv_c .dprog i', e => parseFloat(e.style.width)); await sleep(4500);
  const w1 = await pg.$eval('#drv_c .dprog i', e => parseFloat(e.style.width));
  ok(w1 > w0 && (await log()).filter(x => x === 'GET /api/drive/progress').length >= 2, `tự cập nhật (${w0}% → ${w1}%)`);
  const qp = await pg.$eval('#drv_q .dprog i', e => parseFloat(e.style.width));
  ok(qp > 25 && qp < 50, `thanh chung tính cả phần file đang tải (${qp}%)`);
  // xem lại từ Drive: ngày chỉ còn trên Drive có chấm tím; đoạn trong máy lỗi -> phát bản trên Drive
  await pg.evaluate(() => go('play')); await sleep(1500);
  const Y4 = await pg.evaluate(() => { const d = new Date(); d.setDate(d.getDate() - 4); return dstr(d); });
  if (W <= 720) { const h = await pg.$eval('#pbar', e => [e.getBoundingClientRect().height, getComputedStyle(e).overflow, document.querySelector('#pcamsel').getBoundingClientRect().height]);
    ok(h[0] >= 34 && h[1] === 'visible' && h[2] >= 34, `điện thoại: thanh chọn camera/ngày đủ cao, không bị cắt (${h})`); }
  ok(await pg.$(`#days .chip[data-d="${Y4}"] .drm`) !== null && !(await pg.$eval(`#days .chip[data-d="${Y4}"]`, e => e.disabled)), 'chip ngày chỉ còn trên Drive: chấm tím, bấm được');
  ok(await pg.$(`#days .chip[data-d="${await pg.evaluate(() => todayStr())}"] i`) === null, 'hôm nay (còn trong máy): không chấm');
  await pg.$eval(`#days .chip[data-d="${Y4}"]`, e => e.click()); await sleep(1500);
  ok(await pg.evaluate(() => SEGS.length === 2 && SEGS.every(s => s.src === 'drive' && s.url.startsWith('/media/drive/'))), 'ngày trên Drive: đoạn phát từ /media/drive');
  ok(await pg.$eval('#lgdrv', e => !e.classList.contains('hidden')), 'chú thích: Trên Google Drive');
  await pg.evaluate(() => openSheet('play')); await sleep(300);
  ok(await pg.$(`#dscal button[data-d="${Y4}"] i.drm`) !== null, 'lịch: chấm tím ở ngày chỉ còn trên Drive'); await pg.evaluate(() => closeSheet());
  await fetch(BASE + '_badint');
  await pg.$eval(`#days .chip[data-d="${await pg.evaluate(() => todayStr())}"]`, e => e.click()); await sleep(1500);
  await pg.evaluate(() => playSeg(0, 5)); await sleep(2500);
  ok(await pg.evaluate(() => SEGS[0].src === 'drive' && SEGS[0].url.startsWith('/media/drive/') && V.dataset.src.startsWith('/media/drive/')), 'đoạn trong máy đọc lỗi: tự phát bản trên Drive');
  ok(!/không phát được/.test(await pg.$eval('#pmsg', e => e.closest('.hidden') ? '' : e.textContent).catch(() => '')), 'không báo lỗi khi đã có bản Drive');
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('rec', false)); await sleep(400);
  // tóm tắt mục (trang Cài đặt chính)
  ok(/Drive 52,3 GB/.test(await txt(pg, '#sm_rec')), 'dòng tóm tắt Ghi hình: có Drive 52,3 GB');
  await pg.click('#drv_off'); await sleep(800);
  ok(/Chưa kết nối/.test(await txt(pg, '#drv_st')), 'ngắt kết nối: về Chưa kết nối');

  // ---- Sửa camera: Dự phòng Google Drive ----
  await pg.evaluate(() => spShow('cams', false)); await sleep(300);
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  ok(await vis(pg, '#f_drv') && await pg.$eval('#f_drv', e => e.value) === '0', 'Sửa camera: có ô Dự phòng Google Drive, mặc định 0');
  ok(/Dự phòng Drive/.test(await txt(pg, '#recfields')), 'có dòng giải thích');
  await pg.fill('#f_drv', '45'); await pg.click('#f_save2'); await sleep(600);
  const cb = JSON.parse(await lastBody('/api/cameras') || '{}');
  ok(cb.drive_days === 30, `lưu camera: drive_days kẹp 30 (${cb.drive_days})`);
  ok(!errs.length, 'không lỗi JS' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await ctx.close();
}

async function viewer(b) {
  console.log('--- người xem ---');
  await fetch(BASE + '_clear'); await fetch(BASE + '_role?viewer');
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
  const pg = await ctx.newPage(); const errs = [];
  pg.on('pageerror', e => errs.push(e.message));
  await pg.goto(BASE); await sleep(2000);
  ok(await pg.evaluate(() => ST.drive === null), 'người xem: không nhận trạng thái Drive');
  ok(!errs.length, 'người xem: không lỗi JS' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'desk');
    await run(b, 390, 844, 'phone');
    await viewer(b);
  } catch (e) { fails++; console.log('FAIL ngoại lệ: ' + e.message); }
  await b.close();
  await fetch(BASE + '_clear');
  console.log(fails ? `CÓ ${fails} LỖI` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
