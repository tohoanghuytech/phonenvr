// WebRTC "đã nối" nhưng không giải mã được khung hình (WebView Android TV, NullVideoDecoder) -> rtcConnect phải trả null
// để connect() chuyển HLS; giải mã được thì vẫn dùng WebRTC. Chạy trên server giả (mock/server.py).
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
(async () => {
  await fetch(BASE + '_clear');
  const b = await chromium.launch(); const pg = await b.newPage();
  await pg.goto(BASE); await pg.waitForTimeout(1500);
  const run = (dec, recv, wait, width) => pg.evaluate(async ([dec, recv, wait, width]) => {
    const RealPC = window.RTCPeerConnection, realFetch = window.fetch;
    class FakePC { constructor(){ this.connectionState='new'; this.iceGatheringState='complete'; this.localDescription={sdp:'v=0'}; }
      addTransceiver(){} async createOffer(){ return {type:'offer',sdp:'v=0'}; } async setLocalDescription(){}
      async setRemoteDescription(){ setTimeout(()=>{ this.connectionState='connected'; this.onconnectionstatechange&&this.onconnectionstatechange(); },100); }
      async getStats(){ return new Map([['x',{type:'inbound-rtp',kind:'video',framesReceived:recv,framesDecoded:dec}]]); }
      close(){ this.connectionState='closed'; } }
    window.RTCPeerConnection = FakePC;
    window.fetch = async (u, o) => /whep/.test(u) ? new Response('v=0', {status: 201}) : realFetch(u, o);
    const v = document.createElement('video'); if (width) Object.defineProperty(v, 'videoWidth', {get: () => width});
    const states = []; const t0 = Date.now();
    let pc; try { pc = await rtcConnect('x', v, s => states.push(s), wait); } finally { window.RTCPeerConnection = RealPC; window.fetch = realFetch; }
    return { got: pc ? (pc === 'nodec' ? 'nodec' : 'pc') : null, ms: Date.now() - t0, states };
  }, [dec, recv, wait, width]);
  let r = await run(0, 40, 2000, 0);
  ok(r.got === 'nodec' && r.ms >= 1900, `nhận khung nhưng không giải mã -> trả 'nodec' sau ~wait (${r.ms}ms)`);
  r = await run(5, 40, 2000, 0);
  ok(r.got === 'pc' && r.ms < 1500 && r.states.includes('live'), `giải mã được -> dùng WebRTC ngay (${r.ms}ms)`);
  r = await run(0, 0, 1500, 0);
  ok(r.got === 'pc', 'chưa nhận khung nào (chờ khung khoá) -> giữ như cũ, không bỏ WebRTC');
  r = await run(0, 40, 2000, 640);
  ok(r.got === 'pc' && r.ms < 1500, 'video đã có kích thước -> coi là có hình');

  // connect(): H.264 không giải mã được qua WebRTC -> HLS, nhớ cho cả máy; lần sau vào thẳng HLS không thử WebRTC
  const conn = (codec, dec, pre) => pg.evaluate(async ([codec, dec, pre]) => {
    const RealPC = window.RTCPeerConnection, realFetch = window.fetch, realHls = window.hlsPlay;
    if (pre === 'clear') localStorage.removeItem('rtcnodec');
    let made = 0, hls = 0;
    class FakePC { constructor(){ made++; this.connectionState='new'; this.iceGatheringState='complete'; this.localDescription={sdp:'v=0'}; }
      addTransceiver(){} async createOffer(){ return {type:'offer',sdp:'v=0'}; } async setLocalDescription(){}
      async setRemoteDescription(){ setTimeout(()=>{ this.connectionState='connected'; this.onconnectionstatechange&&this.onconnectionstatechange(); },50); }
      async getStats(){ return new Map([['x',{type:'inbound-rtp',kind:'video',framesReceived:30,framesDecoded:dec}]]); }
      close(){ this.connectionState='closed'; } }
    window.RTCPeerConnection = FakePC;
    window.fetch = async (u, o) => /whep/.test(u) ? new Response('v=0', {status: 201}) : realFetch(u, o);
    window.hlsPlay = async () => { hls++; return {hls: true, close(){}}; };
    const realIts = MediaSource.isTypeSupported;   // Chromium headless ARM không có HEVC: giả như máy có (TV có)
    MediaSource.isTypeSupported = t => /hvc1|hev1/.test(t) || realIts.call(MediaSource, t);
    const v = document.createElement('video');
    let pc; try { pc = await connect('x', v, () => {}, codec); }
    finally { window.RTCPeerConnection = RealPC; window.fetch = realFetch; window.hlsPlay = realHls; MediaSource.isTypeSupported = realIts; }
    return { made, hls, isHls: !!(pc && pc.hls), flag: !!localStorage.rtcnodec };
  }, [codec, dec, pre]);
  let c = await conn('H264', 0, 'clear');
  ok(c.made === 1 && c.isHls && c.flag, 'H.264 không giải mã được -> chuyển HLS và nhớ cho cả máy');
  c = await conn('H264', 5, '');
  ok(c.made === 0 && c.isHls, 'đã nhớ -> H.264 vào thẳng HLS, không thử WebRTC');
  c = await conn('H265', 5, '');
  ok(c.made === 0 && c.isHls, 'đã nhớ -> H.265 cũng vào thẳng HLS');
  c = await conn('H264', 5, 'clear');
  ok(c.made === 1 && !c.isHls && !c.flag, 'máy bình thường -> H.264 vẫn dùng WebRTC, không đặt cờ');
  await pg.evaluate(() => localStorage.removeItem('rtcnodec'));
  await b.close();
  console.log(fails ? `${fails} FAIL` : 'TẤT CẢ ĐẠT'); process.exit(fails ? 1 : 0);
})();
