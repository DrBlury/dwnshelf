// Turn the disposable browser walkthrough into a standalone, captioned MP4.
// Every screen and click target comes from a real capture in capture-showcase.cjs.
const { readFile, writeFile, mkdir, copyFile } = require('node:fs/promises');
const { join } = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');

const fps = 24;
const chapters = [
  { title: '', scenes: [['intro', 3]] },
  {
    label: 'Overview', title: 'What’s on\ntonight?',
    copy: 'Pick a new arrival or finish a video you started earlier.',
    scenes: [['home', 4], ['detail', 3]],
  },
  {
    label: 'Playback', title: 'Find the\nright line.',
    copy: 'Jump to a chapter or search the captions for a phrase.',
    scenes: [['player', 4.25], ['transcript', 3]],
  },
  {
    label: 'Bookmarks', title: 'Keep that\nmoment.',
    copy: 'Give a timestamp a name so you can find it again.',
    scenes: [['bookmark', 2.75], ['saved', 2.75]],
  },
  {
    label: 'Mini player', title: 'Keep\nwatching.',
    copy: 'Browse the library and add videos to your queue while you watch.',
    scenes: [['mini', 3.75]],
  },
  {
    label: 'Collections', title: 'Make a\nmovie night.',
    copy: 'Mix video and music in a shared collection. Play them in your own order.',
    scenes: [['groups', 3], ['blue', 2.75], ['arrange', 2], ['moved', 1.5], ['arranged', 2.25]],
  },
  {
    label: 'Smart shelves', title: 'Save a\nsearch.',
    copy: 'Turn filters into a smart shelf. New matches appear automatically.',
    scenes: [['search', 3.25], ['coast', 3]],
  },
  {
    label: 'Series', title: 'The next\nepisode.',
    copy: 'Follow a series by season. Start an episode or pick up where you left off.',
    scenes: [['series', 2], ['scenic', 2], ['season', 2]],
  },
  {
    label: 'Audio', title: 'Put on\na record.',
    copy: 'Browse albums by cover, play tracks in order or shuffle the whole record.',
    scenes: [['albums', 2.75], ['waterlines', 3.25], ['audio', 3.75]],
  },
  {
    label: 'Subscriptions', title: 'Follow your\ncreators.',
    copy: 'Choose which sources to check and download. Track transfers in Activity.',
    scenes: [['sources', 3.5], ['inbox', 3.5], ['activity', 3.25]],
  },
  {
    label: 'Library tools', title: 'Make room.',
    copy: 'Review storage and check for identical copies, empty files and missing titles.',
    scenes: [['report', 3.25], ['checked', 2.5]],
  },
  {
    label: 'TV mode', title: 'On the\nbig screen.',
    copy: 'Use the arrow keys to browse your shelves. Press Enter to play.',
    scenes: [['tv', 3.25], ['tvRail', 2.75]],
  },
  {
    label: 'On your phone', title: 'Switch\nscreens.',
    copy: 'Resume on another device with the same library and sign-in.',
    scenes: [['phones', 4.5]],
  },
  { title: '', scenes: [['outro', 3.5]] },
];

