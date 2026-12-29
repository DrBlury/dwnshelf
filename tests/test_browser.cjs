const { test, before, after, beforeEach, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir, userInfo } = require('node:os');
const path = require('node:path');
const { chromium, firefox, webkit } = require('playwright');

function testBrowser() {
  const name = process.env.DWNSHELF_TEST_BROWSER || 'chromium';
  if (name === 'chromium') return chromium;
  if (name === 'firefox') return firefox;
  assert.equal(name, 'webkit', 'Choose chromium, firefox or webkit');
  if (process.platform === 'darwin') {
    // WebKit requires the login user's unmodified Home and default keychain.
    assert.equal(process.env.HOME, userInfo().homedir, 'WebKit requires the login HOME');
    assert.ok(!process.env.CFFIXED_USER_HOME, 'WebKit requires the normal user environment');
    const keychain = execFileSync('/usr/bin/security', ['default-keychain', '-d', 'user'], { encoding: 'utf8' });
    assert.ok(keychain.trim(), 'WebKit needs the existing default keychain');
  }
  return webkit;
}

const root = path.resolve(__dirname, '..');
const python = process.env.PYTHON || path.join(root, '.venv/bin/python');
let browser, server, directory, origin, page;
let errors = [];

before(async () => {
  directory = mkdtempSync(path.join(tmpdir(), 'dwnshelf-browser-'));
  execFileSync(python, ['scripts/create-demo-catalog.py', '--test-fixture', '--data-dir', path.join(directory, 'data'), '--library-dir', path.join(directory, 'library')], { cwd: root });
  const environment = Object.fromEntries(Object.entries(process.env).filter(([key]) => !key.startsWith('DWNSHELF_')));
  server = spawn(python, ['-m', 'uvicorn', 'dwnshelf.main:create_app', '--factory', '--host', '127.0.0.1', '--port', '0', '--no-access-log'], {
    cwd: root, env: { ...environment, DWNSHELF_DATA_DIR: path.join(directory, 'data'), DWNSHELF_LIBRARY_DIR: path.join(directory, 'library'), DWNSHELF_WORKER_ENABLED: 'false', DWNSHELF_SCAN_ON_START: 'false' }, stdio: ['ignore', 'ignore', 'pipe'],
  });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Isolated test server did not start')), 15000);
    let output = '';
    server.stderr.on('data', (chunk) => {
      output = (output + chunk).slice(-4096);
      const match = output.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
      if (match) { origin = match[1]; clearTimeout(timer); resolve(); }
    });
    server.once('exit', (code) => { clearTimeout(timer); reject(new Error(`Test server exited ${code}: ${output}`)); });
  });
  browser = await testBrowser().launch({ headless: true, downloadsPath: directory });
});

after(async () => {
  await browser?.close();
  if (server && server.exitCode === null) {
    const stopped = new Promise((resolve) => server.once('exit', resolve));
    server.kill('SIGTERM'); await stopped;
  }
  if (directory) rmSync(directory, { recursive: true, force: true });
});

beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  errors = []; page.on('pageerror', (error) => errors.push(error.message));
});
afterEach(async () => { await page.close(); assert.deepEqual(errors, []); });

async function ready(route = '/') {
  await page.goto(`${origin}${route}`);
  await page.waitForFunction(() => document.querySelector('#health-dot').classList.contains('ok') && currentView() === readRoute().name && refreshPromise === null);
}

async function settled() {
  await page.waitForFunction(() => refreshPromise === null);
}

test('featured picks and shelves support directional navigation without starting playback', async () => {
  await ready();
  const ids = await page.locator('.spot-dot').evaluateAll(nodes => nodes.map(node => node.dataset.feature));
  assert.equal(ids.length, 5);
  assert.equal(new Set(ids).size, ids.length);
  for (const width of [320, 570, 640, 900, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const clear = await page.locator('.spot-controls').evaluate(controls => {
      const box = controls.getBoundingClientRect();
      return [...document.querySelectorAll('.spot-actions > *')].every(action => {
        const bounds = action.getBoundingClientRect();
        return bounds.bottom <= box.top || bounds.right <= box.left;
      });
    });
    assert.ok(clear, `Featured title controls overlap at ${width}px`);
  }
  await page.locator('#spotlight .open-video').press('ArrowRight');
  assert.equal(await page.locator('#spotlight .open-video').getAttribute('data-video'), ids[1]);
  await page.keyboard.press('ArrowLeft');
  assert.equal(await page.locator('.spot-dot:focus').getAttribute('data-feature'), ids[0]);
  const cards = page.locator('#recent-rail .media-thumb');
  await cards.first().press('ArrowRight');
  assert.ok(await cards.nth(1).evaluate(node => node === document.activeElement));
  await page.keyboard.press('End');
  assert.ok(await cards.last().evaluate(node => node === document.activeElement));
  assert.ok(await page.locator('#player-modal').isHidden());
});

test('history and download status filters survive reload and browser Back', async () => {
  await page.setViewportSize({ width: 320, height: 720 });
  await ready('/#history');
  await page.locator('[data-history=in_progress]').click(); await settled();
  assert.ok(await page.evaluate(() => state.historyItems.length && state.historyItems.every(item => item.position_seconds > 0 && !item.watched)));
  await page.locator('[data-history=watched]').click(); await settled();
  await page.reload(); await settled();
  assert.equal(await page.locator('[data-history=watched]').getAttribute('aria-pressed'), 'true');
  assert.ok(await page.evaluate(() => state.historyItems.length && state.historyItems.every(item => item.watched)));
  await page.goBack();
  await page.waitForFunction(() => state.historyTab === 'in_progress' && !refreshPromise);
  await ready('/#jobs?q=Coastal');
  await page.locator('[data-transfer-filter=completed]').click(); await settled();
  assert.equal(await page.locator('#transfer-status').inputValue(), 'completed');
  assert.equal(await page.locator('#transfer-search').inputValue(), 'Coastal');
  await page.locator('[data-transfer-filter=queued]').click(); await settled();
  assert.equal(await page.locator('#transfer-status').inputValue(), 'queued');
  await page.goBack();
  await page.waitForFunction(() => byId('transfer-status').value === 'completed' && !refreshPromise);
  assert.equal(await page.locator('[data-transfer-filter=completed]').getAttribute('aria-pressed'), 'true');
  await page.locator('[data-transfer-filter=completed]').click(); await settled();
  assert.equal(await page.locator('#transfer-status').inputValue(), '');
});

test('a bookmarked page beyond the last page loads the corrected page immediately', async () => {
  await ready('/#library?mode=all&page=999&pageSize=2');
  assert.equal(await page.locator('#library-card-grid .video-card').count(), 2);
  assert.match(page.url(), /page=4&/);
  assert.equal(await page.locator('[data-pagination="library"] .pagination-summary').first().textContent(), '7–8 of 8');
});

test('reapplying the current page preserves loaded thumbnails', async () => {
  await ready('/#library?mode=all&page=1&pageSize=2');
  await page.locator('[data-pagination="library"] [data-page-number]').first().fill('1');
  await page.locator('[data-pagination="library"] [data-page-number]').first().press('Tab');
  await settled();
  assert.equal(await page.locator('#library-card-grid img[data-thumbnail-key]').count(), 2);
});

test('a directly opened video plays and can toggle its favorite twice', async () => {
  await ready('/videos/1');
  await page.waitForFunction(() => document.querySelector('#video-player').readyState >= 1);
  await page.locator('#video-player').evaluate((video) => { video.muted = true; return video.play(); });
  await page.waitForFunction(() => document.querySelector('#video-player').currentTime > 0);
  await page.locator('#video-player').evaluate((video) => video.pause());
  const favorite = page.locator('#player-favorite-button');
  const original = await favorite.getAttribute('aria-pressed');
  for (const expected of [String(original !== 'true'), original]) {
    const response = page.waitForResponse((response) => response.url().endsWith('/api/videos/1') && response.request().method() === 'PATCH');
    await favorite.click(); assert.equal((await response).status(), 200);
    await settled(); assert.equal(await favorite.getAttribute('aria-pressed'), expected);
  }
  await page.locator('#player-close').click();
  assert.equal(await page.locator('#video-player').getAttribute('src'), null);
});

test('opening a creator from Overview filters the library on the first click', async () => {
  await ready();
  const creator = page.locator('#recent-rail [data-creator-browse]').first();
  const id = await creator.getAttribute('data-creator-browse');
  await creator.click();
  await page.waitForFunction((creatorId) => currentView() === 'library' && refreshPromise === null && document.querySelector('#library-creator').value === creatorId, id);
  const ids = await page.locator('#library-card-grid [data-creator-browse]').evaluateAll((nodes) => nodes.map((node) => node.dataset.creatorBrowse));
  assert.ok(ids.length > 0); assert.ok(ids.every((value) => value === id));
});

test('creator merges refresh the creator list immediately', async () => {
  await ready('/#library?mode=creators');
  const originalCount = await page.locator('.creator-card').count();
  // Intercept only the destructive mutation; the refresh still consumes the real
  // catalog. Count the fresh creator request to prove the cached list is invalidated.
  let creatorReads = 0;
  page.on('request', (request) => { if (request.url().endsWith('/api/creators')) creatorReads++; });
  await page.route('**/api/creators/*/merge', (route) => route.fulfill({ json: { creator: { name: 'Merged demo' } } }));
  await page.locator('.creator-merge-action').first().click();
  await page.locator('#creator-merge-target').selectOption({ index: 1 });
  await page.locator('#creator-merge-submit').click();
  await page.waitForFunction(() => document.querySelector('#creator-merge-modal').hidden && refreshPromise === null);
  assert.ok(creatorReads > 0); assert.equal(await page.locator('.creator-card').count(), originalCount);
});

test('polling changed settings preserves the form being edited', async () => {
  await ready('/#settings');
  await page.locator('#download-format').fill('my-unsaved-format');
  await page.route('**/api/settings', (route) => route.fulfill({ json: { download_format: 'server-format', write_subtitles: true, sync_interval_hours: 8 } }));
  await page.evaluate(() => refresh({ background: true }));
  assert.equal(await page.locator('#download-format').inputValue(), 'my-unsaved-format');
});

test('mobile navigation keeps focus inside the open drawer and restores it when closed', async () => {
  await page.setViewportSize({ width: 390, height: 844 }); await ready();
  assert.equal(await page.locator('.sidebar').evaluate((node) => node.inert), true);
  await page.locator('#menu-button').click();
  for (let index = 0; index < 16; index++) {
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.querySelector('.sidebar').contains(document.activeElement)), true);
  }
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#menu-button').evaluate((node) => node === document.activeElement), true);
  assert.equal(await page.locator('main').evaluate((node) => node.inert), false);
});

test('all main views fit desktop, tablet and narrow mobile screens', async () => {
  await ready();
  const views = await page.locator('.nav-item[data-view]').evaluateAll((nodes) => nodes.map((node) => node.dataset.view));
  for (const width of [1280, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    for (const view of views) {
      await ready(`/#${view}`);
      const size = await page.evaluate(() => ({ document: document.documentElement.scrollWidth, viewport: innerWidth }));
      assert.ok(size.document <= size.viewport + 1, `${view} overflows at ${width}px: ${JSON.stringify(size)}`);
    }
  }
});

test('source deletion confirmation can be cancelled without sending a deletion', async () => {
  await ready('/#sources');
  let mutations = 0; page.on('request', (request) => { if (request.method() === 'DELETE') mutations++; });
  await page.locator('.source-delete-action').first().click();
  assert.match(await page.locator('#confirm-message').textContent(), /will stay in your library/);
  await page.locator('#confirm-cancel').click();
  assert.equal(await page.locator('#confirm-modal').isHidden(), true); assert.equal(mutations, 0);
});

test('library tabs support arrow keys and the narrow Add button has a name', async () => {
  await page.setViewportSize({ width: 320, height: 844 }); await ready('/#library');
  assert.equal(await page.getByRole('button', { name: 'Add source', exact: true }).count(), 1);
  await page.getByRole('tab', { name: 'All media' }).focus();
  await page.keyboard.press('ArrowRight'); await settled();
  assert.equal(await page.getByRole('tab', { name: 'Creators' }).getAttribute('aria-selected'), 'true');
  assert.equal(await page.getByRole('tabpanel', { name: 'Creators' }).isVisible(), true);
  await page.keyboard.press('End'); await settled();
  assert.equal(await page.getByRole('tabpanel', { name: 'Tags', exact: true }).isVisible(), true);
  await page.keyboard.press('Home'); await settled();
  assert.equal(await page.getByRole('tab', { name: 'All media' }).getAttribute('tabindex'), '0');
});

test('unknown routes inherited from Object.prototype return to Overview', async () => {
  await ready('/#constructor');
  assert.equal(await page.locator('.view.active').getAttribute('data-page'), 'dashboard');
  assert.equal(await page.locator('#page-title').textContent(), 'Overview');
});

test('saving settings preserves edits made while the save response is pending', async () => {
  await ready('/#settings');
  let release;
  const pending = new Promise((resolve) => { release = resolve; });
  await page.route('**/api/settings', async (route) => {
    if (route.request().method() !== 'PUT') return route.continue();
    const submitted = route.request().postDataJSON();
    await pending; await route.fulfill({ json: submitted });
  });
  await page.locator('#download-format').fill('first-edit');
  const requested = page.waitForRequest((request) => request.url().endsWith('/api/settings') && request.method() === 'PUT');
  await page.locator('#settings-form [type="submit"]').click(); await requested;
  await page.locator('#download-format').fill('newer-unsaved-edit');
  release();
  await page.waitForFunction(() => !document.querySelector('#settings-form [type="submit"]').disabled);
  assert.equal(await page.locator('#download-format').inputValue(), 'newer-unsaved-edit');
  await page.evaluate(() => refresh({ background: true }));
  assert.equal(await page.locator('#download-format').inputValue(), 'newer-unsaved-edit');
});

test('spotlight starts playback, persists a pause and resumes after reload', async () => {
  await ready();
  await page.getByRole('button', { name: 'Next feature' }).click();
  assert.match(await page.locator('#spotlight h2').textContent(), /Coastal Rail/);
  await page.getByRole('button', { name: 'Previous feature' }).click();
  await page.locator('#spotlight .open-video').click();
  await page.waitForFunction(() => !player.paused && player.currentTime > 0);
  const pause = page.waitForResponse((response) => response.url().endsWith('/api/videos/1/playback'));
  await page.locator('video').evaluate(async (video) => {
    video.currentTime = 4;
    await new Promise((resolve) => video.addEventListener('seeked', resolve, { once: true }));
    video.pause();
  });
  assert.equal((await pause).status(), 200);
  await page.locator('#player-close').click();
  await ready('/#dashboard');
  const resume = page.locator('#continue-rail .media-thumb[data-video="1"]');
  assert.equal(await resume.locator('.play-progress').count(), 1);
  await resume.click();
  await page.waitForFunction(() => !player.paused && player.currentTime >= 4);
  assert.ok(await page.locator('video').evaluate((video) => video.currentTime < 7));
  await page.locator('#player-collect').click();
  await page.locator('#collection-choices button').first().waitFor();
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('#player-modal').isVisible());
  await page.locator('#player-restart').click();
  await page.waitForFunction(() => !player.paused && player.currentTime < 2);
  await page.locator('#player-watched').click();
  await page.waitForFunction(() => document.querySelector('#player-watched').getAttribute('aria-pressed') === 'true');
  await page.locator('#player-close').click();
  await ready('/#library?mode=all&watch=watched');
  assert.equal(await page.locator('.view.active .media-thumb[data-video="1"] .watched-mark').count(), 1);
  await page.locator('[data-video-layout="list"]').click();
  assert.equal(await page.locator('#library-table-body tr').count(), 2);
  await page.locator('#library-table-body tr').filter({ hasText: 'Quiet Morning' }).locator('summary').click();
  await page.getByRole('button', { name: 'Mark unwatched' }).click();
  await page.waitForFunction(() => document.querySelectorAll('#library-table-body tr').length === 1);
});

test('bulk collection changes survive reload and deleting a collection keeps the videos', async () => {
  await ready('/#library?mode=all&pageSize=2');
  await page.locator('#select-visible-button').click();
  await page.locator('#bulk-collect').click();
  await page.locator('#collection-name').fill('Evenings & weekends');
  await page.locator('#collection-save').click();
  await page.locator('#collection-modal').waitFor({ state: 'hidden' });
  await page.locator('[data-view="my-collections"]').click();
  await page.locator('.collection-card').filter({ hasText: 'Evenings & weekends' }).click();
  await settled();
  assert.match(page.url(), /collection=\d/);
  await page.reload(); await settled();
  assert.equal(await page.locator('#library-result-count').textContent(), '2 results');
  await page.locator('#rename-collection').click();
  await page.locator('#collection-name').fill('Weekend reel');
  await page.locator('#collection-save').click();
  await page.getByRole('heading', { name: 'Weekend reel' }).waitFor();
  await page.locator('.video-card-select').first().click();
  await page.locator('#bulk-uncollect').click();
  await page.getByText('1 result', { exact: true }).waitFor();
  await page.locator('#delete-collection').click();
  await page.locator('#confirm-accept').click();
  await page.waitForFunction(() => currentView() === 'my-collections' && refreshPromise === null);
  assert.equal(await page.locator('#collection-grid').getByText('Weekend reel').count(), 0);
  await page.locator('[data-view="library"]').click(); await settled();
  assert.equal(await page.locator('#library-result-count').textContent(), '8 results');
});

