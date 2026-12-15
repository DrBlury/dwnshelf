// Make a portable walkthrough from captured screens. No URLs, credentials or live data.
const { readFile, mkdir, writeFile, copyFile } = require('node:fs/promises');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');

// A highlighted control is the real location of the action in the capture script.
const chapters = [
  ['Watch', [
    ['home', 'What’s on tonight?', 'Pick up an unfinished film, browse an evening playlist, or start with the latest arrival.', 'Open details'],
    ['detail', 'Before you press play', 'Read the summary, explore chapters and see related titles. Add a favorite or save this one for later.', 'Play the film'],
    ['player', 'Find the right line', 'The chapter list follows playback. Switch to captions to look up a moment by the words you remember.', 'Open transcript'],
    ['transcript', 'Search the captions', 'Type a phrase and select a line to jump to it. Local SRT and WebVTT subtitles work with the same player.', 'Add a bookmark'],
    ['bookmark', 'Name a moment', 'Put a label on this exact second. Your bookmarks stay with your viewing profile.', 'Save bookmark'],
    ['saved', 'Jump right back', 'Return to the water turning gold in one click. The timestamp is saved alongside the title.', 'Minimize player'],
    ['mini', 'Keep watching', 'Browse the catalog while the film plays. Add the next title to the queue and save the lineup as a collection.', 'See collections'],
  ]],
  ['Organize', [
    ['groups', 'Curate your library', 'Build a shared collection by hand or save a filter as a personal smart shelf that updates as your library grows.', 'Open Blue hour'],
    ['blue', 'One evening by the water', 'Blue hour mixes a sound recording with two films. Play them together in the order you choose.', 'Arrange titles'],
    ['arrange', 'Choose the opener', 'Move the harbor film to the front. Drag a row or use the controls beside it.', 'Move to first'],
    ['moved', 'Choose the cover', 'The first title supplies the artwork. Moving it updates the cover and play order immediately.', 'Done'],
    ['arranged', 'Ready to play', 'The harbor now leads Blue hour. The underlying media files stayed in place.', 'Search the library'],
    ['search', 'Follow a thread', 'A search for “coast” finds titles, tags and saved shelves across the library. Press / to start anywhere in the app.', 'Open the shelf'],
    ['coast', 'A shelf that grows', 'This saved view collects every title tagged Coast. The next matching download joins it automatically.'],
    ['series', 'Follow a series', 'Use embedded tags or a name like “Coast S01E02.mp4” to group your episodes. You can correct the match from any title.', 'Open The Scenic Route'],
    ['scenic', 'Back to the dunes', 'The recommended episode follows your own viewing history. You can also choose a season to see just its episodes.', 'Choose season one'],
    ['season', 'Catch the next train', 'Resume Coastal Rail in Spring from the saved position. Between episodes, Overview suggests what to watch next.'],
    ['albums', 'Rediscover your albums', 'Scan a tagged music folder to find albums by their artwork, title or artist. Open Waterlines to see its tracks.', 'Open Waterlines'],
    ['waterlines', 'Hear them in order', 'Play every track in disc order, shuffle the album, or add it to a collection alongside your films.', 'Play album'],
    ['audio', 'Listen to the collection', 'Open a track in the listening view. Cover art, chapters, playback speed and bookmarks are available here too.'],
    ['history', 'Your favorite moments', 'Find a bookmark by label or title. With sign-in enabled, your history and bookmarks follow you across devices.'],
  ]],
  ['Manage', [
    ['sources', 'Follow a creator', 'Check sources on a schedule or on demand. Decide separately which ones can download new releases automatically.', 'Review new titles'],
    ['inbox', 'Choose what to keep', 'Review the latest releases from your subscriptions. Pick individual titles or select a page and queue them together.', 'View activity'],
    ['activity', 'Follow a download', 'Check active transfers, find a previous download or retry a failed one. Completed titles lead back to the library.'],
    ['report', 'See what needs care', 'Check space and runtime, open the largest files, and find missing covers, summaries or tags.', 'Check files'],
    ['checked', 'Review before cleanup', 'Compare same-size files by content and flag missing or empty files. The check leaves every original in place.'],
  ]],
  ['Personalize', [
    ['customize', 'Make it yours', 'Move the shelves you use most to the top of Overview. Hide sections you don’t use and bring them back at any time.'],
    ['grid', 'Daylight or Midnight', 'Browse large artwork or switch to a compact list. Combine creator, format, duration and playback filters to find a title.'],
    ['appearance', 'Set your defaults', 'Choose a theme or follow the device. The host can also configure a name, message, accent and logo.'],
    ['login', 'Your own sign-in', 'A self-hosted library can use a trusted network or an OpenID Connect provider. This example uses a fictional account setup.'],
  ]],
  ['TV mode', [
    ['tv', 'A view for the sofa', 'Open TV mode in Overview. Move up and down between shelves, and left and right through the titles.', 'Next title'],
    ['tvRail', 'Ready when you are', 'Press Enter to resume. During playback, use left and right to skip ten seconds. Press Esc to return to the shelf.'],
  ]],
  ['Mobile', [
    ['mobile', 'Take it with you', 'Continue watching from your phone on the same server. The bottom bar keeps the library, collections and watch list nearby.'],
    ['mobileGrid', 'Browse with a thumb', 'The phone layout keeps the filters and selection tools within reach, with two covers across on a narrow screen.'],
    ['mobilePlayer', 'Pick up where you left off', 'The picture stays visible while you browse chapters, captions and the queue. Open the live demo to try it yourself.'],
  ]],
];

