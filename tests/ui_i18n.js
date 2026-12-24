// Ngôn ngữ: giao diện tiếng Anh không còn chữ Việt, đổi ngôn ngữ, tên người dùng đặt không bị dịch.
// Server giả (mock/server.py). node tests/ui_i18n.js [thư mục ảnh]
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/', OUT = process.argv[2] || '/tmp';
// chữ Việt còn thấy trên màn hình, trừ tên camera / nhóm / người dùng (và ô có translate="no")
const left = pg => pg.evaluate(async () => {
  const st = await (await fetch('/api/status')).json(), names = st.cams.flatMap(c => [c.name, ...(c.groups || [])]).sort((a, b) => b.length - a.length);
  const VN = /[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]/i, out = [];
  const chk = s => { let x = s; names.forEach(n => { x = x.split(n).join(''); }); if (VN.test(x)) out.push(s.trim().slice(0, 90)); };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const p = w.currentNode.parentElement; if (!/^(SCRIPT|STYLE|TEXTAREA)$/.test(p.tagName) && !p.closest('[translate="no"]')) chk(w.currentNode.data); }
  document.querySelectorAll('[title],[placeholder],[aria-label]').forEach(e => { if (!e.closest('[translate="no"]')) ['title', 'placeholder', 'aria-label'].forEach(a => e.getAttribute(a) && chk(e.getAttribute(a))); });
  return [...new Set(out)];
});

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: W <= 720 });
  const pg = await ctx.newPage(), errs = [];
  pg.on('pageerror', e => errs.push(e.message)); pg.on('dialog', d => d.accept());
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'live'; localStorage.uilang = 'en'; }); await pg.reload(); await sleep(1500);
  ok(await pg.evaluate(() => I18N.lang === 'en' && document.documentElement.lang === 'en' && !document.documentElement.style.visibility), 'tiếng Anh, trang hiện ra');
  ok(await pg.$eval('#tile_shopcam', e => /Tiệm/.test(e.textContent)), 'tên camera giữ nguyên');
  const shot = n => pg.screenshot({ path: `${OUT}/${tag}-en-${n}.png` }).catch(() => {});
  const see = async n => {
    const l = await left(pg); ok(!l.length, `${n}: không còn chữ Việt ${l.length ? JSON.stringify(l.slice(0, 12)) : ''}`);
    ok(await pg.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), n + ': không tràn ngang'); await shot(n); };
  await see('live');
  for (const t of ['play', 'ev', 'sys', 'set']) {
    await pg.evaluate(t => go(t), t); await sleep(900); ok(await pg.evaluate(() => TAB) === t, 'mở tab ' + t); await see(t);
  }
  await pg.evaluate(() => go('set')); await sleep(200);
  for (const s of await pg.$$eval('[data-sp]', e => [...new Set(e.map(x => x.dataset.sp))].filter(Boolean))) {
    await pg.evaluate(s => spShow(s, false), s); await sleep(350); await see('set-' + s);
  }
  await pg.evaluate(() => spShow('cams', false)); await pg.evaluate(() => editCam('shopcam')); await sleep(400);
  await see('editcam'); await pg.click('#f_advgo'); await sleep(300); await see('editcam-adv');
  await pg.evaluate(() => document.querySelector('#dlg').close());
  // đổi ngôn ngữ trong Cài đặt: tải lại trang, lưu cho cả server
  await pg.evaluate(() => { const s = document.querySelector('#o_lang'); s.value = 'vi'; s.dispatchEvent(new Event('change')); }); await sleep(1800);
  ok(await pg.evaluate(() => I18N.lang === 'vi' && /Trực tiếp/.test(document.body.textContent)), 'đổi về tiếng Việt');
  const log = await (await fetch(BASE + '_log')).json();
  ok(log.some(x => x.startsWith('BODY /api/settings') && /"lang": ?"vi"/.test(x)), 'quản trị đổi: gửi lang cho server');
  ok(!errs.length, 'không lỗi JS ' + errs.slice(0, 3).join(' | '));
  await ctx.close();
}
(async () => {
  const b = await chromium.launch();
  await run(b, 390, 844, 'phone'); await run(b, 1280, 900, 'pc');
  await b.close(); process.exit(fails ? 1 : 0);
})();
