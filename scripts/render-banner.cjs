// Render the editable identity layer over the bundled illustration, entirely offline.
const { readFile } = require('node:fs/promises');
const { join } = require('node:path');
const { chromium } = require('playwright');

async function renderBanner(browser) {
  const base = join(__dirname, '..', 'docs', 'brand', 'banner', 'dwnshelf-banner');
  const svg = await readFile(base + '.svg', 'utf8');
  const art = await readFile(base + '-art.png');
  const page = await browser.newPage({ viewport: { width: 2400, height: 800 }, offline: true });
  try {
    await page.setContent('<style>body{margin:0}svg{display:block}</style>' +
      svg.replace('dwnshelf-banner-art.png', 'data:image/png;base64,' + art.toString('base64')));
    await page.evaluate(() => document.fonts.ready);
    await page.locator('svg').screenshot({ path: base + '.png' });
  } finally {
    await page.close();
  }
}

module.exports = { renderBanner };
if (require.main === module) {
  chromium.launch().then(async browser => {
    try { await renderBanner(browser); }
    finally { await browser.close(); }
  }).catch(error => { console.error(error); process.exitCode = 1; });
}
