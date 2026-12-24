// Lists every text of the interface that can be translated and compares it with the language files.
//   node tools/i18n-extract.js            missing and unused keys per language (exit 1 when English has missing keys)
//   node tools/i18n-extract.js --keys     print all keys
const fs = require('fs'), path = require('path'), { execFileSync } = require('child_process'), acorn = require('acorn');
const R = path.join(__dirname, '..'), SRC = path.join(R, 'src');
const VN = /[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]/i, H = '\u0001';
const ascii = new Map();   // --ascii: texts without accents, to look for Vietnamese words among them
const keys = new Map(), norm = s => s.replace(/\s+/g, ' ').trim();
const dec = s => s.replace(/&(nbsp|lt|gt|quot|amp|#39);/g, (_, x) => ({ nbsp: ' ', lt: '<', gt: '>', quot: '"', amp: '&', '#39': "'" }[x]));
const enc = s => s.replace(/&(?!(nbsp|lt|gt|amp);)/g, '&amp;').replace(/&quot;/g, '"');
function add(s, where) {
  for (let part of s.split(' · ')) {
    part = norm(part).replace(/^[\s·•●▶⏸\ufe0f“"–—:,;-]+(?=\S)/, '').replace(/[\s·:,;-]+$/, '');
    if (part[0] === '(' && !part.includes(')')) part = part.slice(1);
    if (part.endsWith(')') && !part.includes('(')) part = part.slice(0, -1);
    if (part.endsWith('”') && !part.includes('“')) part = part.slice(0, -1);
    if (part.length < 2 || !VN.test(part)) { if (process.argv.includes('--ascii') && /[a-z]{2}/i.test(part)) ascii.set(part.replace(/\u0001/g, '{}'), where); continue; }
    let i = 0; const k = part.replace(new RegExp(H, 'g'), () => `{${i++}}`);
    if (i <= 9 && !keys.has(k)) keys.set(k, where);
  }
}
// text with markup: split at tags; keep "a <b>b</b> c" together when it is the whole content of an element
function markup(s, where) {
  for (const m of s.matchAll(/\b(?:title|placeholder|aria-label|alt)="([^"]*)"/g)) add(dec(m[1]), where);
  const out = s.replace(/<!--[^]*?-->/g, '').split(/(<(?!\/?(?:b|code|br|i)>)\/?[a-zA-Z][^>]*>)/);
  for (let i = 0; i < out.length; i += 2) {
    const seg = out[i]; if (!VN.test(seg) && !process.argv.includes('--ascii')) continue;
    if (/<\/?(b|code|br|i)>/.test(seg)) {
      const open = out[i - 1], close = out[i + 1];
      const bal = ['b', 'code', 'i'].every(t => seg.split(`<${t}>`).length === seg.split(`</${t}>`).length);
      if (bal && open && close && !/^<\//.test(open) && /^<\//.test(close) && !seg.includes(H)) { const k = norm(enc(seg)); if (!keys.has(k)) keys.set(k, where); continue; }
      seg.split(/<[^>]+>/).forEach(x => add(dec(x), where));
    } else add(dec(seg), where);
  }
}
function script(code, off) {
  const ast = acorn.parse(code, { ecmaVersion: 2022, locations: true, allowReturnOutsideFunction: true });
  const isStr = n => (n.type === 'Literal' && typeof n.value === 'string') || n.type === 'TemplateLiteral';
  const flat = n => n.type === 'BinaryExpression' && n.operator === '+' ? [...flat(n.left), ...flat(n.right)] : [n];
  const emit = (ps, line) => { let s = ''; for (const p of ps) s += p.type === 'Literal' && typeof p.value === 'string' ? p.value : p.type === 'TemplateLiteral' ? p.quasis.map(q => q.value.cooked).join(H) : H;
    if (VN.test(s) || process.argv.includes('--ascii')) markup(s, 'index.html:' + (line + off)); };
  (function walk(n) {
    if (!n || typeof n.type !== 'string') return;
    if (n.type === 'BinaryExpression' && n.operator === '+') {
      const ps = flat(n); if (ps.some(isStr)) { emit(ps, n.loc.start.line); ps.forEach(p => p.type === 'TemplateLiteral' ? p.expressions.forEach(walk) : p.type !== 'Literal' && walk(p)); return; }
    }
    if (isStr(n)) { emit([n], n.loc.start.line); (n.expressions || []).forEach(walk); return; }
    for (const k in n) { const v = n[k]; if (Array.isArray(v)) v.forEach(x => x && walk(x)); else if (v && typeof v === 'object' && k !== 'loc') walk(v); }
  })(ast);
}
const page = fs.readFileSync(path.join(SRC, 'index.html'), 'utf8');
let html = page;
for (const m of page.matchAll(/<script>([^]*?)<\/script>/g)) { script(m[1], page.slice(0, m.index).split('\n').length - 1); html = html.replace(m[0], ''); }
markup(html.replace(/<style[^]*?<\/style>/g, ''), 'index.html');
for (const [w, s, isHtml] of JSON.parse(execFileSync('python3', [path.join(__dirname, 'i18n_py.py')], { maxBuffer: 1 << 26 }))) (isHtml ? markup : add)(s, w);

// Vietnamese words without accents: not detected automatically (find new ones with --ascii)
for (const k of ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'Camera sau', '1 camera', '{0} camera', 'Khung HD', 'Nhanh', 'PTZ qua SDK', 'Pin', 'Pin {0}', 'Token bot', 'Xong', '{0} ph', 'trang {0}', 'khung {0}×{1}',
  // sentences put together from several pieces
  'Camera này chưa có ảnh chuyển động nào hôm nay.', 'Camera này chưa có ảnh chuyển động nào trong ngày này.', 'Chưa có ảnh chuyển động nào hôm nay.', 'Chưa có ảnh chuyển động nào trong ngày này.', '(trong camera: {0})', 'Dừng ghi hình (camera vẫn kết nối)', 'hôm qua', 'hôm nay', 'Ảnh lúc {0}']) keys.set(k, 'word list');
if (process.argv.includes('--ascii')) { console.log([...ascii].map(([k, w]) => w + '\t' + k).join('\n')); process.exit(0); }
if (process.argv.includes('--keys')) { console.log(JSON.stringify(Object.fromEntries(keys), null, 1)); process.exit(0); }
let bad = 0;
for (const f of fs.readdirSync(path.join(SRC, 'static')).filter(x => /^lang-.*\.json$/.test(x))) {
  const d = JSON.parse(fs.readFileSync(path.join(SRC, 'static', f), 'utf8')), miss = [...keys].filter(([k]) => !d[k]);
  const ph = s => (s.match(/\{\d\}/g) || []).sort().join(), wrong = Object.entries(d).filter(([k, v]) => k[0] !== '_' && ph(k) !== ph(v));
  const tags = s => (s.match(/<[^>]*>/g) || []).sort().join(), tag = Object.entries(d).filter(([k, v]) => tags(k) !== tags(v));
  console.log(`${f}: ${keys.size - miss.length}/${keys.size} translated, ${wrong.length} with wrong {n}, ${tag.length} with different tags`);
  miss.slice(0, 40).forEach(([k, w]) => console.log(`  missing (${w}): ${k}`)); wrong.concat(tag).forEach(([k]) => console.log('  check: ' + k));
  if (wrong.length || tag.length || (f === 'lang-en.json' && miss.length)) bad = 1;
}
process.exit(bad);