test('global search, source browsing and watch filters work with browser history', async () => {
  await ready('/#sources');
  await page.locator('[data-source-browse="1"]').click(); await settled();
  assert.equal(await page.locator('#library-context h2').textContent(), 'Field Notes');
  assert.equal(await page.locator('#library-card-grid .video-card').count(), 6);
  assert.equal(await page.locator('#library-card-grid .media-thumb.open-video').count(), 2);
  assert.equal(await page.locator('#library-card-grid .download-action').count(), 4);
  await page.keyboard.press('/');
  await page.locator('#global-search').fill('Coastal');
  await page.locator('#search-results .search-result').first().waitFor();
  await page.locator('#global-search').press('Enter'); await settled();
  assert.equal(await page.locator('#library-card-grid .video-card').count(), 1);
  await page.locator('#library-watch').selectOption('in_progress'); await settled();
  await page.reload(); await settled();
  assert.equal(await page.locator('#library-watch').inputValue(), 'in_progress');
  assert.equal(await page.locator('#library-search').inputValue(), 'Coastal');
  await page.goBack(); await settled();
  assert.equal(await page.locator('#library-context h2').textContent(), 'Field Notes');
  assert.equal(await page.locator('#library-watch').inputValue(), '');
});

test('play shown advances to the next downloaded item on completion', async () => {
  await ready('/#library?mode=all&sort=newest');
  await page.locator('#play-shown').click();
  await page.waitForFunction(() => !player.paused && player.currentTime > 0);
  assert.equal(await page.locator('#autoplay').isChecked(), true);
  assert.match(await page.locator('#next-video').textContent(), /Coastal Rail/);
  await page.locator('video').evaluate((video) => { video.currentTime = video.duration - 0.3; });
  await page.waitForFunction(() => state.currentVideo.id === 2 && !player.paused);
  await page.locator('#player-close').click();
  await page.waitForFunction(() => pendingSaves.size === 0);
  assert.equal((await (await page.request.get(origin + '/api/videos/1')).json()).watched, 1);
});

test('video menus on a phone allow reversible, searchable library title edits', async () => {
  await page.setViewportSize({ width: 320, height: 740 });
  await ready('/#library?mode=all&q=Summer');
  await page.locator('#library-card-grid summary').click();
  await page.getByRole('button', { name: 'Edit title' }).click();
  await page.locator('#display-title').fill('Mountain <lake>');
  await page.locator('#display-title').press('Enter');
  await page.locator('#title-modal').waitFor({ state: 'hidden' });
  await ready('/#library?mode=all&q=Mountain');
  assert.equal(await page.locator('#library-card-grid .video-title').textContent(), 'Mountain <lake>');
  await page.locator('#library-card-grid summary').click();
  await page.getByRole('button', { name: 'Edit title' }).click();
  await page.locator('#restore-title').click();
  await page.locator('#library-empty').waitFor();
});

test('empty library offers a working scan action without needing a source', async () => {
  await page.route('**/api/home', async (route) => {
    const { layout } = await (await route.fetch()).json();
    await route.fulfill({ json: { layout, recent: [], continue: [], favorites: [], later: [], collections: [], pinned: [] } });
  });
  await ready();
  assert.ok(await page.locator('#spotlight').isHidden());
  const queued = page.waitForResponse((response) => response.url().endsWith('/api/library/scan'));
  await page.locator('#quick-start [data-scan]').click();
  assert.equal((await queued).status(), 202);
  await page.waitForFunction(() => currentView() === 'jobs' && refreshPromise === null);
});

test('missing artwork keeps titles and progress usable', async () => {
  await page.route('**/thumbnail?**', (route) => route.fulfill({ status: 404 }));
  await ready();
  await page.locator('#spotlight .spot-image').waitFor({ state: 'hidden' });
  assert.ok(await page.locator('#spotlight .open-video').isVisible());
  const first = page.locator('#continue-rail .media-thumb').first();
  await first.locator('.missing-cover').waitFor();
  assert.ok(await first.locator('.play-progress').isVisible());
});

test('collection membership and clearing progress work from the video menu', async () => {
  await ready('/#library?mode=all&q=Four+Herbs');
  await page.locator('#library-card-grid summary').click();
  await page.getByRole('button', { name: 'Add to collection' }).click();
  const choice = page.locator('#collection-choices button').filter({ hasText: 'Out of town' });
  assert.match(await choice.textContent(), /Add/);
  await choice.click();
  await page.locator('#collection-modal').waitFor({ state: 'hidden' });
  await settled();
  await page.locator('#library-card-grid summary').click();
  await page.getByRole('button', { name: 'Add to collection' }).click();
  assert.match(await choice.textContent(), /Remove/);
  await choice.click();
  await page.locator('#collection-modal').waitFor({ state: 'hidden' });
  await settled();
  await page.locator('#library-card-grid summary').click();
  await page.getByRole('button', { name: 'Clear progress' }).click();
  await page.locator('#library-card-grid .play-progress').waitFor({ state: 'detached' });
  assert.equal((await (await page.request.get(origin + '/api/videos/5')).json()).last_played_at, null);
});

test('details support bookmarks, related titles, reversible personal saves and browser Back', async () => {
  await ready();
  await page.locator('#spotlight [data-details]').click();
  await page.locator('.detail-play').waitFor();
  assert.match(page.url(), /details=1/);
  assert.match(await page.locator('#detail-heading').textContent(), /Quiet Morning/);
  assert.equal(await page.locator('.detail-chapter').count(), 3);
  assert.ok(await page.locator('.related-grid button').count() > 0);
  await page.locator('.detail-actions [data-later]').click();
  await page.locator('.detail-actions [data-saved=true]').waitFor();
  await page.reload();
  await page.locator('.detail-actions [data-saved=true]').waitFor();
  await page.locator('.related-grid button').first().click();
  await page.waitForFunction(() => detailSession?.data?.video.id !== 1 && !!detailSession?.data);
  await page.goBack();
  await page.waitForFunction(() => detailSession?.data?.video.id === 1);
  await page.locator('#details-close').click();
  await page.locator('#details-modal').waitFor({ state: 'hidden' });
  await page.locator('.sidebar [data-view="watch-later"]').click();
  await page.locator('#later-grid summary').first().click();
  await page.locator('#later-grid [data-saved=true]').first().click();
  await page.locator('#later-empty').waitFor();
  assert.equal((await (await page.request.get(origin + '/api/videos/1')).json()).saved_at, null);
});

test('chapters, captions, speed, timestamp links and named bookmarks work together', async () => {
  await ready('/#dashboard?details=1');
  await page.locator('.detail-chapter').nth(1).click();
  await page.waitForFunction(() => !player.paused && player.currentTime >= 4);
  await page.locator('#video-player').evaluate((video) => video.pause());
  assert.ok(await page.evaluate(() => player.currentTime < 8));
  await page.locator('#playback-speed').selectOption('1.5');
  assert.equal(await page.evaluate(() => player.playbackRate), 1.5);
  await page.locator('[data-panel="captions"]').click();
  await page.locator('#transcript .watch-cue').first().waitFor();
  await page.locator('#show-subtitles').check();
  await page.waitForFunction(() => player.textTracks[0].mode === 'showing');
  await page.locator('#find-cue').fill('water');
  assert.equal(await page.locator('#transcript .watch-cue').count(), 1);
  await page.locator('#transcript .watch-cue').click();
  await page.waitForFunction(() => player.currentTime >= 8 && !player.paused);
  await page.locator('#video-player').evaluate((video) => video.pause());
  await page.locator('#bookmark-now').click();
  await page.locator('#catalog-form [name=label]').fill('The lake <morning>');
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#pane-bookmarks .moment').waitFor();
  await page.locator('#player-close').click();
  await page.locator('#details-close').click();
  await ready('/#history?tab=bookmarks');
  assert.equal(await page.locator('#history-list .moment strong').textContent(), 'The lake <morning>');
  await page.locator('#history-list [data-rename-moment]').click();
  await page.locator('#catalog-form [name=label]').fill('Sunlight');
  await page.locator('#catalog-form [type=submit]').click();
  await page.getByText('Sunlight', { exact: true }).waitFor();
  await page.locator('#history-list .moment-main').click();
  await page.waitForFunction(() => player.currentTime >= 8);
  await page.locator('#player-close').click();
  await page.locator('#history-list [data-delete-moment]').click();
  await page.locator('#confirm-accept').click();
  await page.locator('#history-list .empty-state').waitFor();
  await ready('/videos/1?t=1.5');
  await page.waitForFunction(() => player.currentTime === 1.5);
  assert.equal(await page.evaluate(() => player.paused), true);
  await page.keyboard.press('k');
  await page.waitForFunction(() => !player.paused);
  await page.keyboard.press('b');
  await page.locator('#catalog-form [name=label]').waitFor();
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !player.paused);
});

test('library notes and tags are safe, searchable and survive a reload', async () => {
  await ready('/#library?mode=all&q=Clay');
  await page.locator('#library-card-grid .video-title').click();
  await page.locator('#details-modal [data-notes]').click();
  await page.locator('[name=synopsis]').fill('Sunlit <em>clay</em>');
  await page.locator('#catalog-modal [name=tags]').fill('Throwing, ceramics');
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('.synopsis').filter({ hasText: 'Sunlit <em>clay</em>' }).waitFor();
  assert.equal(await page.locator('.synopsis em').count(), 0);
  await page.locator('#details-modal [data-tag-browse="ceramics"]').click();
  await settled();
  await page.reload();
  await page.locator('#library-card-grid .video-card').first().waitFor();
  assert.equal(await page.locator('#library-card-grid .video-card').count(), 1);
  await page.locator('#select-visible-button').click();
  await page.locator('#bulk-tags').click();
  await page.locator('#catalog-form select').selectOption('remove');
  await page.locator('#catalog-form input').fill('ceramics');
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#library-empty').waitFor();
});

test('a pinned smart shelf follows live filter changes and can be removed safely', async () => {
  await ready('/#library?mode=all&q=Studio');
  await page.locator('#save-shelf').click();
  await page.locator('#catalog-form [name="name"]').fill('Music & studio');
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  await page.locator('.sidebar [data-view=dashboard]').click();
  const shelf = page.locator('#custom-rails .shelf');
  await shelf.getByText('Music & studio', { exact: true }).waitFor();
  await shelf.getByRole('button', { name: /See all/ }).click();
  await settled();
  assert.equal(await page.locator('#library-search').inputValue(), 'Studio');
  await page.locator('.sidebar [data-view="my-collections"]').click();
  await page.locator('[data-edit-shelf]').first().click();
  await page.locator('#remove-shelf').click();
  await page.locator('#confirm-accept').click();
  await page.locator('#saved-shelves p').waitFor();
  assert.equal((await (await page.request.get(origin + '/api/videos?status=available')).json()).length, 8);
});

test('shuffle, custom queue order and phone tabs are usable from a narrow screen', async () => {
  await page.setViewportSize({ width: 320, height: 710 });
  await ready();
  await page.locator('.phone-tabs [data-go=library]').click();
  await page.locator('[data-shuffle="videos"]').click();
  await page.waitForFunction(() => !player.paused);
  const items = await page.evaluate(() => playingSession.queue.map((item) => item.id));
  assert.equal(new Set(items).size, 8);
  await page.locator('#player-queue summary').click();
  await page.locator('[data-queue-move="2"]').click();
  assert.equal(await page.evaluate(() => playingSession.queue[1].id), items[2]);
  await page.locator('[data-queue-drop="2"]').click();
  assert.equal(await page.evaluate(() => playingSession.queue.length), 7);
  await page.locator('#next-video').click();
  await page.waitForFunction((id) => !player.paused && state.currentVideo.id === id, items[2]);
  assert.ok(await page.locator('.player-modal').evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
  await page.locator('#player-close').click();
  await page.locator('.phone-tabs [data-go=dashboard]').click();
  await page.locator('#spotlight [data-details]').click();
  await page.locator('.detail-play').waitFor();
  assert.ok(await page.locator('.details-modal').evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
});

test('subscription filters survive reload and scheduled checks are independent of auto download', async () => {
  await ready('/#sources');
  const first = page.locator('.source-card').first();
  const id = await first.locator('.auto-action').getAttribute('data-source');
  const title = await first.locator('h3').textContent();
  const originalAuto = await first.locator('.auto-action').getAttribute('aria-pressed');
  await page.locator('#source-search').fill(title);
  await page.waitForFunction(() => document.querySelectorAll('.source-card').length === 1);
  await first.locator('[data-source-pause]').click();
  await first.locator('[data-source-pause][aria-pressed="true"]').waitFor();
  await page.locator('#source-filter').selectOption('paused');
  await page.waitForFunction(() => location.hash.includes('filter=paused'));
  await page.reload();
  await first.locator('[data-source-pause][aria-pressed="true"]').waitFor();
  assert.equal(await first.locator('.auto-action').getAttribute('aria-pressed'), originalAuto);
  assert.equal(await first.locator('h3').textContent(), title);
  await first.locator('[data-source-pause]').click();
  await page.locator('#clear-source-filters').click();
  await first.locator('[data-source-pause][aria-pressed="false"]').waitFor();
  assert.equal(await first.locator('.auto-action').getAttribute('data-source'), id);
  await page.setViewportSize({ width: 320, height: 740 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});

test('pick across searches, change the cover on a phone and play the full collection in order', async () => {
  await ready('/#my-collections');
  await page.locator('#new-collection').click();
  await page.locator('#collection-name').fill('Postcards');
  await page.locator('#collection-description').fill('Pilot episodes <weekly>');
  await page.locator('#collection-save').click();
  await page.locator('[data-add-group]').click();
  const picker = page.locator('#pick-list');
  await picker.locator('input[value="4"]').check();
  await page.locator('#pick-query').fill('Coastal');
  await page.waitForFunction(() => document.querySelectorAll('.pick-row').length === 1);
  await picker.locator('input[value="2"]').check();
  await page.locator('#pick-query').fill('');
  await picker.locator('input[value="1"]').check();
  assert.ok(await picker.locator('input[value="4"]').isChecked());
  await page.locator('#catalog-form [type="submit"]').click();
  await page.locator('[data-arrange-group]').waitFor();
  assert.equal(await page.locator('.group-copy p').textContent(), 'Pilot episodes <weekly>');
  const ids = () => page.locator('#library-card-grid .media-thumb').evaluateAll((nodes) => nodes.map((node) => node.dataset.video));
  assert.deepEqual(await ids(), ['4', '2', '1']);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.locator('[data-arrange-group]').click();
  await picker.locator('[data-id="1"] [data-move="first"]').click();
  await page.waitForFunction(() => document.querySelector('.arrange-row')?.dataset.id === '1');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && byId('pick-list').scrollWidth <= byId('pick-list').clientWidth), true);
  await page.locator('#catalog-form [type="submit"]').click();
  await page.locator('.group-cover img[src*="/1/thumbnail"]').waitFor();
  await page.reload(); await settled();
  assert.deepEqual(await ids(), ['1', '4', '2']);
  await page.locator('#library-search').fill('Coastal');
  await page.waitForFunction(() => document.querySelectorAll('#library-card-grid .video-card').length === 1);
  await page.locator('[data-play-group]').click();
  await page.waitForFunction(() => !playerModal.hidden && !player.paused);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), [1, 4, 2]);
  await page.locator('#player-close').click();
});

