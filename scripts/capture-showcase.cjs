// Capture the real UI. Always start a disposable catalog, never accept an operator URL.
const { chromium } = require('playwright');
const { spawn, execFileSync } = require('node:child_process');
const { once } = require('node:events');
const { mkdtemp, mkdir, copyFile, rm } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const { join, resolve } = require('node:path');
const assert = require('node:assert/strict');

const root = resolve(__dirname, '..');
const python = process.env.PYTHON || join(root, '.venv/bin/python');
const gallery = join(root, 'docs/screenshots');
const includeTour = process.argv.includes('--tour');
const includeGuide = includeTour || process.argv.includes('--guide');
const desktop = { width: 1440, height: 900 };
const phone = { width: 390, height: 844 };

async function startDemo(server) {
  return new Promise((resolve, reject) => {
    let output = '';
    const timeout = setTimeout(() => reject(new Error('Demo did not start in five minutes')), 300000);
    server.once('error', (error) => { clearTimeout(timeout); reject(error); });
    server.once('exit', () => { clearTimeout(timeout); reject(new Error(output)); });
    server.stderr.on('data', (chunk) => {
      output = (output + chunk).slice(-4096);
      const match = output.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
      if (match) { clearTimeout(timeout); resolve(match[1]); }
    });
  });
}

