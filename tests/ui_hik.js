// Camera Hikvision/Ezviz qua SDK: ô cài đặt PTZ/ảnh chuyển động, cài đặt chung, trang Sự kiện "Ảnh chuyển động",
// bảng PTZ không zoom. Chạy trên server giả (mock/server.py), camera giả hik1 bật bằng /_hik.
// node tests/ui_hik.js [thư mục ảnh]
const { chromium } = require('playwright');
const OUT = process.argv[2] || '/tmp/uihik';
require('fs').mkdirSync(OUT, { recursive: true });
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const lastBody = async k => ((await log()).filter(x => x.startsWith('BODY ' + k + ' ')).pop() || '').slice(k.length + 6);
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none');

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear'); await fetch(BASE + '_hik');
  const phone = W <= 720;
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: phone });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  pg.on('dialog', d => d.accept());
  await pg.goto(BASE);
  await pg.evaluate(() => localStorage.clear());
  await pg.reload(); await sleep(2000);

  // ---- hộp sửa camera: PTZ + ảnh chuyển động ----
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('cams', false)); await sleep(300);
  ok(/SDK Hikvision/.test(await pg.$eval('#clist .crow[data-id="hik1"]', e => e.textContent)) && /ảnh chuyển động: 37 hôm nay/.test(await pg.$eval('#clist .crow[data-id="hik1"]', e => e.textContent)), 'danh sách camera: hik1 có "SDK Hikvision" + số ảnh hôm nay');
  await pg.evaluate(() => editCam('hik1')); await sleep(300);
  ok(/chụp ảnh chuyển động/.test(await pg.$eval('#f_advsum', e => e.textContent)) && /PTZ qua SDK/.test(await pg.$eval('#f_advsum', e => e.textContent)), 'tóm tắt Nâng cao: PTZ qua SDK, chụp ảnh chuyển động');
  await pg.click('#f_advgo'); await sleep(200);
  ok(await pg.$eval('#f_ptzp', e => e.value) === 'hik' && await pg.$eval('#f_snap', e => e.checked) && await pg.$eval('#f_sgap', e => e.value) === '10' && await pg.$eval('#f_sdkp', e => e.value) === '', 'điền sẵn: ptz_proto=hik, chụp ảnh bật, cách 10 giây, cổng SDK mặc định (trống = 8000)');
  ok(await vis(pg, '#f_sdkp') && await vis(pg, '#f_sgap'), 'hik + chụp ảnh: hiện ô cổng SDK + khoảng cách');
  ok(/đang kết nối qua SDK/.test(await pg.$eval('#f_sdkst', e => e.textContent)), 'trạng thái SDK: đang kết nối');
  ok(/không ghi video/.test(await pg.$eval('#pg_adv', e => e.textContent)) && /SDK Hikvision\/Ezviz/.test(await pg.$eval('#pg_adv', e => e.textContent)), 'dòng giải thích: chỉ lưu ảnh, không ghi video, cần SDK');
  await pg.$eval('#f_snap', e => e.click()); await sleep(50);
  ok(!(await vis(pg, '#f_sgap')) && await vis(pg, '#f_sdkp'), 'tắt chụp ảnh: ẩn khoảng cách, vẫn hiện cổng SDK (hik)');
  await pg.selectOption('#f_ptzp', 'onvif'); await sleep(50);
  ok(!(await vis(pg, '#f_sdkp')), 'ONVIF + không chụp ảnh: ẩn cổng SDK');
  await pg.selectOption('#f_ptzp', 'off'); await sleep(50);
  ok(!(await vis(pg, '#f_sdkp')), 'Tắt: ẩn cổng SDK');
  await pg.selectOption('#f_ptzp', 'auto'); await sleep(50);
  ok(await vis(pg, '#f_sdkp'), 'Tự động: hiện cổng SDK');
  await pg.$eval('#f_snap', e => e.click()); await sleep(50);
  ok(await vis(pg, '#f_sq') && await pg.$eval('#f_sq', e => e.value) === '0', 'bật chụp ảnh: hiện "Chất lượng ảnh", mặc định Cao nhất');
  await pg.selectOption('#f_ptzp', 'hik'); await pg.fill('#f_sdkp', '8001'); await pg.fill('#f_sgap', '1'); await pg.selectOption('#f_sq', '1');
  if (phone) await pg.screenshot({ path: `${OUT}/${tag}-1-edit.png` });
  else { await pg.$eval('#f_ptzp', e => e.scrollIntoView({ block: 'center' })); await pg.screenshot({ path: `${OUT}/${tag}-1-edit.png` }); }
  ok(await pg.$eval('#dlg', d => d.scrollWidth <= d.clientWidth + 1), 'hộp sửa camera không tràn ngang');
  await pg.click('#cform button[type=submit]'); await sleep(500);
  let cb = await lastBody('/api/cameras');
  ok(/"ptz_proto":"hik"/.test(cb) && /"sdk_port":8001/.test(cb) && /"snap_motion":true/.test(cb) && /"snap_gap":3/.test(cb) && /"snap_q":1/.test(cb), 'lưu: gửi snap_q, ptz_proto, sdk_port, snap_motion, snap_gap (kẹp 3–300): ' + cb.slice(cb.indexOf('"ptz_proto"'), cb.indexOf('"ptz_proto"') + 90));
  // camera ghi hình thường: mặc định Tự động, cổng trống, chụp ảnh tắt → gửi auto / 8000 / false / 10
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  await pg.click('#f_advgo'); await sleep(100);
  ok(await pg.$eval('#f_ptzp', e => e.value) === 'auto' && !(await pg.$eval('#f_snap', e => e.checked)) && !(await vis(pg, '#f_sgap')) && await pg.$eval('#f_sdkst', e => e.textContent) === '', 'camera ONVIF: mặc định Tự động, tắt chụp ảnh, không có dòng SDK');
  await pg.click('#cform button[type=submit]'); await sleep(500);
  cb = await lastBody('/api/cameras');
  ok(/"ptz_proto":"auto"/.test(cb) && /"sdk_port":8000/.test(cb) && /"snap_motion":false/.test(cb) && /"snap_gap":10/.test(cb) && /"snap_q":0/.test(cb) && !(await vis(pg, '#f_sq')), 'camera thường: gửi auto/8000/false/10/0, ẩn chất lượng ảnh');
  // SDK lỗi: hiện lý do
  await fetch(BASE + '_hik?bad'); await pg.evaluate(() => refresh()); await sleep(600);
  await pg.evaluate(() => editCam('hik1')); await sleep(300);
  const why = await pg.$eval('#f_sdkst', e => [e.textContent, e.classList.contains('warn')]);
  ok(/không kết nối được SDK.*sai mật khẩu/.test(why[0]) && why[1], 'SDK lỗi: hiện lý do, màu cảnh báo: ' + why[0]);
  ok(/SDK lỗi/.test(await pg.$eval('#clist .crow[data-id="hik1"]', e => e.textContent)), 'danh sách camera: "SDK lỗi"');
  await pg.evaluate(() => $('#dlg').close());
  await fetch(BASE + '_hik'); await pg.evaluate(() => refresh()); await sleep(500);

  // ---- cài đặt chung: ảnh chuyển động ----
  await pg.evaluate(() => spShow('rec', false)); await sleep(400);
  ok(await pg.$eval('#s_sdays', e => e.value) === '7' && await pg.$eval('#s_smb', e => e.value) === '2048', 'cài đặt: giữ ảnh 7 ngày, tối đa 2048 MB (mặc định)');
  await pg.fill('#s_sdays', '99'); await pg.fill('#s_smb', '3000'); await pg.click('#s_save'); await sleep(500);
  const sb = await lastBody('/api/settings');
  ok(/"snap_days": 60/.test(sb) && /"snap_max_mb": 3000/.test(sb) && /"keep_days": 2/.test(sb), 'lưu cài đặt: snap_days (kẹp 60), snap_max_mb, giữ các trường cũ: ' + sb);
  await pg.evaluate(() => refresh()); await sleep(400);
  ok(await pg.$eval('#s_sdays', e => e.value) === '60' && await pg.$eval('#s_smb', e => e.value) === '3000', 'cài đặt: hiện giá trị đã lưu');
  await pg.$eval('#s_sdays', e => e.scrollIntoView({ block: 'center' }));
  await pg.screenshot({ path: `${OUT}/${tag}-2-settings.png` });

  // ---- trang Sự kiện ----
  await pg.evaluate(() => go('ev')); await sleep(1200);
  ok((await pg.$$eval('#evcamsel option', os => os.map(o => o.value))).includes('hik1'), 'Sự kiện: camera chỉ xem có ảnh chuyển động có trong danh sách chọn');
  ok(await vis(pg, '#evkind') && await pg.$eval('#evkind [data-k="ppl"]', e => e.classList.contains('on')), 'Tất cả camera: hiện chọn "Có người / Ảnh chuyển động", mặc định Có người');
  const pplCards = (await pg.$$('#evlist .evc[data-c]')).length;
  ok(pplCards > 0, 'Có người: vẫn hiện sự kiện người như cũ (' + pplCards + ')');
  await pg.click('#evkind [data-k="snap"]'); await sleep(300);
  const nAll = [(await pg.$$('#evlist .evc[data-i]')).length, await pg.$eval('#evdaylab', e => e.textContent)];
  ok(nAll[0] === 37 && /· 37$/.test(nAll[1]), 'Ảnh chuyển động: 37 ảnh hôm nay (tất cả camera): ' + nAll);
  ok(!(await pg.$('#snapdel')), 'tất cả camera: không có nút xoá (phải chọn 1 camera)');
  if (phone) await pg.selectOption('#evcamsel', 'hik1'); else await pg.click('#evcams [data-c="hik1"]');
  await sleep(300);
  ok(!(await vis(pg, '#evkind')), 'camera chỉ có ảnh: ẩn chọn loại');
  const ts = await pg.$$eval('#evlist .evc[data-i] .etm', es => es.map(e => e.textContent));
  ok(ts.length === 37 && ts.every((t, i) => !i || ts[i - 1] >= t), 'lưới ảnh mới nhất trước, có giờ: ' + ts.slice(0, 3).join(', '));
  ok(await pg.$$eval('#evlist .evc img', is => is.every(i => i.loading === 'lazy' && /^\/snap\/hik1\//.test(i.getAttribute('src')))), 'ảnh lazy-load, đường dẫn /snap/hik1/...');
  ok((await pg.$$('#evlist .evh')).length >= 2 && /ảnh$/.test(await pg.$eval('#evlist .evh', e => e.textContent)), 'nhóm theo giờ: "HH:00 – HH:00 · N ảnh"');
  ok(await vis(pg, '#snapdel'), 'quản trị: có nút "Xoá ảnh ngày này"');
  ok(await pg.$eval('main', m => m.scrollWidth <= m.clientWidth + 1) && await pg.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'trang Sự kiện không tràn ngang');
  await pg.screenshot({ path: `${OUT}/${tag}-3-snaps.png` });
  // lightbox
  await pg.click('#evlist .evc[data-i="1"]'); await sleep(300);
  const lbt = () => pg.$eval('#lbt', e => e.textContent);
  ok(await vis(pg, '#lbox') && /Chuyển động · 2\/37/.test(await lbt()) && /^\/snap\/hik1\//.test(await pg.$eval('#lbimg', e => e.getAttribute('src'))), 'bấm ảnh: mở hộp xem ảnh lớn: ' + await lbt());
  ok(!(await vis(pg, '#lbmode')) && !(await vis(pg, '#lbgo')), 'ảnh chuyển động: ẩn chọn khung HD và "Xem đoạn này" (camera không ghi)');
  await pg.screenshot({ path: `${OUT}/${tag}-4-lightbox.png` });
  const s1 = await pg.$eval('#lbimg', e => e.getAttribute('src'));
  await pg.keyboard.press('ArrowRight'); await sleep(150);
  ok(/3\/37/.test(await lbt()) && await pg.$eval('#lbimg', e => e.getAttribute('src')) !== s1, 'phím →: ảnh kế (cũ hơn)');
  await pg.keyboard.press('ArrowLeft'); await pg.keyboard.press('ArrowLeft'); await sleep(150);
  ok(/1\/37/.test(await lbt()) && await pg.$eval('#lbprev', e => e.disabled), 'phím ← hai lần: ảnh đầu, nút trước bị mờ');
  await pg.keyboard.press('Escape'); await sleep(150);
  ok(await pg.$eval('#lbox', e => e.classList.contains('hidden')), 'Esc: đóng');
  // ngày khác qua bảng chọn ngày
  if (phone) { await pg.click('#evdaybtn'); await sleep(500); } else { await pg.evaluate(() => loadEvDays()); await sleep(300); }
  const y1 = await pg.evaluate(() => { const d = new Date(); d.setDate(d.getDate() - 1); return dstr(d); });
  ok(await pg.evaluate(y => !!EVDW[y], y1), 'bảng chọn ngày: có ngày có ảnh chuyển động (hôm qua)');
  if (phone) await pg.screenshot({ path: `${OUT}/${tag}-3b-daysheet.png` });
  await pg.click(phone ? `#dsheet [data-d="${y1}"]` : `#evdays [data-d="${y1}"]`); await sleep(600);
  ok(await pg.evaluate(y => EVD === y && $('#dsheet').classList.contains('hidden'), y1), 'chọn ngày hôm qua');
  ok((await pg.$$('#evlist .evc[data-i]')).length === 12, 'hôm qua: 12 ảnh');
  // xoá ngày
  await pg.click('#snapdel'); await sleep(800);
  const db = await lastBody('/api/snaps/delete');
  ok(db === JSON.stringify({ cam: 'hik1', day: y1 }).replace(/,/g, ', ').replace(/:/g, ': '), 'xoá ngày (sau xác nhận): POST /api/snaps/delete {cam, day}: ' + db);
  ok((await pg.$$('#evlist .evc[data-i]')).length === 0 && /chưa có ảnh chuyển động/.test(await pg.$eval('#evlist', e => e.textContent)), 'sau khi xoá: ngày trống');
  // xem lại 1 camera (Trực tiếp → mở camera): ảnh chuyển động hôm nay + PTZ qua SDK không zoom
  await pg.evaluate(() => { go('live'); }); await sleep(500);
  await pg.evaluate(() => openFocus('hik1')); await sleep(1500);
  ok(await pg.$eval('#ptz', e => !e.classList.contains('hidden')) && (await pg.$$('#ptz .pad [data-x]')).length === 4, 'PTZ hik: 4 hướng');
  ok((await pg.$$('#ptz [data-z]')).length === 0 && !(await pg.$('#ptz [data-home]')), 'PTZ hik: không có zoom ±, không có về gốc');
  ok((await pg.$$('#ppl .ppc[data-t]')).length === 1 && await pg.$eval('#ppl .ppc[data-t="1"] img', i => !!i.getAttribute('src')) && !!(await pg.$('#ppadd')), 'PTZ hik: preset có ảnh + tên, nút "Lưu vị trí này"');
  ok(/Ảnh chuyển động· 37 hôm nay/.test(await pg.$eval('#fev', e => e.textContent)) && (await pg.$$('#fev .evc')).length === 37, 'màn 1 camera: ảnh chuyển động hôm nay (37)');
  await pg.$eval('#fev', e => e.scrollIntoView({ block: 'start' })); await sleep(300);
  await pg.screenshot({ path: `${OUT}/${tag}-5-focus.png` });
  await pg.click('#fev .evc[data-i="0"]'); await sleep(300);
  ok(/1\/37/.test(await lbt()), 'màn 1 camera: bấm ảnh mở hộp xem ảnh');
  await pg.keyboard.press('Escape'); await sleep(100);
  await pg.click('#fevall'); await sleep(800);
  ok(await pg.evaluate(() => TAB === 'ev' && EVCAM === 'hik1' && evKind() === 'snap'), '"Tất cả": mở trang Sự kiện, camera này, ảnh chuyển động');
  ok(!errs.length, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();
}

async function viewer(b) {
  console.log('--- người xem ---');
  await fetch(BASE + '_clear'); await fetch(BASE + '_hik'); await fetch(BASE + '_role?viewer');
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, hasTouch: true });
  const pg = await ctx.newPage();
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'ev'; localStorage.evcam = 'hik1'; }); await pg.reload(); await sleep(2000);
  ok(await pg.evaluate(() => TAB === 'ev' && EVCAM === 'hik1'), 'người xem: chọn được camera ảnh chuyển động');
  ok((await pg.$$('#evlist .evc[data-i]')).length === 37, 'người xem: thấy lưới ảnh');
  ok(!(await pg.$('#snapdel')), 'người xem: không có nút xoá');
  await fetch(BASE + '_role');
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