test('global search filters suggestions, opens details and keeps removable recents until reload', async () => {
  await page.setViewportSize({ width: 320, height: 480 });
  await ready('/');
  await page.keyboard.press('/');
  const input = page.locator('#global-search');
  await input.fill('Field');
  await page.locator('#search-groups [data-filter="creators"]').press('ArrowRight');
  assert.equal(await page.locator('#search-groups [aria-pressed="true"]').getAttribute('data-filter'), 'videos');
  assert.ok(await page.locator('#search-results [data-creator-browse]').first().isHidden());
  assert.ok(await page.locator('#search-results .search-result mark').first().isVisible());
  assert.ok(await page.evaluate(() => ['search-results', 'global-search-form'].every((name) => byId(name).scrollWidth <= byId(name).clientWidth)));
  await page.keyboard.press('ArrowDown');
  assert.ok(await page.locator('#search-results .search-result:focus').count());
  await page.keyboard.press('Control+k');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'global-search');
  await page.locator('#search-results [data-details]').first().click();
  await page.locator('.detail-play').waitFor();
  assert.ok(await page.locator('#search-modal').isHidden());
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !detailSession && !location.hash.includes('details'));
  await page.keyboard.press('/');
  await page.locator('[data-recent]').click();
  assert.equal(await input.inputValue(), 'Field');
  await page.locator('#search-clear').click();
  await page.locator('[data-forget]').click();
  assert.equal(await page.locator('[data-recent]').count(), 0);
  await input.fill('Skyline');
  await page.locator('[data-search-catalog]').click();
  await page.waitForFunction(() => state.includeNotDownloaded && state.videos.some((video) => video.id === 10) && !refreshPromise);
  assert.equal(await page.locator('#library-search').inputValue(), 'Skyline');
  await page.keyboard.press('/');
  assert.equal(await page.locator('[data-recent]').innerText(), 'Skyline');
  await page.reload(); await settled();
  await page.keyboard.press('/');
  await page.locator('#search-results [data-shortcut]').first().waitFor();
  assert.equal(await page.locator('[data-recent]').count(), 0);
});

test('global search cancels stale queries, retries failed searches and queues from the mini player', async () => {
  await ready('/#dashboard?details=1');
  await page.locator('.detail-play').click();
  await page.waitForFunction(() => playingSession?.started);
  await page.evaluate(() => player.pause());
  await page.locator('#minimize-player').click();
  const slow = page.waitForRequest('**/api/search?q=Old');
  let release;
  const pending = new Promise((resolve) => { release = resolve; });
  await page.route('**/api/search?q=Old', async (route) => {
    await pending;
    await route.fulfill({ json: { videos: [], creators: [{ id: 8, name: 'Stale suggestion' }] } });
  });
  await page.route('**/api/search?q=Coastal', (route) => route.fulfill({ status: 503, json: { detail: 'Try later' } }), { times: 1 });
  await page.keyboard.press('/');
  const input = page.locator('#global-search');
  await input.fill('Old');
  await slow;
  await input.fill('Coastal');
  await page.locator('[data-retry-search]').click();
  await page.locator('#search-results [data-append-video="2"]').waitFor();
  release();
  await page.locator('#search-results [data-append-video="2"]').click();
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map((item) => item.id)), [1, 2]);
  assert.equal(await page.locator('#search-results [data-creator-browse]').count(), 0);
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('.mini-player').isVisible());
  await page.locator('#mini-close').click();
});

test('library search shortcuts, keyboard navigation and grouped hits open the right destinations', async () => {
  await ready('/');
  await page.keyboard.press('Control+k');
  const input = page.locator('#global-search');
  await input.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => currentView() === 'library' && byId('library-watch').value === 'in_progress');
  await page.keyboard.press('/');
  await input.fill('Field');
  await page.locator('#search-results [data-creator-browse]').first().waitFor();
  await input.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => currentView() === 'library' && Number(byId('library-creator').value) === 1);
  await page.keyboard.press('/');
  await input.fill('Travel');
  await page.locator('#search-results [data-tag-browse]').first().click();
  await page.waitForFunction(() => state.selectedTag === 'Travel' && refreshPromise === null);
  await page.keyboard.press('/');
  await input.fill('Weekend');
  await page.locator('#search-results [data-collection]').first().click();
  await page.locator('#library-context h2').filter({ hasText: 'Weekend projects' }).waitFor();
  assert.ok(await page.locator('#search-modal').isHidden());
});

test('related videos can join and leave the queue without replacing the current video', async () => {
  await ready('/#dashboard?details=1');
  await page.locator('.detail-play').click();
  await page.waitForFunction(() => playingSession?.started && watchData?.related?.length);
  await page.evaluate(() => player.pause());
  const suggestion = page.locator('#watch-related [data-queue-add]').first();
  const id = Number(await suggestion.getAttribute('data-queue-add'));
  await suggestion.click();
  assert.equal(await suggestion.getAttribute('aria-pressed'), 'true');
  assert.equal(await page.evaluate(() => state.currentVideo.id), 1);
  assert.equal(await page.evaluate(() => playingSession.queue[1].id), id);
  await page.locator('[data-queue-drop="1"]').click();
  assert.ok(await page.locator('#player-next').isHidden());
  assert.equal(await suggestion.getAttribute('aria-pressed'), 'false');
  await suggestion.click();
  await page.keyboard.press('n');
  await page.waitForFunction((id) => state.currentVideo?.id === id && watchData?.video?.id === id, id);
  assert.equal(await page.evaluate(() => playingSession.queue.length), 1);
  await page.setViewportSize({ width: 375, height: 667 });
  await page.locator('.player-modal').evaluate((node) => { node.scrollTop = node.scrollHeight; });
  assert.equal(await page.locator('#player-close').evaluate((node) => node.getBoundingClientRect().top >= 0), true);
  await page.locator('#player-close').click();
  assert.ok(await page.locator('#details-modal').isVisible());
});

test('choose a frame from real playback as cover and restore the original', async () => {
  await ready('/#dashboard?details=1');
  await page.locator('.detail-play').click();
  await page.waitForFunction(() => playingSession?.started && watchData && !byId('watch-cover').disabled);
  await page.evaluate(() => { player.pause(); player.currentTime = 3; });
  await page.waitForFunction(() => !player.seeking && player.currentTime >= 2.9);
  await page.locator('#watch-cover').click();
  assert.ok(await page.locator('#cover-frame').isVisible());
  const saved = page.waitForResponse((response) => response.url().endsWith('/poster') && response.request().method() === 'PUT');
  await page.locator('#catalog-form [type="submit"]').click();
  assert.equal((await saved).status(), 200);
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  assert.equal((await page.request.get(origin + '/api/videos/1/thumbnail')).headers()['x-thumbnail-storage'], 'catalog');
  await page.locator('#player-close').click();
  await page.locator('[data-restore-cover]').click();
  await page.locator('#confirm-accept').click();
  await page.locator('[data-restore-cover]').waitFor({ state: 'hidden' });
  assert.notEqual((await page.request.get(origin + '/api/videos/1/thumbnail')).headers()['x-thumbnail-storage'], 'catalog');
});

test('library report opens a live filter and saved rules can be revised in place', async () => {
  await ready('/#library');
  await page.locator('#library-tools-button').click();
  await page.locator('[data-report="largest"]').click(); await settled();
  assert.equal(await page.locator('#library-sort').inputValue(), 'largest');
  await page.locator('#filter-toggle').click();
  await page.locator('#library-tag').fill('Travel');
  await page.locator('#library-curation').selectOption('unfiled');
  await settled();
  await page.locator('#save-shelf').click();
  await page.locator('#catalog-form [name=name]').fill('Needs a collection');
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  await page.locator('.sidebar [data-view="my-collections"]').click();
  const shelf = page.locator('.smart-card').filter({ hasText: 'Needs a collection' });
  await shelf.locator('[data-edit-shelf]').click();
  await page.locator('#edit-shelf-filters').click();
  await page.locator('#end-shelf-edit').waitFor();
  await page.reload(); await settled();
  assert.equal(await page.locator('#library-curation').inputValue(), 'unfiled');
  assert.equal(await page.locator('#library-tag').inputValue(), 'Travel');
  await page.locator('#library-curation').selectOption('');
  await page.locator('#library-watch').selectOption('watched');
  await settled();
  await page.locator('#save-shelf').click();
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  await page.locator('.sidebar [data-view="my-collections"]').click();
  await shelf.getByText(/Watched/).waitFor();
  assert.doesNotMatch(await shelf.textContent(), /Not in a collection/);
  assert.equal(await shelf.count(), 1);
});

test('mini player keeps the live session while browsing, editing and building a queue', async () => {
  await ready('/#dashboard?details=1');
  await page.locator('.detail-play').click();
  await page.waitForFunction(() => playingSession?.started && player.currentTime > 0.1);
  await page.locator('#minimize-player').click();
  await page.locator('.mini-player #mini-toggle').waitFor();
  assert.ok(await page.locator('#details-modal').isHidden());
  const position = await page.evaluate(() => player.currentTime);
  await page.locator('.sidebar [data-view="library"]').click();
  await page.waitForFunction((t) => currentView() === 'library' && !player.paused && player.currentTime > t && !refreshPromise, position);
  await page.locator('#library-card-grid .row-menu').nth(1).locator('summary').click();
  await page.locator('#library-card-grid .row-menu[open] [data-append-video]').click();
  assert.equal(await page.locator('#mini-caption').textContent(), '1 in queue');
  await page.locator('#mini-toggle').click();
  await page.waitForFunction(() => player.paused);
  await page.locator('#library-card-grid [data-details]').first().click();
  await page.locator('.detail-play').waitFor();
  await page.keyboard.press('Escape');
  await page.locator('#details-modal').waitFor({ state: 'hidden' });
  assert.equal(await page.evaluate(() => playingSession.queue.length), 2);
  await page.setViewportSize({ width: 320, height: 690 });
  const result = await page.evaluate(() => {
    const rect = byId('player-modal').getBoundingClientRect();
    const nav = document.querySelector('.phone-tabs').getBoundingClientRect();
    return { right: rect.right, overlap: rect.bottom > nav.top, width: innerWidth };
  });
  assert.equal(result.overlap, false);
  assert.ok(result.right <= result.width);
  await page.locator('.phone-tabs [data-go="my-collections"]').click();
  await page.locator('#mini-toggle').click();
  await page.waitForFunction(() => !player.paused);
  await page.locator('#mini-expand').click();
  await page.locator('#player-next').waitFor();
  assert.ok(await page.evaluate(() => player.controls && player.currentTime >= 0.1 && currentView() === 'my-collections'));
  await page.keyboard.press('i');
  await page.locator('#mini-close').click();
  assert.ok(await page.locator('#player-modal').isHidden());
});

test('download history stays searchable across pages and leads to the playable library item', async () => {
  await ready('/#jobs?downloadSize=1&status=completed');
  await page.locator('.download-job [data-details]').waitFor();
  assert.equal(await page.locator('.download-job').count(), 1);
  await page.locator('[data-pagination=transfers] [data-page-action=next]').last().click();
  await page.waitForFunction(() => location.hash.includes('downloads=2') && refreshPromise === null);
  await page.locator('#transfer-search').fill('Coastal');
  await page.locator('.download-job-heading strong').filter({ hasText: 'Coastal Rail' }).waitFor();
  await page.reload(); await settled();
  assert.equal(await page.locator('#transfer-search').inputValue(), 'Coastal');
  assert.equal(await page.locator('#transfer-status').inputValue(), 'completed');
  await page.locator('.download-job [data-details]').click();
  await page.locator('#detail-heading').filter({ hasText: 'Coastal Rail' }).waitFor();
  await page.locator('.detail-play').click();
  await page.waitForFunction(() => playingSession?.started && state.currentVideo.id === 2);
});

test('custom Overview keeps shelf order on reload and recovers from hiding everything', async () => {
  await page.setViewportSize({ width: 320, height: 720 });
  await ready();
  try {
    await page.locator('#customize-home').click();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      byId('catalog-form').scrollWidth <= byId('catalog-form').clientWidth));
    const move = page.getByRole('button', { name: 'Move Recently added up' });
    for (let i = 0; i < 3; i++) await move.click();
    await page.locator('[data-show="featured"]').uncheck();
    await page.locator('[data-show="activity"]').uncheck();
    await page.getByRole('button', { name: 'Save layout' }).click();
    await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
    await ready();
    assert.ok(await page.locator('#spotlight').isHidden());
    assert.ok(await page.locator('#home-activity').isHidden());
    assert.equal(await page.locator('#home-rails > :first-child').getAttribute('id'), 'recent-rail');
    assert.ok(await page.locator('#recent-rail').isVisible());
    await page.locator('#customize-home').click();
    for (const toggle of await page.locator('#home-order input').all()) await toggle.uncheck();
    await page.getByRole('button', { name: 'Save layout' }).click();
    await page.locator('#no-shelves').waitFor();
    await page.locator('[data-customize]').click();
    await page.locator('#reset-home').click();
    await page.getByRole('button', { name: 'Save layout' }).click();
    await page.locator('#spotlight').waitFor();
    assert.ok(await page.locator('#home-activity').isVisible());
    assert.equal(await page.locator('#home-rails > :first-child').getAttribute('id'), 'continue-rail');
  } finally {
    await page.request.put(origin + '/api/home/layout', { data: {} });
  }
});


test('subscription inbox reviews picks across pages and skips stale or unchecked videos', async () => {
  const submitted = [];
  await page.route('**/api/videos/bulk-download', async route => {
    submitted.push(route.request().postDataJSON().video_ids);
    await route.fulfill({ json: { queued: 1, already_active: 0 } });
  });
  await ready('/#new-videos?pageSize=2');
  await page.locator('#select-inbox').click();
  await page.locator('#new-videos-pagination-top [data-page-action="next"]').click();
  await settled();
  assert.equal(await page.locator('#select-inbox').textContent(), 'Select shown');
  await page.locator('#select-inbox').click();
  assert.equal(await page.locator('#inbox-count').textContent(), '4 selected');
  await page.locator('#select-inbox').click();
  assert.equal(await page.locator('#inbox-count').textContent(), '2 selected');
  await page.locator('[data-inbox-id]').first().check();
  const lastPick = Number(await page.locator('[data-inbox-id]').first().getAttribute('data-inbox-id'));
  await page.goBack();
  await page.waitForFunction(() => state.pagination.newVideos.page === 1 && !refreshPromise);
  assert.equal(await page.locator('[data-inbox-id]:checked').count(), 2);
  await page.setViewportSize({ width: 320, height: 730 });
  await page.locator('#toggle-inbox-filters').click();
  await page.locator('#new-videos-duration').selectOption('min:600');
  await settled();
  await page.locator('#toggle-inbox-filters').click();
  assert.match(await page.locator('#inbox-context').textContent(), /2 off this page/);
  await page.route('**/api/videos/download-preview', async route => {
    const items = await (await route.fetch()).json();
    items[0].state = 'active';
    await route.fulfill({ json: items });
  });
  await page.locator('#download-selected').click();
  await page.locator('#review-page-only').waitFor();
  assert.equal(await page.locator('.inbox-review input:checked').count(), 2);
  assert.equal(await page.locator('.inbox-review input:disabled').count(), 1);
  assert.match(await page.locator('.inbox-review').innerText(), /Already in the queue/);
  assert.deepEqual(submitted, []);
  await page.locator('#review-page-only').click();
  assert.equal(await page.locator('.inbox-review input:checked').count(), 1);
  const queue = page.getByRole('button', { name: 'Queue downloads' });
  await page.locator('.inbox-review input:checked').uncheck();
  assert.ok(await queue.isDisabled());
  await page.locator(`.inbox-review input[value="${lastPick}"]`).check();
  await queue.click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  assert.deepEqual(submitted, [[lastPick]]);
  assert.ok(await page.locator('#inbox-actions').isHidden());
});

test('subscription inbox supports ranges and preserves picks after a failed review', async () => {
  await ready('/#new-videos');
  const picks = page.locator('[data-inbox-id]');
  await picks.first().check();
  await picks.nth(2).click({ modifiers: ['Shift'] });
  assert.equal(await page.locator('[data-inbox-id]:checked').count(), 3);
  await page.route('**/api/videos/download-preview', route =>
    route.fulfill({ status: 503, json: { detail: 'Could not load videos' } }));
  await page.locator('#download-selected').click();
  await page.locator('#catalog-error').waitFor();
  assert.ok(await page.getByRole('button', { name: 'Queue downloads' }).isDisabled());
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('[data-inbox-id]:checked').count(), 3);
  await page.locator('.sidebar [data-view="library"]').click();
  await settled();
  await page.goBack();
  await page.waitForFunction(() => currentView() === 'new-videos' && !refreshPromise);
  assert.ok(await page.locator('#inbox-actions').isHidden());
});