async function capture(browser, origin, folder) {
  const context = await browser.newContext({
    viewport: desktop, reducedMotion: 'reduce', locale: 'en-US', timezoneId: 'UTC',
  });
  const errors = [];
  const page = await context.newPage();
  const shots = {};
  const images = [];
  page.on('pageerror', (error) => errors.push(error.message));
  // The showcase must be reproducible without requesting any external content.
  await context.route('**/*', (route) => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    errors.push('Unexpected request outside the demo');
    return route.abort();
  });
  const click = (selector) => page.locator(selector).first().click();
  async function visit(route, theme = 'midnight', viewport = desktop) {
    await page.setViewportSize(viewport);
    await page.goto(`${origin}/#${route}`);
    await page.waitForFunction(() => currentView() === readRoute().name &&
      refreshPromise === null && byId('health-dot').classList.contains('ok'));
    await page.evaluate((choice) => window.dwnshelfTheme.set(choice), theme);
    await page.evaluate(() => { document.activeElement?.blur(); window.scrollTo(0, 0); });
  }
  async function shot(key, file, target) {
    await page.mouse.move(0, 0);
    await page.waitForFunction(() => (typeof refreshPromise === 'undefined' || refreshPromise === null) && !document.querySelector('.toast') &&
      [...document.images].every((img) => {
        const { width, top, bottom } = img.getBoundingClientRect();
        return !width || bottom <= 0 || top >= innerHeight || (img.complete && img.naturalWidth);
      }));
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(140);
    const geometry = await page.evaluate(() => ({
      width: innerWidth, height: innerHeight,
      fits: document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll('.modal-backdrop:not([hidden]) .modal')].every((el) => el.scrollWidth <= el.clientWidth),
    }));
    assert.ok(geometry.fits, `${key} has horizontal overflow`);
    const path = join(folder, (file || key) + '.jpg');
    if (file) images.push(file + '.jpg');
    const box = target && await page.locator(target).first().boundingBox();
    if (target) assert.ok(box && box.y + box.height / 2 < geometry.height, `Hidden click target on ${key}`);
    shots[key] = { path, ...geometry, point: box ? [box.x + box.width / 2, box.y + box.height / 2] : null };
    await page.screenshot({ path, type: 'jpeg', quality: 95, animations: 'disabled', caret: 'hide' });
    console.log(`Captured ${file || key}`);
  }

  await visit('dashboard');
  assert.match(await page.locator('#spotlight').innerText(), /Quiet Morning/);
  await shot('home', 'overview-midnight', '.spot-details');
  await click('.spot-details');
  await page.locator('.detail-play').waitFor();
  await shot('detail', 'details-midnight', '.detail-play');
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !detailSession && !location.hash.includes('details'));
  await click('#customize-home');
  await page.locator('#home-order input').first().waitFor();
  await shot('customize', 'customize-midnight');
  await page.keyboard.press('Escape');
  await click('#open-tv');
  await page.waitForSelector('.tv-scene img.loaded');
  await page.waitForSelector('#tv-shelves [data-tv-shelf="7"]');
  await shot('tv', 'tv-midnight', '#tv-next');
  await click('#tv-next');
  await page.waitForSelector('.tv-scene img.loaded');
  assert.match(await page.locator('#tv-title').innerText(), /Coastal Rail/);
  await shot('tvRail', 'tv-rail-midnight');
  await page.keyboard.press('Escape');
  await visit('dashboard', 'midnight', phone);
  await shot('mobile', 'mobile-overview-midnight');
  await visit('library', 'daylight', phone);
  await shot('mobileGrid', 'mobile-library-daylight');
  await visit('library', 'daylight');
  await shot('grid', 'library-daylight');
  await visit('library?mode=series');
  const series = await page.locator('.series-tile').filter({ hasText: 'The Scenic Route' }).getAttribute('data-series');
  const tile = '.series-tile[data-series="' + series + '"]';
  await shot('series', 'series-midnight', tile);
  await click(tile);
  await page.waitForFunction(() => state.episodes.length === 4);
  await shot('scenic', 'show-midnight', '[data-season="1"]');
  await click('[data-season="1"]');
  await page.waitForFunction(() => state.episodes.length === 2);
  assert.match(await page.locator('.series-title').innerText(), /S01E02/);
  await shot('season', 'season-midnight');
  await visit('settings', 'daylight');
  await shot('appearance', 'appearance-daylight');
  await visit('new-videos');
  await page.locator('[data-inbox-id]').first().check();
  await page.locator('[data-inbox-id]').nth(2).check();
  await shot('inbox', 'inbox-midnight', '[data-view="jobs"]');
  await visit('sources');
  await shot('sources', 'sources-midnight', '[data-view="new-videos"]');
  await visit('jobs');
  await shot('activity', 'activity-midnight');
  await visit('library');
  await click('#library-tools-button');
  await page.locator('[data-report="largest"]').waitFor();
  await shot('report', 'library-tools-midnight', '#file-review summary');
  await click('#file-review summary');
  await click('#review-start');
  await page.waitForFunction(() => byId('review-status').textContent.includes('Last check'));
  await shot('checked', 'file-check-midnight');
  await click('#file-review summary');
  await click('#library-tools-button');
  await visit('my-collections');
  await shot('groups', 'collections-midnight', '[data-page="my-collections"] [data-collection="4"]');
  await click('[data-page="my-collections"] [data-collection="4"]');
  await page.locator('[data-arrange-group]').waitFor();
  await shot('blue', 'collection-midnight', '[data-arrange-group]');
  await click('[data-arrange-group]');
  await page.locator('#pick-list .arrange-row').first().waitFor();
  await shot('arrange', null, '.arrange-row:last-child [data-move="first"]');
  if (includeGuide) {
    await click('.arrange-row:last-child [data-move="first"]');
    await page.locator('#pick-list .arrange-row:first-child[data-id="3"]').waitFor();
    await shot('moved', null, '#catalog-form [type="submit"]');
    await click('#catalog-form [type="submit"]');
    await page.waitForFunction(() => state.videos[0]?.id === 3);
    await shot('arranged', null, '#search-launch');
  } else {
    await page.keyboard.press('Escape');
  }
  await page.keyboard.press('/');
  await page.locator('#global-search').fill('coast');
  await page.locator('#search-results [data-found-shelf]').waitFor();
  await shot('search', 'search-midnight', '#search-results [data-found-shelf]');
  await click('#search-results [data-found-shelf]');
  await page.locator('#library-tag-filter').waitFor();
  await shot('coast');
  await visit('dashboard');
  await click('.spot-details');
  await click('.detail-play');
  await page.waitForFunction(() => !player.paused && watchData?.chapters?.length && selectedTrack());
  async function pauseAt(time) {
    await page.evaluate((t) => { player.pause(); player.currentTime = t; }, time);
    await page.waitForFunction((t) => !player.seeking && player.readyState >= 2 && Math.abs(player.currentTime - t) < .08, time);
  }
  await pauseAt(15);
  const frames = [];
  if (includeTour) {
    await page.mouse.move(0, 0);
    await page.evaluate(() => player.play());
    let time = 0;
    while (time < 18.5) {
      time = await page.evaluate(() => player.currentTime);
      const path = join(folder, 'frame-' + frames.length + '.jpg');
      await page.screenshot({ path, type: 'jpeg', quality: 95 });
      frames.push({ time: time - 15, path });
      assert.ok(frames.length < 300 && !(await page.evaluate(() => player.paused)), 'Playback stalled');
    }
    assert.ok(frames.length > 3, 'No playback frames');
    console.log('Recorded ' + frames.length + ' playback frames');
  }
  await pauseAt(18.5);
  await shot('player', 'player-midnight', '[data-panel="captions"]');
  shots.player.frames = frames;
  await page.setViewportSize(phone);
  await shot('mobilePlayer', 'mobile-player-midnight');
  await page.setViewportSize(desktop);
  await click('[data-panel="captions"]');
  await page.locator('#transcript .watch-cue').first().waitFor();
  await page.locator('#find-cue').fill('Paddle');
  await shot('transcript', null, '#bookmark-now');
  await click('#bookmark-now');
  await page.locator('#catalog-form [name="label"]').fill('The water turns gold');
  await shot('bookmark', null, '#catalog-form [type="submit"]');
  await click('#catalog-form [type="submit"]');
  await page.getByText('The water turns gold', { exact: true }).first().waitFor();
  await shot('saved', null, '#minimize-player');
  await click('#minimize-player');
  await click('.sidebar [data-view="library"]');
  await page.locator('#library-card-grid .video-card').first().waitFor();
  if (await page.locator('#clear-filters').isVisible()) await click('#clear-filters');
  await page.waitForFunction(() => state.videos.length === 15);
  await shot('mini', 'mini-player-midnight', '.sidebar [data-view="my-collections"]');
  await click('#mini-close');
  await page.waitForFunction(() => pendingSaves.size === 0);
  await visit('history?tab=bookmarks');
  await page.getByText('The water turns gold', { exact: true }).first().waitFor();
  await shot('history', 'bookmarks-midnight');
  await visit('library?mode=albums');
  const album = await page.locator('.album-tile').filter({ hasText: 'Waterlines' }).getAttribute('data-album');
  const selector = `.album-tile[data-album="${album}"]`;
  await shot('albums', 'albums-midnight', selector);
  await click(selector);
  await page.waitForFunction(() => state.albumTracks?.length === 3);
  assert.deepEqual(await page.locator('.track-play strong').allTextContents(), ['Below the Surface', 'Sea Glass', 'Wake Lines']);
  await shot('waterlines', 'album-midnight', '[data-album-action="play"]');
  await click('[data-album-action="play"]');
  await page.waitForFunction(() => !player.paused && !byId('audio-art').hidden && watchData?.chapters?.length);
  await page.evaluate(() => player.pause());
  await shot('audio', 'audio-midnight');
  await click('#player-close');
  const login = execFileSync(python, ['scripts/create-demo-catalog.py', '--login-page'], { cwd: root, encoding: 'utf8' });
  await page.route(origin + '/login', (route) => route.fulfill({ contentType: 'text/html', body: login }));
  await page.goto(origin + '/login');
  await page.locator('#login-link').waitFor();
  await page.evaluate(() => window.dwnshelfTheme.set('daylight'));
  await shot('login', 'oidc-login-daylight');
  assert.deepEqual(errors, []);
  await context.close();
  return { shots, images };
}

