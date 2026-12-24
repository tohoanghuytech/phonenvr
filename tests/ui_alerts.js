// Cảnh báo: dải "Mất kết nối" trên Trực tiếp / Hệ thống, Cài đặt > Thông báo (Telegram: mất kết nối, có người, gửi thử).
// Chạy trên server giả (mock/server.py), không gửi gì ra Telegram thật. node tests/ui_alerts.js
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

  // ---- dải Mất kết nối ----
  ok(!(await vis(pg, '#downlive')), 'không camera nào mất: không có dải');
  await fetch(BASE + '_down?shopcam,sidecam');
  await pg.evaluate(() => refresh()); await sleep(500);
  ok(await vis(pg, '#downlive'), 'Trực tiếp: hiện dải mất kết nối');
  const t = await txt(pg, '#downlive');
  ok(t === 'Mất kết nối: Tiệm (từ 18/12 07:50), Tenda (từ 18/12 07:50)', 'nội dung: tên camera + từ ngày/giờ: ' + t);
  const box = await pg.$eval('#downlive', e => { const r = e.getBoundingClientRect(), g = document.querySelector('#grid').getBoundingClientRect(); return { top: r.top, gtop: g.top, w: r.width }; });
  ok(box.top < box.gtop && box.w > 200, 'dải nằm trên lưới camera, đủ rộng');
  if (W <= 720) await pg.screenshot({ path: `${process.argv[2] || '/tmp'}/${tag}-alerts-live.png` }).catch(() => {});
  await pg.evaluate(() => go('sys')); await sleep(500);
  ok(await vis(pg, '#downsys') && (await txt(pg, '#downsys')) === t, 'Hệ thống: cùng dải mất kết nối');
  await pg.evaluate(() => go('live')); await sleep(300);
  await pg.evaluate(() => document.body.classList.add('wall')); await sleep(100);
  ok(!(await vis(pg, '#downlive')), 'màn hình quan sát (wall): ẩn dải');
  await pg.evaluate(() => document.body.classList.remove('wall'));
  await fetch(BASE + '_down');
  await pg.evaluate(() => refresh()); await sleep(500);
  ok(!(await vis(pg, '#downlive')), 'có lại hết: dải biến mất');

  // ---- Cài đặt > Thông báo ----
  await pg.evaluate(() => go('set')); await sleep(200);
  const items = await pg.$$eval('#smenu [data-sp]', a => a.map(e => e.dataset.sp));
  ok(items.indexOf('alert') === items.indexOf('rec') + 1 && items[items.length - 1] === 'acc', 'menu Cài đặt: "Thông báo" ngay sau Ghi hình, Tài khoản vẫn cuối: ' + items.join(','));
  ok(/Đang tắt/.test(await txt(pg, '#sm_alert')), 'tóm tắt: đang tắt');
  await pg.evaluate(() => spShow('alert', false)); await sleep(500);
  ok(await vis(pg, '#al_save'), 'mở mục Thông báo');
  ok(!(await pg.$eval('#al_down', e => e.checked)) && !(await pg.$eval('#al_ppl', e => e.checked)), 'mặc định: mọi thông báo TẮT');
  ok(await pg.$eval('#al_dmin', e => e.value) === '10' && await pg.$eval('#al_gap', e => e.value) === '10', 'mặc định: 10 phút mất kết nối, chờ 10 phút giữa hai tin');
  ok(/trễ khoảng 15–20 phút/.test(await txt(pg, '[data-sp=alert] .alnote')), 'nói rõ thông báo có người trễ 15–20 phút');
  ok(/telegram.ini/.test(await txt(pg, '#al_tg')), 'Telegram: đang dùng bot của telegram.ini');
  ok(await pg.$eval('#al_tok', e => e.type) === 'password' && await pg.$eval('#al_tok', e => e.value) === '', 'ô token ẩn ký tự, để trống');
  ok(await pg.$eval('#al_all', e => e.checked) && !(await vis(pg, '#al_cams .alcam')), 'mặc định: mọi camera');
  // một giờ thiếu: không gửi
  await pg.fill('#al_h1', '22:00'); await pg.click('#al_save'); await sleep(300);
  ok(!(await log()).includes('POST /api/alerts'), 'khung giờ thiếu giờ kết thúc: không gửi');
  await pg.fill('#al_h2', '06:00');
  await pg.$eval('#al_down', e => e.click()); await pg.fill('#al_dmin', '15');
  await pg.$eval('#al_ppl', e => e.click()); await pg.fill('#al_gap', '5');
  await pg.$eval('#al_all', e => e.click()); await sleep(100);
  ok(await vis(pg, '#al_cams .alcam'), 'bỏ "Mọi camera": hiện từng camera');
  const ids = await pg.$$eval('#al_cams [data-c]', a => a.map(e => e.dataset.c));
  for (const id of ids) if (id !== 'shopcam') await pg.$eval(`#al_cams [data-c="${id}"]`, e => e.click());
  if (!(await pg.$eval('#al_tgo', e => e.open))) await pg.click('#al_tgo summary');
  await pg.fill('#al_tok', '123456:' + 'A'.repeat(35)); await pg.fill('#al_chat', '-100555');
  await pg.click('#al_save'); await sleep(600);
  const body = JSON.parse(await lastBody('/api/alerts') || '{}');
  ok(body.down_on === true && body.down_min === 15 && body.people_on === true && body.people_gap === 5 && body.people_hours === '22:00-06:00',
    'Lưu: bật báo mất kết nối 15 phút, có người 22:00-06:00, chờ 5 phút');
  ok(JSON.stringify(body.people_cams) === '["shopcam"]', 'Lưu: chỉ camera đã chọn');
  ok(body.tg_token === '123456:' + 'A'.repeat(35) && body.tg_chat === '-100555', 'Lưu: gửi token + chat_id ghi đè');
  ok(await pg.$eval('#al_tok', e => e.value) === '' && /Đã đặt token riêng/.test(await pg.$eval('#al_tok', e => e.placeholder)) && await vis(pg, '#al_tokclr'),
    'sau khi lưu: xoá ô token, báo "đã đặt", có nút Bỏ token riêng');
  ok(/bot riêng/.test(await txt(pg, '#al_tg')) && /mất kết nối, có người/.test(await txt(pg, '#sm_alert')), 'trạng thái: bot riêng; tóm tắt: mất kết nối, có người');
  await pg.click('#al_save'); await sleep(500);
  ok(!('tg_token' in JSON.parse(await lastBody('/api/alerts') || '{}')), 'lưu lại khi ô token trống: không gửi token (giữ token cũ)');
  // gửi thử (giả)
  await pg.click('#al_test'); await sleep(600);
  ok((await log()).includes('POST /api/alerts/test') && /Đã gửi tin thử/.test(await txt(pg, '#al_testst')), 'Gửi thử: báo đã gửi');
  await fetch(BASE + '_tgbad');
  await pg.click('#al_test'); await sleep(600);
  ok(/chat not found/.test(await txt(pg, '#al_testst')), 'Gửi thử lỗi: hiện lý do');
  await pg.click('#al_tokclr'); await sleep(600);
  ok(JSON.parse(await lastBody('/api/alerts') || '{}').tg_token_clear === true && !(await vis(pg, '#al_tokclr')) && /telegram.ini/.test(await txt(pg, '#al_tg')),
    'Bỏ token riêng: quay về bot telegram.ini');
  // mở lại trang: cài đặt đã lưu hiện đúng
  await pg.reload(); await sleep(1500); await pg.evaluate(() => { go('set'); spShow('alert', false); }); await sleep(600);
  ok(await pg.$eval('#al_down', e => e.checked) && await pg.$eval('#al_ppl', e => e.checked) && await pg.$eval('#al_h1', e => e.value) === '22:00'
    && !(await pg.$eval('#al_all', e => e.checked)) && await pg.$eval('#al_cams [data-c="shopcam"]', e => e.checked) && !(await pg.$eval('#al_cams [data-c="sidecam"]', e => e.checked)),
    'mở lại: hiện đúng cài đặt đã lưu');
  if (W <= 720) await pg.screenshot({ path: `${process.argv[2] || '/tmp'}/${tag}-alerts-set.png`, fullPage: true }).catch(() => {});
  ok(!errs.length, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();
}

async function viewer(b) {
  console.log('--- người xem ---');
  await fetch(BASE + '_clear'); await fetch(BASE + '_role?viewer'); await fetch(BASE + '_down?shopcam,tri');
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
  const pg = await ctx.newPage(); const errs = [];
  pg.on('pageerror', e => errs.push(e.message));
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'live'; }); await pg.reload(); await sleep(1500);
  ok(await vis(pg, '#downlive') && (await txt(pg, '#downlive')) === 'Mất kết nối: Tiệm (từ 18/12 07:50)', 'người xem: chỉ thấy camera được xem bị mất (không thấy "Ba góc")');
  await pg.evaluate(() => go('set')); await sleep(300);
  ok(!(await vis(pg, '#smenu [data-sp=alert]')), 'người xem: không có mục Thông báo');
  ok(!(await log()).includes('GET /api/alerts'), 'người xem: không hỏi cài đặt cảnh báo');
  ok(!errs.length, 'không lỗi JS (người xem): ' + errs.join(' | '));
  await fetch(BASE + '_role'); await fetch(BASE + '_clear');
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'pc');
    await run(b, 390, 844, 'phone');
    await viewer(b);
  } finally { await b.close(); }
  console.log(fails ? `CÓ ${fails} LỖI` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