test('subscription inbox queues the reviewed page and excludes active transfers', async () => {
  await ready('/#new-videos?pageSize=2');
  await page.locator('#select-inbox').click();
  assert.equal(await page.locator('[data-inbox-id]:checked').count(), 2);
  await page.locator('[data-pagination="newVideos"] [data-page-action="next"]').first().click();
  await settled();
  assert.match(await page.locator('#inbox-context').textContent(), /2 off this page/);
  await page.locator('[data-inbox-id]').first().check();
  await page.locator('#new-videos-search').fill('Drawing');
  await page.waitForFunction(() => state.newVideos.every((item) => item.title.includes('Drawing')));
  assert.equal(await page.locator('#inbox-count').textContent(), '3 selected');
  assert.equal(await page.locator('[data-inbox-id]:checked').count(), 1);
  await page.locator('#reset-inbox').click();
  await settled();
  assert.equal(await page.locator('#inbox-count').textContent(), '3 selected');
  await page.locator('#clear-inbox').click();
  assert.ok(await page.locator('#inbox-actions').isHidden());
  await page.setViewportSize({ width: 320, height: 730 });
  await page.locator('#select-inbox').click();
  await page.locator('#download-selected').click();
  await page.locator('.inbox-review li').first().waitFor();
  assert.equal(await page.locator('.inbox-review li').count(), 2);
  assert.match(await page.locator('#catalog-copy').textContent(), /paused/);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
    byId('catalog-form').scrollWidth <= byId('catalog-form').clientWidth), true);
  await page.locator('#catalog-cancel').click();
  assert.equal(await page.locator('[data-inbox-id]:checked').count(), 2);
  await page.locator('#download-selected').click();
  const response = page.waitForResponse('**/api/videos/bulk-download');
  await page.getByRole('button', { name: 'Queue downloads' }).click();
  assert.deepEqual(await (await response).json(), { queued: 2, already_active: 0 });
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  assert.equal(await page.locator('#new-videos-grid [data-track-download]').count(), 2);
  assert.equal(await page.locator('[data-inbox-id]').count(), 0);
  await page.locator('#new-videos-grid [data-track-download]').first().click();
  await page.waitForFunction(() => currentView() === 'jobs' && refreshPromise === null);
  assert.equal(await page.locator('.download-job .status.queued').count(), 2);
});

test('first-run import opens settings and source errors preserve the typed link', async () => {
  await page.route('**/api/home', async (route) => {
    const { layout } = await (await route.fetch()).json();
    await route.fulfill({ json: { layout, recent: [], continue: [], favorites: [], later: [], collections: [], pinned: [] } });
  });
  await page.route('**/api/sources', async (route) => {
    assert.equal(route.request().postDataJSON().auto_download, false);
    await route.fulfill({ status: 422, json: { detail: 'Double-check the link' } });
  });
  await ready();
  await page.locator('#source-url').fill('https://example.com/channel');
  await page.locator('#auto-download').uncheck();
  await page.locator('#quick-add-form button').click();
  await page.locator('#quick-add-form .source-problem').waitFor();
  assert.equal(await page.locator('#source-url').inputValue(), 'https://example.com/channel');
  await page.locator('#welcome-import').click();
  await settled();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'import-yaml');
});


test('core views and hosted login pass automated accessibility checks in both themes', async () => {
  await page.addInitScript({ path: require.resolve('axe-core/axe.min.js') });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const findings = [];
  const check = async (label) => {
    await page.evaluate(() => document.fonts.ready);
    const violations = await page.evaluate(async () => {
      const result = await axe.run(document, { runOnly: {
        type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'],
      } });
      return result.violations.map(({ id, nodes }) => [id, nodes[0].target, nodes[0].failureSummary]);
    });
    if (violations.length) findings.push({ label, violations });
  };
  for (const [theme, width] of [['midnight', 1280], ['daylight', 390]]) {
    await page.setViewportSize({ width, height: 844 });
    for (const route of ['dashboard', 'library', 'library?mode=series', 'music', 'music?view=all', 'my-collections', 'sources', 'new-videos', 'jobs', 'settings', 'tv']) {
      await ready('/#' + route);
      if (route === 'tv') await page.locator('#tv-strip .tv-tile[aria-current]').waitFor();
      await page.evaluate((choice) => window.dwnshelfTheme.set(choice), theme);
      await check(theme + ' ' + route);
      if (route === 'library?mode=series') {
        await page.locator('.series-tile').filter({ hasText: 'Scenic Route' }).click();
        await page.locator('.episode-main').first().waitFor();
        await check(theme + ' episodes');
      }
      if (route === 'dashboard') {
        await page.locator('#home-feature [data-mix]').click();
        await page.locator('#mix-list input').first().waitFor();
        await check(theme + ' mix');
        await page.keyboard.press('Escape');
        await page.locator('#spotlight .spot-details').click();
        await page.locator('.detail-play').waitFor();
        await check(theme + ' details');
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !detailSession && !location.hash.includes('details'));
      }
    }
  }
  const login = execFileSync(python, ['scripts/create-demo-catalog.py', '--login-page'], { cwd: root, encoding: 'utf8' });
  await page.route(origin + '/login', (route) => route.fulfill({ contentType: 'text/html', body: login }));
  await page.goto(origin + '/login');
  await page.locator('#login-link').waitFor();
  assert.match(await page.locator('#login-link').getAttribute('href'), /^\/auth\/login/);
  await check('hosted login');
  assert.deepEqual(findings, []);
});

test('playback recovery keeps the queue, position and a working original download', async () => {
  // Reject direct play once. FFmpeg reads the real file on the server.
  await page.route(/\/api\/videos\/1\/stream$/, (route) => route.fulfill({ status: 415, body: '' }), { times: 1 });
  await ready('/#library');
  await page.locator('#library-card-grid .open-video[data-video="1"]').first().click();
  await page.locator('#player-error').waitFor();
  await page.locator('#prepare-copy').waitFor();
  const ids = await page.evaluate(() => playingSession.queue.map((item) => item.id));
  assert.ok(ids.length > 1);
  assert.match(await page.locator('#media-tracks').innerText(), /H264/);
  const original = await page.request.get(origin + await page.locator('#save-original').getAttribute('href'));
  assert.match(original.headers()['content-disposition'], /^attachment/);
  assert.ok((await original.body()).length > 100);
  await page.locator('#prepare-copy').click();
  await page.locator('#switch-copy').waitFor({ timeout: 15000 });
  await page.setViewportSize({ width: 320, height: 680 });
  assert.equal(await page.evaluate(() => byId('media-panel').scrollWidth <= byId('media-panel').clientWidth), true);
  await page.locator('#switch-copy').click();
  await page.waitForFunction(() => playingSession.copy && player.videoWidth > 0 && !player.paused);
  assert.match(await page.locator('#video-player').getAttribute('src'), /browser-copy\/stream/);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map((item) => item.id)), ids);
  await page.evaluate(() => { player.pause(); player.currentTime = 4.5; });
  await page.waitForFunction(() => !player.seeking);
  await page.locator('#media-info').click();
  await page.getByRole('button', { name: 'Play original' }).click();
  await page.waitForFunction(() => !playingSession.copy && player.videoWidth > 0 && !player.paused && player.currentTime >= 4);
  assert.ok(await page.evaluate(() => player.currentTime < 7));
  await page.locator('#player-close').click();
  await ready('/#settings');
  await page.locator('#clear-copies').click();
  await page.locator('#confirm-accept').click();
  await page.waitForFunction(() => byId('clear-copies').disabled && byId('confirm-modal').hidden);
  assert.equal((await page.request.get(origin + '/api/videos/1/browser-copy/stream')).status(), 404);
  assert.equal((await page.request.get(origin + '/api/videos/1/stream')).status(), 200);
});

test('file format filters survive reload and audio has a listening view on a phone', async () => {
  await page.setViewportSize({ width: 320, height: 710 });
  await ready('/#library');
  await page.locator('#filter-toggle').click();
  await page.locator('#library-format').selectOption('audio');
  await page.waitForFunction(() => state.videos.length === 1 && state.videos[0].audio_format);
  assert.match(page.url(), /format=audio/);
  await page.reload(); await settled();
  assert.equal(await page.locator('#library-format').inputValue(), 'audio');
  await page.locator('#library-card-grid .duration-badge').filter({ hasText: /Audio/ }).first().waitFor();
  await page.locator('#library-card-grid .open-video').first().click();
  await page.locator('#audio-art').waitFor();
  assert.match(await page.locator('#audio-title').innerText(), /Below the Surface/);
  assert.match(await page.locator('#audio-codec').innerText(), /FLAC/);
  await page.waitForFunction(() => !player.paused);
  assert.equal(await page.locator('#watch-cover').isDisabled(), true);
  assert.ok(await page.evaluate(() => playerFrame.scrollWidth <= playerFrame.clientWidth));
  await page.locator('#minimize-player').click();
  await page.locator('#clear-filters').click();
  await page.locator('#library-card-grid .open-video[data-video="1"]').first().click();
  await page.waitForFunction(() => !isMiniPlayer() && player.videoWidth && !player.paused);
  assert.ok(await page.locator('#audio-art').isHidden());
  await page.locator('#player-close').click();
});

test('save queue turns a custom playback order into a permanent collection', async () => {
  await ready('/#library');
  await page.locator('#library-card-grid .open-video').first().click();
  await page.waitForFunction(() => !player.paused);
  await page.locator('#player-queue summary').click();
  await page.locator('[data-queue-move="3"]').click();
  await page.locator('[data-queue-drop="2"]').click();
  const ids = await page.evaluate(() => playingSession.queue.map(item => item.id));
  await page.locator('#save-queue').click();
  await page.locator('#collection-name').fill('An evening lineup');
  const response = page.waitForResponse(r => r.url().endsWith('/api/collections') && r.request().method() === 'POST');
  await page.locator('#collection-save').click();
  const { id } = await (await response).json();
  await page.locator('#collection-modal').waitFor({ state: 'hidden' });
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), ids);
  await page.locator('#player-close').click();
  await ready('/#library?collection=' + id);
  assert.deepEqual(await page.evaluate(() => state.videos.map(item => item.id)), ids);
  assert.ok((await page.request.delete(origin + '/api/collections/' + id)).ok());
});


test('file check reviews duplicate test clips without queuing a deletion', async () => {
  await page.setViewportSize({ width: 320, height: 720 });
  await ready('/#library');
  await page.locator('#library-tools-button').click();
  await page.locator('#file-review summary').click();
  await page.locator('#review-start').click();
  // Six identical silent clips, one multi-language video and one audio file.
  await page.locator('#review-list button').first().waitFor({ timeout: 10000 });
  assert.equal(await page.locator('#review-list button').count(), 6);
  assert.equal(await page.locator('#review-list button[data-details="2"]').count(), 0);
  assert.match(await page.locator('#review-guidance').innerText(), /1 matching set/);
  assert.equal(await page.locator('#review-matches').getAttribute('aria-pressed'), 'true');
  await page.locator('#review-issues').click();
  await page.locator('#review-list button').first().waitFor({ state: 'hidden' });
  assert.match(await page.locator('#review-guidance').innerText(), /No missing/);
  await page.locator('#review-matches').click();
  await page.locator('#review-list button[data-details="1"]').click();
  await page.locator('.detail-play').waitFor();
  await page.locator('#details-close').click();
  await page.waitForFunction(() => !detailSession && !refreshPromise);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
    byId('review-list').scrollWidth <= byId('review-list').clientWidth), true);
  assert.equal((await (await page.request.get(origin + '/api/jobs?kind=delete_videos')).json()).length, 0);
});


test('bookmarkable inbox, catalog tabs and collection search keep the right filters', async () => {
  await ready('/#new-videos?creator=1&duration=min%3A600&sort=oldest');
  assert.equal(await page.locator('#new-videos-creator').inputValue(), '1');
  assert.equal(await page.locator('#new-videos-duration').inputValue(), 'min:600');
  assert.equal(await page.locator('#new-videos-sort').inputValue(), 'oldest');
  assert.equal(await page.locator('#new-videos-grid .video-card').count(), 2);
  assert.deepEqual(await page.evaluate(() => state.newVideos.map(row => row.duration_seconds)), [900, 729]);
  await page.locator('#new-videos-status').selectOption('queued');
  await settled();
  assert.match(page.url(), /status=queued/);
  await page.reload(); await settled();
  assert.equal(await page.locator('#new-videos-status').inputValue(), 'queued');
  await page.locator('#reset-inbox').click();
  await settled();
  assert.doesNotMatch(page.url(), /(creator|status|duration|sort)=/);
  assert.equal(await page.locator('#new-videos-grid .video-card').count(), 4);
  await page.locator('.sidebar [data-view="library"]').click();
  await page.locator('#library-tab-creators').click();
  await page.locator('#library-search').fill('Northbound');
  await page.reload(); await settled();
  assert.equal(await page.locator('#library-search').inputValue(), 'Northbound');
  await page.locator('#library-tab-tags').click();
  await page.locator('#library-search').fill('Coast');
  await page.locator('.sidebar [data-view="my-collections"]').click();
  await page.locator('#collection-search').fill('Weekend');
  await page.reload(); await settled();
  assert.equal(await page.locator('#collection-search').inputValue(), 'Weekend');
  await page.goBack();
  await page.waitForFunction(() => currentView() === 'library' && state.libraryMode === 'tags');
  assert.equal(await page.locator('#library-search').inputValue(), 'Coast');
});

test('range selection plays in order and offers reviewed batch actions on a phone', async () => {
  await ready('/#library');
  const checkboxes = page.locator('#library-card-grid .video-select');
  await checkboxes.first().click();
  await checkboxes.nth(3).click({ modifiers: ['Shift'] });
  assert.equal(await page.locator('#selected-count').innerText(), '4');
  assert.match(await page.locator('#selection-duration').innerText(), /0:48/);
  const ids = await page.evaluate(() => selectedTitles().map(item => item.id));
  await page.locator('#bulk-play').click();
  await page.waitForFunction(() => !player.paused);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), ids);
  await page.locator('#player-close').click();
  await page.setViewportSize({ width: 320, height: 720 });
  await page.locator('#selection-more summary').click();
  const menu = page.locator('#selection-more div');
  assert.ok(await menu.evaluate(element => {
    const box = element.getBoundingClientRect();
    return box.x >= 0 && box.right <= innerWidth &&
      box.top >= document.querySelector('.topbar').getBoundingClientRect().bottom &&
      box.bottom <= document.querySelector('.phone-tabs').getBoundingClientRect().top &&
      element.scrollWidth <= element.clientWidth && element.scrollHeight <= element.clientHeight;
  }));
  await page.locator('[data-apply-selection="watched"]').click();
  assert.equal(await page.locator('#catalog-form li').count(), 4);
  await page.locator('#catalog-cancel').click();
  assert.equal(await page.locator('#selected-count').innerText(), '4');
  await page.locator('#selection-more summary').click();
  await page.locator('[data-apply-selection="watched"]').click();
  await page.locator('#catalog-form [type="submit"]').click();
  await page.waitForFunction(() => !state.selected.size && !refreshPromise && byId('catalog-modal').hidden);
  assert.equal(await page.evaluate(() => state.videos.slice(0,4).every(item => item.watched)), true);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test('TV mode switches shelves, plays with directional controls and returns to a resumable title', async () => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await ready();
  await page.locator('#open-tv').click();
  await page.locator('#tv-strip .tv-tile[aria-current]').waitFor();
  assert.match(page.url(), /#tv$/);
  const title = () => page.locator('#tv-title').innerText();
  const first = await title();
  const press = (key) => page.keyboard.press(key);
  await press('ArrowRight');
  assert.notEqual(await title(), first);
  await press('Home');
  assert.equal(await title(), first);
  for (const [width, height] of [[1920, 1080], [667, 375], [390, 844], [1280, 720]]) {
    await page.setViewportSize({ width, height });
    const fits = await page.evaluate(() => {
      const tv = byId('tv');
      return tv.scrollWidth <= tv.clientWidth && tv.scrollHeight <= tv.clientHeight &&
        byId('tv-play').getBoundingClientRect().bottom <= byId('tv-shelves').getBoundingClientRect().top;
    });
    assert.ok(fits, `TV controls clipped at ${width}×${height}`);
  }
  await press('ArrowDown');
  await press('ArrowDown');
  await press('ArrowDown');
  await page.waitForFunction(() => byId('tv-action').textContent === 'Open');
  const group = await title();
  await press('Enter');
  await page.waitForFunction((name) => byId('tv-byline').textContent === name, group);
  await press('Escape');
  await page.waitForFunction((name) => byId('tv-title').textContent === name, group);
  await page.locator('[data-tv-shelf="0"]').click();
  await page.waitForFunction((name) => byId('tv-title').textContent === name, first);
  await press('Enter');
  await page.waitForFunction(() => !player.paused && player.readyState >= 2 && !player.seeking);
  await press('Enter');
  await page.waitForFunction(() => player.paused);
  await page.evaluate(() => { player.currentTime = 0; });
  await press('ArrowRight');
  await page.waitForFunction(() => !player.seeking && player.currentTime > 9);
  await press('ArrowLeft');
  await page.waitForFunction(() => !player.seeking && player.currentTime < .5);
  await page.evaluate(() => { player.currentTime = 4; });
  await page.waitForFunction(() => !player.seeking);
  await press('Escape');
  await page.waitForFunction(() => playerModal.hidden && pendingSaves.size === 0);
  assert.match(await page.locator('#tv-play').innerText(), /Resume at 0:04/);
  assert.ok(await page.locator('#tv-strip .tv-tile[aria-current]:focus').count());
  await press('Escape');
  await page.locator('#open-tv').waitFor();
  assert.ok(await page.locator('#open-tv:focus').count());
  await ready('/#tv');
  await page.waitForFunction(() => byId('tv-play').textContent.includes('Resume at 0:04'));
  await page.locator('#tv-exit').click();
  assert.equal(await page.locator('.sidebar').isVisible(), true);
});

