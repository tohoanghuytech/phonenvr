// Makes the icons in src/static from docs/img/logo.svg.   node tools/icons.js   (needs: npm ci && npx playwright install chromium)
const { chromium } = require('playwright'), fs = require('fs'), path = require('path');
const R = path.join(__dirname, '..'), svg = fs.readFileSync(path.join(R, 'docs/img/logo.svg'), 'utf8');
const square = svg.replace('rx="112"', '');                                                    // iOS and Android cut the corners themselves
const maskable = square.replace('<g id="mark">', '<g id="mark" transform="translate(256 256) scale(.8) translate(-256 -256)">');   // stay inside the safe circle
(async () => {
  const b = await chromium.launch(), p = await b.newPage();
  for (const [name, size, s] of [['favicon', 64, svg], ['icon-180', 180, square], ['icon-512', 512, svg], ['icon-maskable', 512, maskable]]) {
    await p.setViewportSize({ width: size, height: size });
    await p.setContent(`<style>*{margin:0}svg{display:block;width:${size}px;height:${size}px}</style>${s}`);
    await p.screenshot({ path: path.join(R, 'src/static', name + '.png'), omitBackground: true });
  }
  await b.close();
})();