async function main() {
  const folder = await mkdtemp(join(tmpdir(), 'dwnshelf-showcase-'));
  const server = spawn(python, ['scripts/create-demo-catalog.py', '--serve', '--port', '0'], {
    cwd: root, stdio: ['ignore', 'inherit', 'pipe'],
  });
  let browser;
  try {
    const origin = await startDemo(server);
    browser = await chromium.launch({ headless: true, downloadsPath: folder });
    await require('./render-banner.cjs').renderBanner(browser);
    const { images, shots } = await capture(browser, origin, folder);
    if (includeGuide) {
      const { buildShowcase } = require('./build-showcase.cjs');
      await buildShowcase({ root, browser, folder, shots });
    }
    if (includeTour) {
      const { renderTour } = require('./render-tour.cjs');
      await renderTour({ root, browser, origin, folder, shots });
      // Only include the two files from this run. Other files in dist/ may be private.
      const bundle = 'Dwnshelf-Preview.zip';
      const names = ['Dwnshelf-Showcase.html', 'Dwnshelf-Tour.mp4'];
      execFileSync(python, ['-m', 'zipfile', '-c', bundle, ...names], { cwd: folder });
      execFileSync(python, ['-m', 'zipfile', '-t', bundle], { cwd: folder });
      await copyFile(join(folder, bundle), join(root, 'dist', bundle));
      console.log('Saved the offline walkthrough and movie together in dist/' + bundle);
    }
    await mkdir(gallery, { recursive: true });
    for (const name of images) await copyFile(join(folder, name), join(gallery, name));
    console.log(`Saved ${images.length} images in ${gallery}`);
  } finally {
    await browser?.close();
    if (server.pid && server.exitCode === null && !server.signalCode) {
      const done = once(server, 'exit');
      server.kill('SIGTERM');
      await done;
    }
    await rm(folder, { recursive: true, force: true });
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