// This function runs in a dedicated blank browser page without access to the app.
async function compositor({ images, chapters, shots, total, fps }) {
  const width = 1920;
  const height = 1080;
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d', { alpha: false, willReadFrequently: true });
  const decode = async (data) => {
    const img = new Image();
    img.src = data;
    await img.decode();
    return img;
  };
  const assets = {};
  await Promise.all(Object.entries(images).map(async ([name, data]) => { assets[name] = await decode(data); }));
  const clamp = (x) => Math.min(1, Math.max(x, 0));
  const ease = (x) => clamp(x) ** 2 * (3 - 2 * clamp(x));
  const fade = (x) => 1 - (1 - clamp(x)) ** 3;
  function paint(color) {
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, width, height);
  }
  function text(str, x, y, size, weight, color = '#f9faff', spacing = 0) {
    ctx.font = `${weight} ${size}px system-ui, sans-serif`;
    ctx.letterSpacing = spacing + 'px';
    ctx.fillStyle = color;
    ctx.fillText(str, x, y);
    return ctx.measureText(str).width;
  }
  function brand(x, y, size) {
    ctx.drawImage(assets.mark, x, y, size, size);
    text('Dwnshelf', x + size * 1.32, y + size * .77, size * .73, 720, '#fff', -size * .025);
  }
  function glow(x, y, radius, color) {
    const g = ctx.createRadialGradient(x, y, 0, x, y, radius);
    g.addColorStop(0, color);
    g.addColorStop(1, 'transparent');
    paint(g);
  }
  function cover(key, time, duration) {
    const end = key === 'outro';
    const img = assets[end ? 'dunes' : 'lake'];
    const scale = (1 + (end ? 1 - time / duration : time / duration) * .056) *
      Math.max(width / img.width, height / img.height);
    const w = img.width * scale, h = img.height * scale;
    ctx.drawImage(img, (width - w) * .78, (height - h) / 2, w, h);
    const g = ctx.createLinearGradient(0, 0, width, 0);
    g.addColorStop(0, '#060a14fa');
    g.addColorStop(.33, '#060a14d9');
    g.addColorStop(.79, '#0c102012');
    g.addColorStop(1, '#0c10202e');
    paint(g);
    const f = fade((time + (end ? 0 : .35)) / .85);
    ctx.save();
    ctx.globalAlpha *= f;
    ctx.translate(0, 26 * (1 - f));
    brand(137, 333, 74);
    text(end ? 'Media, on' : 'Your own', 130, 567, 126, 740, '#fff', -5);
    text(end ? 'your terms.' : 'media library.', 130, 697, 126, 740, '#fff', -5);
    ctx.restore();
    if (end) paint(`rgba(7, 9, 15, ${ease((time - duration + .65) / .65)})`);
  }
  function description(chapter, index, time) {
    const enter = fade(time / .6);
    ctx.save();
    ctx.globalAlpha *= enter;
    ctx.translate(0, (1 - enter) * 28);
    text(chapter.label.toUpperCase(), 62, 341, 21, 690, '#9bb0ff', 2.6);
    let y = 444;
    for (const line of chapter.title.split('\n')) {
      const measured = text(line, 58, y, 65, 740, '#fafbff', -2.35);
      if (measured > 383) throw new Error('Tour headline too wide: ' + line);
      y += 71;
    }
    y += 1;
    let line = '';
    for (const word of chapter.copy.split(' ')) {
      ctx.font = '430 29px system-ui, sans-serif';
      ctx.letterSpacing = '-.3px';
      if (ctx.measureText(line + ' ' + word).width > 351) {
        text(line, 62, y, 29, 430, '#bac4d7', -.3);
        y += 41;
        line = '';
      }
      line = (line + ' ' + word).trim();
    }
    text(line, 62, y, 29, 430, '#bac4d7', -.3);
    ctx.restore();
    text(String(index).padStart(2, '0'), 62, 965, 26, 640, '#eef1ff');
    text(' / ' + String(chapters.length - 2).padStart(2, '0'), 101, 965, 26, 500, '#8a97b0');
  }
  function mouse(x, y, elapsed, length) {
    const remaining = length - elapsed;
    const alpha = clamp((elapsed - .22) / .24) * clamp(remaining / .15);
    const t = ease((elapsed - .22) / (length - .75));
    const press = ease((.52 - remaining) / .22);
    ctx.save();
    ctx.globalAlpha *= alpha;
    ctx.translate(x + (x < 1250 ? 218 : -204) * (1 - t), y + (y < 520 ? 93 : -102) * (1 - t) + Math.sin(t * Math.PI) * 39);
    if (press > 0) {
      ctx.strokeStyle = `rgba(167,193,255,${1 - press})`;
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.arc(0, 0, 9 + press * 42, 0, Math.PI * 2);
      ctx.stroke();
    }
    const size = 1 - Math.sin(Math.PI * press) * .2;
    ctx.scale(size, size);
    ctx.shadowColor = '#0407149c';
    ctx.shadowBlur = 7;
    ctx.shadowOffsetY = 3;
    ctx.fillStyle = '#fff';
    ctx.strokeStyle = '#101425';
    ctx.lineJoin = 'round';
    ctx.lineWidth = 2.5;
    const arrow = new Path2D('M0 0 L2 31 L10 23 L17 36 L23 33 L16 20 L28 19 Z');
    ctx.fill(arrow);
    ctx.stroke(arrow);
    ctx.restore();
  }
  function screen(key, x, y, w, time, length, active) {
    const shot = shots[key];
    const h = w * shot.height / shot.width;
    const radius = shot.width < 500 ? 31 : 19;
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, radius);
    ctx.fillStyle = '#0b0d12';
    ctx.shadowColor = '#000b';
    ctx.shadowBlur = 56;
    ctx.shadowOffsetY = 17;
    ctx.fill();
    ctx.shadowColor = 'transparent';
    ctx.save();
    ctx.clip();
    ctx.drawImage(assets[key], x, y, w, h);
    ctx.restore();
    ctx.strokeStyle = '#ecf1ff33';
    ctx.lineWidth = 1.6;
    ctx.stroke();
    if (shot.point && active) {
      mouse(x + w * shot.point[0] / shot.width, y + h * shot.point[1] / shot.height, time, length);
    }
    ctx.restore();
  }
  window.draw = async ({ frame, index, key, last, time, age, duration, movie }) => {
    const at = frame / fps;
    if (movie) assets.live = await decode(movie);
    paint('#080b13');
    if (key === 'intro' || key === 'outro') {
      cover(key, time, duration);
    } else {
      glow(340 + Math.sin(at / 9) * 170, 190, 1120, '#354b9144');
      glow(1710, 958, 1120, '#2445844f');
      brand(62, 104, 49);
      description(chapters[index], index, age);
      ctx.fillStyle = '#edf2ff24';
      ctx.fillRect(63, 985, 268, 4);
      ctx.fillStyle = '#7895ff';
      ctx.fillRect(63, 985, 268 * at / total, 4);
      if (key === 'phones') {
        ['mobile', 'mobilePlayer', 'mobileGrid'].forEach((phone, i) => {
          const enter = fade((time - i * .12) / .72);
          ctx.save();
          ctx.globalAlpha = enter;
          screen(phone, 487 + i * 460, 92 + (1 - enter) * 100, 414, 0, 0, false);
          ctx.restore();
        });
      } else {
        const f = ease(time / .3);
        const first = last === 'intro';
        const y = 99 + (first ? (1 - fade(time / .68)) * 48 : 0);
        if (!first && f < 1) screen(last, 457, y, 1410, 0, 0, false);
        ctx.save();
        ctx.globalAlpha = f;
        const live = key === 'player' && assets.live && time < 3.5;
        if (live) shots.live = shots.player;
        screen(live ? 'live' : key, 457, y, 1410, time, duration, true);
        ctx.restore();
      }
      if (at < 3.4) {
        ctx.save();
        ctx.globalAlpha = 1 - ease(time / .4);
        cover('intro', 3, 3);
        ctx.restore();
      }
    }
    return canvas.toDataURL('image/jpeg', .945).split(',')[1];
  };
}


