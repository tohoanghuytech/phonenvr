// Nút "Không phải người" trên ảnh sự kiện (trang Sự kiện + hộp xem ảnh khi xem lại) và danh sách "Vật đã đánh dấu không phải người"
// trong cài đặt camera. Chạy trên server giả (mock/server.py): MOCK_PORT=8782 node tests/ui_notperson.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const bodies = async k => (await log()).filter(x => x.startsWith('BODY ' + k + ' ')).map(x => x.slice(k.length + 6));
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null);
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const SHOTS = process.argv[2];   // thư mục lưu ảnh chụp giao diện (tuỳ chọn)
const shot = async (pg, n) => { if (SHOTS) { require('fs').mkdirSync(SHOTS, { recursive: true }); await pg.screenshot({ path: `${SHOTS}/notperson-${n}.png` }); } };
const at = (h, m, s) => { const d = new Date(today() + 'T00:00:00'); d.setHours(h, m, s); return d.getTime(); };

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: W <= 720 });
  const pg = await ctx.newPage();
  const errs = [], dlg = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  pg.on('dialog', d => { dlg.push(d.message()); d.accept(); });
  await pg.goto(BASE); await pg.evaluate(() => localStorage.clear()); await pg.reload(); await sleep(1500);

  // ---- trang Sự kiện ----
  await pg.evaluate(() => { localStorage.evcam = 'shopcam'; EVCAM = 'shopcam'; go('ev'); }); await sleep(1200);
  const nev = (await pg.$$('#evlist .evc')).length, nnp = (await pg.$$('#evlist .enp')).length;
  await shot(pg, tag + '-sukien');
  ok(nev === 4 && nnp === 3, `4 sự kiện, 3 có ảnh -> 3 nút "Không phải người" (${nev}, ${nnp})`);
  ok(await pg.$eval('#evlist .enp', e => e.textContent === 'Không phải người' && e.closest('.evcw') && !e.closest('.evc')), 'nút nằm cạnh thẻ (không lồng trong nút thẻ)');
  // sự kiện 08:05:00: đoạn 1, lần thứ 2 (worker mới, có ô người -> học được)
  const t1 = at(8, 5, 0);
  ok(await pg.$(`#evlist [data-np="${t1}"]`) !== null, 'có nút cho sự kiện 08:05:00');
  await pg.click(`#evlist [data-np="${t1}"]`); await sleep(800);
  ok(dlg.length === 1 && /PhoneNVR nhớ vật trong khung/.test(dlg[0]) && /Tiệm/.test(dlg[0]), 'hỏi lại trước khi đánh dấu, nói rõ sẽ nhớ vật ở camera Tiệm');
  const b1 = JSON.parse((await bodies('/api/notperson')).pop() || '{}');
  ok(b1.cam === 'shopcam' && b1.day === today() && b1.seg === '08-00-00-000001.mp4' && b1.k === 1, `gửi đúng camera/ngày/đoạn/k (${JSON.stringify(b1)})`);
  ok((await pg.$$('#evlist .evc')).length === 3 && await pg.$(`#evlist [data-t="${t1}"]`) === null, 'sự kiện biến mất ngay, không tải lại trang');
  ok(/không báo lại/.test(await pg.$eval('#toast', e => e.textContent)), 'báo: PhoneNVR sẽ không báo lại');
  ok(await pg.$eval('#evlist', e => [...e.querySelectorAll('img')].some(i => /08-00-00-000001-s0\.jpg\?v=\d+-1-1$/.test(i.getAttribute('src')))),
    'ảnh còn lại của đoạn đổi địa chỉ theo rev (không dùng ảnh cũ trong bộ nhớ đệm)');
  // sự kiện 08:20:00: đoạn 2 chưa có ô người (ảnh cũ) -> chỉ xoá, nói rõ
  const t2 = at(8, 20, 0);
  await pg.click(`#evlist [data-np="${t2}"]`); await sleep(800);
  ok(dlg.length === 2 && /chưa nhớ được/.test(dlg[1]), 'ảnh cũ: hộp hỏi nói rõ chỉ xoá, chưa học được');
  ok((await pg.$$('#evlist .evc')).length === 2 && /ảnh cũ/.test(await pg.$eval('#toast', e => e.textContent)), 'ảnh cũ: vẫn xoá sự kiện, báo chưa nhớ được');
  // bỏ qua hỏi lại -> không gửi
  pg.removeAllListeners('dialog'); pg.on('dialog', d => { dlg.push(d.message()); d.dismiss(); });
  const nb = (await bodies('/api/notperson')).length;
  await pg.click('#evlist .enp'); await sleep(500);
  ok((await bodies('/api/notperson')).length === nb && (await pg.$$('#evlist .evc')).length === 2, 'bấm Huỷ: không gửi, không xoá');
  pg.removeAllListeners('dialog'); pg.on('dialog', d => { dlg.push(d.message()); d.accept(); });
  // tải lại trang: máy chủ đã xoá thật
  await pg.reload(); await sleep(1500); await pg.evaluate(() => { EVCAM = 'shopcam'; go('ev'); }); await sleep(1000);
  ok((await pg.$$('#evlist .evc')).length === 2, 'tải lại trang: vẫn còn 2 sự kiện');

  // ---- Xem lại: hộp xem ảnh sự kiện ----
  await pg.evaluate(() => { localStorage.pcam = 'shopcam'; goPlayAt('shopcam', todayStr(), new Date(todayStr() + 'T08:00:10').getTime()); }); await sleep(1800);
  const evs = await pg.evaluate(() => EVENTS.filter(e => e.img).map(e => e.a));
  ok(evs.length === 1, `xem lại: còn 1 sự kiện có ảnh (${evs.length})`); if (evs.length !== 1) console.log(await bodies('/api/notperson'), await pg.evaluate(() => JSON.stringify({PCAM, PDAY, TAB, E: EVENTS.map(e => [new Date(e.a).toTimeString().slice(0,8), !!e.img])})));
  await pg.evaluate(a => openLb(a), evs[0]); await sleep(600);
  await shot(pg, tag + '-hopanh');
  ok(await vis(pg, '#lbnp') && await vis(pg, '#lbgo'), 'hộp xem ảnh: có nút "Không phải người" (quản trị)');
  await pg.click('#lbnp'); await sleep(900);
  const b3 = JSON.parse((await bodies('/api/notperson')).pop() || '{}');
  ok(b3.seg === '08-00-00-000001.mp4' && b3.k === 0, 'hộp xem ảnh: gửi đúng lần có người của ảnh đang xem');
  ok(await pg.$eval('#lbox', e => e.classList.contains('hidden')), 'hết ảnh sự kiện: hộp xem ảnh tự đóng');
  ok(await pg.evaluate(() => EVENTS.filter(e => e.img).length) === 0 && (await pg.$$('#evs .ecard')).length === 1, 'danh sách sự kiện bên cạnh video cập nhật ngay');

  // ---- Cài đặt camera: danh sách vật đã đánh dấu ----
  await pg.evaluate(() => { go('set'); editCam('shopcam'); }); await sleep(900);
  await pg.click('#f_advgo'); await sleep(300);
  ok(await vis(pg, '#f_npbox'), 'Sửa camera › Nâng cao: có mục "Vật đã đánh dấu không phải người"');
  await pg.$eval('#f_npbox', e => e.scrollIntoView()); await sleep(200); await shot(pg, tag + '-caidat');
  const items = await pg.$$('#f_np .npi');
  ok(items.length === 2, `cài đặt camera: 2 vật đã đánh dấu (${items.length})`);
  ok(await pg.$eval('#f_np .npi img', e => /^\/api\/notperson\/shopcam\/[0-9a-f]{12}\.jpg$/.test(e.getAttribute('src'))), 'có ảnh nhỏ của vật');
  const boxes = await pg.$$eval('#f_np .npi', es => es.map(e => e.querySelectorAll('.npimg i').length));
  ok(JSON.stringify(boxes) === '[1,2]', `khung đỏ quanh vật trên ảnh nhỏ, mới nhất trước (${boxes})`);
  ok(await pg.$eval('#f_np .npi .npimg i', e => parseFloat(e.style.left) === 31.25 && parseFloat(e.style.width) === 12.5), 'khung đặt theo tỉ lệ khung 640 px');
  ok(/08:00:30/.test(await pg.$eval('#f_np .npi', e => e.textContent)), 'ghi lúc chụp ảnh (08:00:30)');
  await pg.click('#f_np [data-npdel]'); await sleep(800);
  ok((await log()).some(x => /^POST \/api\/notperson\/shopcam\/[0-9a-f]{12}\/delete$/.test(x)), 'Bỏ đánh dấu: gửi xoá đúng mục');
  ok((await pg.$$('#f_np .npi')).length === 1 && /Đã bỏ đánh dấu/.test(await pg.$eval('#toast', e => e.textContent)), 'Bỏ đánh dấu: danh sách còn 1');
  await pg.evaluate(() => editCam('sidecam')); await sleep(800);
  ok((await pg.$$('#f_np .npi')).length === 0 && /Chưa có vật nào/.test(await pg.$eval('#f_np', e => e.textContent)), 'camera khác: chưa có vật nào');
  await pg.evaluate(() => { $('#dlg').close(); editCam(''); }); await sleep(500);
  ok(await pg.$eval('#f_npbox', e => e.classList.contains('hidden')), 'thêm camera mới: ẩn mục này');
  await pg.evaluate(() => $('#dlg').close());

  // ---- người xem: không có nút ----
  await fetch(BASE + '_role?viewer'); await pg.reload(); await sleep(1500);
  await pg.evaluate(() => { EVCAM = 'sidecam'; go('ev'); }); await sleep(1000);
  ok((await pg.$$('#evlist .evc')).length > 0 && (await pg.$$('#evlist .enp')).length === 0, 'người xem: thấy sự kiện, không có nút "Không phải người"');
  await pg.evaluate(() => { goPlayAt('sidecam', todayStr(), new Date(todayStr() + 'T08:15:10').getTime()); }); await sleep(1500);
  const ve = await pg.evaluate(() => EVENTS.filter(e => e.img).map(e => e.a));
  if (ve.length) { await pg.evaluate(a => openLb(a), ve[0]); await sleep(400); }
  ok(ve.length > 0 && !(await vis(pg, '#lbnp')), 'người xem: hộp xem ảnh không có nút');
  ok(!errs.length, 'không lỗi trang' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 860, 'máy tính');
    await run(b, 390, 844, 'iPhone');
  } finally { await b.close(); }
  await fetch(BASE + '_clear');
  process.exit(fails ? 1 : 0);
})();