test('TV paging stays bounded and cancelled requests cannot replace a newer shelf', async () => {
  await page.route(/\/api\/videos\?/, async (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get('watch_state') === 'in_progress') return route.fulfill({ status: 503, json: { detail: 'Shelf unavailable' } });
    if (params.has('file_format')) return route.fulfill({ json: { items: [], total: 0 } });
    const offset = Number(params.get('offset'));
    const count = Math.min(42 - offset, Number(params.get('limit')));
    const items = Array.from({ length: count }, (_, i) => ({ id: i % 8 + 1, title: 'Title ' + (offset + i + 1), status: 'available' }));
    await route.fulfill({ json: { items, total: 42, offset } });
  });
  await ready('/#tv');
  const expectTitle = (name) => page.waitForFunction((title) => byId('tv-title').textContent === title, name);
  await expectTitle('Title 1');
  await page.keyboard.press('End');
  await expectTitle('Title 42');
  assert.equal(await page.locator('.tv-tile').count(), 6);
  await page.keyboard.press('Home');
  await expectTitle('Title 1');
  await page.keyboard.press('ArrowDown');
  await page.locator('#tv-play', { hasText: 'Try again' }).waitFor();
  await page.locator('[data-tv-shelf="5"]').click();
  await expectTitle('No titles in Audio');
  await page.locator('[data-tv-shelf="0"]').click();
  await expectTitle('Title 1');
  await page.locator('#tv-exit').click();
});

test('playback speed and caption settings follow this device and media metadata is opt-in', async () => {
  await ready('/#settings');
  const controls = page.locator('#device-controls');
  const supported = await controls.isVisible();
  assert.equal(await controls.isChecked(), false);
  await page.locator('#device-speed').selectOption('1.25');
  await page.locator('#device-captions').check();
  await ready('/#library');
  await page.locator('#library-card-grid .open-video[data-video="1"]').first().click();
  await page.waitForFunction(() => player.readyState >= 2 && selectedTrack()?.track.mode === 'showing');
  assert.equal(await page.evaluate(() => player.playbackRate), 1.25);
  assert.equal(await page.evaluate(() => Boolean(navigator.mediaSession?.metadata)), false);
  await page.locator('#playback-speed').selectOption('0.75');
  await page.locator('#video-player').focus();
  await page.keyboard.press('c');
  await page.waitForFunction(() => selectedTrack()?.track.mode !== 'showing');
  await page.locator('#player-close').click();
  await ready('/#settings');
  assert.equal(await page.locator('#device-captions').isChecked(), false);
  assert.equal(await page.locator('#device-speed').inputValue(), '0.75');
  if (supported) await controls.check();
  await ready('/#dashboard');
  await page.locator('#spotlight .open-video').click();
  await page.waitForFunction(() => !player.paused && Boolean(selectedTrack()));
  assert.equal(await page.evaluate(() => player.playbackRate), .75);
  assert.equal(await page.evaluate(() => byId('show-subtitles').checked), false);
  if (supported) {
    const actual = await page.evaluate(() => ({
      title: navigator.mediaSession.metadata?.title,
      current: state.currentVideo.title,
      cover: navigator.mediaSession.metadata?.artwork?.[0]?.src,
    }));
    assert.equal(actual.title, actual.current);
    assert.ok(actual.cover?.startsWith(origin + '/api/videos/'));
  }
  await page.locator('#player-close').click();
  assert.equal(await page.evaluate(() => Boolean(navigator.mediaSession?.metadata)), false);
});

test('deletion preview counts related files, preserves the player on cancel and confirms the reviewed set', async () => {
  await ready('/videos/1');
  const sent = [];
  await page.route('**/api/videos/bulk-delete', route => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ status: 409, json: { detail: 'The files changed. Open the deletion preview again.' } });
  });
  await page.locator('#player-modal .file-actions summary').click();
  await page.locator('#player-delete-button').click();
  await page.locator('#confirm-accept:enabled').waitFor();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'confirm-cancel');
  assert.match(await page.locator('#confirm-message').textContent(), /1 media file and \d+ related file/);
  assert.match(await page.locator('#confirm-samples').textContent(), /MP4/);
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('#player-modal').isVisible());
  assert.equal(sent.length, 0);
  await page.locator('#player-close').click();
  await page.setViewportSize({ width: 320, height: 640 });
  await ready('/#library?mode=all&pageSize=2');
  await page.locator('#select-visible-button').click();
  await page.locator('#selection-more summary').click();
  const response = page.waitForResponse(item => item.url().endsWith('/api/videos/delete-preview'));
  await page.locator('#bulk-delete-button').click();
  const preview = await (await response).json();
  await page.locator('#confirm-accept:enabled').waitFor();
  assert.equal(await page.locator('#confirm-samples div').count(), 2);
  assert.ok(await page.locator('#confirm-modal').evaluate(node => node.scrollWidth <= innerWidth));
  await page.locator('#confirm-accept').click();
  await page.locator('.toast').filter({ hasText: 'The files changed' }).waitFor();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].review_token, preview.review_token);
  assert.deepEqual(sent[0].video_ids.sort(), preview.items.map(item => item.id).sort());
  await page.locator('#confirm-cancel').click();
  assert.equal(await page.locator('.video-select:checked').count(), 2);
});

test('albums open from search, follow track order across pages and start the queue at a chosen track', async () => {
  await page.setViewportSize({ width: 320, height: 750 });
  await ready('/#library?mode=albums&pageSize=1');
  await page.locator('#library-search').fill('Along the Coast');
  await page.locator('.album-tile').filter({ hasText: 'Along the Coast' }).click();
  await page.locator('.track-play').waitFor();
  assert.match(page.url(), /album=[a-f0-9]{24}/);
  assert.equal(await page.locator('.track-play strong').innerText(), 'A Walk Through Old Harbor');
  await page.reload(); await settled();
  await page.locator('[data-album-action="play"]').click();
  await page.waitForFunction(() => playingSession?.queue.length === 2);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), [3, 2]);
  await page.locator('#player-close').click();
  await page.locator('#library-search').fill('Rail');
  await page.locator('.track-play').filter({ hasText: 'Rail' }).click();
  await page.waitForFunction(() => state.currentVideo?.id === 2);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), [2]);
  await page.locator('#player-close').click();
  await page.locator('.album-track [data-details]').click();
  await page.locator('#details-content [data-album]').click();
  await page.locator('.track-play').filter({ hasText: 'Harbor' }).waitFor();
  await page.locator('[data-album-action="collect"]').click();
  await page.locator('#collection-modal').waitFor();
  assert.match(await page.locator('#collection-hint').textContent(), /2 titles selected/);
  await page.keyboard.press('Escape');
  await page.keyboard.press('/');
  await page.locator('#global-search').fill('Waterlines');
  await page.locator('#search-results [data-album]').click();
  await page.locator('.album-release h2').filter({ hasText: 'Waterlines' }).waitFor();
  assert.equal(await page.locator('.track-format').textContent(), 'FLAC');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.goBack();
  await page.locator('.album-release h2').filter({ hasText: 'Along the Coast' }).waitFor();
});

test('series keep season filters and queue later episodes outside the current search and page', async () => {
  await page.setViewportSize({ width: 320, height: 750 });
  await ready('/#library?mode=series&pageSize=1');
  await page.locator('#library-search').fill('Scenic');
  await page.locator('.series-tile').filter({ hasText: 'Scenic Route' }).click();
  await page.locator('.episode-main').waitFor();
  assert.equal(await page.locator('.episode-main strong').textContent(), 'A Walk Through Old Harbor');
  assert.match(page.url(), /series=[a-f0-9]{24}/);
  await page.locator('[data-season="2"]').click();
  await page.locator('.episode-main').filter({ hasText: 'S02E01' }).waitFor();
  await page.reload(); await settled();
  assert.match(page.url(), /season=2/);
  assert.equal(await page.locator('[data-season="2"]').getAttribute('aria-pressed'), 'true');
  await page.locator('[data-season=""]').click(); await settled();
  await page.locator('#library-search').fill('S01E02');
  await page.locator('.episode-main').filter({ hasText: 'Coastal Rail' }).click();
  await page.waitForFunction(() => playingSession?.queue.length === 3);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), [2, 1, 6]);
  await page.locator('#player-close').click();
  await page.locator('[data-season="1"]').click();
  await page.locator('.episode-main').filter({ hasText: 'Old Harbor' }).waitFor();
  await page.locator('[data-episode-review]').click();
  await page.locator('#catalog-form li').first().waitFor();
  assert.equal(await page.locator('#catalog-form li').count(), 2);
  await page.locator('#catalog-cancel').click();
  await page.locator('.episode-row [data-details]').click();
  await page.locator('[data-edit-episode]').click();
  await page.locator('#episode-fields [name="title"]').fill('New Lands');
  await page.locator('#episode-fields [name="number"]').fill('12');
  await page.locator('#catalog-form [type="submit"]').click();
  await page.locator('#details-content [data-series]').filter({ hasText: 'New Lands · S01E12' }).waitFor();
  await page.locator('[data-edit-episode]').click();
  await page.locator('#catalog-form [name="mode"]').selectOption('auto');
  assert.equal(await page.locator('#episode-fields').isVisible(), false);
  await page.locator('#catalog-form [type="submit"]').click();
  await page.locator('#details-content [data-series]').filter({ hasText: 'The Scenic Route · S01E01' }).waitFor();
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !detailSession && !location.hash.includes('details'));
  await page.keyboard.press('/');
  await page.locator('#global-search').fill('Studio Visits');
  await page.locator('#search-results [data-series]').click();
  await page.locator('.series-title h2').filter({ hasText: 'Studio Visits' }).waitFor();
  await page.goBack();
  await page.locator('.series-title h2').filter({ hasText: 'The Scenic Route' }).waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test('TV series shelf opens the suggested episode and returns to the right show', async () => {
  await ready('/#tv');
  await page.locator('#tv-shelves button').filter({ hasText: 'Series' }).click();
  await page.locator('#tv-play').filter({ hasText: 'Browse episodes' }).waitFor();
  const series = await page.locator('#tv-title').innerText();
  const id = (await (await page.request.get(origin + '/api/series')).json()).items[0].id;
  const { next } = await (await page.request.get(origin + '/api/series?series=' + id)).json();
  await page.keyboard.press('Enter');
  await page.waitForFunction((name) => byId('tv-byline').textContent === name, series);
  assert.match(await page.locator('#tv-info').innerText(), /S\d+E\d+/);
  assert.equal(await page.locator('#tv-title').innerText(), next.title);
  await page.keyboard.press('Enter');
  await page.waitForFunction((id) => state.currentVideo?.id === id && !player.paused, next.id);
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => playerModal.hidden);
  await page.keyboard.press('Escape');
  await page.waitForFunction((name) => byId('tv-title').textContent === name, series);
});

test('Next episodes links a finished title to the rest of the series without repeating Continue watching', async () => {
  for (const id of [1, 2, 3, 6]) {
    const response = await page.request.put(`${origin}/api/videos/${id}/playback`, { data: { watched: id === 3 } });
    assert.ok(response.ok());
  }
  await ready();
  await page.locator('#episodes-rail [data-episode-start="2"]').click();
  await page.waitForFunction(() => playingSession?.queue.length === 3);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), [2, 1, 6]);
  await page.waitForFunction(() => player.readyState >= 2 && !player.seeking);
  await page.evaluate(() => { player.pause(); player.currentTime = 5; });
  await page.waitForFunction(() => !player.seeking && player.currentTime === 5);
  await page.locator('#player-close').click();
  await page.waitForFunction(() => pendingSaves.size === 0);
  await ready();
  assert.equal(await page.locator('#episodes-rail [data-episode-start="2"]').count(), 0);
  assert.ok(await page.locator('#continue-rail .open-video[data-video="2"]').isVisible());
});

test('mix preview respects library rules across pages and plays the reviewed order', async () => {
  await page.setViewportSize({ width: 390, height: 844 });
  await ready('/#library?mode=all&pageSize=1&format=video&duration=max:900');
  await page.locator('#library-mix').click();
  assert.equal(await page.locator('#mix-scope').inputValue(), 'current');
  assert.match(await page.locator('#mix-rules').textContent(), /Under 15 minutes/);
  const checklist = page.locator('#mix-list input');
  await checklist.nth(1).waitFor();
  await page.locator('#mix-minutes').fill('0');
  assert.ok(await page.locator('#catalog-form [type=submit]').isDisabled());
  await page.locator('#mix-minutes').fill('1');
  await checklist.nth(1).waitFor();
  assert.ok(await checklist.count() <= 5);
  await checklist.first().uncheck();
  const ids = await page.locator('#mix-list input:checked').evaluateAll(boxes => boxes.map(box => Number(box.value)));
  assert.ok(ids.length > 0 && !ids.includes(8));
  assert.ok(await page.evaluate(() => byId('mix').scrollWidth <= byId('mix').clientWidth));
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#player-modal').waitFor();
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), ids);
  assert.ok(await page.locator('#autoplay').isChecked());
  await page.locator('#player-close').click();
  await page.locator('[data-remove-filter="duration"]').click();
  await settled();
  assert.equal(await page.locator('#library-duration').inputValue(), '');
  assert.equal(await page.locator('#library-format').inputValue(), 'video');
  assert.doesNotMatch(page.url(), /duration=/);
  await page.reload(); await settled();
  assert.ok(await page.locator('[data-remove-filter="format"]').isVisible());
  await page.locator('[data-remove-filter="format"]').click(); await settled();
  assert.ok(await page.locator('#shelf-hint').isHidden());
});

test('home mixes recover from no matching titles and discard a closed preview', async () => {
  await ready('/#dashboard');
  const launch = page.locator('#home-feature [data-mix]');
  await launch.click();
  await page.locator('#mix-list input').first().waitFor();
  await page.locator('#mix-format').selectOption('audio');
  await page.waitForFunction(() => byId('mix-status').textContent.startsWith('1 title ·'));
  assert.equal(await page.locator('#mix-list input').inputValue(), '8');
  await page.route('**/api/library/mix', route => route.fulfill({ json: [] }), { times: 1 });
  await page.locator('#mix-refresh').click();
  await page.locator('#mix-status').filter({ hasText: 'Nothing fits' }).waitFor();
  assert.ok(await page.locator('#catalog-form [type=submit]').isDisabled());
  await page.locator('#mix-refresh').click();
  await page.locator('#mix-list input').waitFor();
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('#catalog-modal').isHidden());
  assert.equal(await page.evaluate(() => playingSession), null);
});

test('library selections span pages and searches with a cancellable review before edits', async () => {
  await page.setViewportSize({ width: 320, height: 720 });
  await ready('/#library?mode=all&pageSize=2');
  await page.locator('#select-visible-button').click();
  const first = await page.evaluate(() => selectedTitles().map(item => item.id));
  await page.locator('[data-library-mode="all"]').click();
  assert.equal(await page.locator('#selected-count').textContent(), '2');
  await page.locator('#library-pagination-top [data-page-action=next]').click();
  await page.waitForFunction(() => !refreshPromise && state.pagination.library.page === 2);
  assert.match(await page.locator('#selected-away').textContent(), /2 off page/);
  await page.locator('#library-card-grid .video-select').first().check();
  const ids = await page.evaluate(() => selectedTitles().map(item => item.id));
  assert.deepEqual(ids.slice(0, 2), first);
  assert.equal(ids.length, 3);
  await page.locator('#library-search').fill('Quiet Morning');
  await page.waitForFunction(() => !refreshPromise && state.videos.length === 1);
  assert.equal(await page.locator('#selected-count').textContent(), '3');
  await page.locator('#review-selection').click();
  await page.locator('#selection-list input').first().uncheck();
  await page.locator('#catalog-cancel').click();
  assert.deepEqual(await page.evaluate(() => selectedTitles().map(item => item.id)), ids);
  await page.locator('#bulk-collect').click();
  await page.locator('#selection-list input').first().uncheck();
  await page.locator('#catalog-form [type=submit]').click();
  await page.locator('#collection-modal').waitFor();
  assert.deepEqual(await page.evaluate(() => editor.ids), ids.slice(1));
  await page.locator('#collection-close').click();
  await page.locator('[data-video-layout="list"]').click();
  assert.equal(await page.locator('#selected-count').textContent(), '2');
  await page.locator('#clear-filters').click(); await settled();
  assert.equal(await page.locator('#library-table-body .video-select:checked').count(), 1);
  await page.locator('#clear-selection-button').click();
  assert.equal(await page.locator('#library-table-body .video-select:checked').count(), 0);
  assert.ok(await page.locator('#bulk-actions').isHidden());
});

