// Kiểm tra giao diện v3 trên server giả: 5 màn, ở 390x844 (iPhone) và 1280x800 (máy tính)
const { chromium } = require('playwright');
const OUT = process.argv[2] || '/tmp/uiv3';
require('fs').mkdirSync(OUT, { recursive: true });
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const wheps = async () => (await log()).filter(x => x.startsWith('POST /api/whep/')).map(x => x.slice(15));

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, acceptDownloads: true, hasTouch: W < 700 });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  const resp = await pg.goto(BASE);
  ok(resp.status() === 200, 'trang trả 200');
  await pg.evaluate(() => localStorage.clear());
  await pg.reload(); await sleep(2500);
  const phone = W <= 720;
  // ---- điều hướng ----
  ok(await pg.$eval('.side', e => getComputedStyle(e).display !== 'none') === !phone, phone ? 'iPhone: ẩn cột trái' : 'máy tính: có cột trái');
  ok(await pg.$eval('#btabs', e => getComputedStyle(e).display !== 'none') === phone, phone ? 'iPhone: có thanh dưới' : 'máy tính: không có thanh dưới');
  ok((await pg.$$eval('#btabs [data-tab]', bs => bs.map(b => b.dataset.tab))).join() === 'live,play,ev,set', 'thanh dưới 4 mục: Trực tiếp, Xem lại, Sự kiện, Cài đặt');
  ok((await pg.$$eval('#sidenav [data-tab]', bs => bs.map(b => b.dataset.tab))).join() === 'live,play,ev,sys,set', 'cột trái 5 mục');
  ok(/camera trực tuyến/.test(await pg.$eval('#sstat', e => e.textContent)), 'ô trạng thái đáy cột trái: ' + (await pg.$eval('#sstat', e => e.textContent.replace(/\s+/g, ' ').trim())));
  ok(!(await pg.$eval('#warn', e => e.classList.contains('hidden'))) && /rút sạc/.test(await pg.$eval('#warn', e => e.textContent)), 'cảnh báo rút sạc hiện ở đầu trang');
  // ---- trực tiếp ----
  ok(await pg.$eval('#gstream button.on', e => e.dataset.s) === 'sub', 'lưới mặc định SD');
  let w = await wheps();
  ok(w.includes('shopcam_alt') && !w.includes('shopcam'), 'lưới SD dùng path phụ: ' + w.join(','));
  ok(await pg.$eval('#cols button.on', e => e.dataset.c) === (phone ? '1' : '2'), 'số cột mặc định ' + (phone ? 1 : 2));
  ok((await pg.$$('#lgroups .chip')).length >= 3, 'chip nhóm thật');
  const nt = (await pg.$$('#grid .tile')).length;
  ok(nt === 10, 'hiện hết camera, camera 3 góc tách thành 3 ô (không phân trang): ' + nt + ' ô');
  ok(await pg.$eval('#tile_shopcam .tq', e => e.textContent) === 'SD', 'nhãn SD/HD góc trên phải');
  ok(await pg.$eval('#tile_tri_2 .nm', e => e.textContent) === 'Ba góc · Góc 3', 'ô tách ghi Góc 3');
  await pg.evaluate(() => { PLAST.shopcam = Date.now() - 3 * 6e4; updatePeople(); });
  ok(/Có người · 3 phút trước/.test(await pg.$eval('#tile_shopcam .mb', e => e.classList.contains('hidden') ? '' : e.textContent)), 'nhãn "Có người · 3 phút trước"');
  if (phone) {   // màn cảm ứng: ô đang phát chỉ hiện hình, chạm 1 lần mới hiện tên + "Có người" + nút
    const vis = () => pg.$eval('#tile_shopcam', t => ['.tl', '.mb', '.tq'].map(q => getComputedStyle(t.querySelector(q)).opacity).join());
    await pg.evaluate(() => { document.documentElement.classList.add('touch'); const t = document.querySelector('#tile_shopcam'); t.classList.add('live'); t.classList.remove('show'); }); await sleep(400);
    const v0 = await vis();
    await pg.evaluate(() => showCtl('shopcam')); await sleep(400);
    const v1 = await vis();
    ok(v0 === '0,0,0' && v1 === '1,1,1', `cảm ứng: tên/Có người/SD ẩn khi đang phát (${v0}), chạm thì hiện (${v1})`);
    await pg.evaluate(() => { document.documentElement.classList.remove('touch'); document.querySelector('#tile_shopcam').classList.remove('show'); });
  }
  await pg.click('#cols [data-c="3"]'); await sleep(300);
  ok(await pg.$eval('#grid', e => getComputedStyle(e).gridTemplateColumns.split(' ').length) === 3, 'chọn 3 cột');
  await pg.screenshot({ path: `${OUT}/${tag}-1-live.png` });
  await pg.click(`#cols [data-c="${phone ? 1 : 2}"]`); await sleep(300);
  // chặn zoom trang
  ok(/maximum-scale=1/.test(await pg.$eval('meta[name=viewport]', e => e.content)) && await pg.$eval('html', e => getComputedStyle(e).touchAction) === 'manipulation', 'chặn zoom: viewport maximum-scale=1 + touch-action manipulation');
  if (await pg.evaluate(() => matchMedia('(pointer:coarse)').matches)) ok(await pg.$eval('#pcamsel', e => getComputedStyle(e).fontSize) === '16px', 'ô chọn camera 16px (iPhone không tự phóng to khi chạm)');
  // bố cục camera chính
  const first = () => pg.$eval('#grid .tile', e => e.dataset.id);
  const f0 = await first(), L0 = await pg.evaluate(() => Object.keys(LIVE).sort().join());
  await pg.click('#cols [data-c="m"]'); await sleep(400);
  const mg = await pg.evaluate(() => { const g = document.querySelector('#grid'), t = g.querySelector('.tile.lmain'), o = g.querySelector('.tile:not(.lmain)');
    return { has: g.classList.contains('hasmain'), cols: getComputedStyle(g).gridTemplateColumns.split(' ').length, id: t && t.dataset.id, first: g.querySelector('.tile').dataset.id,
      tw: Math.round(t.getBoundingClientRect().width), gw: Math.round(g.getBoundingClientRect().width), ow: Math.round(o.getBoundingClientRect().width), on: document.querySelector('#cols [data-c="m"]').classList.contains('on') }; });
  ok(mg.has && mg.on && mg.cols === 2 && mg.id === mg.first && Math.abs(mg.tw - mg.gw) < 3 && mg.ow < mg.gw * 0.6, 'camera chính: chiếm 2 cột ở đầu, camera khác xếp 2 cột bên dưới: ' + JSON.stringify(mg));
  ok(await pg.evaluate(() => Object.keys(LIVE).sort().join()) === L0 || L0 === '', 'bật camera chính không ngắt các luồng đang phát');
  await pg.evaluate(() => { const t = document.querySelector('#tile_sidecam'); t.classList.add('show'); t.scrollIntoView(); });
  await pg.$eval('#tile_sidecam .tpin', e => e.click()); await sleep(400);
  ok(await first() === 'sidecam' && await pg.$eval('#tile_sidecam', e => e.classList.contains('lmain')) && await pg.$eval('#tile_sidecam .tpin', e => e.classList.contains('on')), 'nút ghim trên ô: đổi camera chính');
  ok(JSON.parse(await pg.evaluate(() => localStorage.lmain))[''] === 'sidecam', 'nhớ camera chính theo nhóm');
  await pg.screenshot({ path: `${OUT}/${tag}-1b-main.png` });
  await pg.click('#cols [data-c="m"]'); await sleep(400);
  ok(await first() === f0 && !(await pg.$eval('#grid', e => e.classList.contains('hasmain'))) && await pg.$eval('#grid', e => getComputedStyle(e).gridTemplateColumns.split(' ').length) === (phone ? 1 : 2), 'tắt camera chính: về thứ tự và số cột cũ');
  await pg.evaluate(() => scrollTo(0, 0)); await pg.evaluate(() => document.querySelector('main') && (document.querySelector('main').scrollTop = 0)); await sleep(500);
  // ô đang kết nối / thử lại: luôn có nút Dừng, bấm thì dừng và nhớ sau khi mở lại
  const cn = await pg.evaluate(() => { const t = [...document.querySelectorAll('#grid .tile.conn')].find(x => x.querySelector('.tpp')); if (!t) return null; t.scrollIntoView();
    const vis = e => !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0 && getComputedStyle(e.closest('.tctl')).opacity === '1';
    return { id: t.dataset.id, stop: vis(t.querySelector('.tpp')), snd: vis(t.querySelector('.snd')), title: t.querySelector('.tpp').title }; });
  ok(cn && cn.stop && !cn.snd && /Dừng/.test(cn.title), 'ô đang kết nối/thử lại: hiện sẵn nút Dừng (chỉ nút này): ' + JSON.stringify(cn));
  if (cn) {
    await pg.$eval(`#tile_${cn.id} .tpp`, e => e.click()); await sleep(400);
    ok(await pg.evaluate(id => PAUSED.has(id) && !LIVE[id] && JSON.parse(localStorage.tpaused).includes(id), cn.id), 'bấm Dừng ô đang kết nối: ngắt luồng, lưu lại');
    await pg.reload(); await sleep(2500);
    await pg.evaluate(id => document.querySelector('#tile_' + id).scrollIntoView(), cn.id); await sleep(800);
    ok(await pg.evaluate(id => PAUSED.has(id) && !LIVE[id] && document.querySelector('#tile_' + id).classList.contains('paused'), cn.id), 'mở lại ứng dụng: ô đó vẫn dừng');
    await pg.evaluate(id => { PAUSED.delete(id); savePaused(); syncLive(); scrollTo(0, 0); const m = document.querySelector('main'); if (m) m.scrollTop = 0; }, cn.id); await sleep(800);
  }
  // phát/dừng từng ô
  await pg.evaluate(() => { const t = document.querySelector('#tile_shopcam'); t.classList.add('show'); });
  await pg.$eval('#tile_shopcam .tpp', e => e.click()); await sleep(300);
  ok(await pg.evaluate(() => PAUSED.has('shopcam')) && /Đã dừng/.test(await pg.$eval('#tile_shopcam .msg', e => e.textContent)), 'bấm dừng từng ô');
  await pg.$eval('#tile_shopcam .tpp', e => e.click()); await sleep(300);
  ok(await pg.evaluate(() => !PAUSED.has('shopcam')), 'bấm phát lại ô');
  // ---- chống chớp đen khi luồng chập chờn ----
  const rt = await pg.evaluate(async () => {
    const o = {};
    localStorage['rtc265_a'] = String(Date.now() - 7 * 36e5); rtc265('a'); o.oldGone = !localStorage['rtc265_a'];
    localStorage['rtc265_a'] = String(Date.now()); o.keep = rtc265('a') === false && !!localStorage['rtc265_a'];
    o.other = rtc265('b') === rtcHas265(); o.global = localStorage.rtc265 === undefined; delete localStorage['rtc265_a'];
    const of = window.fetch; window.fetch = (u, x) => String(u).includes('/api/whep/') ? Promise.resolve(new Response(JSON.stringify({ error: "WebRTC doesn't support H265 streams with B-frames" }), { status: 400 })) : of(u, x);
    try { await rtcConnect('tricam', document.createElement('video'), () => {}, 0); o.bf = 'ok'; } catch (e) { o.bf = e.message; } window.fetch = of;
    HLSSTABLE.set('zz'); o.st = HLSSTABLE.has('zz'); localStorage['hlsst_zz'] = String(Date.now() - 25 * 36e5); o.stOld = !HLSSTABLE.has('zz'); delete localStorage['hlsst_zz'];
    const c = document.createElement('canvas'); c.width = 64; c.height = 36; const g = c.getContext('2d'); g.fillStyle = '#f00'; g.fillRect(0, 0, 64, 36);
    const v = document.createElement('video'); v.muted = true; v.srcObject = c.captureStream(10); document.body.appendChild(v); await v.play().catch(() => {});
    for (let i = 0; i < 20 && !(v.videoWidth && v.readyState >= 2); i++) { g.fillRect(0, 0, 64, 36); await new Promise(r => setTimeout(r, 100)); }
    freezeFrame(v); o.poster = /^data:image\/jpeg/.test(v.poster || ''); v.remove();
    return o; });
  ok(rt.oldGone && rt.keep && rt.other && rt.global, 'WebRTC lỗi chỉ nhớ cho riêng luồng đó (6 giờ), không kéo camera khác sang HLS: ' + JSON.stringify(rt));
  ok(rt.bf === 'codec', 'H.265 có B-frame (WebRTC không chở được): coi là lỗi codec -> chuyển HLS, không thử lại mãi: ' + rt.bf);
  ok(rt.st && rt.stOld, 'luồng từng lỗi LL-HLS: nhớ chế độ HLS ổn định 24 giờ');
  ok(rt.poster, 'giữ khung hình cuối làm ảnh nền khi luồng lỗi / nối lại (không màn đen)');
  // ---- xem 1 camera ----
  const before = (await wheps()).length;
  await pg.$eval('#tile_shopcam', e => e.click()); await sleep(1500);
  if (!(await pg.$('#focus'))) { await pg.$eval('#tile_shopcam', e => e.click()); await sleep(1500); }   // điện thoại: chạm đầu tiên chỉ hiện nút nếu ô đang phát
  ok(!!(await pg.$('#focus')) && await pg.$eval('#grid', e => getComputedStyle(e).display === 'none'), 'bấm ô: xem 1 camera lớn, ẩn lưới');
  w = (await wheps()).slice(before);
  ok(w.includes('shopcam'), 'màn 1 camera mặc định HD (luồng chính): ' + w);
  ok(!(await pg.$('#fstrip')), 'xem 1 camera: không còn dải các camera khác');
  await sleep(800);
  const fe = await pg.evaluate(() => ({ n: document.querySelectorAll('#fevlist .evc').length, h: (document.querySelector('.fevh') || {}).textContent || '', c: (document.querySelector('#fevlist') || {}).dataset?.c }));
  ok(fe.n > 0 && /Sự kiện hôm nay/.test(fe.h) && fe.c === '2', 'xem 1 camera: ảnh sự kiện hôm nay của camera, mặc định 2 cột: ' + JSON.stringify(fe));
  await pg.click('#fevcols'); await sleep(150);
  ok(await pg.$eval('#fevlist', e => e.dataset.c) === '3' && await pg.evaluate(() => localStorage.fevcol) === '3', 'đổi kiểu cột ảnh sự kiện (nhớ riêng)');
  await pg.click('#fevcols'); await sleep(150); await pg.click('#fevcols'); await sleep(150);
  if (phone) {
    // màn cảm ứng: chữ trên hình ẩn, chạm mới hiện
    await pg.evaluate(() => { document.documentElement.classList.add('touch'); document.querySelector('#fv').classList.remove('show'); }); await sleep(400);
    ok(await pg.$eval('#fv .tl', e => getComputedStyle(e).opacity) === '0', 'cảm ứng: tên camera trên hình lớn ẩn');
    const fvr = await pg.$eval('#fv', e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
    await pg.mouse.click(fvr[0], fvr[1]); await sleep(400);
    ok(await pg.$eval('#fv .tl', e => getComputedStyle(e).opacity) === '1', 'cảm ứng: chạm hình lớn thì hiện tên');
    await pg.evaluate(() => document.documentElement.classList.remove('touch'));
    const fs = await pg.evaluate(async () => { const s = document.querySelector('#fmore'), v = document.querySelector('#fv'), t0 = v.getBoundingClientRect().top;
      s.scrollTop = 9999; await new Promise(r => setTimeout(r, 200));
      return { more: s.scrollTop, main: document.querySelector('main').scrollTop, moved: Math.round(v.getBoundingClientRect().top - t0), sw: s.scrollWidth <= s.clientWidth + 1 }; });
    ok(fs.more > 0 && fs.main === 0 && fs.moved === 0 && fs.sw, 'iPhone: chỉ vùng PTZ + sự kiện cuộn, hình lớn đứng yên, không tràn ngang: ' + JSON.stringify(fs));
  }
  const btns = await pg.$$eval('.fbar', e => e[0].textContent);
  ok(/Lưới/.test(btns) && !!(await pg.$('#fst')) && !!(await pg.$('#fsnd')), 'có nút Lưới, SD/HD, tiếng, chụp, xem lại, toàn màn hình');
  await pg.click('#fst [data-w="sub"]'); await sleep(1200);
  ok(await pg.evaluate(() => localStorage.fst_shopcam) === 'sub' && await pg.$eval('#fst [data-w="sub"]', e => e.classList.contains('on')), 'đổi sang SD, nhớ theo camera');
  const fv = await pg.$eval('#fv', e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
  await pg.mouse.dblclick(fv[0], fv[1]); await sleep(200);
  ok(/scale\(2\.5\)/.test(await pg.$eval('#focus video', e => e.style.transform)), 'chạm đúp phóng 2.5x');
  await pg.screenshot({ path: `${OUT}/${tag}-2-focus.png` });
  await pg.mouse.dblclick(fv[0], fv[1]); await sleep(200);
  // ---- PTZ (camera shopcam giả có quay/zoom/preset) ----
  ok(await pg.$eval('#fptzb', e => !e.classList.contains('hidden') && e.classList.contains('on')) && await pg.$eval('#ptz', e => !e.classList.contains('hidden')), 'PTZ: camera có PTZ hiện nút điều khiển, bảng mở sẵn');
  ok((await pg.$$('#ptz .pad [data-x]')).length === 4 && (await pg.$$('#ptz [data-z]')).length === 2 && !!(await pg.$('#ptz [data-home]')), 'PTZ: 4 hướng + zoom ± + về gốc');
  ok((await pg.$$eval('#ppl .pp:not(#ppadd)', es => es.map(e => e.textContent.trim()))).join() === 'Cổng,Sân', 'PTZ: ô preset chọn nhanh');
  ok(await pg.$eval('#ppl .ppc[data-t="1"] img', e => e.complete && e.naturalWidth > 0) && !(await pg.$('#ppl .ppc[data-t="2"] img')), 'PTZ: preset có ảnh hiện ảnh (Cổng), chưa có ảnh hiện biểu tượng (Sân)');
  ok(/Chụp ảnh 1 vị trí/.test(await pg.$eval('#ppsnap', e => e.textContent)) && /trong camera: Preset1/.test(await pg.$eval('#ppl .pp[data-t="1"]', e => e.title)), 'PTZ: nút chụp ảnh vị trí chưa có ảnh; tên đặt lại ghi kèm tên trong camera');
  pg.once('dialog', d => d.dismiss()); await pg.click('#ppsnap'); await sleep(200);
  ok(!(await log()).some(x => /snapall/.test(x)), 'PTZ: chụp ảnh các vị trí: bấm Huỷ thì không làm gì');
  await fetch(BASE + '_clear');
  const hold = async sel => { const bb = await pg.$eval(sel, e => { e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
    await pg.mouse.move(bb[0], bb[1]); await pg.mouse.down(); await sleep(300); await pg.mouse.up(); await sleep(400); };
  await hold('#ptz [data-y="1"]');
  let pl = (await log()).filter(x => x.startsWith('BODY /api/ptz/shopcam')).map(x => x.slice(21));
  ok(pl.length === 2 && /"act": "move", "x": 0, "y": 0.5/.test(pl[0]) && /"stop"/.test(pl[1]), 'PTZ: giữ nút Lên = quay (tốc độ vừa), thả = dừng, gửi đúng thứ tự: ' + pl.join(' | '));
  await pg.click('#ptzspd [data-s="1"]'); await hold('#ptz [data-z="1"]');
  pl = (await log()).filter(x => x.startsWith('BODY /api/ptz/shopcam')).map(x => x.slice(21));
  ok(/"act": "move", "z": 1/.test(pl[2]) && /"stop"/.test(pl[3]) && await pg.evaluate(() => localStorage.ptzspd) === '1', 'PTZ: tốc độ Nhanh + giữ nút + = zoom: ' + pl.slice(2).join(' | '));
  await pg.click('#ppl .pp[data-t="2"]'); await sleep(300);
  ok((await log()).some(x => /"act": "goto", "token": "2"/.test(x)), 'PTZ: bấm preset Sân = quay tới vị trí đó');
  ok(await pg.$eval('#ppl .ppc[data-t="2"]', e => e.classList.contains('on') && !!e.querySelector('.spin')), 'PTZ: preset vừa quay tới được đánh dấu; chưa có ảnh -> đang chụp');
  await sleep(3000);
  ok(await pg.$eval('#ppl .ppc[data-t="2"] img', e => e.complete && e.naturalWidth > 0).catch(() => false), 'PTZ: máy chủ chụp xong -> tự hiện ảnh (hỏi lại sau vài giây)');
  ok(!(await pg.$('#ppsnap')), 'PTZ: mọi vị trí có ảnh: ẩn nút chụp ảnh các vị trí');
  await hold('#ptz [data-x="1"]');
  ok(!(await pg.$('#ppl .ppc.on')), 'PTZ: tự quay bằng tay: bỏ đánh dấu preset');
  pg.once('dialog', d => d.accept('Ban công')); await pg.click('#ppadd'); await sleep(400);
  ok((await log()).some(x => /"act": "set", "name": "Ban công"/.test(x)) && (await pg.$$eval('#ppl .pp', es => es.map(e => e.textContent.trim()))).includes('Ban công')
     && !!(await pg.$('#ppl .ppc[data-t="12"] .spin')), 'PTZ: lưu vị trí mới, hiện ngay (đang chụp ảnh)');
  await pg.click('#ppedit'); await sleep(200);
  ok((await pg.$$('#ppl .ppx')).length === 3 && !(await pg.$('#ppadd')) && await pg.$eval('#ppedit', e => e.textContent) === 'Xong', 'PTZ: Sửa: mỗi ô có Đổi tên / Chụp lại / Xoá');
  const nGo = (await log()).filter(x => /"goto"/.test(x)).length;
  await pg.click('#ppl .pp[data-t="1"]'); await sleep(200);
  ok((await log()).filter(x => /"goto"/.test(x)).length === nGo, 'PTZ: đang Sửa: bấm ô không quay camera');
  pg.once('dialog', d => d.accept('  Cổng trước ')); await pg.click('#ppl .ppc[data-t="1"] [data-a="ren"]'); await sleep(400);
  ok((await log()).some(x => /"act": "rename", "token": "1", "name": "Cổng trước"/.test(x)) && await pg.$eval('#ppl .ppc[data-t="1"] .pnm', e => e.textContent) === 'Cổng trước', 'PTZ: đổi tên (lưu trên PhoneNVR)');
  await pg.click('#ppl .ppc[data-t="2"] [data-a="snap"]'); await sleep(300);
  ok((await log()).some(x => /"act": "snap", "token": "2"/.test(x)) && !!(await pg.$('#ppl .ppc[data-t="2"] .spin')), 'PTZ: chụp lại ảnh 1 vị trí');
  pg.once('dialog', d => d.accept()); await pg.click('#ppl .ppc[data-t="12"] [data-a="del"]'); await sleep(400);
  ok((await log()).some(x => /"act": "remove", "token": "12"/.test(x)) && !(await pg.$$eval('#ppl .pp', es => es.map(e => e.textContent.trim()))).includes('Ban công'), 'PTZ: Sửa + nút Xoá = xoá vị trí');
  await pg.click('#ppedit'); await sleep(200);
  if (phone) await pg.screenshot({ path: `${OUT}/${tag}-2b-ptz.png` });
  await pg.click('#fptzb'); await sleep(200);
  ok(await pg.$eval('#ptz', e => e.classList.contains('hidden')), 'PTZ: bấm nút lần nữa ẩn bảng');
  await pg.evaluate(() => { const id = FID; closeFocus(true); openFocus(id); }); await sleep(800);
  ok(await pg.$eval('#ptz', e => !e.classList.contains('hidden')), 'PTZ: mở lại camera có PTZ thì bảng tự bật');
  await pg.click('#fevall'); await sleep(800);
  ok(await pg.evaluate(() => TAB === 'ev' && EVCAM === 'shopcam'), 'nút Tất cả: sang trang Sự kiện, lọc đúng camera');
  await pg.evaluate(() => { EVCAM = ''; localStorage.evcam = ''; go('live'); }); await sleep(800);
  if (!(await pg.$('#focus'))) { await pg.evaluate(() => openFocus('shopcam')); await sleep(800); }
  await pg.click('.fbar .ib'); await sleep(500);
  ok(!(await pg.$('#focus')) && await pg.$eval('#grid', e => getComputedStyle(e).display !== 'none'), 'nút Lưới: quay lại lưới');
  // ---- camera nhiều góc khi xem 1 camera: mỗi góc một khung (luồng giả 3 dải màu = 3 góc) ----
  {
    const fake = (h, cols) => pg.evaluate(([h, cols]) => { const c = document.createElement('canvas'); c.width = 640; c.height = h; const g = c.getContext('2d');
      const paint = () => cols.forEach((col, i) => { g.fillStyle = col; g.fillRect(0, i * h / cols.length, 640, h / cols.length); }); paint(); setInterval(paint, 40);
      const v = $('#fv video'); v.srcObject = c.captureStream(25); v.play(); }, [h, cols]);
    const cells = () => pg.evaluate(() => [...$$('#fv .fcell')].map(d => { const cv = d.querySelector('canvas'); if (!cv) return d.dataset.k + ':v';
      const p = cv.getContext('2d').getImageData(cv.width / 2 | 0, cv.height / 2 | 0, 1, 1).data; return d.dataset.k + ':' + [p[0], p[1], p[2]].map(x => x > 128 ? 1 : 0).join(''); }).join(' '));
    await pg.evaluate(() => openFocus('tri')); await sleep(900);
    ok(await pg.$eval('#fptzb', e => !e.classList.contains('hidden') && e.classList.contains('ld')), 'PTZ: camera trả lời chậm -> nút PTZ hiện mờ "đang hỏi camera"');
    await fake(1080, ['#e00000', '#00c000', '#0000e0']); await sleep(1500);
    ok(await pg.$eval('#fptzb', e => !e.classList.contains('hidden') && !e.classList.contains('ld') && e.classList.contains('on')) && !(await pg.$eval('#ptz', e => e.classList.contains('hidden'))), 'PTZ: có kết quả -> nút sáng, bảng tự mở');
    const L = await pg.evaluate(() => { const b = $('#fv').getBoundingClientRect(), c = [...$$('#fv .fcell')].map(x => x.getBoundingClientRect());
      return { w: b.width, vw: innerWidth, big: $('#fv .fcell').classList.contains('big'), c0: c[0].width, c1: c[1].width, c2: c[2].width, top: c[1].top - c[0].bottom }; });
    ok(L.big && Math.abs(L.c0 - L.w) < 2 && Math.abs(L.c1 - L.c2) < 2 && L.c1 < L.w * 0.6 && L.top >= 0 && (!phone || L.w === L.vw),
      '3 góc: hàng đầu góc lớn trải 2 cột, hàng dưới 2 góc' + (phone ? ', tràn ngang màn hình' : '') + ': ' + JSON.stringify(L));
    ok(await cells() === '0:v 1:010 2:001', '3 góc: khung lớn là video, góc 2/3 vẽ đúng phần hình: ' + await cells());
    await pg.click('#fv .fcell[data-k="2"]'); await sleep(800);
    ok(await cells() === '2:v 0:100 1:010' && !(await pg.evaluate(() => $('#fv video').paused)) && await pg.evaluate(() => localStorage.fbig_tri) === '2', 'bấm góc nhỏ: lên khung lớn, video không dừng, nhớ lựa chọn');
    if (phone) await pg.screenshot({ path: `${OUT}/${tag}-2c-tri.png` });
    await pg.evaluate(() => { closeFocus(); openFocus('tri'); }); await sleep(600);
    ok(await pg.$eval('#fv .fcell.big', e => e.dataset.k) === '2', 'mở lại: góc đã chọn vẫn ở khung lớn');
    await pg.evaluate(() => { closeFocus(); openFocus('dual'); }); await sleep(800); await fake(720, ['#e00000', '#00c000']); await sleep(1200);
    const D = await pg.evaluate(() => [...$$('#fv .fcell')].map(x => { const r = x.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width)]; }));
    ok(D.length === 2 && (phone ? D[0][0] === D[1][0] && D[1][1] > D[0][1] && D[0][2] === 390 : D[0][1] === D[1][1] && D[1][0] > D[0][0]),
      '2 góc: ' + (phone ? 'xếp dọc, rộng hết màn hình' : 'cạnh nhau (màn ngang)') + ': ' + JSON.stringify(D));
    ok(await cells() === '0:v 1:010', '2 góc: góc 2 vẽ đúng phần hình');
    await sleep(600);
    ok(await pg.$eval('#fptzb', e => e.classList.contains('hidden')) && await pg.$eval('#ptz', e => e.classList.contains('hidden')), 'camera không có PTZ (kiểu Yoosee): không hiện nút PTZ');
    if (phone) await pg.screenshot({ path: `${OUT}/${tag}-2d-dual.png` });
    await pg.evaluate(() => closeFocus()); await sleep(300);
  }
  // ---- xem lại ----
  await pg.click(phone ? '#btabs [data-tab=play]' : '#sidenav [data-tab=play]'); await sleep(1500);
  { const a = await pg.evaluate(() => { const last = SEGS[SEGS.length - 1], end = Math.min(Date.now(), last.t0 + last.dur * 1000), h0 = new Date(end); h0.setMinutes(0, 0, 0);
      const p = PSPANS.find(x => x.a >= +h0 && x.a < end); return { want: p ? Math.max(+h0, p.a - 2000) : +h0, got: autoStart(), cur }; });
    // server giả: video chỉ dài vài giây, không tua được -> kiểm điểm bắt đầu tính ra và đã bắt đầu phát
    ok(a.got === a.want && a.cur >= 0, 'mở Xem lại hôm nay: tự phát từ đầu giờ (hoặc lần có người đầu tiên trong giờ): ' + new Date(a.got).toTimeString().slice(0, 8)); }
  if (phone) {
    ok(await pg.$eval('#scrub', e => e.clientHeight) === 44, 'iPhone: thanh thời gian thấp (44px, trước 66px)');
    const hb = await pg.$eval('#t-play .hdr', e => [e.getBoundingClientRect().height, getComputedStyle(document.querySelector('#days')).display, getComputedStyle(document.querySelector('#pcams')).display, getComputedStyle(document.querySelector('#hourbox')).display]);
    ok(hb[0] < 64 && hb[1] === 'none' && hb[2] === 'none' && hb[3] === 'none', 'iPhone: tiêu đề + camera + ngày gom 1 hàng (chip ngày, chip camera, ô giờ ẩn): cao ' + hb[0]);
    ok(await pg.$eval('#pdaylab', e => e.textContent) === 'Hôm nay' && await pg.$eval('#pcamsel', e => e.value) === 'shopcam', 'nút ngày "Hôm nay", danh sách camera chọn sẵn');
    ok(/chưa ghi hình/.test(await pg.$eval('#pcamsel option[value="solo"]', e => e.textContent)), 'camera chỉ xem: ghi "(chưa ghi hình)" trong danh sách');
    ok((await pg.$$eval('.pctl button, .pctl a', bs => bs.filter(b => getComputedStyle(b).display !== 'none').length)) === 8 && await pg.$eval('.pctl', e => e.scrollWidth <= e.clientWidth + 1 && e.getBoundingClientRect().height < 48), 'iPhone: nút điều khiển 1 hàng (bỏ −10s/+10s/PiP)');
  } else {
    const days = await pg.$$eval('#days button', bs => bs.map(b => ({ t: b.textContent, on: b.classList.contains('on'), off: b.disabled })));
    ok(days[0].t === 'Hôm nay' && days[0].on && days.filter(d => !d.off).length === 2, 'chip ngày: Hôm nay chọn, 2 ngày có bản ghi');
    const solo = await pg.$eval('#pcams [data-c="solo"]', e => e.className + '|' + e.textContent);
    ok(/dim/.test(solo) && /Chưa ghi hình/.test(solo), 'camera chỉ xem: chip mờ "Chưa ghi hình"');
  }
  ok((await pg.$$('#evs .ecard')).length === 4 && (await pg.$$('#evs .ecard img')).length === 3, 'danh sách sự kiện trong ngày (4, 3 có ảnh)');
  await pg.evaluate(() => document.querySelector('#evs .ecard img').scrollIntoView({ block: 'center' })); await sleep(600);
  const iw = await pg.$eval('#evs .ecard img', e => [Math.round(e.getBoundingClientRect().width), Math.round(e.getBoundingClientRect().height), e.naturalWidth, e.naturalHeight]);
  ok(iw[0] >= (phone ? 150 : 340) && Math.abs(iw[1] / iw[0] - iw[3] / iw[2]) < 0.02, `ảnh sự kiện đủ to, đúng tỉ lệ (không cắt): ${iw[0]}x${iw[1]}`);
  if (phone) ok(await pg.$eval('#evs', e => getComputedStyle(e).gridTemplateColumns.split(' ').length) === 2, 'iPhone: ảnh sự kiện 2 cột');
  await pg.screenshot({ path: `${OUT}/${tag}-3a-evlist.png` });
  await pg.evaluate(() => toTop());
  await pg.click('#evs .ecard:last-child .eimgb'); await sleep(1500);
  ok(await pg.evaluate(() => cur >= 0 && !V.paused), 'bấm sự kiện: phát đúng đoạn');
  { await pg.evaluate(() => { window.__sk = []; const o = seekTo; window.seekTo = t => { __sk.push(t); return o(t); }; });
    await pg.click('#evs .ecard:last-child .eimgb'); await sleep(300);
    const r = await pg.evaluate(() => { const b = document.querySelector('#evs .ecard:last-child .eimgb'); return { a: +b.dataset.t, s: +b.dataset.s, k: __sk[0] }; });
    ok(r.s - r.a === 10000 && r.k === r.s, `bấm ảnh sự kiện: tua tới đúng lúc chụp ảnh (ảnh sau lúc bắt đầu ${(r.s - r.a) / 1000}s, tua tới ${((r.k - r.a) / 1000)}s)`); }
  ok(await pg.$eval('#clock', e => getComputedStyle(e).display) === 'none', 'không hiện giờ trên khung hình (camera đã in giờ)');
  await pg.$eval('#scrub', e => e.scrollIntoView({ block: 'center' })); await sleep(400);
  const sc = await pg.$eval('#scrub', e => { const r = e.getBoundingClientRect(); return [r.x, r.y + 20, r.width]; });
  await pg.mouse.move(sc[0] + sc[2] * 0.30, sc[1]); await pg.mouse.down(); await pg.mouse.move(sc[0] + sc[2] * 0.345, sc[1], { steps: 6 });
  ok(!(await pg.$eval('#sprev', e => e.classList.contains('hidden'))), 'kéo thanh: có ảnh xem trước');
  await pg.screenshot({ path: `${OUT}/${tag}-3-play-drag.png` });
  await pg.mouse.up(); await sleep(800);
  const t0 = await pg.evaluate(() => CT);
  await pg.click('#evprev'); await sleep(800);
  ok(await pg.evaluate(t => CT < t, t0), 'nút sự kiện trước');
  // đoạn giả chỉ dài vài giây: +10s vượt cuối đoạn thì sang đoạn sau
  await pg.evaluate(() => { V.pause(); V.currentTime = 0; }); await sleep(200);
  const c1 = await pg.evaluate(() => [cur, V.currentTime, V.duration]); await pg.$eval('#fwd', e => e.click()); await sleep(400);
  // server giả không hỗ trợ Range nên video không tua thật được: ghi lại giá trị nút gán cho currentTime
  const fw = await pg.evaluate(() => { let set = null; const ct = V.currentTime; Object.defineProperty(V, 'currentTime', { configurable: true, get: () => ct, set: v => { set = v; } });
    document.querySelector('#fwd').click(); delete V.currentTime; return [ct, set, cur]; });
  ok(fw[1] != null ? Math.abs(fw[1] - fw[0] - 10) < 0.01 : await pg.evaluate(c => cur === c + 1, fw[2]), '+10s: ' + JSON.stringify(fw));
  // chạm đúp trái / phải khung hình: lùi / tới 10 giây; giữa: phóng to
  { await pg.evaluate(() => { window._bf = []; window._ob = pbBack; window._of = pbFwd; pbBack = () => _bf.push('b'); pbFwd = () => _bf.push('f'); V.pause(); });
    const pr = await pg.$eval('#player', e => { e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.x, r.y + r.height / 2, r.width]; }); await sleep(300);
    await pg.mouse.dblclick(pr[0] + pr[2] * 0.15, pr[1]); await sleep(150);
    const lt = await pg.$eval('#dtl', e => e.classList.contains('on') && e.textContent);
    await sleep(1000); await pg.mouse.dblclick(pr[0] + pr[2] * 0.85, pr[1]); await sleep(150);
    const rt = await pg.$eval('#dtr', e => e.classList.contains('on') && e.textContent);
    ok(await pg.evaluate(() => _bf.join()) === 'b,f' && lt === '−10 giây' && rt === '+10 giây', `chạm đúp trái −10s, phải +10s (${lt} / ${rt})`);
    await sleep(1000); await pg.mouse.dblclick(pr[0] + pr[2] * 0.5, pr[1]); await sleep(150);
    ok(await pg.evaluate(() => _bf.length === 2 && PZ.s > 2), 'chạm đúp giữa: phóng to như cũ');
    await pg.evaluate(() => { PZ.reset(); pbBack = _ob; pbFwd = _of; }); }
  await pg.click('#spd'); ok(await pg.$eval('#spd', e => e.textContent) === '2×', 'tốc độ 2×'); await pg.click('#spd'); await pg.click('#spd'); await pg.click('#spd'); await pg.click('#spd');
  await pg.click('#zin'); ok(await pg.evaluate(() => VSPAN === 432e5), 'phóng to thanh thời gian');
  await pg.click('#zout');
  // bấm vạch cam = nhảy tới lúc có người
  await pg.evaluate(() => { VSPAN = 72e5; VW0 = PSPANS[2].a - 36e5; clampWin(); draw(); });   // 4 lần có người cách nhau vài phút: giãn thanh để bấm đúng vạch
  const hit = await pg.evaluate(() => { const r = SC.getBoundingClientRect(), p = PSPANS[2]; return [r.x + (p.a - VW0) / VSPAN * r.width + 1, r.y + 20, p.a]; });
  await pg.evaluate(() => { const o = seekTo; window._seek = null; seekTo = t => { window._seek = t; return o(t); }; });
  await pg.mouse.click(hit[0], hit[1]); await sleep(300);
  ok(await pg.evaluate(a => Math.abs(window._seek - (a - 2000)) < 1500 && cur === 1, hit[2]), 'bấm vạch cam: nhảy tới lúc có người (2 giây trước)');
  await pg.screenshot({ path: `${OUT}/${tag}-4-play.png`, fullPage: true });
  ok(await pg.evaluate(() => { V.pause(); CT = EVENTS[1].a + 500; evT = 0; renderEventsLite(); const on = [...document.querySelectorAll('#evs .ecard.on')]; return on.length === 1 && +on[0].dataset.t === EVENTS[1].a; }), 'thẻ đang phát được tô sáng');
  // ---- ảnh sự kiện toàn màn hình ----
  await pg.click('#evs .ecard .ezoom'); await sleep(1200);
  ok(!(await pg.$eval('#lbox', e => e.classList.contains('hidden'))) && /-s\d+\.jpg/.test(await pg.$eval('#lbimg', e => e.src)), 'nút phóng to: mở ảnh toàn màn hình');
  ok(await pg.evaluate(() => V.paused), 'mở ảnh: tạm dừng video');
  const lst = await pg.$eval('#lbstage', e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.width]; });
  ok(lst[2] >= W - 20, 'ảnh chiếm hết chiều ngang màn hình');
  await pg.mouse.click(lst[0] - 40, lst[1]); await sleep(120); await pg.mouse.click(lst[0] - 40, lst[1]); await sleep(300);
  ok(await pg.evaluate(() => LZ.z > 2), 'chạm 2 lần: phóng to để soi người');
  await pg.waitForTimeout(2500);
  await pg.screenshot({ path: `${OUT}/${tag}-4a-lightbox.png` });
  await pg.click('#lbnext'); await sleep(400);
  ok(await pg.evaluate(() => LBI === 1 && LZ.z === 1), 'nút › sang ảnh sự kiện sau');
  await pg.keyboard.press('Escape'); await sleep(300);
  ok(await pg.$eval('#lbox', e => e.classList.contains('hidden')), 'Esc: đóng ảnh');
  const ib = await pg.$eval('#evs .ecard .eimgb', e => { e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
  await sleep(500);
  const ib2 = await pg.$eval('#evs .ecard .eimgb', e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
  await pg.mouse.move(ib2[0], ib2[1]); await pg.mouse.down(); await sleep(800); await pg.mouse.up(); await sleep(300);
  ok(!(await pg.$eval('#lbox', e => e.classList.contains('hidden'))) && await pg.evaluate(() => V.paused), 'chạm giữ ảnh: mở toàn màn hình, không nhảy video');
  await pg.click('#lbx'); await sleep(300);
  ok(await pg.$eval('#lbox', e => e.classList.contains('hidden')), 'nút X: đóng ảnh');
  await pg.evaluate(() => toTop());
  // ---- báo "không giải mã được hình": chỉ khi thật sự không có khung hình ----
  const nopic = () => pg.evaluate(() => ({ on: PNOPIC, msg: document.querySelector('#pmsg').classList.contains('hidden') ? '' : document.querySelector('#pmsg').textContent }));
  await pg.evaluate(() => { V.muted = true; playSeg(0, 0); }); await sleep(8000);
  let np = await nopic();
  ok(!np.on && !/giải mã/.test(np.msg), 'có hình: không báo lỗi giải mã');
  // giống iPhone: requestVideoFrameCallback không được gọi nhưng video vẫn có hình
  await pg.evaluate(() => { V.requestVideoFrameCallback = () => 0; V.muted = true; V.dataset.src = ''; playSeg(0, 0); }); await sleep(8000);
  np = await nopic();
  ok(!np.on && !/giải mã/.test(np.msg), 'bộ đếm khung không chạy (như iPhone) nhưng có hình: không báo nhầm');
  // thật sự không có khung hình nào
  await pg.evaluate(() => { V.getVideoPlaybackQuality = () => ({ totalVideoFrames: 0, droppedVideoFrames: 0 }); Object.defineProperty(V, 'webkitDecodedFrameCount', { configurable: true, get: () => 0 }); V.dataset.src = ''; playSeg(0, 0); }); await sleep(8500);
  np = await nopic();
  ok(np.on && /giải mã/.test(np.msg), 'không có khung hình nào: báo không giải mã được');
  await pg.screenshot({ path: `${OUT}/${tag}-4b-nopic.png` });
  await pg.evaluate(() => { delete V.requestVideoFrameCallback; delete V.getVideoPlaybackQuality; delete V.webkitDecodedFrameCount; frameLoop(); }); await sleep(1500);
  np = await nopic();
  ok(!np.on && !/giải mã/.test(np.msg), 'khung hình đầu tiên vẽ ra: ẩn báo ngay');
  await pg.evaluate(() => { V.getVideoPlaybackQuality = () => ({ totalVideoFrames: 0, droppedVideoFrames: 0 }); Object.defineProperty(V, 'webkitDecodedFrameCount', { configurable: true, get: () => 0 }); V.requestVideoFrameCallback = () => 0; V.dataset.src = ''; playSeg(0, 0); }); await sleep(8500);
  if (phone) await pg.selectOption('#pcamsel', 'tri'); else await pg.click('#pcams [data-c="tri"]');
  await sleep(600);
  np = await nopic();
  ok(!np.on && !/giải mã/.test(np.msg), 'đổi camera: xoá trạng thái báo');
  await pg.evaluate(() => { delete V.requestVideoFrameCallback; delete V.getVideoPlaybackQuality; delete V.webkitDecodedFrameCount; });
  // camera nhiều góc: tất cả góc cùng lúc, bấm góc để phóng to
  await sleep(900);
  ok((await pg.$$eval('#pviews button', bs => bs.map(b => b.textContent))).join() === 'Tất cả góc,Góc 1,Góc 2,Góc 3', 'nút Tất cả góc / Góc 1..3');
  ok((await pg.$$('#player .pcell')).length === 3 && await pg.$eval('#player', e => e.classList.contains('multi')), 'tất cả góc: 3 ô trong khung phát');
  await pg.click('#evs .ecard:last-child .eimgb'); await sleep(1500);
  ok(await pg.evaluate(() => { const c = document.querySelector('#player .pcell.x canvas'); return c && c.width > 0; }), 'các góc vẽ từ cùng một video (một dòng thời gian)');
  await pg.screenshot({ path: `${OUT}/${tag}-5-play-multi.png` });
  await pg.click('#player .pcell.x[data-k="2"]'); await sleep(400);
  ok(await pg.evaluate(() => PVIEW === 2) && (await pg.$$('#player .pcell')).length === 1 && await pg.$eval('#pc0', e => e.style.getPropertyValue('--k') === '2'), 'bấm góc 3: phóng to góc đó');
  await pg.screenshot({ path: `${OUT}/${tag}-6-play-view3.png` });
  // ---- bảng chọn ngày + giờ (điện thoại) ----
  if (phone) {
    await pg.selectOption('#pcamsel', 'shopcam'); await sleep(1200);
    await pg.evaluate(() => toTop()); await pg.click('#pdaybtn'); await sleep(400);
    ok(!(await pg.$eval('#dsheet', e => e.classList.contains('hidden'))), 'bấm nút ngày: mở bảng chọn ngày, giờ');
    const cal = await pg.$$eval('#dscal button.has', bs => bs.map(b => b.dataset.d + (b.classList.contains('on') ? '*' : '')));
    ok(cal.length === 2 && cal.some(d => d.endsWith('*')), 'lịch: 2 ngày có bản ghi sáng, ngày đang xem được chọn: ' + cal);
    const hs = await pg.$$eval('#dshours button.has', bs => bs.map(b => b.textContent));
    ok(hs.length >= 1 && (await pg.$$('#dshours button')).length === 24, 'lưới 24 giờ, giờ có ghi hình sáng lên: ' + hs);
    const other = cal.find(d => !d.endsWith('*'));
    await pg.click(`#dscal [data-d="${other}"]`); await sleep(1500);
    ok(await pg.evaluate(d => PDAY === d, other) && !(await pg.$eval('#dsheet', e => e.classList.contains('hidden'))), 'chọn ngày khác: đổi ngày, bảng vẫn mở để chọn giờ');
    const h1 = await pg.$eval('#dshours button.has', e => +e.dataset.h);
    await pg.evaluate(() => { const o = seekTo; window._seek = null; seekTo = t => { window._seek = t; return o(t); }; });
    await pg.click(`#dshours [data-h="${h1}"]`); await sleep(800);
    ok(await pg.$eval('#dsheet', e => e.classList.contains('hidden')) && await pg.evaluate(h => window._seek != null && new Date(window._seek).getHours() === h, h1), 'chọn giờ: nhảy tới giờ đó, đóng bảng');
    ok(await pg.$eval('#pdaylab', e => e.textContent) !== 'Hôm nay', 'nút ngày đổi theo ngày đã chọn: ' + await pg.$eval('#pdaylab', e => e.textContent));
    await pg.screenshot({ path: `${OUT}/${tag}-6b-sheet-after.png` });
  }
  // ---- khung ứng dụng: đầu trang + thanh dưới đứng yên, nội dung cuộn bên trong ----
  if (phone) {
    await pg.selectOption('#pcamsel', 'shopcam'); await sleep(1500);
    const ps = await pg.evaluate(async () => { const s = document.querySelector('.pside'), pl = document.querySelector('#player'), t0 = pl.getBoundingClientRect().top;
      s.style.maxHeight = '120px'; s.scrollTop = 9999; await new Promise(r => setTimeout(r, 200));
      const o = { side: s.scrollTop, main: document.querySelector('main').scrollTop, moved: Math.round(pl.getBoundingClientRect().top - t0), w: Math.round(pl.getBoundingClientRect().width), vw: innerWidth };
      s.style.maxHeight = ''; return o; });
    ok(ps.side > 0 && ps.main === 0 && ps.moved === 0 && ps.w === ps.vw, 'iPhone: xem lại chỉ cuộn danh sách sự kiện, khung phát đứng yên, đủ ngang: ' + JSON.stringify(ps));
    const vg = await pg.evaluate(() => { Object.defineProperty(navigator, 'standalone', { configurable: true, get: () => true });
      Object.defineProperty(screen, 'height', { configurable: true, get: () => innerHeight + 34 }); Object.defineProperty(screen, 'width', { configurable: true, get: () => innerWidth });
      vgapCheck(); const a = document.documentElement.classList.contains('vgap') && [Math.round(document.body.getBoundingClientRect().height) - innerHeight, Math.round(document.querySelector('#btabs').getBoundingClientRect().bottom) - innerHeight].join('/');
      Object.defineProperty(screen, 'height', { configurable: true, get: () => innerHeight }); vgapCheck(); const b = document.documentElement.classList.contains('vgap');
      delete navigator.standalone; delete screen.height; delete screen.width; vgapCheck(); return [a, b]; });
    ok(vg[0] === '0/0' && vg[1] === false, 'web app hụt đáy (iOS 26): chỉ dò để chẩn đoán, trang vẫn cao đúng khung (không vẽ ra ngoài vùng bị cắt): ' + vg);
    ok(await pg.$eval('meta[name="apple-mobile-web-app-status-bar-style"]', e => e.content) === 'black', 'thanh trạng thái kiểu "black" (iOS 26 web app không hụt đáy)');
    const bh = await pg.evaluate(() => [Math.round(document.body.getBoundingClientRect().height), innerHeight, getComputedStyle(document.documentElement).getPropertyValue('--apph')]);
    ok(bh[0] === bh[1] && bh[2] === bh[1] + 'px', 'chiều cao trang = innerHeight đo bằng JS (không dựa vào 100dvh): ' + bh);
  }
  // ---- sự kiện ----
  await pg.click(phone ? '#btabs [data-tab=ev]' : '#sidenav [data-tab=ev]'); await sleep(1500);
  const nev = (await pg.$$('#evlist .evc')).length;
  ok(nev === 4 * 7, 'sự kiện của mọi camera ghi hình: ' + nev);
  ok(/08:00 – 09:00/.test(await pg.$eval('#evlist .evh', e => e.textContent)), 'nhóm theo giờ');
  if (phone) { await pg.selectOption('#evcamsel', 'sidecam'); await sleep(300); } else { await pg.click('#evcams [data-c="sidecam"]'); await sleep(300); }
  ok((await pg.$$('#evlist .evc')).length === 4 && /Tenda/.test(await pg.$eval('#evlist .enm', e => e.textContent)), 'lọc theo camera ' + (phone ? 'bằng danh sách thả' : 'bằng chip'));
  // kiểu xem ảnh sự kiện: 1/2/3 cột
  const evc = () => pg.$eval('#evlist .evgrid', e => getComputedStyle(e).gridTemplateColumns.split(' ').length);
  const ec2 = await evc();
  ok(await pg.$eval('#evlist', e => e.dataset.c) === '2' && (!phone || ec2 === 2), 'Sự kiện: mặc định 2 cột / cỡ vừa (' + ec2 + ' cột)');
  await pg.click('#evcols'); await sleep(200); const ec3 = await evc();
  ok(phone ? ec3 === 3 : ec3 > ec2, 'bấm đổi kiểu: 3 cột / ảnh nhỏ (' + ec3 + ' cột)');
  await pg.click('#evcols'); await sleep(200); const ec1 = await evc();
  ok((phone ? ec1 === 1 : ec1 < ec2) && await pg.evaluate(() => localStorage.evcol) === '1', 'bấm tiếp: 1 cột / ảnh lớn, nhớ lựa chọn (' + ec1 + ' cột)');
  if (phone) await pg.screenshot({ path: `${OUT}/${tag}-8b-ev1.png` });
  await pg.click('#evcols'); await sleep(200);
  ok(await pg.$eval('#evlist', e => e.dataset.c) === '2', 'vòng lại 2 cột');
  if (phone) {
    ok(await pg.$eval('#t-ev .hdr', e => e.getBoundingClientRect().height < 64) && /Hôm nay · 4/.test(await pg.$eval('#evdaylab', e => e.textContent)), 'iPhone: Sự kiện - camera + ngày 1 hàng, nút ngày kèm số sự kiện');
    await pg.click('#evdaybtn'); await sleep(800);
    const ec = await pg.$$eval('#dscal button.has', bs => bs.map(b => b.dataset.d));
    ok(ec.length === 2 && await pg.$eval('#dshours', e => e.classList.contains('hidden')), 'bảng ngày của Sự kiện: chỉ lịch, ngày có bản ghi sáng: ' + ec);
    const od = await pg.evaluate(ds => ds.find(d => d !== todayStr()), ec);
    await pg.click(`#dscal [data-d="${od}"]`); await sleep(1500);
    ok(await pg.evaluate(d => EVD === d, od) && await pg.$eval('#dsheet', e => e.classList.contains('hidden')), 'chọn ngày: đổi ngày sự kiện, đóng bảng');
    await pg.evaluate(() => { EVD = todayStr(); loadEvView(); }); await sleep(1200);
    await pg.selectOption('#evcamsel', ''); await sleep(300);
    const es = await pg.evaluate(async () => { const m = document.querySelector('main'); m.scrollTop = 99999; await new Promise(r => setTimeout(r, 300));
      const h = document.querySelector('#t-ev .hdr').getBoundingClientRect(), b = document.querySelector('#btabs').getBoundingClientRect();
      return { st: m.scrollTop, ws: scrollY, ht: Math.round(h.top), bb: Math.round(b.bottom), ih: innerHeight }; });
    ok(es.st > 0 && es.ws === 0 && es.ht <= 1 && es.bb === es.ih, 'iPhone: Sự kiện chỉ cuộn danh sách ảnh, đầu trang dính trên, thanh dưới sát đáy: ' + JSON.stringify(es));
    await pg.evaluate(() => toTop()); await pg.selectOption('#evcamsel', 'sidecam'); await sleep(300);
  }
  await pg.screenshot({ path: `${OUT}/${tag}-7-events.png`, fullPage: true });
  const evs = await pg.$eval('#evlist .evc', b => +b.dataset.s);
  await pg.evaluate(() => { window.__sk = []; const o = seekTo; window.seekTo = t => { __sk.push(t); return o(t); }; });
  await pg.click('#evlist .evc'); await sleep(1800);
  ok(await pg.evaluate(() => TAB === 'play' && PCAM === 'sidecam' && cur >= 0), 'bấm thẻ: sang Xem lại đúng camera, đúng thời điểm');
  { const k = await pg.evaluate(() => __sk[0]); ok(k === evs, `trang Sự kiện: tua tới đúng lúc chụp ảnh (lệch ${((k - evs) / 1000)}s)`); }
  // ---- hệ thống ----
  if (phone) { await pg.click('#btabs [data-tab=set]'); await sleep(500); ok(await pg.$eval('#syscard', e => getComputedStyle(e).display !== 'none'), 'iPhone: thẻ Hệ thống đầu trang Cài đặt'); await pg.click('#syscard'); }
  else await pg.click('#sidenav [data-tab=sys]');
  await sleep(1500);
  ok((await pg.$$('#stats .stat')).length === 8, 'thẻ số liệu hệ thống (8 thẻ)');
  const st = await pg.$eval('#stats', e => e.textContent);
  ok(/Đã rút sạc/.test(st) && /Ổ lưu trữ/.test(st) && /RAM/.test(st), 'pin xem plugged (đang rút sạc), ổ, RAM');
  const ram = await pg.$$eval('#stats .stat', cs => (cs.find(c => /RAM/.test(c.textContent)) || {}).textContent || '');
  ok(/\d,\d\s*\/ 7,6 GB/.test(ram) && /Đã dùng \d+%/.test(ram), 'RAM theo GB kiểu Việt + %: ' + ram.replace(/\s+/g, ' '));
  const upc = await pg.$$eval('#stats .stat', cs => (cs.find(c => /Hoạt động liên tục/.test(c.textContent)) || {}).textContent || '');
  ok(/8 ngày 16 giờ/.test(upc) && /Web và bộ ghi chạy được 1 ngày 17 giờ/.test(upc), 'thời gian chạy của máy và của web: ' + upc.replace(/\s+/g, ' '));
  ok((await pg.$$('#charts .mchart')).length === 6, '6 biểu đồ realtime');
  ok((await pg.$$('#syscams .srow2')).length === 8 && /H\.265/.test(await pg.$eval('#syscams', e => e.textContent)), 'danh sách camera có trạng thái, codec, luồng ghi');
  ok(/Ghi luồng chính · đã tối ưu/.test(await pg.$eval('#syscams', e => e.textContent)), 'Hệ thống › Camera: ghi chú "đã tối ưu"');
  if (phone) ok(await pg.$eval('#btabs [data-tab=set]', e => e.classList.contains('on')), 'thanh dưới sáng mục Cài đặt khi ở Hệ thống');
  ok(/khung \d+×\d+ · dvh \d+ · đáy \d+/.test(await pg.$eval('#devinfo', e => e.textContent)), 'thông tin máy: dòng "Màn hình máy này" (số đo để chẩn đoán)');
  await pg.screenshot({ path: `${OUT}/${tag}-8-system.png`, fullPage: true });
  // ---- cài đặt ----
  await pg.click(phone ? '#btabs [data-tab=set]' : '#sidenav [data-tab=set]'); await sleep(600);
  ok((await pg.$$eval('#smenu .smi b', bs => bs.map(b => b.textContent))).join('|') === 'Camera và nhóm|Lưu trữ|Ghi hình và thẻ nhớ|Thông báo|Sao lưu cấu hình|Xem trực tiếp|Máy PhoneNVR|Tài khoản', 'đủ mục cài đặt');
  const dvi = await pg.$eval('#devinfo', e => e.textContent.replace(/\s+/g, ' '));
  ok(/RAM\s*3,1 \/ 7,6 GB · 41%/.test(dvi) && /Hoạt động liên tục\s*8 ngày 16 giờ/.test(dvi), 'Máy PhoneNVR: RAM GB + thời gian chạy');
  await pg.screenshot({ path: `${OUT}/${tag}-9-settings.png`, fullPage: true });
  await pg.click('#smenu [data-sp=cams]'); await sleep(400);
  ok((await pg.$$('#clist .crow')).length === 9 && (await pg.$$('#clist .crow .dragh')).length === 9 && (await pg.$$('#clist .crow .eyeb')).length === 9, 'Camera và nhóm: mỗi dòng có nút kéo + nút ẩn/hiện (camera 2 nhóm hiện ở cả 2 nhóm)');
  const twin = await pg.$$eval('#clist .csec', ss => ss.map(x => [x.dataset.g, [...x.querySelectorAll('.crow')].map(r => r.dataset.id), (x.querySelector('.crow[data-id="shopcam"]') || {}).textContent || '']));
  ok(twin.some(([g, ids, t]) => g === 'Tiệm' && ids.includes('shopcam') && /cũng ở: Nhà/.test(t)) && twin.some(([g, ids, t]) => g === 'Nhà' && ids.includes('shopcam') && /cũng ở: Tiệm/.test(t)),
     'camera thuộc 2 nhóm: hiện ở nhóm Tiệm và Nhà, ghi "cũng ở: …"');
  ok(!(await pg.$('#clist .url')) && await pg.$eval('#clist .crow', e => e.getBoundingClientRect().height < 80), 'dòng camera gọn: tên + 1 dòng tóm tắt, không hiện link RTSP');
  // kéo-thả trong nhóm "Đa góc" (Hai góc, Ba góc, Tự nhận): kéo dòng đầu xuống cuối
  const grpIds = () => pg.$$eval('#clist .clist2', ls => ls.map(l => [...l.children].map(r => r.dataset.id)).find(a => a.includes('dual')));
  const g0 = await grpIds();
  const hb = await pg.$eval(`#clist .crow[data-id="${g0[0]}"] .dragh`, e => { e.scrollIntoView({ block: 'center' }); const b = e.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; });
  const lb = await pg.$eval(`#clist .crow[data-id="${g0[g0.length - 1]}"]`, e => { const b = e.getBoundingClientRect(); return b.y + b.height - 4; });
  await pg.mouse.move(hb[0], hb[1]); await pg.mouse.down(); await pg.mouse.move(hb[0], (hb[1] + lb) / 2, { steps: 6 }); await pg.mouse.move(hb[0], lb + 10, { steps: 6 }); await pg.mouse.up(); await sleep(500);
  const g1 = await grpIds();
  ok(g1[g1.length - 1] === g0[0] && g1.length === g0.length, 'kéo-thả: dòng đầu nhóm xuống cuối: ' + g0.join() + ' -> ' + g1.join());
  const ob = (await log()).filter(x => x.startsWith('BODY /api/cameras/order')).pop() || '';
  ok(ob.endsWith(g1.join()) || ob.includes(g1.join()), 'kéo-thả gửi thứ tự mới lên máy chủ: ' + ob);
  ok(await pg.evaluate(ids => { const o = ST.cams.map(c => c.id).filter(i => ids.includes(i)); return o.join() === ids.join(); }, g1), 'thứ tự trong máy khớp với danh sách');
  await fetch(BASE + '_clear');
  await pg.focus(`#clist .crow[data-id="${g1[0]}"] .dragh`); await pg.keyboard.press('ArrowDown'); await sleep(400);
  ok((await grpIds())[1] === g1[0] && (await log()).includes('POST /api/cameras/order'), 'phím ↓ trên nút kéo: xuống 1 bậc, lưu thứ tự');
  // ẩn camera khỏi lưới Trực tiếp
  await pg.$eval('#clist .crow[data-id="solo"] .eyeb', e => e.click()); await sleep(400);
  ok((await log()).includes('POST /api/cameras/solo/hide') && await pg.$eval('#clist .crow[data-id="solo"]', e => e.classList.contains('hid') && /Đang ẩn/.test(e.textContent)), 'bấm con mắt: ẩn camera, dòng mờ + ghi "Đang ẩn"');
  const hid = await pg.evaluate(() => { startAllLive(); return { tile: !!document.querySelector('#tile_solo'), n: document.querySelectorAll('#grid .tile').length, note: document.querySelector('#livecount').textContent, chip: document.querySelector('#lgroups .chip small').textContent }; });
  ok(!hid.tile && hid.n === 9 && /1 camera đang ẩn/.test(hid.note) && hid.chip === '7', 'camera ẩn không lên lưới Trực tiếp, chip đếm 7, có ghi chú: ' + JSON.stringify(hid));
  await pg.$eval('#clist .crow[data-id="solo"] .eyeb', e => e.click()); await sleep(400);
  ok(await pg.evaluate(() => !ST.cams.find(c => c.id === 'solo').hidden) && !(await pg.$eval('#clist .crow[data-id="solo"]', e => e.classList.contains('hid'))), 'bấm lần nữa: hiện lại');
  await pg.evaluate(() => stopAllLive());
  await pg.screenshot({ path: `${OUT}/${tag}-10-cams.png`, fullPage: true });
  { // hộp Thêm/Sửa camera (khối riêng: tên biến cục bộ)
  await pg.click('#add'); await sleep(600);
  ok(await pg.$eval('#dlg', e => e.open) && !(await pg.$eval('#pg_pick', e => e.classList.contains('hidden'))), 'thêm camera: mở trang chọn cách thêm');
  ok((await log()).some(x => x.startsWith('BODY /api/onvif/scan') && /"deep": ?false/.test(x)), 'trang chọn: tự dò camera trong mạng nhà');
  const scl = await pg.$$eval('#scanlist .li', es => es.map(e => e.textContent));
  ok(scl.length === 2 && /192\.168\.0\.100/.test(scl[0]) && /ONVIF :6688/.test(scl[0]) && /đã thêm: Tiệm/.test(scl[1]), 'kết quả dò: IP, ONVIF, đánh dấu camera đã thêm: ' + JSON.stringify(scl));
  await pg.screenshot({ path: `${OUT}/${tag}-10c-addpick.png` });
  await pg.click('#deepscan'); await sleep(500);
  ok((await pg.$$('#scanlist .li')).length === 3 && /RTSP :554/.test(await pg.$eval('#scanlist', e => e.textContent)), 'Quét sâu: thêm máy chỉ có RTSP');
  ok(await pg.$eval('#pk_copy', e => e.options.length) === 1 + await pg.evaluate(() => ST.cams.length), 'mục "Giống camera": liệt kê camera có sẵn');
  await pg.click('#scanlist .li >> nth=1'); await sleep(200);
  ok(await pg.$eval('#f_id', e => e.value) === 'shopcam' && await pg.$eval('#dtitle', e => e.textContent) === 'Sửa camera', 'bấm camera đã thêm: mở Sửa camera đó');
  await pg.click('#f_cancel'); await sleep(100);
  await pg.click('#add'); await sleep(300);
  await pg.click('#scanlist .li >> nth=0'); await sleep(200);
  const f0 = await pg.evaluate(() => ({ host: f_host.value, op: f_oport.value, t: dtitle.textContent, hint: odisc.textContent, back: f_cancel.textContent }));
  ok(f0.host === '192.168.0.100' && f0.op === '6688' && f0.t === 'Camera mới' && /Tự dò bằng ONVIF/.test(f0.hint) && /Quay lại/.test(f0.back),
     'chọn camera tìm thấy: điền địa chỉ + cổng ONVIF, nhắc nhập mật khẩu rồi tự dò: ' + JSON.stringify(f0));
  ok((await pg.$$eval('#pg_form .lh', es => es.map(e => e.textContent))).join('|') === 'Địa chỉ|Đăng nhập camera|Ghi hình', 'trang thông tin: Địa chỉ, Đăng nhập camera, Ghi hình');
  await pg.click('#f_cancel'); await sleep(100);
  ok(!(await pg.$eval('#pg_pick', e => e.classList.contains('hidden'))), 'Quay lại: về trang chọn cách thêm');
  await pg.click('#pk_ip'); await sleep(200);
  ok(await pg.$eval('#f_enc', e => e.value) === 'auto' && await pg.$eval('#f_host', e => e.value) === '', 'thêm bằng địa chỉ: form trống, Tối ưu dung lượng mặc định Tự động');
  // dán cả link RTSP vào ô Địa chỉ: tách ra các ô
  await pg.fill('#f_host', 'rtsp://u1:p%40ss@192.168.0.77:8554/live/ch0?x=1'); await sleep(100);
  const pv = await pg.evaluate(() => ({ h: f_host.value, p: f_rport.value, path: f_path.value, u: f_user.value, pw: f_pw.value === 'p@ss', url: f_url.value, prev: f_prev.textContent }));
  ok(pv.h === '192.168.0.77' && pv.p === '8554' && pv.path === '/live/ch0?x=1' && pv.u === 'u1' && pv.pw && pv.url === 'rtsp://192.168.0.77:8554/live/ch0?x=1' && /rtsp:\/\/u1:•••@192\.168\.0\.77:8554\/live\/ch0/.test(pv.prev),
     'dán link RTSP: tách địa chỉ, cổng, đường dẫn, tài khoản; dòng xem trước che mật khẩu: ' + JSON.stringify(pv));
  // tự dò bằng ONVIF: thất bại rồi thành công
  await pg.fill('#f_host', 'khongco'); await pg.fill('#f_rport', ''); await pg.fill('#f_path', ''); await pg.click('#f_odisc'); await sleep(400);
  ok(await pg.$eval('#odisc', e => e.classList.contains('bad') && /Không thấy ONVIF/.test(e.textContent) && /đường dẫn luồng/.test(e.textContent)), 'tự dò thất bại: báo lý do + cách nhập tay');
  await pg.fill('#f_host', '192.168.0.50'); await pg.fill('#f_user', 'admin'); await pg.fill('#f_pw', 'x'); await pg.click('#f_odisc'); await sleep(500);
  const od = await pg.evaluate(() => ({ url: f_url.value, sub: f_urls.value, path: f_path.value, spath: f_spath.value, port: f_oport.value, name: f_name.value, txt: odisc.textContent }));
  ok(od.url === 'rtsp://192.168.0.50/stream0' && od.sub === 'rtsp://192.168.0.50/stream1' && od.path === '/stream0' && od.spath === '/stream1' && od.port === '6688' && od.name === 'Tenda CP7' && /PTZ/.test(od.txt),
     'tự dò: điền đường dẫn chính/phụ, cổng ONVIF, tên gợi ý, báo có PTZ: ' + JSON.stringify(od));
  await pg.selectOption('#f_ps', ''); await sleep(100);
  ok(await pg.$eval('#f_urls', e => e.value) === '' && /không luồng phụ/.test(await pg.$eval('#f_advsum', e => e.textContent)), 'chọn luồng phụ "Không dùng": bỏ luồng phụ');
  await pg.selectOption('#f_ps', '1'); await sleep(100);
  await pg.click('#f_advgo'); await sleep(200);
  ok(await pg.$eval('#dtitle', e => e.textContent) === 'Nâng cao' && await pg.$eval('#f_subon', e => e.checked) && await pg.$eval('#f_spath', e => e.value) === '/stream1', 'Nâng cao: luồng phụ đã điền sẵn');
  await pg.screenshot({ path: `${OUT}/${tag}-10d-adv.png` });
  await pg.click('#f_trseg [data-v=udp]');
  ok(await pg.$eval('#f_tr', e => e.value) === 'udp', 'Nâng cao: chọn kiểu kết nối UDP');
  await pg.click('#f_cancel'); await sleep(100);
  ok(/UDP/.test(await pg.$eval('#f_advsum', e => e.textContent)) && await pg.$eval('#dtitle', e => e.textContent) === 'Camera mới', 'Quay lại: dòng Nâng cao tóm tắt "UDP"');
  await pg.click('#f_save2'); await sleep(500);
  const cb = (await log()).filter(x => x.startsWith('BODY /api/cameras ')).pop() || '';
  ok(/"onvif_port":6688/.test(cb) && /"url":"rtsp:\/\/192.168.0.50\/stream0"/.test(cb) && /"url_sub":"rtsp:\/\/192.168.0.50\/stream1"/.test(cb) && /"transport":"udp"/.test(cb),
     'lưu camera gửi cổng ONVIF + link đã dò + UDP: ' + cb.slice(0, 200));
  await pg.evaluate(() => spShow('cams')); await sleep(300);
  ok(/ONVIF :6688 · PTZ · báo chuyển động/.test(await pg.$eval('#clist .crow[data-id="shopcam"]', e => e.textContent)), 'danh sách camera ghi cổng ONVIF + PTZ + báo chuyển động');
  // thêm camera cùng loại
  await pg.click('#add'); await sleep(300);
  await pg.selectOption('#pk_copy', 'shopcam'); await sleep(200);
  const cp = await pg.evaluate(() => ({ h: f_host.value, n: f_name.value, p: f_rport.value, path: f_path.value, u: f_user.value, ph: f_pw.placeholder, sub: f_spath.value, g: FGRPS.join() }));
  ok(cp.h === '' && cp.n === '' && cp.p === '8554' && cp.path === '/p0' && cp.sub === '/p1' && cp.u === 'admin' && /Như Tiệm/.test(cp.ph) && cp.g === 'Tiệm,Nhà',
     'Giống camera: giữ cổng, đường dẫn, tài khoản, nhóm; bỏ tên + địa chỉ: ' + JSON.stringify(cp));
  await pg.fill('#f_name', 'Cam mới'); await pg.fill('#f_host', '192.168.0.88');
  await pg.click('#f_save'); await sleep(400);
  const cb2 = (await log()).filter(x => x.startsWith('BODY /api/cameras ')).pop() || '';
  ok(/"copy_from":"shopcam"/.test(cb2) && /"url":"rtsp:\/\/192.168.0.88:8554\/p0"/.test(cb2) && /"url_sub":"rtsp:\/\/192.168.0.88:8554\/p1"/.test(cb2) && /"password":""/.test(cb2),
     'lưu camera cùng loại: gửi copy_from (mật khẩu lấy trên PhoneNVR), link theo địa chỉ mới: ' + cb2.slice(0, 220));
  // nhiều nhóm: bỏ tích Nhà, thêm nhóm mới "Kho" (gõ trùng hoa/thường nhóm có sẵn thì dùng nhóm có sẵn)
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  ok((await pg.$$eval('#f_grps .chip.on', es => es.map(e => e.dataset.g).sort())).join() === 'Nhà,Tiệm' && await pg.evaluate(() => FGRPS.join()) === 'Tiệm,Nhà', 'sửa camera: tích sẵn 2 nhóm Tiệm, Nhà');
  await pg.click('#f_grps .chip[data-g="Nhà"]'); await pg.click('#f_gnew');
  ok(await pg.$eval('#f_grprow', e => !e.classList.contains('hidden')), 'bấm "+ Nhóm mới": hiện ô nhập');
  await pg.fill('#f_grp', '  Kho  '); await pg.press('#f_grp', 'Enter'); await sleep(100);
  await pg.click('#f_gnew'); await pg.fill('#f_grp', 'đa GÓC'); await pg.click('#f_grpadd'); await sleep(100);
  ok(await pg.evaluate(() => FGRPS.join()) === 'Tiệm,Kho,Đa góc' && (await pg.$$('#f_grps .chip.on')).length === 3, 'Enter / nút Thêm: thêm nhóm và tích; trùng hoa thường dùng nhóm có sẵn');
  await pg.click('#f_save'); await sleep(400);
  const cbg = (await log()).filter(x => x.startsWith("BODY /api/cameras ")).pop() || "";
  ok(/"groups":\["Tiệm","Kho","Đa góc"\]/.test(cbg) && !/"group":/.test(cbg), 'lưu camera gửi groups (danh sách): ' + cbg.slice(0, 160));
  // thiếu tên: báo lỗi, không gửi; camera không cần tài khoản
  await pg.click('#add'); await sleep(300); await pg.click('#pk_ip'); await sleep(100);
  const nBefore = (await log()).filter(x => x.startsWith('BODY /api/cameras ')).length;
  await pg.fill('#f_host', '192.168.0.9'); await pg.click('#f_save'); await sleep(200);
  ok(/Nhập tên camera/.test(await pg.$eval('#ferr', e => e.textContent)) && await pg.$eval('#dlg', e => e.open) && (await log()).filter(x => x.startsWith('BODY /api/cameras ')).length === nBefore, 'thiếu tên: báo lỗi, không gửi, không đóng');
  await pg.fill('#f_name', 'Không mật khẩu'); await pg.$eval('#f_auth', e => e.click()); await pg.fill('#f_path', '/live');
  ok(await pg.$eval('#f_user', e => e.closest('.li').classList.contains('hidden')), 'tắt "Có tài khoản": ẩn tên đăng nhập/mật khẩu');
  await pg.click('#f_save'); await sleep(400);
  const cb3 = (await log()).filter(x => x.startsWith("BODY /api/cameras ")).pop() || "";
  ok(/"noauth":true/.test(cb3) && /"user":""/.test(cb3) && /"url":"rtsp:\/\/192.168.0.9\/live"/.test(cb3), 'camera không cần tài khoản: gửi noauth: ' + cb3.slice(0, 160));
  // sửa camera: không đổi địa chỉ thì gửi nguyên link cũ (giữ ":554"), nút kính lúp tìm địa chỉ trong mạng nhà
  await pg.evaluate(() => editCam('sidecam')); await sleep(200);
  ok(await pg.evaluate(() => f_url.value === 'rtsp://1.1.1.2:554/t' && f_urls.value === 'rtsp://1.1.1.2:554/ts' && f_rport.value === '' && f_spath.value === '/ts'), 'sửa camera: link cũ giữ nguyên khi không đổi gì');
  await pg.fill('#f_path', '/t2'); await sleep(50);
  ok(await pg.$eval('#f_url', e => e.value) === 'rtsp://1.1.1.2/t2', 'đổi đường dẫn: link mới');
  await pg.click('#f_find'); await sleep(300);
  ok(await pg.$eval('#dtitle', e => e.textContent) === 'Tìm camera' && await pg.$eval('#pk_more', e => e.classList.contains('hidden')), 'kính lúp: mở danh sách camera trong mạng (không có mục thêm bằng tay)');
  await pg.click('#scanlist .li >> nth=0'); await sleep(200);
  ok(await pg.evaluate(() => f_host.value === '192.168.0.100' && f_id.value === 'sidecam' && dtitle.textContent === 'Sửa camera' && f_path.value === '/t2'), 'chọn camera: chỉ thay địa chỉ, giữ các ô khác');
  await pg.evaluate(() => $('#dlg').close());
  }
  // tối ưu dung lượng ghi theo từng camera
  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  const encSt = await pg.$eval('#f_encst', e => e.textContent);
  ok(await pg.$eval('#f_enc', e => e.value) === 'auto' && /Hiện tại: đang tối ưu: 896 kbps \(gốc 1280\)/.test(encSt), 'hộp thoại: chế độ + trạng thái tối ưu: ' + encSt);
  await pg.click('#f_advgo'); await sleep(100);
  await pg.selectOption('#f_enc', 'on');
  await pg.screenshot({ path: `${OUT}/${tag}-10b-enc.png` });
  await pg.click('#cform button[type=submit]');
  await sleep(500);
  const body = (await log()).filter(l => l.startsWith('BODY /api/cameras')).pop() || '';
  ok(/"enc_opt":"on"/.test(body) && /"url":"rtsp:\/\/1.1.1.1:8554\/p0"/.test(body), 'lưu từ trang Nâng cao: gửi enc_opt=on, link giữ nguyên');
  await pg.evaluate(() => editCam('nha4')); await sleep(200);
  ok(await pg.$eval('#f_encst', e => e.classList.contains('warn') && /không có ONVIF/.test(e.textContent)), 'không chỉnh được: hiện màu cảnh báo + lý do');
  await pg.evaluate(() => $('#dlg').close());
  if (phone) { await pg.click('#sback'); await sleep(300); }
  await pg.click('#smenu [data-sp=store]'); await sleep(800);
  ok(!(await pg.$eval('.spane[data-sp=store]', e => e.classList.contains('hidden'))), 'mục Lưu trữ mở');
  // ---- dải cổng ONVIF dò thêm (Ghi hình và thẻ nhớ) ----
  if (phone) { await pg.click('#sback'); await sleep(300); }
  await pg.click('#smenu [data-sp=rec]'); await sleep(500);
  ok(await pg.$eval('#s_oports', e => e.value) === '33000-34000', 'ô dải cổng ONVIF dò thêm: hiện giá trị đang dùng');
  await pg.fill('#s_oports', 'abc'); await pg.click('#s_save'); await sleep(500);
  ok(/Dải cổng ONVIF/.test(await pg.$eval('.toast', e => e.textContent)), 'dải cổng sai: báo lỗi, không báo "Đã lưu"');
  await pg.fill('#s_oports', '33000-34000, 8999'); await pg.click('#s_save'); await sleep(500);
  ok((await log()).some(x => x.startsWith('BODY /api/settings') && x.includes('"onvif_ports": "33000-34000, 8999"')), 'lưu dải cổng ONVIF mới');
  // ---- tài khoản: quản trị thêm người xem ----
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('acc', false)); await sleep(500);
  ok(await pg.$eval('#mename', e => e.textContent) === 'Quản trị' && await pg.$eval('#ucard', e => getComputedStyle(e).display !== 'none') && /Chưa có người xem/.test(await pg.$eval('#ulist', e => e.textContent)), 'Tài khoản (quản trị): thẻ Người xem, danh sách trống');
  await pg.click('#uadd'); await sleep(300);
  await pg.fill('#u_name', 'Bé Na'); await pg.fill('#u_un', 'Na');
  await pg.$eval('#u_all', e => e.click()); await sleep(100);
  ok((await pg.$$('#u_grps .ugrp:not(.hidden)')).length >= 3, 'bỏ "Mọi nhóm": hiện danh sách nhóm để chọn');
  ok(await pg.$$eval('#u_grps [data-g]', es => es.every(e => e.checked)), 'bỏ "Mọi nhóm": các nhóm đang tích sẵn, bỏ tích nhóm không cho xem');
  await pg.$$eval('#u_grps [data-g]', es => es.filter(e => e.dataset.g !== 'Tiệm').forEach(e => e.click()));
  await pg.click('#u_save'); await sleep(500);
  const ub = (await log()).filter(x => x.startsWith('BODY /api/users')).pop() || '';
  ok(/"groups": ?\["Tiệm"\]/.test(ub) && /"username": ?"Na"/.test(ub), 'thêm người xem gửi tên + nhóm Tiệm: ' + ub);
  ok(await pg.$eval('#u_code', e => !e.classList.contains('hidden') && /1A2B-3C4D-5E6F/.test(e.textContent) && /invite=1/.test(e.textContent)), 'hiện mã mời + link + nút sao chép');
  ok(/Bé Na/.test(await pg.$eval('#ulist', e => e.textContent)) && /chờ kích hoạt/.test(await pg.$eval('#ulist', e => e.textContent)) && /@na · Tiệm/.test(await pg.$eval('#ulist', e => e.textContent)), 'danh sách: Bé Na @na · Tiệm · chờ kích hoạt');
  if (phone) await pg.screenshot({ path: `${OUT}/${tag}-11-user.png` });
  pg.once('dialog', d => d.accept());
  await pg.click('#u_dis'); await sleep(500);
  ok((await log()).includes('POST /api/users/u1/disable') && /Đã khoá/.test(await pg.$eval('#ulist', e => e.textContent)) && /Mở khoá/.test(await pg.$eval('#u_dis', e => e.textContent)), 'khoá người xem: danh sách ghi Đã khoá, nút đổi thành Mở khoá');
  await pg.click('#u_x'); await sleep(200);
  // ---- đăng nhập bằng tài khoản người xem ----
  await fetch(BASE + '_role?viewer'); await pg.evaluate(() => { localStorage.tab = 'live'; }); await pg.reload(); await sleep(2500);
  const vw = await pg.evaluate(() => { const vis = s => { const e = document.querySelector(s); return !!e && getComputedStyle(e).display !== 'none'; };
    return { cls: document.documentElement.classList.contains('viewer'), sys: vis('#sidenav [data-tab=sys]'), syscard: vis('#syscard'), dl: vis('#dl'), warn: vis('#warn'),
      menu: [...document.querySelectorAll('#smenu .smi')].filter(e => getComputedStyle(e).display !== 'none').map(e => e.dataset.sp).join(),
      cams: ST.cams.length, tiles: document.querySelectorAll('#grid .tile').length }; });
  ok(vw.cls && !vw.sys && !vw.syscard && !vw.dl && !vw.warn && vw.menu === 'view,acc', 'người xem: ẩn Hệ thống, nút tải, cảnh báo PhoneNVR; Cài đặt chỉ còn Xem trực tiếp + Tài khoản: ' + JSON.stringify(vw));
  ok(vw.cams === 2 && vw.tiles === 2, 'người xem: lưới chỉ có camera được phép (2)');
  await pg.evaluate(() => go('sys')); await sleep(300);
  ok(await pg.evaluate(() => TAB) === 'live', 'người xem: mở Hệ thống bị đưa về Trực tiếp');
  await pg.evaluate(() => { localStorage.sp = 'cams'; go('set'); }); await sleep(500);
  ok(await pg.evaluate(() => SP === '' || SP === 'acc') && (phone || await pg.$eval('.spane[data-sp=acc]', e => !e.classList.contains('hidden'))), 'người xem: không mở được Camera và nhóm (về Tài khoản)');
  await pg.evaluate(() => spShow('acc', false)); await sleep(300);
  ok(/Bé Na · @na · người xem/.test(await pg.$eval('#mename', e => e.textContent)) && await pg.$eval('#ucard', e => getComputedStyle(e).display === 'none'), 'người xem: Tài khoản ghi tên mình, không có quản lý người xem');
  if (phone) await pg.screenshot({ path: `${OUT}/${tag}-12-viewer.png` });
  await fetch(BASE + '_role');
  ok(errs.length === 0, 'không lỗi console: ' + errs.join(' | '));
  await ctx.close();
}
(async () => {
  const b = await chromium.launch();
  await run(b, 390, 844, 'phone');
  await run(b, 1280, 800, 'desk');
  await b.close();
  console.log(fails ? `${fails} FAIL` : 'ALL PASS');
})();
