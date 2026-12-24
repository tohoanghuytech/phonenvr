// Bảo vệ ổ 3 mức (22/12): cảnh báo trên đầu chỉ khi dùng vùng đệm / dưới 10 GB; Cài đặt > Ghi hình: giữ trống + vùng đệm;
// Cài đặt > Thông báo: báo bộ nhớ PhoneNVR. Server giả (mock/server.py). node tests/ui_guard.js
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
  const warn = async () => (await vis(pg, '#warn')) ? await txt(pg, '#warn') : '';

  ok(!/Bộ nhớ/.test(await warn()), 'còn nhiều chỗ: không cảnh báo bộ nhớ');
  await fetch(BASE + '_disk?free=14.2');
  await pg.evaluate(() => refresh()); await sleep(500);
  ok(!/Bộ nhớ/.test(await warn()), '14,2 GB (dưới mức giữ trống, PhoneNVR đang xoá dần bản đã lên Drive): KHÔNG cảnh báo');
  await fetch(BASE + '_disk?free=13.6&wait=1');
  await pg.evaluate(() => refresh()); await sleep(500);
  let w = await warn();
  ok(/chờ tải lên Drive/.test(w) && /13 GB/.test(w), 'đang dùng vùng đệm: cảnh báo chờ Drive: ' + w);
  await fetch(BASE + '_disk?free=9.5&wait=0&low=1');
  await pg.evaluate(() => refresh()); await sleep(500);
  w = await warn();
  ok(/dưới mức tối thiểu 10 GB/.test(w), 'dưới sàn: cảnh báo đỏ: ' + w);

  // ---- Cài đặt > Ghi hình: giữ trống + vùng đệm ----
  await pg.evaluate(() => { go('set'); spShow('rec', false); }); await sleep(500);
  ok(await vis(pg, '#s_buf'), 'có ô vùng đệm');
  ok((await pg.$eval('#s_min', e => e.value)) === '15' && (await pg.$eval('#s_buf', e => e.value)) === '2', 'giá trị mặc định 15 / 2');
  ok(/tối thiểu 10 GB/.test(await pg.$eval('#s_buf', e => e.parentElement.textContent)), 'chú thích nói rõ sàn 10 GB');
  await pg.fill('#s_min', '16'); await pg.fill('#s_buf', '3');
  await pg.click('#s_save'); await sleep(500);
  const sb = JSON.parse(await lastBody('/api/settings') || '{}');
  ok(sb.min_free_gb === 16 && sb.guard_buffer_gb === 3, 'Lưu gửi min_free_gb + guard_buffer_gb: ' + JSON.stringify({ m: sb.min_free_gb, b: sb.guard_buffer_gb }));

  // ---- Cài đặt > Thông báo: báo bộ nhớ ----
  await pg.evaluate(() => { go('set'); spShow('alert', false); }); await sleep(600);
  ok(await vis(pg, '#al_disk'), 'có công tắc báo bộ nhớ PhoneNVR');
  ok(!(await pg.$eval('#al_disk', e => e.checked)), 'mặc định tắt');
  await pg.$eval('#al_disk', e => e.click());
  await pg.click('#al_save'); await sleep(500);
  const ab = JSON.parse(await lastBody('/api/alerts') || '{}');
  ok(ab.disk_on === true, 'Lưu gửi disk_on: true');
  await pg.evaluate(() => go('set')); await sleep(300);
  ok(/bộ nhớ/.test(await txt(pg, '#sm_alert')), 'tóm tắt có "bộ nhớ": ' + await txt(pg, '#sm_alert'));
  ok(errs.length === 0, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();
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