test('two embedded subtitles, local files and transcript offsets coexist without leaking to the next title', async () => {
  await ready('/videos/2?t=2');
  await page.locator('#watch-tracks').click();
  await page.waitForFunction(() => byId('track-select').length === 3 && player.currentTime === 2);
  assert.match(await page.locator('#track-select').textContent(), /Sidecar/);
  await page.locator('#track-select').selectOption('1');
  await page.locator('#second-track-select').selectOption('2');
  await page.waitForFunction(() => selectedTrack().track.activeCues?.[0]?.text === 'Am Meer' &&
    secondTrack().track.activeCues?.[0]?.text === 'Au bord de la mer');
  assert.equal(await page.locator('#second-track-select option[value="1"]').evaluate(option => option.disabled), true);
  await page.locator('#track-sync summary').click();
  await page.locator('#subtitle-offset').fill('-1500');
  await page.locator('#subtitle-offset').press('Enter');
  assert.equal(await page.evaluate(() => selectedTrack().track.cues[0].startTime), 0);
  await page.locator('#subtitle-offset').fill('240');
  await page.locator('#subtitle-offset').press('Enter');
  await page.getByRole('button', { name: 'Second subtitle 100 ms earlier' }).click();
  assert.equal(await page.locator('#transcript .watch-cue').getAttribute('data-seek'), '1.24');
  assert.equal(await page.evaluate(() => secondTrack().track.cues[0].startTime), 0.9);
  await page.locator('#sync-reset').click();
  assert.equal(await page.locator('#transcript .watch-cue').getAttribute('data-seek'), '1');
  assert.equal(await page.evaluate(() => secondTrack().track.cues[0].startTime), 1);

  const local = [
    { name: 'local.srt', mimeType: 'text/plain', buffer: Buffer.from('1\r\n00:00:00,000 --> 00:00:07,000\r\nLocal & private\r\n') },
    { name: 'extra.vtt', mimeType: 'text/vtt', buffer: Buffer.from('WEBVTT\n\n00:00.000 --> 00:07.000\nAnother line\n') },
  ];
  await page.locator('#subtitle-files').setInputFiles(local);
  await page.locator('#transcript .watch-cue').filter({ hasText: 'Local & private' }).waitFor();
  await page.waitForFunction(() => !playingSession.addingTracks);
  assert.deepEqual(await page.evaluate(() => [...player.querySelectorAll('track')].map(t => t.track.mode)),
    ['disabled', 'disabled', 'showing', 'showing', 'disabled']);
  await page.locator('#second-track-select').selectOption('4');
  await page.waitForFunction(() => secondTrack().track.activeCues?.[0]?.text === 'Another line');
  await page.locator('#show-subtitles').uncheck();
  await page.waitForFunction(() => selectedTrack().track.mode === 'hidden' && secondTrack().track.mode === 'disabled');
  await page.locator('#show-subtitles').check();
  await page.waitForFunction(() => selectedTrack().track.mode === 'showing' && secondTrack().track.mode === 'showing');
  await page.setViewportSize({ width: 320, height: 720 });
  assert.ok(await page.evaluate(() => byId('pane-captions').scrollWidth <= byId('pane-captions').clientWidth));
  await page.locator('#player-close').click();
  assert.equal(await page.locator('#video-player track').count(), 0);
  assert.equal(await page.locator('#second-track-select').inputValue(), '');
});

test('local subtitles work on their own and reject malformed files', async () => {
  await page.route('**/api/videos/1/tracks?*', (route) => route.fulfill({ json: { audio: [], subtitles: [], inspected: true } }));
  await ready('/videos/1');
  await page.locator('[data-panel="captions"]').click();
  await page.getByText('Add SRT, WebVTT, ASS or SSA files from this device.').waitFor();
  const picker = page.waitForEvent('filechooser');
  await page.locator('#add-subtitles').click();
  await (await picker).setFiles([
    { name: 'bad.srt', mimeType: 'text/plain', buffer: Buffer.from('invalid') },
    { name: 'test.vtt', mimeType: 'text/vtt', buffer: Buffer.from('WEBVTT\n\n00:00.100 --> 00:04.000\nFrom this device\n') },
  ]);
  await page.locator('#transcript .watch-cue').filter({ hasText: 'From this device' }).waitFor();
  assert.equal(await page.locator('#video-player track').count(), 1);
  assert.ok(await page.locator('#show-subtitles').isChecked());
  assert.equal(await page.locator('#second-track-select').isVisible(), false);
  await page.locator('#subtitle-files').setInputFiles({
    name: 'more.de.ass', mimeType: 'text/plain',
    buffer: Buffer.from('[Events]\nDialogue: 0,0:00:00.50,0:00:05.00,Default,,0,0,0,,{\\i1}Eins, zwei\\Ndrei'),
  });
  await page.locator('#transcript .watch-cue').filter({ hasText: 'Eins, zwei' }).waitFor();
  assert.equal(await page.locator('#transcript .watch-cue').getAttribute('data-seek'), '0.5');
});

test('audio language and signed sync follow play, seek, mute and pause', async () => {
  await ready('/videos/2?t=3');
  await page.locator('[data-panel="captions"]').click();
  await page.waitForFunction(() => player.currentTime === 3 && byId('audio-select').length === 3);
  await page.locator('#audio-select').selectOption('2');
  await page.waitForFunction(() => player.audioTracks?.[1]?.enabled || alternateAudio?.index === 2);
  await page.locator('#track-sync summary').click();
  await page.getByRole('button', { name: 'Audio 100 ms later' }).click();
  assert.equal(await page.locator('#audio-offset').inputValue(), '100');
  assert.equal(await page.evaluate(() => player.paused), true);
  await page.locator('#video-player').focus();
  await page.keyboard.press('k');
  const inSync = () => page.waitForFunction(() => {
    const stream = alternateAudio;
    return stream?.index === 2 && !stream.audio.paused && stream.audio.currentTime > 0 &&
      Math.abs(player.currentTime - playingSession.audioOffset / 1000 - stream.start - stream.audio.currentTime) < .1;
  }, null, { timeout: 8000 });
  await inSync();
  await page.locator('#playback-speed').selectOption('1.25');
  await page.evaluate(() => { player.muted = true; player.currentTime = 6; });
  await page.waitForFunction(() => !player.seeking && alternateAudio.audio.muted && alternateAudio.audio.playbackRate === 1.25);
  await inSync();
  await page.locator('#audio-offset').fill('-400');
  await page.locator('#audio-offset').press('Enter');
  await inSync();
  await page.evaluate(() => player.pause());
  await page.waitForFunction(() => alternateAudio.audio.paused);
  await page.locator('#sync-reset').click();
  await page.locator('#audio-select').selectOption('');
  assert.ok(await page.evaluate(() => !alternateAudio && audioRoute.gain.value === 1 && player.muted && player.paused));
  await page.locator('#player-close').click();
});

test('a prepared MP4 can use the original languages and releases them on queue advance', async () => {
  await ready('/videos/2?t=2');
  await page.locator('#watch-tracks').click();
  await page.locator('#track-select').selectOption('1');
  await page.locator('#second-track-select').selectOption('2');
  await page.locator('#audio-select').selectOption('2');
  await page.evaluate(async () => { playingSession.queue.push(await api('/api/videos/1')); });
  await page.locator('#media-info').click();
  await page.locator('#prepare-copy').click();
  await page.locator('#switch-copy').click({ timeout: 15000 });
  await page.waitForFunction(() => playingSession.copy && player.currentTime >= 2 &&
    alternateAudio?.index === 2 && alternateAudio.audio.currentTime > 0);
  assert.deepEqual(await page.evaluate(() => [selectedTrack()?.track.mode, secondTrack()?.track.mode]), ['showing', 'showing']);
  await page.locator('#video-player').focus();
  await page.keyboard.press('n');
  await page.waitForFunction(() => state.currentVideo.id === 1 && player.readyState >= 2 && selectedTrack());
  assert.equal(await page.locator('#video-player track').count(), 1);
  assert.ok(await page.evaluate(() => !alternateAudio && audioRoute.gain.value === 1 && !secondTrack()));
  assert.ok(await page.locator('#audio-options').isHidden());
  assert.ok(await page.locator('#track-sync').evaluate(node => !node.open));
});

test('track choices and individual offsets resume per video even if a sidecar changes the order', async () => {
  await ready('/videos/2?t=2');
  await page.locator('#watch-tracks').click();
  await page.waitForFunction(() => playingSession?.tracksReady && player.readyState >= 2);
  await page.locator('#track-select').selectOption('1');
  await page.locator('#second-track-select').selectOption('2');
  await page.locator('#audio-select').selectOption('2');
  await page.locator('#track-sync summary').click();
  for (const [id, value] of [['audio', '220'], ['subtitle', '-420'], ['second', '380']]) {
    const field = page.locator('#' + id + '-offset');
    await field.fill(value);
    await field.press('Enter');
  }
  await page.locator('#audio-select').selectOption('1');
  assert.equal(await page.locator('#audio-offset').inputValue(), '0');
  await page.locator('#audio-select').selectOption('2');
  assert.equal(await page.locator('#audio-offset').inputValue(), '220');
  await page.locator('#player-close').click();
  await page.waitForFunction(() => !trackWrites.size);
  await ready('/videos/3?t=2');
  await page.waitForFunction(() => playingSession?.tracksReady);
  assert.equal(await page.locator('#subtitle-offset').inputValue(), '0');
  assert.equal(await page.locator('#audio-offset').inputValue(), '0');
  assert.equal(await page.locator('#second-track-select').inputValue(), '');
  await page.route('**/api/videos/2/tracks?*', async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.subtitles.shift();
    await route.fulfill({ json: data });
  });
  await ready('/videos/2?t=2');
  await page.waitForFunction(() => playingSession?.tracksReady && secondTrack()?.readyState === 2 && selectedTrack()?.readyState === 2);
  assert.deepEqual(await page.evaluate(() => [
    byId('audio-select').value, byId('audio-offset').value, byId('show-subtitles').checked,
    selectedTrack().dataset.key, selectedTrack().track.cues[0].startTime.toFixed(2),
    secondTrack().dataset.key, secondTrack().track.cues[0].startTime.toFixed(2),
  ]), ['2', '220', true, 'embedded-3', '0.58', 'embedded-4', '1.38']);
  await page.locator('#video-player').focus();
  await page.keyboard.press('k');
  await page.waitForFunction(() => alternateAudio?.index === 2 && alternateAudio.audio.currentTime > 0);
  await page.evaluate(() => player.pause());
  await page.locator('#watch-tracks').click();
  await page.locator('#show-subtitles').uncheck();
  await page.waitForFunction(() => !trackWrites.size);
  await page.reload();
  await page.waitForFunction(() => playingSession?.tracksReady);
  assert.ok(!await page.locator('#show-subtitles').isChecked());
  assert.equal(await page.locator('#second-offset').inputValue(), '380');
});

test('pinyin, drag placement, color and background persist with private local subtitles', async () => {
  const updates = [];
  page.on('request', request => {
    if (request.method() !== 'GET') updates.push(request.postData() || '');
  });
  await ready('/videos/4?t=2');
  await page.locator('#watch-tracks').click();
  await page.waitForFunction(() => playingSession?.tracksReady && player.readyState >= 2);
  await page.locator('#subtitle-files').setInputFiles({
    name: 'private.zh-Hans.srt', mimeType: 'text/plain',
    buffer: Buffer.from('1\n00:00:00,000 --> 00:00:06,000\n你好，世界！\n\n2\n00:00:06,000 --> 00:00:11,000\n重庆银行欢迎你\n'),
  });
  await page.locator('#transcript .watch-cue').first().waitFor();
  await page.locator('#second-track-select').selectOption('0');
  await page.locator('#caption-style summary').click();
  await page.locator('#caption-pinyin').check();
  await page.locator('#caption-background').uncheck();
  await page.locator('.caption-colors [data-color="#ffe269"]').click();
  await page.locator('#primary-caption rt').first().waitFor();
  assert.deepEqual(await page.locator('#primary-caption rt').allTextContents(), ['nǐ', 'hǎo', 'shì', 'jiè']);
  assert.ok(await page.locator('#primary-caption').evaluate(node =>
    getComputedStyle(node).color === 'rgb(255, 226, 105)' && getComputedStyle(node).backgroundColor === 'rgba(0, 0, 0, 0)'));
  const box = await page.locator('#primary-caption').boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 - 120, box.y + box.height / 2 - 95, { steps: 6 });
  await page.mouse.up();
  const x = await page.locator('#caption-x').inputValue();
  const y = await page.locator('#caption-y').inputValue();
  assert.ok(Number(x) < 50 && Number(y) < 83);
  if (await page.locator('#caption-fullscreen').isVisible()) {
    await page.locator('#caption-fullscreen').click();
    await page.waitForFunction(() => document.fullscreenElement === playerFrame && !byId('caption-layer').classList.contains('editing'));
    assert.ok(await page.locator('#primary-caption rt').first().isVisible());
    assert.ok(await page.locator('#secondary-caption').isVisible());
    await page.locator('#exit-caption-fullscreen').click();
    await page.waitForFunction(() => !document.fullscreenElement);
  }
  await page.locator('#caption-target button').nth(1).click();
  assert.equal(await page.locator('#caption-color').inputValue(), '#ffffff');
  assert.equal(await page.locator('#caption-background').isChecked(), true);
  await page.locator('#caption-x').press('End');
  await page.locator('#caption-y').press('Home');
  await page.locator('#track-sync summary').click();
  await page.getByRole('button', { name: 'Subtitles 100 ms later', exact: true }).click();
  await page.waitForFunction(() => !trackWrites.size);
  await page.reload();
  await page.locator('#primary-caption rt').first().waitFor();
  assert.equal(await page.locator('#subtitle-offset').inputValue(), '100');
  assert.equal(await page.locator('#caption-x').inputValue(), x);
  assert.equal(await page.locator('#caption-y').inputValue(), y);
  assert.equal(await page.locator('#caption-color').inputValue(), '#ffe269');
  assert.equal(await page.locator('#caption-background').isChecked(), false);
  assert.equal(await page.locator('#caption-pinyin').isChecked(), true);
  assert.deepEqual(await page.evaluate(() => playingSession.captionStyles.map(s => [s.x, s.y])),
    [[Number(x), Number(y)], [100, 0]]);
  await page.evaluate(() => { player.currentTime = 8; });
  await page.waitForFunction(() => byId('primary-caption').textContent.includes('银'));
  assert.deepEqual((await page.locator('#primary-caption rt').allTextContents()).slice(0, 4), ['chóng', 'qìng', 'yín', 'háng']);
  assert.ok(!updates.some(value => value.includes('private.zh') || value.includes('你好') || value.includes('重庆')));
  await page.setViewportSize({ width: 320, height: 740 });
  await page.locator('#watch-tracks').click();
  await page.locator('#caption-style summary').click();
  assert.ok(await page.evaluate(() => {
    const frame = byId('caption-layer').getBoundingClientRect();
    const text = byId('secondary-caption').getBoundingClientRect();
    return text.right <= frame.right + 1 && text.top >= frame.top - 1 &&
      byId('pane-captions').scrollWidth <= byId('pane-captions').clientWidth;
  }));
  await page.locator('#forget-subtitles').click();
  await page.waitForFunction(() => !playingSession.localFiles.length && !trackWrites.size);
  await page.reload();
  await page.waitForFunction(() => playingSession?.tracksReady);
  assert.equal(await page.locator('#video-player track[src^="blob:"]').count(), 0);
});

