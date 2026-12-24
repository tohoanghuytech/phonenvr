/* PhoneNVR interface translation. The page is written in Vietnamese; this script swaps the text as it appears on screen.
   A language is one file, static/lang-<code>.json: {"Vietnamese text": "translation"}. {0}, {1}… stand for changing parts.
   See docs/translating.md. */
(() => {
  'use strict';
  const root = document.documentElement, meta = document.querySelector('meta[name="pnvr-i18n"]');
  let conf = {}; try { conf = JSON.parse(meta.content); } catch (e) { /* no meta: Vietnamese only */ }
  const langs = Object.assign({ vi: 'Tiếng Việt' }, conf.langs), has = l => Object.prototype.hasOwnProperty.call(langs, l);
  const stored = () => { try { return localStorage.uilang; } catch (e) { return ''; } };
  const fromBrowser = () => (navigator.languages || [navigator.language || '']).map(x => x.toLowerCase().split('-')[0]).find(has);
  const lang = [stored(), conf.default, fromBrowser(), 'en'].find(l => l && has(l)) || 'vi';

  const load = l => { try { const x = new XMLHttpRequest(); x.open('GET', `/static/lang-${l}.json?v=${conf.v || ''}`, false); x.send(); return x.status === 200 ? JSON.parse(x.responseText) : {}; } catch (e) { return {}; } };
  // Before the first paint, on purpose synchronous. Text missing from a language falls back to English, then Vietnamese.
  const dict = lang === 'vi' ? {} : Object.assign(has('en') ? load('en') : {}, lang === 'en' ? {} : load(lang));

  const norm = s => s.replace(/\s+/g, ' ').trim(), exact = new Map(), pats = [], cache = new Map();
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  for (const [k, v] of Object.entries(dict)) {
    if (k[0] === '_' || !v) continue;
    if (!/\{\d\}/.test(k)) { exact.set(k, v); continue; }
    // a changing part never runs across " · ", the separator between independent pieces of text
    const parts = k.split(/\{\d\}/), ids = k.match(/\{(\d)\}/g).map(x => x[1]);
    pats.push({ re: new RegExp('^' + parts.map(esc).join('((?:(?! · )[^])*?)') + '$'), ids, v, n: parts.join('').length });
  }
  pats.sort((a, b) => b.n - a.n);

  let names = new Set();
  const VN = /[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]/i;
  const missing = new Set();                                  // texts that still show Vietnamese, for translators: I18N.missing in the console
  const leftover = s => { let x = s; for (const n of [...names].sort((a, b) => b.length - a.length)) x = x.split(n).join(''); return VN.test(x); };
  function core(s, depth) {
    if (!s || names.has(s)) return s;
    if (exact.has(s)) return exact.get(s);
    for (const n of names) if (s.startsWith(n) && /^( \(|[,:]| –)/.test(s.slice(n.length))) return n + edge(s.slice(n.length), depth + 1);   // "Front door (offline)"
    for (const n of names) if (depth < 4 && !s.includes(' · ') && s.endsWith(' ' + n)) { const l = s.slice(0, -n.length - 1), r = edge(l, depth + 1); if (r !== l) return r + ' ' + n; }   // "Hide Front door"
    let best;
    for (const p of pats) {
      const m = p.re.exec(s); if (!m) continue;
      const got = {}; p.ids.forEach((id, i) => { got[id] = depth < 4 ? edge(m[i + 1], depth + 1) : m[i + 1]; });
      const r = p.v.replace(/\{(\d)\}/g, (_, d) => got[d] === undefined ? '' : got[d]);
      if (!leftover(r)) return r;
      if (!best) best = r;                                       // a changing part is still Vietnamese: maybe another entry fits better
    }
    if (best) return best;
    if (s.includes(' · ')) return s.split(' · ').map(x => edge(x, depth + 1)).join(' · ');
    // no entry for the whole text: translate the pieces that are known, "a (b)", "a: b", "a, b"
    for (const re of [/^([^(]+)( )(\([^()]+\))(.*)$/, /^(.+?)(: )(.+)$/, /^(.+?)(, )(.+)$/]) {
      const m = depth < 4 && re.exec(s); if (!m) continue;
      let r = m[3]; if (r[0] === '(') { r = core(r, depth + 1); if (r === m[3]) r = '(' + edge(r.slice(1, -1), depth + 1) + ')'; } else r = edge(r, depth + 1);
      const l = edge(m[1], depth + 1); if (l !== m[1] || r !== m[3]) return l + m[2] + r + (m[4] || '');
    }
    return s;
  }
  // keep leading/trailing spaces and punctuation such as " · ", "(", ":" out of the lookup
  function edge(s, depth) {
    const t = norm(s); if (!t) return s;
    if (exact.has(t) || names.has(t)) return s.match(/^\s*/)[0] + core(t, depth) + s.match(/\s*$/)[0];
    // the whole text first, then without the outer separators, then also without brackets and quotes
    const cut = [/^([\s·•,:;–-]*)([^]*?)([\s·•,:;]*)$/, /^([\s·•●▶⏸\ufe0f(“"–—:,;-]*)([^]*?)([\s·)”":,;…-]*)$/].map(x => x.exec(s)).filter(m => m && m[2]);
    for (const m of cut) if (exact.has(norm(m[2]))) return m[1] + exact.get(norm(m[2])) + m[3];
    const whole = core(t, depth);
    const full = whole === t ? s : s.match(/^\s*/)[0] + whole + s.match(/\s*$/)[0];
    if (whole !== t && !leftover(whole)) return full;
    for (const m of cut) { const k = norm(m[2]), r = core(k, depth); if (r !== k && (whole === t || !leftover(r))) return m[1] + r + m[3]; }
    return full;
  }
  function t(s) {
    if (lang === 'vi' || typeof s !== 'string' || !s) return s;
    if (names.has(norm(s))) return s;
    let r = cache.get(s);
    if (r === undefined) { const one = s.includes('\n') ? core(norm(s), 0) : ''; r = one && !VN.test(one.replace(/[“"][^”"]*[”"]/g, '')) ? one.replace('? ', '?\n\n') : s.includes('\n') ? s.split('\n').map(x => edge(x, 0)).join('\n') : edge(s, 0); if (cache.size > 3000) cache.clear(); cache.set(s, r);
      if (leftover(r)) missing.add(s); }
    return r;
  }

  const ATTR = ['title', 'placeholder', 'aria-label', 'alt'], SKIP = /^(SCRIPT|STYLE|TEXTAREA|CODE)$/, BARE = /^(B|CODE|BR|I)$/;
  const done = new WeakMap();                                  // text node, or element + attribute -> what we wrote, so our own change is not translated again
  function text(n) {
    const p = n.parentElement; if (!p || SKIP.test(p.tagName) || p.closest('[translate="no"]') || done.get(n) === n.data) return;
    const src = n.data.includes('\n') && !/pre/.test(getComputedStyle(p).whiteSpace) ? n.data.replace(/\s+/g, ' ') : n.data;   // a line break in the HTML source is just a space
    const r = t(src); if (r === src) return; if (r !== n.data) { n.data = r; done.set(n, r); }
  }
  // "Press <b>Save</b> to…": a sentence with simple inline tags is one unit, so word order can change
  function unit(e) {
    if (!e.firstElementChild || SKIP.test(e.tagName)) return;
    for (const c of e.children) if (!BARE.test(c.tagName) || c.attributes.length || c.firstElementChild) return;
    const k = norm(e.innerHTML), r = exact.get(k); if (r !== undefined && r !== k && !e.closest('[translate="no"]')) e.innerHTML = r;
  }
  function attrs(e) {
    for (const a of ATTR) {
      const v = e.getAttribute(a), d = done.get(e) || {}; if (!v || d[a] === v) continue;
      const r = t(v); if (r !== v) { d[a] = r; done.set(e, d); e.setAttribute(a, r); }
    }
  }
  function tree(n) {
    if (n.nodeType === 3) { if (n.parentElement) unit(n.parentElement); return n.isConnected && text(n); }
    if (n.nodeType !== 1 || SKIP.test(n.tagName)) return;
    [n, ...n.querySelectorAll('*')].forEach(e => { unit(e); attrs(e); });
    const w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT); while (w.nextNode()) text(w.currentNode);
  }

  root.lang = lang;
  if (lang !== 'vi') {
    const watch = () => new MutationObserver(ms => { for (const m of ms) {
      if (m.type === 'childList') m.addedNodes.forEach(n => n.isConnected && tree(n));
      else if (m.type === 'characterData') text(m.target);
      else attrs(m.target);
    } }).observe(document, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTR });
    // Whole sentences can only be matched once they are complete, so wait for the end of the document and hide it until then.
    root.style.visibility = 'hidden';
    document.addEventListener('DOMContentLoaded', () => { try { tree(root); watch(); } finally { root.style.visibility = ''; } });
    for (const f of ['alert', 'confirm', 'prompt']) { const o = window[f].bind(window); window[f] = (m, ...a) => o(t(m), ...a); }
  }

  window.I18N = {
    lang, langs, t, missing,
    locale: { vi: 'vi-VN', en: 'en-GB' }[lang] || lang,
    set(l) { try { localStorage.uilang = l; } catch (e) { /* private mode */ } },
    setNames(list) { const s = new Set(list.filter(Boolean).map(norm)); if (s.size !== names.size || [...s].some(x => !names.has(x))) { names = s; cache.clear(); } }   // camera, group and user names are never translated
  };
})();
