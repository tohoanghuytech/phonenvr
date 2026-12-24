// Màn hình quan sát (tablet / TV) + số cột 4–5 + camera nhiều nhóm trên lưới Trực tiếp. Chạy trên server giả (mock/server.py).
// node tests/ui_wall.js [thư mục ảnh]
const { chromium } = require('playwright');
const OUT = process.argv[2] || '/tmp/uiwall';
require('fs').mkdirSync(OUT, { recursive: true });
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';

// mọi ô đang hiện nằm gọn trong màn hình, không chồng lên nhau
const fitInfo = pg => pg.evaluate(() => {
  const ts = [...document.querySelectorAll('#grid .tile')].filter(t => getComputedStyle(t).display !== 'none');
  const r = ts.map(t => t.getBoundingClientRect());
  const inside = r.every(b => b.top >= -1 && b.left >= -1 && b.bottom <= innerHeight + 1 && b.right <= innerWidth + 1);
  let overlap = false;
  for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++) {
    const a = r[i], b = r[j]; if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) overlap = true; }
  return { n: ts.length, inside, overlap, cols: +getComputedStyle(document.querySelector('#grid')).getPropertyValue('--cols'),
    ids: ts.map(t => t.id), minW: Math.min(...r.map(b => b.width)) };
});

async function run(b, W, H, tag, touch) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: touch });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  await pg.goto(BASE);
  await pg.evaluate(() => { localStorage.clear(); localStorage.maxlive = '16'; });
  await pg.reload(); await sleep(2000);
  const narrow = W <= 720;

  // ---- nhóm: camera Tiệm thuộc cả Tiệm và Nhà ----
  const chips = await pg.$$eval('#lgroups .chip', es => Object.fromEntries(es.map(e => [e.dataset.g, +e.querySelector('small').textContent])));
  ok(chips['Nhà'] === 3 && chips['Tiệm'] === 2 && chips[''] === 8, 'chip nhóm: Nhà 3 (có camera Tiệm), Tiệm 2, Tất cả 8: ' + JSON.stringify(chips));
  await pg.click('#lgroups .chip[data-g="Nhà"]'); await sleep(500);
  ok((await pg.$$eval('#grid .tile', ts => ts.map(t => t.dataset.id))).join() === 'shopcam,nha4,nha5', 'nhóm Nhà: có camera Tiệm (thuộc 2 nhóm) + Nhà 4, Nhà 5');
  await pg.click('#lgroups .chip[data-g=""]'); await sleep(500);

  // ---- số cột 1–5 ----
  ok((await pg.$$('#cols [data-c]')).length === 6, 'thanh số cột có 1–5 + camera chính');
  const vis45 = await pg.$$eval('#cols .c45', es => es.map(e => getComputedStyle(e).display !== 'none'));
  ok(vis45.length === 2 && vis45.every(v => v === !narrow), narrow ? 'điện thoại: ẩn nút 4, 5 cột' : 'màn rộng: có nút 4, 5 cột');
  if (!narrow) {
    for (const n of [4, 5]) {
      await pg.click(`#cols [data-c="${n}"]`); await sleep(300);
      ok(+(await pg.$eval('#grid', g => getComputedStyle(g).getPropertyValue('--cols'))) === n && await pg.$eval(`#cols [data-c="${n}"]`, e => e.classList.contains('on')), `${n} cột`);
    }
    ok(await pg.evaluate(() => localStorage.cols) === '5', 'nhớ số cột 5');
  } else {
    await pg.evaluate(() => { localStorage.cols = '5'; COLS = 5; applyCols(); });
    ok(+(await pg.$eval('#grid', g => getComputedStyle(g).getPropertyValue('--cols'))) <= 3, 'điện thoại: đã chọn 5 cột (máy khác) thì vẫn tối đa 3');
  }

  // ---- vào màn hình quan sát: dừng 1 ô trước, camera "Một luồng" mất kết nối không ảnh hưởng (chỉ xem) ----
  await pg.evaluate(() => { PAUSED.add('nha5'); savePaused(); syncLive(); });
  ok(await pg.$eval('#gfull', e => getComputedStyle(e).display !== 'none'), 'nút màn hình quan sát luôn hiện');
  await pg.click('#gfull'); await sleep(800);
  ok(await pg.evaluate(() => document.body.classList.contains('wall') && localStorage.wall === '1'), 'bấm nút: vào màn hình quan sát, nhớ lại');
  const hid = await pg.evaluate(() => ['.side', '#btabs', '#t-live > .hdr', '#livecount'].map(s => getComputedStyle(document.querySelector(s)).display));
  ok(hid.every(d => d === 'none'), 'ẩn cột trái, thanh dưới, đầu trang, dòng đếm: ' + hid.join(','));
  let f = await fitInfo(pg);
  ok(!f.ids.some(i => i.startsWith('tile_nha5')), 'ô đã dừng (Nhà 5) không hiện trên màn quan sát');
  ok(f.n >= 4 && f.n === await pg.evaluate(() => wallCams().reduce((a, c) => a + (c.split && viewsOf(c) > 1 ? viewsOf(c) : 1), 0)) && f.inside && !f.overlap, `mọi ô đang phát nằm gọn trong màn hình, không chồng nhau (${f.n} ô, ${f.cols} cột)`);
  ok(await pg.evaluate(() => Math.abs(document.querySelector('#grid').getBoundingClientRect().height - innerHeight) < 2), 'lưới cao đúng bằng màn hình');
  ok(await pg.$eval('#wbar', e => !e.classList.contains('hidden')) && /camera · \d cột/.test(await pg.$eval('#wnote', e => e.textContent)), 'thanh nút hiện lúc vào: ' + await pg.$eval('#wnote', e => e.textContent));
  await pg.screenshot({ path: `${OUT}/${tag}-wall.png` });
  // tự chọn số cột: so với mọi số cột khác, ô (16:9) không nhỏ hơn
  const auto = await pg.evaluate(() => { const g = document.querySelector('#grid'), now = +getComputedStyle(g).getPropertyValue('--cols');
    const W = innerWidth, H = innerHeight, area = wallCams().reduce((a, c) => a + viewsOf(c), 0); const sc = c => { const r = Math.ceil(area / c); return Math.min((W - 2 * (c - 1)) / c, (H - 2 * (r - 1)) / r * 16 / 9); };
    return { now, best: [1, 2, 3, 4, 5, 6].every(c => sc(now) >= sc(c) - 0.6) }; });
  ok(auto.best, `Tự động: ${auto.now} cột cho hình to nhất`);

  // camera ghi hình mất kết nối: bỏ khỏi màn quan sát; có lại thì hiện lại
  await pg.evaluate(() => { ST.cams.find(c => c.id === 'nha4').online = false; updateTiles(); }); await sleep(200);
  f = await fitInfo(pg);
  ok(!f.ids.includes('tile_nha4') && f.n >= 3 && f.inside && !f.overlap, 'camera ghi hình mất kết nối: bỏ khỏi màn, xếp lại vừa màn hình ' + JSON.stringify(f));
  await pg.evaluate(() => { ST.cams.find(c => c.id === 'nha4').online = true; updateTiles(); }); await sleep(200);
  ok((await fitInfo(pg)).ids.includes('tile_nha4'), 'có kết nối lại: hiện lại');
  // trình duyệt không giải mã được: bỏ; đang thử lại lâu (> 20 giây): bỏ 2 phút
  await pg.evaluate(() => { LIVE.shopcam = LIVE.shopcam || {}; LIVE.shopcam.state = 'codec'; wallWatch(); }); await sleep(200);
  ok(!(await fitInfo(pg)).ids.includes('tile_shopcam'), 'trình duyệt không giải mã được: bỏ khỏi màn quan sát');
  await pg.evaluate(() => { const L = LIVE.solo || (LIVE.solo = {}); L.state = 'lost'; L.at = Date.now() - 25000; wallWatch(); }); await sleep(200);
  ok(!(await fitInfo(pg)).ids.includes('tile_solo') && await pg.evaluate(() => WOUT.solo - Date.now() > 100000), 'mất kết nối quá 20 giây: tạm bỏ 2 phút');
  await pg.evaluate(() => { WOUT.solo = Date.now() - 1; wallWatch(); }); await sleep(1500);
  ok((await fitInfo(pg)).ids.includes('tile_solo'), 'hết 2 phút: hiện lại để thử');

  // ---- phím / remote TV ----
  await pg.keyboard.press('3'); await sleep(200);
  ok((await fitInfo(pg)).cols === 3 && await pg.$eval('#wcols [data-w="3"]', e => e.classList.contains('on')), 'phím 3: 3 cột');
  f = await fitInfo(pg); ok(f.inside && !f.overlap, '3 cột: vẫn gọn trong màn hình');
  await pg.keyboard.press('0'); await sleep(200);
  ok(await pg.$eval('#wcols [data-w="0"]', e => e.classList.contains('on')) && await pg.evaluate(() => localStorage.wcols) === '0', 'phím 0: Tự động');
  await pg.keyboard.press('ArrowRight'); await sleep(600);
  const g1 = await pg.evaluate(() => LGROUP);
  ok(g1 !== '' && (await pg.$eval('#wgroups .chip.on', e => e.dataset.g)) === g1, 'phím →: sang nhóm kế (' + g1 + ')');
  await pg.keyboard.press('ArrowLeft'); await sleep(600);
  ok(await pg.evaluate(() => LGROUP) === '', 'phím ←: về Tất cả');
  // chọn nhóm trên thanh nút
  await pg.evaluate(() => wbarShow());
  await pg.click('#wgroups .chip[data-g="Nhà"]'); await sleep(700);
  f = await fitInfo(pg);
  ok(f.ids.join() === 'tile_shopcam,tile_nha4' || f.ids.join() === 'tile_nha4', 'nhóm Nhà trên màn quan sát: chỉ camera đang phát (Nhà 5 đã dừng): ' + f.ids.join());
  ok(f.inside && f.minW > W / 3, 'ít camera: ô to ra cho vừa màn hình');
  await pg.click('#wgroups .chip[data-g=""]'); await sleep(600);
  if (!touch) await pg.mouse.move(W - 5, H - 5);

  // không tự dừng khi để yên ở màn quan sát
  await pg.evaluate(() => { IDLEMIN = 1; LASTACT = Date.now() - 5 * 60000; }); await sleep(16000);
  ok(await pg.evaluate(() => !IDLE), 'không tự dừng vì không chạm khi đang ở màn quan sát');
  // thanh nút tự ẩn
  ok(await pg.$eval('#wbar', e => e.classList.contains('hidden')), 'thanh nút tự ẩn sau vài giây');
  if (touch) { await pg.tap('#grid', { position: { x: 30, y: H - 30 } }); } else { await pg.mouse.move(W / 2, H / 2); await pg.mouse.move(W / 2 + 40, H / 2 + 30); }
  await sleep(200);
  ok(await pg.$eval('#wbar', e => !e.classList.contains('hidden')), touch ? 'chạm: hiện thanh nút' : 'rê chuột: hiện thanh nút');

  // ---- mở lại trang: vào lại màn quan sát ----
  await pg.reload(); await sleep(2000);
  ok(await pg.evaluate(() => document.body.classList.contains('wall')), 'mở lại trang: vẫn ở màn hình quan sát');
  f = await fitInfo(pg); ok(f.inside && f.n >= 8, 'mở lại: lưới vừa màn hình');
  // thoát
  await pg.evaluate(() => wbarShow()); await pg.click('#wexit'); await sleep(500);
  ok(await pg.evaluate(() => !document.body.classList.contains('wall') && localStorage.wall === ''), 'nút Thoát: về lưới thường');
  ok(await pg.$eval('#t-live > .hdr', e => getComputedStyle(e).display !== 'none') && (await fitInfo(pg)).ids.includes('tile_nha5'), 'lưới thường: hiện lại đầu trang và ô đã dừng');
  await pg.click('#gfull'); await sleep(400);
  await pg.keyboard.press('Escape'); await sleep(400);
  ok(await pg.evaluate(() => !document.body.classList.contains('wall')), 'Esc: thoát màn quan sát');
  await pg.click('#gfull'); await sleep(400);
  await pg.evaluate(() => go('play')); await sleep(400);
  ok(await pg.evaluate(() => !document.body.classList.contains('wall') && TAB === 'play'), 'sang trang khác: tự thoát màn quan sát');
  ok(errs.length === 0, 'không lỗi JS' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'tablet', true);      // Teclast M50 ngang (CSS px)
    await run(b, 1920, 1080, 'tv', false);
    await run(b, 390, 844, 'iphone', true);
  } finally { await b.close(); }
  console.log(fails ? `CÓ ${fails} LỖI` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