async function buildShowcase({ root, browser, folder, shots }) {
  const slides = [];
  for (const [section, items] of chapters) {
    for (const [key, title, copy, action] of items) {
      const { width, height, point, path } = shots[key];
      const image = 'data:image/jpeg;base64,' + (await readFile(path)).toString('base64');
      if (action) assert.ok(point, 'Expected a real click target for ' + key);
      slides.push({ key, title, section, copy, action, image, width, height,
        point: action ? [point[0] / width, point[1] / height] : undefined });
    }
  }
  const template = await readFile(join(root, 'scripts/showcase.html'), 'utf8');
  const icon = await readFile(join(root, 'dwnshelf/static/brand/logo-mark.svg'));
  const output = join(folder, 'Dwnshelf-Showcase.html');
  await writeFile(output, template.replaceAll('{{MARK}}', 'data:image/svg+xml;base64,' + icon.toString('base64'))
    .replace('{{SCREENS}}', () => JSON.stringify(slides).replaceAll('<', '\\u003c')));
  // Exercise the file as a recipient would, with the server and network unavailable.
  const context = await browser.newContext({ offline: true, reducedMotion: 'reduce' });
  try {
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => { if (/^https?:/.test(request.url())) errors.push('External request'); });
    await page.goto(pathToFileURL(output).href);
    for (const viewport of [{ width: 1440, height: 900 }, { width: 320, height: 680 }]) {
      await page.setViewportSize(viewport);
      for (const [i, slide] of slides.entries()) {
        await page.locator('#picture').evaluate(image => image.decode());
        assert.equal(await page.locator('h1').innerText(), slide.title);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
          document.querySelector('#picture').naturalWidth > 0), 'Overflow or missing image for ' + slide.key);
        if (!i) {
          await page.locator('#enlarge').click();
          assert.ok(await page.locator('dialog').isVisible());
          await page.keyboard.press('Escape');
        }
        if (slide.action) await page.locator('#target').click();
        else await page.locator('#next').click();
      }
    }
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.locator('h1').innerText(), slides[1].title);
    await page.keyboard.press('ArrowLeft');
    assert.equal(await page.locator('h1').innerText(), slides[0].title);
    assert.deepEqual(errors, []);
  } finally { await context.close(); }
  await mkdir(join(root, 'dist'), { recursive: true });
  await copyFile(output, join(root, 'dist/Dwnshelf-Showcase.html'));
  console.log(`Verified ${slides.length} offline screens in dist/Dwnshelf-Showcase.html`);
}

module.exports = { buildShowcase };