test('switching audio on another device preserves the first browser’s local subtitle', async () => {
  await ready('/videos/2?t=2');
  await page.locator('#watch-tracks').click();
  await page.waitForFunction(() => playingSession?.tracksReady && player.readyState >= 2);
  await page.locator('#subtitle-files').setInputFiles({
    name: 'local.srt', mimeType: 'text/plain',
    buffer: Buffer.from('1\n00:00:00,000 --> 00:00:07,000\nMy local captions\n'),
  });
  await page.locator('#transcript .watch-cue').filter({ hasText: 'My local captions' }).waitFor();
  await page.locator('#second-track-select').selectOption('0');
  await page.locator('#track-sync summary').click();
  await page.getByRole('button', { name: 'Subtitles 100 ms earlier', exact: true }).click();
  await page.waitForFunction(() => !trackWrites.size);
  const other = await browser.newPage();
  try {
    await other.goto(origin + '/videos/2?t=2');
    await other.locator('#watch-tracks').click();
    await other.waitForFunction(() => playingSession?.tracksReady && player.readyState >= 2);
    assert.match(await other.locator('#track-status').textContent(), /unavailable/);
    assert.equal(await other.locator('#video-player track[src^="blob:"]').count(), 0);
    await other.locator('#audio-select').selectOption('1');
    await other.locator('#track-sync summary').click();
    await other.locator('#audio-offset').fill('-125');
    await other.locator('#audio-offset').press('Enter');
    await other.waitForFunction(() => !trackWrites.size);
  } finally { await other.close(); }
  await page.reload();
  await page.waitForFunction(() => playingSession?.tracksReady && selectedTrack()?.readyState === 2);
  assert.deepEqual(await page.evaluate(() => [
    byId('audio-select').value, byId('audio-offset').value, byId('subtitle-offset').value,
    selectedTrack().track.cues[0].text, byId('second-track-select').value,
  ]), ['1', '-125', '-100', 'My local captions', '0']);
});

test('sleep timer stops at the end of one title without losing the queue or disabling autoplay', async () => {
  await ready('/#library?mode=all&pageSize=4&sort=newest');
  await page.locator('#play-shown').click();
  await page.waitForFunction(() => playingSession?.started && player.readyState >= 2);
  const ids = await page.evaluate(() => playingSession.queue.map(item => item.id));
  await page.locator('#watch-sleep').click();
  await page.locator('[data-sleep="end"]').click();
  assert.equal(await page.locator('#sleep-label').textContent(), 'End of title');
  await page.evaluate(() => { player.currentTime = player.duration - .3; });
  await page.waitForFunction(() => player.ended && byId('sleep-label').textContent === 'Sleep timer' && !pendingSaves.size);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(item => item.id)), ids);
  assert.ok(await page.locator('#autoplay').isChecked());
  assert.equal((await (await page.request.get(origin + '/api/videos/' + ids[0])).json()).watched, 1);
  await page.locator('#next-video').click();
  await page.waitForFunction(id => state.currentVideo.id === id && !player.paused, ids[1]);
});

test('timed sleep follows autoplay into the mini player, pauses once and resets on close', async () => {
  const now = Date.now();
  await page.clock.setFixedTime(new Date(now));
  await ready('/#library?mode=all&pageSize=4&sort=newest');
  await page.locator('#play-shown').click();
  await page.waitForFunction(() => playingSession?.started && player.readyState >= 2);
  await page.locator('#video-player').press('t');
  await page.locator('#catalog-form [name=minutes]').fill('2');
  await page.locator('#catalog-form [type=submit]').click();
  assert.equal(await page.locator('#sleep-label').textContent(), '2:00');
  const next = await page.evaluate(() => playingSession.queue[1].id);
  await page.locator('#minimize-player').click();
  await page.evaluate(() => { player.currentTime = player.duration - .3; });
  await page.waitForFunction(id => state.currentVideo.id === id && playingSession.started && !player.paused, next);
  assert.equal(await page.locator('#mini-caption').textContent(), 'Sleep · 2:00');
  await page.clock.setFixedTime(new Date(now + 121000));
  await page.waitForFunction(() => player.paused && byId('sleep-label').textContent === 'Sleep timer');
  assert.equal(await page.evaluate(() => state.currentVideo.id), next);
  await page.locator('#mini-toggle').click();
  await page.waitForFunction(() => !player.paused);
  await page.locator('#mini-expand').click();
  await page.locator('#watch-sleep').click();
  await page.locator('[data-sleep="15"]').click();
  await page.locator('#watch-sleep').click();
  assert.equal(await page.locator('#sleep-active').textContent(), '15:00');
  await page.locator('[data-sleep=""]').click();
  assert.equal(await page.locator('#sleep-label').textContent(), 'Sleep timer');
  await page.locator('#watch-sleep').click();
  await page.locator('[data-sleep="30"]').click();
  await page.locator('#player-close').click();
  await page.locator('#play-shown').click();
  assert.equal(await page.locator('#sleep-label').textContent(), 'Sleep timer');
});

test('a sleep timer expiring while a bookmark is being named prevents automatic resume', async () => {
  const now = Date.now();
  await page.clock.setFixedTime(new Date(now));
  await ready('/videos/1?t=1');
  await page.waitForFunction(() => playingSession?.tracksReady && player.readyState >= 2);
  await page.locator('#video-player').press('k');
  await page.waitForFunction(() => !player.paused);
  await page.locator('#watch-sleep').click();
  await page.locator('[data-sleep="15"]').click();
  await page.locator('#bookmark-now').click();
  await page.locator('#catalog-form [name=label]').fill('A moment');
  await page.clock.setFixedTime(new Date(now + 16 * 60000));
  await page.waitForFunction(() => byId('sleep-label').textContent === 'Sleep timer');
  await page.keyboard.press('Escape');
  assert.ok(await page.evaluate(() => player.paused && byId('catalog-modal').hidden && !playerModal.hidden));
});

test('phone player supports accessible seeking, speed shortcuts and reversible queue edits', async () => {
  await page.setViewportSize({ width: 320, height: 710 });
  await ready('/#library?mode=all&pageSize=4&sort=newest');
  await page.locator('#play-shown').click();
  await page.waitForFunction(() => playingSession?.started && player.readyState >= 2);
  await page.evaluate(() => player.pause());
  await page.locator('#video-player').press('5');
  await page.waitForFunction(() => !player.seeking && Math.abs(player.currentTime - player.duration / 2) < .1);
  await page.locator('#watch-back').click();
  await page.waitForFunction(() => !player.seeking && player.currentTime < .1);
  await page.locator('#watch-forward').click();
  await page.waitForFunction(() => !player.seeking && Math.abs(player.currentTime - 10) < .1);
  await page.locator('#video-player').press(']');
  assert.equal(await page.locator('#playback-speed').inputValue(), '1.25');
  await page.locator('#watch-keys').click();
  assert.match(await page.locator('.key-guide').textContent(), /Sleep timer/);
  await page.keyboard.press('Escape');
  await page.locator('#watch-panel-toggle').click();
  await page.locator('#watch-queue').click();
  assert.ok(await page.locator('#player-queue details').evaluate(el => el.open));
  assert.ok(await page.locator('#clear-queue').evaluate(el => {
    const rect = el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(rect.right - 6, rect.top + rect.height / 2));
  }));
  const order = () => page.evaluate(() => playingSession.queue.map(item => item.id));
  const ids = await order();
  await page.locator('[data-queue-drop="2"]').click();
  assert.equal((await order()).length, ids.length - 1);
  await page.locator('#undo-queue').click();
  assert.deepEqual(await order(), ids);
  await page.locator('#clear-queue').click();
  assert.deepEqual(await order(), ids.slice(0, 1));
  assert.ok(await page.locator('#player-next').isHidden());
  await page.locator('#undo-queue').click();
  assert.deepEqual(await order(), ids);
  await page.locator('#watch-tracks').click();
  await page.locator('#find-cue').fill('title');
  await page.locator('#find-cue').press('t');
  assert.ok(await page.locator('#catalog-modal').isHidden());
  assert.ok(await page.locator('.player-modal').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
});

test('music dock plays a local song at normal speed and keeps its position across views and expansion', async () => {
  await ready('/#settings');
  await page.locator('#device-speed').selectOption('1.5');
  await page.locator('.sidebar [data-view="music"]').click();
  await page.locator('#music-nav [data-music-view="all"]').click();
  await page.locator('[data-song="8"] .song-start').click();
  await page.waitForFunction(() => musicPlayer.activeId() === 8 && !player.paused && player.currentTime > .1);
  assert.ok(await page.evaluate(() => isMiniPlayer() && player.playbackRate === 1 && player.currentTime < 3));
  assert.ok(await page.locator('#music-player-artist').innerText());
  await page.locator('#music-player-toggle').click();
  await page.waitForFunction(() => player.paused);
  await page.locator('#music-player-seek').fill('4');
  await page.waitForFunction(() => !player.seeking && Math.abs(player.currentTime - 4) < .2);
  await page.locator('#music-player-mute').click();
  assert.ok(await page.evaluate(() => player.muted));
  await page.locator('#music-player-volume').fill('0.4');
  await page.waitForFunction(() => !player.muted && Math.abs(player.volume - .4) < .01);
  await page.locator('.sidebar [data-view="library"]').click();
  await page.waitForFunction(() => currentView() === 'library' && !refreshPromise);
  await page.setViewportSize({ width: 320, height: 740 });
  await page.locator('#music-player-expand').click();
  await page.locator('#audio-art').waitFor();
  assert.ok(await page.evaluate(() => !isMiniPlayer() && player.paused && Math.abs(player.currentTime - 4) < .2));
  await page.locator('#music-player-add').focus();
  await page.locator('#music-player-add').click();
  await page.locator('#catalog-modal').waitFor();
  await page.keyboard.press('Escape');
  assert.ok(await page.evaluate(() => !isMiniPlayer() && !playerModal.hidden && byId('catalog-modal').hidden));
  await page.keyboard.press('Escape');
  await page.locator('.mini-player #music-player-toggle').click();
  await page.waitForFunction(() => !player.paused && player.currentTime > 4);
  assert.ok(await page.locator('#music-player-bar').evaluate(el => el.scrollWidth <= el.clientWidth));
  await page.locator('#music-player-close').click();
  assert.equal(await page.evaluate(() => musicPlayer.activeId()), null);
  await page.locator('#library-card-grid .open-video[data-video="1"]').first().click();
  await page.waitForFunction(() => player.videoWidth && player.playbackRate === 1.5 && player.controls);
  assert.ok(await page.locator('#music-player-bar').isHidden());
});

test('music queue preserves history, shuffle order, repeat modes and playlist dialog focus during autoplay', async () => {
  // The small test catalog has one FLAC. Reuse its real stream for two more
  // queue positions, leaving catalog files and playback records untouched.
  await page.route(/\/api\/videos\/[34]\/stream$/, route => route.continue({ url: origin + '/api/videos/8/stream' }));
  await page.route(/\/api\/videos\/[348]\/playback$/, route => route.fulfill({ json: {} }));
  await ready('/#library');
  await page.evaluate(async () => {
    const song = await api('/api/videos/8');
    musicPlayer.play([{ ...song, id: 3, title: 'First' }, song, { ...song, id: 4, title: 'Last' }], 1);
  });
  const queue = () => page.evaluate(() => playingSession.queue.map(item => item.id));
  const playing = id => page.waitForFunction(id => musicPlayer.activeId() === id && playingSession.started && !player.paused, id);
  const finish = () => page.evaluate(() => { player.currentTime = player.duration - .25; });
  await playing(8);
  assert.deepEqual(await queue(), [8, 4]);
  await page.locator('#music-player-previous').click();
  await playing(3);
  assert.deepEqual(await queue(), [3, 8, 4]);
  await page.locator('#music-player-shuffle').click();
  assert.equal(await page.locator('#music-player-shuffle').getAttribute('aria-pressed'), 'true');
  await page.locator('#music-player-shuffle').click();
  assert.deepEqual(await queue(), [3, 8, 4]);
  await page.evaluate(() => musicPlayer.enqueue([playingSession.queue[2]], true));
  assert.deepEqual(await queue(), [3, 4, 8]);
  await page.locator('#music-player-repeat').click();
  await page.locator('#music-player-repeat').click();
  assert.equal(await page.locator('#music-player-repeat').getAttribute('data-mode'), 'one');
  await finish();
  await page.waitForFunction(() => musicPlayer.activeId() === 3 && !player.paused && player.currentTime < 3);
  await page.locator('#music-player-repeat').click();
  await page.locator('#music-player-repeat').click();
  assert.equal(await page.locator('#music-player-repeat').getAttribute('data-mode'), 'all');
  await page.locator('#music-player-next').click();
  await playing(4);
  await page.locator('#music-player-queue').click();
  await page.locator('#save-queue').focus();
  await page.locator('#save-queue').click();
  const field = page.locator('#catalog-form [name=name]');
  await field.fill('Listening queue');
  await finish();
  await playing(8);
  assert.ok(await field.evaluate(node => document.activeElement === node && node.value === 'Listening queue'));
  await page.keyboard.press('Escape');
  assert.ok(await page.evaluate(() => !isMiniPlayer() && !playerModal.hidden && byId('catalog-modal').hidden));
  await finish();
  await playing(3);
  assert.deepEqual(await queue(), [3, 4, 8]);
  await page.locator('#player-close').click();
});

// A silent PCM file exercises chunking without relying on network sources.
function silentSong(name, seconds = 12) {
  const size = seconds * 48000 * 2;
  const buffer = Buffer.alloc(44 + size);
  buffer.write('RIFF', 0);
  buffer.writeUInt32LE(size + 36, 4);
  buffer.write('WAVEfmt ', 8);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20);
  buffer.writeUInt16LE(1, 22);
  buffer.writeUInt32LE(48000, 24);
  buffer.writeUInt32LE(96000, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write('data', 36);
  buffer.writeUInt32LE(size, 40);
  return { name, mimeType: 'audio/wav', buffer };
}

test('music import, duplicate detection and song editing persist through album and artist navigation', async () => {
  await page.setViewportSize({ width: 390, height: 844 });
  await ready('/#music');
  await page.locator('#top-add-button').click();
  await page.locator('#music-files').setInputFiles([silentSong('Northern sky.wav'), silentSong('Same song.wav')]);
  const requests = [];
  page.on('request', request => { if (request.url().includes('/api/music/import?')) requests.push(request.url()); });
  await page.locator('#catalog-form .primary').click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  assert.equal(requests.length, 4);
  await page.locator('.song-name').filter({ hasText: 'Northern sky' }).waitFor();
  assert.equal(await page.locator('.song-name').filter({ hasText: 'Same song' }).count(), 0);
  const added = page.locator('.music-row').filter({ hasText: 'Northern sky' });
  await added.locator('[data-song-action=more]').click();
  await page.locator('[data-music-option=edit]').click();
  const form = page.locator('#catalog-form');
  await form.locator('[name=artist]').fill('Artist & Friends');
  await form.locator('[name=album_title]').fill('Aurora Quartet');
  await form.locator('[name=track]').fill('3');
  await form.locator('[name=year]').fill('2026');
  await form.locator('.primary').click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  await page.locator('#music-nav [data-music-view=albums]').click();
  await page.locator('.music-album').filter({ hasText: 'Aurora Quartet' }).click();
  await page.locator('.music-hero h2').filter({ hasText: 'Aurora Quartet' }).waitFor();
  await added.locator('[data-music-view=artist]').click();
  await page.waitForFunction(() => location.hash.includes('view=artist&') && !refreshPromise);
  await page.reload(); await settled();
  assert.equal(await page.locator('.music-hero h2').innerText(), 'Artist & Friends');
  await page.goBack();
  await page.locator('.music-hero h2').filter({ hasText: 'Aurora Quartet' }).waitFor();
  await added.locator('.song-like').click();
  await page.waitForSelector('.song-like[aria-pressed=true]');
  await page.locator('#music-nav [data-music-view=liked]').click();
  await page.waitForFunction(() => location.hash.includes('view=liked') && !refreshPromise);
  await added.locator('.song-start').click();
  await page.waitForFunction(() => !player.paused && state.currentVideo.title === 'Northern sky');
  assert.equal(await page.locator('#music-player-like').getAttribute('aria-pressed'), 'true');
  await page.locator('#music-player-expand').click();
  await page.locator('[data-playing-view=album]').click();
  await page.waitForFunction(() => isMiniPlayer() && location.hash.includes('view=album&') && !refreshPromise);
  assert.equal(await page.locator('.music-copy h2').innerText(), 'Aurora Quartet');
  assert.ok(await page.evaluate(() => !player.paused && state.currentVideo.title === 'Northern sky'));
  await page.locator('#music-nav [data-music-view=liked]').click();
  await page.waitForFunction(() => location.hash.includes('view=liked') && !refreshPromise);
  await page.locator('#music-player-like').click();
  await added.waitFor({state:'detached'});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});