async function dataURL(path, type = 'jpeg') {
  return 'data:image/' + type + ';base64,' + (await readFile(path)).toString('base64');
}

async function renderTour({ root, browser, origin, folder, shots }) {
  const page = await browser.newPage();
  const total = chapters.flatMap((c) => c.scenes).reduce((sum, [, seconds]) => sum + seconds, 0);
  const mark = (await readFile(join(root, 'dwnshelf/static/brand/logo-mark.svg'), 'utf8'))
    .replace('<svg ', '<svg width="192" height="192" ');
  const images = {
    lake: await dataURL(join(root, 'docs/demo-assets/vela.webp'), 'webp'),
    dunes: await dataURL(join(root, 'docs/demo-assets/dunes.webp'), 'webp'),
    mark: 'data:image/svg+xml;base64,' + Buffer.from(mark).toString('base64'),
  };
  for (const [key, { path }] of Object.entries(shots)) images[key] = await dataURL(path);
  await page.evaluate(compositor, { images, chapters, shots, total, fps });
  const sequence = [];
  let last = 'intro';
  for (const [index, chapter] of chapters.entries()) {
    let age = 0;
    for (const [key, duration] of chapter.scenes) {
      const scene = { index, key, last, duration, time: 0, age, frame: 0 };
      // Check slide text and assets before we start encoding.
      await page.evaluate((params) => window.draw(params), { ...scene, frame: 240 });
      sequence.push(scene);
      age += duration;
      last = key;
    }
  }

  const output = join(folder, 'Dwnshelf-Tour.mp4');
  const chapterFile = join(folder, 'tour-metadata.txt');
  let ms = 0;
  const markers = chapters.map(({ label, scenes }, i) => {
    const start = ms;
    ms += scenes.reduce((sum, [, seconds]) => sum + seconds * 1000, 0);
    const title = label || (i ? 'Dwnshelf' : 'Your own media library');
    return ['[CHAPTER]', 'TIMEBASE=1/1000', 'START=' + start, 'END=' + ms, 'title=' + title].join('\n');
  });
  await writeFile(chapterFile, ';FFMETADATA1\n' + markers.join('\n') + '\n');
  const ffmpeg = spawn('ffmpeg', [
    '-v', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', 'pipe:0',
    '-i', origin + '/api/videos/1/stream', '-i', origin + '/api/videos/2/stream',
    '-i', origin + '/api/videos/3/stream',
    '-f', 'ffmetadata', '-i', chapterFile, '-map_chapters', '4',
    '-lavfi', `[1:a][2:a]acrossfade=d=3[first];[first][3:a]acrossfade=d=6,volume=1.5,afade=in:d=1,afade=out:st=${total - 3}:d=3[score]`,
    '-map', '0:v', '-map', '[score]', '-c:v', 'libx264', '-threads', '4',
    '-pix_fmt', 'yuv420p', '-preset', 'fast', '-crf', '16', '-c:a', 'aac', '-b:a', '160k',
    '-metadata', 'title=Dwnshelf · Your own media library',
    '-t', String(total), '-movflags', '+faststart', output,
  ], { stdio: ['pipe', 'ignore', 'inherit'] });
  const done = once(ffmpeg, 'close');
  let error;
  ffmpeg.stdin.on('error', (reason) => { error = reason; });
  try {
    let frame = 0;
    let lastMovie = null;
    for (const scene of sequence) {
      console.log(`Rendering ${scene.key} at ${frame / fps}s of ${total}s`);
      for (let i = 0; i < scene.duration * fps; i++) {
        const time = i / fps;
        const params = { ...scene, time, age: scene.age + time, frame: frame++ };
        if (scene.key === 'player' && time < 3.5) {
          const frames = shots.player.frames;
          const path = (frames.findLast((f) => f.time <= time) || frames[0]).path;
          if (path !== lastMovie) params.movie = await dataURL(path);
          lastMovie = path;
        }
        const jpeg = await page.evaluate((input) => window.draw(input), params);
        if (error) throw error;
        if (!ffmpeg.stdin.write(Buffer.from(jpeg, 'base64'))) await once(ffmpeg.stdin, 'drain');
      }
    }
    ffmpeg.stdin.end();
    const [exit] = await done;
    if (exit !== 0) throw new Error(`Encoder failed with exit code ${exit}`);
    await mkdir(join(root, 'dist'), { recursive: true });
    await copyFile(output, join(root, 'dist', 'Dwnshelf-Tour.mp4'));
  } finally {
    if (ffmpeg.exitCode === null && !ffmpeg.signalCode) ffmpeg.kill();
    await page.close();
  }
}

module.exports = { renderTour };
