// Xem qua tên miền (đường hầm VPS): máy chủ báo rtc=false -> connect() vào thẳng HLS, không thử WebRTC (không chờ 9 giây);
// ô "Xem từ xa qua tên miền" lưu public_url, lời mời người xem dùng địa chỉ đó. Chạy trên server giả (mock/server.py).
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  await fetch(BASE + '_clear');
  const b = await chromium.launch(); const pg = await b.newPage();
  await pg.goto(BASE); await sleep(1500);
  const conn = (codec, rtc) => pg.evaluate(async ([codec, rtc]) => {
    const RealPC = window.RTCPeerConnection, realFetch = window.fetch, realHls = window.hlsPlay, realRtc = ST.rtc;
    localStorage.removeItem('rtcnodec'); Object.keys(localStorage).filter(k => k.startsWith('rtc265_')).forEach(k => localStorage.removeItem(k));
    let made = 0, hls = 0, whep = 0;
    class FakePC { constructor(){ made++; this.connectionState='new'; this.iceGatheringState='complete'; this.localDescription={sdp:'v=0'}; }
      addTransceiver(){} async createOffer(){ return {type:'offer',sdp:'v=0'}; } async setLocalDescription(){}
      async setRemoteDescription(){ setTimeout(()=>{ this.connectionState='connected'; this.onconnectionstatechange&&this.onconnectionstatechange(); },50); }
      async getStats(){ return new Map([['x',{type:'inbound-rtp',kind:'video',framesReceived:30,framesDecoded:30}]]); }
      close(){ this.connectionState='closed'; } }
    window.RTCPeerConnection = FakePC;
    window.fetch = async (u, o) => /whep/.test(u) ? (whep++, new Response('v=0', {status: 201})) : realFetch(u, o);
    window.hlsPlay = async () => { hls++; return {hls: true, close(){}}; };
    const realIts = MediaSource.isTypeSupported;   // Chromium headless ARM không có HEVC: giả như máy có
    MediaSource.isTypeSupported = t => /hvc1|hev1/.test(t) || realIts.call(MediaSource, t);
    ST.rtc = rtc;
    const v = document.createElement('video'); const t0 = Date.now();
    let pc, err = ''; try { pc = await connect('x', v, () => {}, codec); } catch (e) { err = e.message; }
    finally { window.RTCPeerConnection = RealPC; window.fetch = realFetch; window.hlsPlay = realHls; MediaSource.isTypeSupported = realIts; ST.rtc = realRtc; }
    return { made, hls, whep, err, isHls: !!(pc && pc.hls), ms: Date.now() - t0 };
  }, [codec, rtc]);
  let c = await conn('H264', false);
  ok(c.isHls && c.made === 0 && c.whep === 0 && c.ms < 500, `rtc=false, H.264: vào thẳng HLS, không tạo WebRTC, không gọi WHEP (${c.ms}ms)`);
  c = await conn('H265', false);
  ok(c.isHls && c.made === 0 && c.whep === 0, 'rtc=false, H.265: vào thẳng HLS');
  c = await conn('', false);
  ok(c.isHls && c.made === 0 && c.whep === 0, 'rtc=false, chưa biết codec: vào thẳng HLS');
  c = await conn('H264', true);
  ok(!c.isHls && c.made === 1 && c.whep === 1, 'rtc=true (trong nhà): H.264 vẫn dùng WebRTC như cũ');
  c = await conn('H264', undefined);
  ok(!c.isHls && c.made === 1, 'máy chủ cũ chưa báo rtc: vẫn dùng WebRTC như cũ');
  c = await pg.evaluate(async () => { const r = ST.rtc, i = MediaSource.isTypeSupported; ST.rtc = false;
    MediaSource.isTypeSupported = () => false; const mms = window.ManagedMediaSource; try { delete window.ManagedMediaSource; } catch (e) {}
    let err = ''; try { await connect('x', document.createElement('video'), () => {}, 'H265'); } catch (e) { err = e.message; }
    finally { ST.rtc = r; MediaSource.isTypeSupported = i; if (mms) window.ManagedMediaSource = mms; } return { err }; });
  ok(c.err === 'codec', 'rtc=false mà trình duyệt không giải mã được qua HLS: báo lỗi codec ngay, không treo');

  // rtc='relay': qua tên miền, WebRTC phát từ VPS; VPS lỗi -> HLS ngay, không nhớ thành lỗi H.265
  const relay = (codec, whepStatus, whepBody) => pg.evaluate(async ([codec, whepStatus, whepBody]) => {
    const RealPC = window.RTCPeerConnection, realFetch = window.fetch, realHls = window.hlsPlay, realRtc = ST.rtc;
    localStorage.removeItem('rtcnodec'); Object.keys(localStorage).filter(k => k.startsWith('rtc265_')).forEach(k => localStorage.removeItem(k));
    let made = 0, whep = 0;
    class FakePC { constructor(){ made++; this.connectionState='new'; this.iceGatheringState='complete'; this.localDescription={sdp:'v=0'}; }
      addTransceiver(){} async createOffer(){ return {type:'offer',sdp:'v=0'}; } async setLocalDescription(){}
      async setRemoteDescription(){ setTimeout(()=>{ this.connectionState='connected'; this.onconnectionstatechange&&this.onconnectionstatechange(); },50); }
      async getStats(){ return new Map([['x',{type:'inbound-rtp',kind:'video',framesReceived:30,framesDecoded:30}]]); }
      close(){ this.connectionState='closed'; } }
    window.RTCPeerConnection = FakePC;
    window.fetch = async (u, o) => /whep/.test(u) ? (whep++, new Response(whepStatus === 201 ? 'v=0' : JSON.stringify({error: whepBody}), {status: whepStatus})) : realFetch(u, o);
    window.hlsPlay = async () => ({hls: true, close(){}});
    const realIts = MediaSource.isTypeSupported; MediaSource.isTypeSupported = t => /hvc1|hev1/.test(t) || realIts.call(MediaSource, t);
    const realCap = RTCRtpReceiver.getCapabilities;   // giả trình duyệt nhận H.265 qua WebRTC (Safari)
    RTCRtpReceiver.getCapabilities = k => ({codecs: [...((realCap.call(RTCRtpReceiver, k) || {}).codecs || []), {mimeType: 'video/H265'}]});
    ST.rtc = 'relay';
    const v = document.createElement('video'); let pc, err = '';
    try { pc = await connect('vlx', v, () => {}, codec); } catch (e) { err = e.message; }
    finally { window.RTCPeerConnection = RealPC; window.fetch = realFetch; window.hlsPlay = realHls; MediaSource.isTypeSupported = realIts;
      RTCRtpReceiver.getCapabilities = realCap; ST.rtc = realRtc; }
    return { made, whep, err, isHls: !!(pc && pc.hls), flag: !!localStorage['rtc265_vlx'] };
  }, [codec, whepStatus, whepBody]);
  let r = await relay('H265', 201, '');
  ok(!r.isHls && r.made === 1 && r.whep === 1, "rtc='relay', H.265: dùng WebRTC (từ VPS)");
  r = await relay('H264', 201, '');
  ok(!r.isHls && r.made === 1, "rtc='relay', H.264: dùng WebRTC");
  r = await relay('H265', 502, 'Bad Gateway');
  ok(r.isHls && !r.flag && !r.err, "rtc='relay', VPS lỗi 502: chuyển HLS, KHÔNG nhớ thành lỗi H.265");
  r = await relay('H265', 403, '');
  ok(r.isHls && !r.flag, "rtc='relay', không được xem (403): chuyển HLS (máy chủ HLS tự kiểm quyền)");
  await pg.evaluate(() => { window.__reloaded = 0; window.__realReload = location.reload; });
  r = await relay('H265', 401, '');
  const still = await pg.evaluate(() => typeof ST === 'object' && document.readyState === 'complete');
  ok(r.isHls && !r.flag && still, "rtc='relay', relay trả 401: chuyển HLS, KHÔNG tải lại trang (trước đây tải lại liên tục)");
  r = await relay('H265', 400, 'the stream has B-frames which are not supported by WebRTC');
  ok(r.isHls && r.flag, "rtc='relay', luồng H.265 có B-frame: chuyển HLS và nhớ cho luồng đó như ở nhà");

  // WebRTC không nối được (ICE không thông, vd. cổng relay bị chặn): qua relay -> HLS, KHÔNG nhớ thành lỗi H.265; ở nhà giữ như cũ
  const noconn = (rtc) => pg.evaluate(async (rtc) => {
    const RealPC = window.RTCPeerConnection, realFetch = window.fetch, realHls = window.hlsPlay, realRtc = ST.rtc, realTo = window.setTimeout;
    Object.keys(localStorage).filter(k => k.startsWith('rtc265_')).forEach(k => localStorage.removeItem(k));
    class FakePC { constructor(){ this.connectionState='new'; this.iceGatheringState='complete'; this.localDescription={sdp:'v=0'}; }
      addTransceiver(){} async createOffer(){ return {type:'offer',sdp:'v=0'}; } async setLocalDescription(){} async setRemoteDescription(){}
      async getStats(){ return new Map(); } close(){ this.connectionState='closed'; } }
    window.RTCPeerConnection = FakePC;
    window.fetch = async (u, o) => /whep/.test(u) ? new Response('v=0', {status: 201}) : realFetch(u, o);
    window.hlsPlay = async () => ({hls: true, close(){}});
    window.setTimeout = (f, ms, ...a) => realTo(f, ms >= 9000 ? 50 : ms, ...a);   // không chờ 9 giây thật
    const realIts = MediaSource.isTypeSupported; MediaSource.isTypeSupported = t => /hvc1|hev1/.test(t) || realIts.call(MediaSource, t);
    const realCap = RTCRtpReceiver.getCapabilities;
    RTCRtpReceiver.getCapabilities = k => ({codecs: [...((realCap.call(RTCRtpReceiver, k) || {}).codecs || []), {mimeType: 'video/H265'}]});
    ST.rtc = rtc; let pc, err = '';
    try { pc = await connect('vly', document.createElement('video'), () => {}, 'H265'); } catch (e) { err = e.message; }
    finally { window.RTCPeerConnection = RealPC; window.fetch = realFetch; window.hlsPlay = realHls; window.setTimeout = realTo;
      MediaSource.isTypeSupported = realIts; RTCRtpReceiver.getCapabilities = realCap; ST.rtc = realRtc; }
    const flag = !!localStorage['rtc265_vly']; localStorage.removeItem('rtc265_vly');
    return { isHls: !!(pc && pc.hls), flag, err };
  }, rtc);
  r = await noconn('relay');
  ok(r.isHls && !r.flag, "rtc='relay', WebRTC không nối được (cổng bị chặn): HLS, KHÔNG nhớ thành lỗi H.265");
  r = await noconn(true);
  ok(r.isHls && r.flag, 'trong nhà, H.265 không lên hình: vẫn nhớ cho luồng đó như cũ');
  // dấu cũ (trước 23/12) bị xoá một lần khi tải trang
  await pg.evaluate(() => { localStorage.removeItem('rtc265v2'); localStorage['rtc265_n1_alt'] = String(Date.now()); });
  await pg.reload(); await sleep(1200);
  let m = await pg.evaluate(() => ({ old: localStorage['rtc265_n1_alt'] || '', v2: localStorage.rtc265v2 }));
  ok(!m.old && m.v2 === '1', 'tải trang: xoá dấu "WebRTC không lên hình" cũ một lần');
  await pg.evaluate(() => { localStorage['rtc265_n1_alt'] = String(Date.now()); });
  await pg.reload(); await sleep(1200);
  m = await pg.evaluate(() => localStorage['rtc265_n1_alt'] || '');
  ok(!!m, 'lần tải sau: dấu mới vẫn được giữ (chỉ xoá một lần)');
  await pg.evaluate(() => localStorage.removeItem('rtc265_n1_alt'));

  // ô cài đặt (quản trị)
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('acc', false)); await sleep(500);
  ok(await pg.isVisible('#pubcard'), 'Cài đặt › Tài khoản: quản trị thấy ô "Xem từ xa qua tên miền"');
  await pg.fill('#s_purl', 'https://cam.example.com'); await pg.click('#s_psave'); await sleep(700);
  const log = await (await fetch(BASE + '_log')).json();
  ok(log.includes('BODY /api/settings {"public_url": "https://cam.example.com"}'), 'bấm Lưu: gửi public_url lên máy chủ');
  ok(await pg.evaluate(() => ST.settings.public_url) === 'https://cam.example.com', 'sau khi lưu: trạng thái có địa chỉ mới');
  ok(await pg.inputValue('#s_purl') === 'https://cam.example.com', 'ô nhập giữ địa chỉ sau khi làm mới');
  const inv = await pg.evaluate(() => { showCode('ABCD-1234-EF56', {name: 'Na', username: 'na'}); return $('#u_code').textContent; });
  ok(inv.includes('https://cam.example.com/?invite=1'), 'mã mời: link dùng địa chỉ xem từ xa');
  const inv2 = await pg.evaluate(() => { const p = ST.settings.public_url; ST.settings.public_url = ''; showCode('ABCD-1234-EF56', {name: 'Na', username: 'na'});
    const t = $('#u_code').textContent; ST.settings.public_url = p; return t; });
  ok(inv2.includes(BASE + '?invite=1'), 'chưa đặt địa chỉ: link dùng địa chỉ đang mở trang (như cũ)');
  await fetch(BASE + '_clear');
  await b.close();
  console.log(fails ? `${fails} FAIL` : 'TẤT CẢ ĐẠT'); process.exit(fails ? 1 : 0);
})();