test('music playlists support picking, reordering, cross-page playback and removal without deleting songs', async () => {
  await ready('/#music?view=playlists&pageSize=1');
  await page.locator('#top-add-button').click();
  await page.locator('#music-files').setInputFiles(silentSong('Only a test.wav', 13));
  await page.locator('#catalog-form .primary').click();
  await page.locator('.song-name').filter({hasText:'Only a test'}).waitFor();
  await page.locator('[data-music-new]').click();
  const form = page.locator('#catalog-form');
  await form.locator('[name=name]').fill('City lights');
  await form.locator('.primary').click();
  await page.locator('[data-music-pick]').click();
  const findSong = async text => {
    await page.locator('#music-pick-query').fill(text);
    const checkbox = page.locator('#music-picker label').filter({ hasText: text }).locator('input');
    await checkbox.check();
  };
  await findSong('Only a test');
  await findSong('Below the Surface');
  await form.locator('.primary').click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  const title = page.locator('.song-name').first();
  assert.equal(await title.innerText(), 'Only a test');
  await page.locator('[data-song-action=down]').first().click();
  await page.waitForFunction(() => !refreshPromise && document.querySelector('.song-name')?.textContent === 'Below the Surface');
  await page.reload(); await settled();
  assert.equal(await page.locator('.music-row').count(), 1);
  await page.locator('[data-music-play=current]').click();
  await page.waitForFunction(() => playingSession?.queue.length === 2 && !player.paused);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(song => song.title)), ['Below the Surface', 'Only a test']);
  await page.locator('#music-player-next').click();
  await page.waitForFunction(() => state.currentVideo.title === 'Only a test' && !player.paused);
  await page.locator('[data-edit-list]').click();
  await form.locator('[name=name]').fill('Morning walk');
  await form.locator('.primary').click();
  await page.locator('.music-copy h2').filter({hasText:'Morning walk'}).waitFor();
  await page.locator('[data-song-action=more]').first().click();
  await page.locator('[data-music-option=remove]').click();
  await page.locator('#confirm-accept').click();
  await page.locator('.song-name').filter({hasText:'Only a test'}).waitFor();
  await page.locator('[data-edit-list]').click();
  await page.locator('#music-delete-list').click();
  await page.locator('#confirm-accept').click();
  await page.waitForFunction(() => location.hash.includes('view=playlists') && !refreshPromise);
  await page.locator('#music-nav [data-music-view=all]').click();
  await page.locator('#music-search').fill('Only a test');
  await page.locator('.song-name').filter({hasText:'Only a test'}).waitFor();
  assert.equal(await page.locator('#music-player-title').textContent(), 'Only a test');
});

test('music keeps unavailable playlists navigable and album shuffle inside its release', async () => {
  await page.setViewportSize({ width: 320, height: 780 });
  await ready('/#music?view=playlist&playlist=8399384');
  assert.match(await page.locator('#music-content').innerText(), /Playlist unavailable/);
  assert.ok(await page.locator('#refresh-error').isHidden());
  await page.locator('#music-content [data-music-view=playlists]').click();
  await settled();
  await page.locator('#music-nav [data-music-view=home]').click();
  await page.locator('[data-music-play=shuffle-album]').click();
  await page.waitForFunction(() => musicPlayer.activeId() && !player.paused);
  assert.ok(await page.evaluate(() => playingSession.queue.every(song => song.album_id === state.currentVideo.album_id)));
  assert.equal(await page.locator('#music-nav').evaluate(nav => nav.scrollWidth <= nav.clientWidth + 1), true);
  await page.locator('#music-nav [data-music-view=all]').click();
  await page.locator('.song-start').first().waitFor();
  await page.locator('#music-search').fill('Below the Surface');
  await page.waitForFunction(() => document.querySelectorAll('.music-row').length === 1 && !refreshPromise);
  await page.locator('[data-song-action=more]').first().click();
  await page.locator('[data-music-option=add]').click();
  if (await page.locator('#music-create-with-song').isVisible()) await page.locator('#music-create-with-song').click();
  await page.locator('#catalog-form [name=name]').fill('Seaside test');
  await page.locator('#catalog-form .primary').click();
  await page.locator('#music-content .music-copy h2').filter({ hasText: 'Seaside test' }).waitFor();
  assert.equal(await page.locator('.song-name').first().innerText(), 'Below the Surface');
  assert.ok(await page.locator('.music-buttons > button').evaluateAll(nodes => nodes.every(node =>
    node.scrollWidth <= node.clientWidth + 1 && node.getBoundingClientRect().height <= 48)));
  await page.locator('[data-edit-list]').click();
  await page.locator('#music-delete-list').click();
  await page.locator('#confirm-accept').click();
  await page.locator('#confirm-modal').waitFor({ state: 'hidden' });
});

test('music resume restores the exact sequence and time, including Previous and unshuffle after editing', async () => {
  // Give the single fixture stream a second queue identity for Previous.
  await page.route(/\/api\/videos\/3\/stream$/, route => route.continue({ url: origin + '/api/videos/8/stream' }));
  await page.route(/\/api\/videos\/[38]\/playback$/, route => route.fulfill({ json: {} }));
  await ready('/#library');
  await page.evaluate(async () => {
    const song = await api('/api/videos/8');
    const tracks = [3, 8, 4, 5].map(id => ({ ...song, id, title: 'Track ' + id }));
    musicPlayer.resume(tracks, 1, 4, false, 'all');
  });
  const sequence = () => page.evaluate(() => {
    const { items, ...rest } = musicPlayer.snapshot();
    return { ...rest, ids: items.map(song => song.id) };
  });
  await page.waitForFunction(() => playingSession?.started && player.currentTime >= 4 && !player.seeking);
  assert.ok(await page.evaluate(() => player.currentTime < 7));
  const baseline = { ids: [3, 8, 4, 5], index: 1, repeat: 'all', shuffle: false };
  assert.deepEqual(await sequence(), baseline);
  await page.locator('#music-player-shuffle').click();
  const shuffled = await sequence();
  assert.ok(shuffled.shuffle);
  await page.evaluate(() => {
    const { items, index, shuffle, repeat } = musicPlayer.snapshot();
    closePlayer();
    musicPlayer.resume(items, index, 2, shuffle, repeat);
  });
  await page.waitForFunction(() => playingSession?.started && player.currentTime >= 2 && !player.seeking);
  assert.deepEqual(await sequence(), shuffled);
  await page.evaluate(() => {
    const { items, index } = musicPlayer.snapshot();
    musicPlayer.play(items, index);
    musicPlayer.updateTrack({ id: 3, title: 'Revised title', artist: 'Revised artist' });
  });
  await page.locator('#music-player-shuffle').click();
  await page.locator('#music-player-previous').click();
  await page.waitForFunction(() => musicPlayer.activeId() === 3 && playingSession.started);
  assert.equal(await page.locator('#music-player-title').textContent(), 'Revised title');
  assert.equal(await page.locator('#music-player-artist').textContent(), 'Revised artist');
  await page.locator('#music-player-shuffle').click();
  assert.deepEqual(await sequence(), { ...shuffled, index: 0, shuffle: false, repeat: 'off' });
  await page.locator('#music-player-shuffle').click();
  await page.locator('#music-player-queue').click();
  const pinned = (await sequence()).ids[2];
  await page.locator('[data-queue-move="2"]').click();
  await page.locator('#music-player-shuffle').click();
  assert.equal((await sequence()).ids[1], pinned);
});

test('end-of-title sleep wins over repeat one and a queued video returns to normal playback', async () => {
  await ready('/#library');
  await page.evaluate(async () => {
    const [song, video] = await Promise.all([api('/api/videos/8'), api('/api/videos/1')]);
    window.addEventListener('musicstopping', () => {
      const { items, index } = musicPlayer.snapshot();
      window.outgoingMusic = { ids: items.map(item => item.id), index };
    }, { once: true });
    musicPlayer.resume([song, { ...video, position_seconds: 0 }], 0, 0, false, 'one');
  });
  await page.waitForFunction(() => playingSession?.started && !player.paused && state.currentVideo.liked != null);
  await page.locator('#music-player-expand').click();
  await page.locator('#watch-sleep').click();
  await page.locator('[data-sleep=end]').click();
  await page.locator('#minimize-player').click();
  await page.evaluate(() => { player.currentTime = player.duration - .25; });
  await page.waitForFunction(() => player.ended && player.paused && byId('sleep-label').textContent === 'Sleep timer');
  assert.equal(await page.evaluate(() => musicPlayer.activeId()), 8);
  await page.locator('#music-player-next').click();
  await page.waitForFunction(() => state.currentVideo.id === 1 && player.videoWidth && !player.paused);
  assert.deepEqual(await page.evaluate(() => window.outgoingMusic), { ids: [8, 1], index: 0 });
  assert.equal(await page.evaluate(() => musicPlayer.snapshot()), null);
  assert.ok(await page.locator('#music-player-bar').isHidden());
  await page.locator('#mini-expand').click();
  assert.ok(await page.evaluate(() => player.controls && !isMiniPlayer() && byId('audio-art').hidden));
  await page.locator('#player-close').click();
});

test('music import retries only failed files and keeps the rest of the batch intact', async () => {
  await page.setViewportSize({ width: 320, height: 730 });
  await ready('/#music');
  const sent = [];
  const longName = 'Track & ' + 'name'.repeat(28) + '.wav';
  await page.route('**/api/music/import?*', async route => {
    const name = new URL(route.request().url()).searchParams.get('filename');
    sent.push(name);
    if (name === longName && sent.length === 2) {
      return route.fulfill({ status: 503, json: { detail: 'Try again when storage is ready.' } });
    }
    await route.fulfill({ json: { id: 1, duplicate: name === 'Existing.wav' } });
  });
  await page.locator('#top-add-button').click();
  await page.locator('#music-files').setInputFiles([
    silentSong('Added.wav', 1), silentSong(longName, 1),
    { name: 'Empty.wav', mimeType: 'audio/wav', buffer: Buffer.alloc(0) },
    silentSong('Existing.wav', 1),
  ]);
  const submit = page.locator('#catalog-form .primary');
  await submit.click();
  const status = page.locator('#music-import-status');
  await status.filter({ hasText: '2 failed' }).waitFor();
  assert.match(await status.innerText(), /1 added · 1 already in library · 2 failed/);
  assert.equal(await page.locator('#music-import-files li.failed').count(), 2);
  assert.match(await page.locator('#music-import-files').innerText(), /storage is ready/);
  assert.ok(await page.locator('#catalog-form').evaluate(form => form.scrollWidth <= form.clientWidth));
  await page.getByRole('button', { name: 'Remove Empty.wav from import' }).click();
  assert.match(await submit.innerText(), /Retry failed \(1\)/);
  await submit.click();
  await page.locator('#catalog-modal').waitFor({ state: 'hidden' });
  assert.deepEqual(sent, ['Added.wav', longName, 'Existing.wav', longName]);
  assert.match(await page.locator('.toast').last().innerText(), /2 added · 1 already in library/);
});

test('music import stops between chunks and cleans up a late upload without touching a new dialog', async () => {
  await ready('/#music');
  let release;
  const waiting = new Promise(resolve => { release = resolve; });
  const calls = [];
  const token = 'a'.repeat(48);
  await page.route(/\/api\/music\/import[?/]/, async route => {
    const request = route.request();
    calls.push(request.method());
    if (request.method() === 'DELETE') {
      assert.ok(request.url().endsWith(token));
      return route.fulfill({ json: { cancelled: true } });
    }
    await waiting;
    await route.fulfill({ json: { upload: token, offset: 1024 * 1024 } });
  });
  await page.locator('#top-add-button').click();
  await page.locator('#music-files').setInputFiles([silentSong('Part.wav'), silentSong('Leave alone.wav')]);
  const pending = page.waitForRequest('**/api/music/import?*');
  await page.locator('#catalog-form .primary').click();
  await pending;
  const progress = page.getByRole('progressbar', { name: 'Import progress' });
  assert.match(await progress.getAttribute('aria-valuetext'), /1 of 2/);
  await page.getByRole('button', { name: 'Stop import' }).click();
  await page.locator('#top-add-button').click();
  await page.locator('#music-files').setInputFiles([silentSong('New.wav', 1)]);
  const removed = page.waitForResponse('**/api/music/import/' + token);
  release();
  await removed;
  await settled();
  assert.deepEqual(calls, ['POST', 'DELETE']);
  assert.match(await page.locator('#music-import-status').innerText(), /1 selected/);
  assert.match(await page.locator('#music-import-files').innerText(), /New.wav/);
  assert.ok(await page.locator('#catalog-form .primary').isEnabled());
  await page.locator('#catalog-cancel').click();
});

test('saved listening queue survives reload across pages and waits for an explicit resume', async () => {
  const ids = [];
  for (const [file, seconds] of [['Journey A.wav', 7], ['Journey B.wav', 8]]) {
    const response = await page.request.post(origin + '/api/music/import?last=true&filename=' + encodeURIComponent(file), {
      headers: { 'Content-Type': 'application/octet-stream' }, data: silentSong(file, seconds).buffer,
    });
    assert.ok(response.ok());
    ids.push((await response.json()).id);
  }
  await ready('/#music?view=all&pageSize=1&page=2&sort=title&q=Journey');
  assert.equal(await page.locator('.music-row').count(), 1);
  const order = page.waitForResponse('**/api/music/order?*');
  await page.locator(`[data-song="${ids[1]}"] .song-start`).click();
  assert.deepEqual((await (await order).json()).ids, ids);
  await page.waitForFunction(() => playingSession?.started);
  await page.locator('#music-player-toggle').click();
  await page.locator('#music-player-repeat').click();
  await page.locator('#music-player-seek').fill('3');
  await page.waitForFunction(async () => {
    const row = await api('/api/music/resume');
    return row?.index === 1 && row.repeat === 'all' && Math.abs(row.seconds - 3) < .15;
  });
  await page.reload();
  const resume = page.locator('[data-music-resume]');
  await resume.waitFor();
  await settled();
  assert.ok(await page.evaluate(() => player.paused && !musicPlayer.activeId()));
  assert.match(await resume.innerText(), /Journey B/);
  assert.match(await resume.innerText(), /0:03 · Song 2 of 2/);
  await page.setViewportSize({ width: 320, height: 740 });
  assert.ok(await page.locator('#music-resume').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await resume.click();
  await page.waitForFunction(() => playingSession?.started && player.currentTime >= 2.95);
  assert.deepEqual(await page.evaluate(() => {
    const { items, index, repeat } = musicPlayer.snapshot();
    return [items.map(song => song.id), index, repeat];
  }), [ids, 1, 'all']);
  await page.locator('#music-player-expand').click();
  await page.locator('#music-player-previous').click();
  await page.waitForFunction(id => musicPlayer.activeId() === id && playingSession?.started, ids[0]);
  await page.keyboard.press('Escape');
  await page.locator('#music-player-close').click();
  await resume.filter({ hasText: 'Journey A' }).waitFor();
  await page.locator('[data-music-forget]').click();
  await resume.waitFor({ state: 'hidden' });
  assert.equal(await page.evaluate(() => api('/api/music/resume')), null);
});

test('music spotlight opens the full album and adds all pages in track order to playlists and the queue', async () => {
  const ids = [];
  for (const track of [1, 2]) {
    const title = track === 1 ? 'Zulu' : 'Alfa';
    const response = await page.request.post(origin + '/api/music/import?last=true&filename=' + title + '.wav', {
      headers: { 'Content-Type': 'application/octet-stream' }, data: silentSong(title, 8 + track).buffer,
    });
    const { id } = await response.json();
    ids.push(id);
    assert.ok((await page.request.put(origin + '/api/music/tracks/' + id + '/metadata', {
      data: { title, artist: 'Quartet', album_title: '01. Studio album', track },
    })).ok());
  }
  await page.setViewportSize({ width: 320, height: 760 });
  await ready('/#music?view=all&pageSize=1&q=Below+the+Surface');
  await page.locator('[data-song="8"] .song-start').click();
  await page.waitForFunction(() => playingSession?.started);
  await page.locator('#music-player-toggle').click();
  await page.locator('#music-nav [data-music-view=home]').click();
  await page.getByRole('button', { name: 'Open album 01. Studio album' }).click();
  await page.locator('.music-hero h2').filter({ hasText: 'Studio album' }).waitFor();
  assert.equal(await page.locator('.music-row').count(), 1);
  assert.ok(await page.locator('.music-buttons > button').evaluateAll(nodes =>
    nodes.every(node => node.scrollWidth <= node.clientWidth + 1)));
  await page.locator('[data-music-batch=queue]').click();
  await page.waitForFunction(() => playingSession.queue.length === 3);
  assert.deepEqual(await page.evaluate(() => playingSession.queue.map(song => song.id)), [8, ...ids]);
  assert.ok(await page.evaluate(() => player.paused));
  await page.locator('[data-music-batch=save]').click();
  await page.locator('#catalog-modal').waitFor();
  if (await page.locator('#music-create-with-song').isVisible()) await page.locator('#music-create-with-song').click();
  await page.locator('#catalog-form [name=name]').fill('Saved from album');
  await page.locator('#catalog-form .primary').click();
  await page.locator('.music-hero h2').filter({ hasText: 'Saved from album' }).waitFor();
  assert.deepEqual(await page.evaluate(async () => (await api('/api/music/order?view=playlist&playlist=' +
    readRoute().params.get('playlist'))).ids), ids);
});
