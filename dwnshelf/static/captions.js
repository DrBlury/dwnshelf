// Native cues remain the clock and the source of the searchable transcript.
// Use an HTML layer for free placement and ruby on browsers with limited ::cue styling.
let captionSlot = 0;
let draggingCaption = null;
let loadingPinyin = false;

function loadPinyin() {
  if (window.pinyinPro || loadingPinyin) return;
  loadingPinyin = true;
  const script = document.createElement('script');
  script.src = '/static/vendor/pinyin-pro-3.29.5.min.js';
  script.onload = () => {
    loadingPinyin = false;
    renderCaptionLayer();
    if (playingSession) renderTranscript();
  };
  script.onerror = () => {
    loadingPinyin = false;
    toast('Could not load the local pinyin dictionary.', true);
  };
  document.head.append(script);
}

function captionMarkup(text, pinyin) {
  if (!pinyin || !window.pinyinPro || !/\p{Script=Han}/u.test(text)) return escapeHtml(text);
  // Convert phrases together for context-sensitive readings. Non-Han text,
  // punctuation and line breaks stay intact. Never insert raw cue markup.
  return window.pinyinPro.pinyin(text, { type: 'all', nonZh: 'consecutive' }).map(part =>
    part.isZh ? `<ruby>${escapeHtml(part.origin)}<rt>${escapeHtml(part.pinyin)}</rt></ruby>`
      : escapeHtml(part.origin)).join('');
}

function resetCaptionLayer() {
  captionSlot = 0;
  draggingCaption = null;
  byId('caption-style').open = false;
  byId('caption-style').hidden = byId('caption-layer').hidden = byId('caption-fullscreen').hidden = true;
  for (const line of byId('caption-layer').children) {
    line.replaceChildren();
    delete line.dataset.content;
  }
  player.controlsList?.remove('nofullscreen');
}

function editingCaptions() {
  return byId('caption-style').open && !byId('pane-captions').hidden && !byId('watch-side').hidden &&
    !isMiniPlayer() && !document.fullscreenElement;
}

function customCaptions() {
  const styles = playingSession?.captionStyles;
  if (!styles || document.fullscreenElement === player || document.pictureInPictureElement === player ||
      player.webkitDisplayingFullscreen) return false;
  return editingCaptions() || styles.some((style, index) => {
    if (index && !secondTrack()) return false;
    const defaults = defaultCaptionStyle(index === 1);
    return Object.keys(defaults).some(key => style[key] !== defaults[key]);
  });
}

function updateCaptionControls() {
  if (!playingSession?.captionStyles) return;
  if (!secondTrack()) captionSlot = 0;
  const style = playingSession.captionStyles[captionSlot];
  byId('caption-target').hidden = !secondTrack();
  [...byId('caption-target').children].forEach((button, index) =>
    button.setAttribute('aria-pressed', String(index === captionSlot)));
  for (const prop of ['x', 'y']) {
    const input = byId('caption-' + prop);
    input.value = style[prop];
    input.nextElementSibling.value = style[prop] + '%';
  }
  byId('caption-color').value = style.color;
  byId('caption-background').checked = style.background;
  byId('caption-pinyin').checked = style.pinyin;
  for (const button of document.querySelectorAll('.caption-colors [data-color]')) {
    button.setAttribute('aria-pressed', String(button.dataset.color === style.color));
  }
  if (playingSession.captionStyles.some(style => style.pinyin)) loadPinyin();
}

function renderCaptionLayer() {
  const layer = byId('caption-layer');
  const enabled = playingSession?.tracksReady && byId('show-subtitles').checked && selectedTrack() && customCaptions();
  layer.hidden = !enabled;
  const frameFullscreen = enabled && document.fullscreenEnabled && playerFrame.requestFullscreen;
  byId('caption-fullscreen').hidden = !frameFullscreen;
  if (frameFullscreen) player.controlsList?.add('nofullscreen');
  else player.controlsList?.remove('nofullscreen');
  if (!enabled) return;
  const editing = editingCaptions();
  layer.classList.toggle('editing', editing);
  [selectedTrack(), secondTrack()].forEach((node, slot) => {
    const line = layer.children[slot];
    const style = playingSession.captionStyles[slot];
    const cues = Array.from(node?.track.activeCues || []);
    let text = cues.map(cue => cue.getCueAsHTML?.().textContent ?? cue.text).join('\n');
    if (!text && editing && node && player.paused && slot === captionSlot) {
      text = style.pinyin ? '你好，世界' : slot ? 'Second subtitle' : 'Primary subtitle';
    }
    line.hidden = !text;
    if (!text) return;
    line.style.setProperty('--caption-x', style.x + '%');
    line.style.setProperty('--caption-y', style.y + '%');
    line.style.color = style.color;
    line.classList.toggle('no-background', !style.background);
    line.classList.toggle('active-slot', slot === captionSlot);
    const reading = style.pinyin && Boolean(window.pinyinPro);
    const content = String(reading) + text;
    if (line.dataset.content !== content) {
      line.innerHTML = captionMarkup(text, reading);
      line.dataset.content = content;
    }
  });
}

function refreshCaptionMode() {
  if (!playingSession?.tracksReady || !selectedTrack()) return;
  syncCaptionModes();
  renderCaptionLayer();
}

function updateStyle(changes, save = true) {
  if (!playingSession?.tracksReady) return;
  Object.assign(playingSession.captionStyles[captionSlot], changes);
  updateCaptionControls();
  refreshCaptionMode();
  if (Object.hasOwn(changes, 'pinyin')) renderTranscript();
  if (save) rememberTracks();
}

function togglePlayerFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else if (customCaptions() && playerFrame.requestFullscreen) playerFrame.requestFullscreen().catch(() => {});
  else if (player.requestFullscreen) player.requestFullscreen().catch(() => {});
  else player.webkitEnterFullscreen?.();
}

function setupCaptionLayer() {
  const layer = byId('caption-layer');
  byId('caption-style').addEventListener('toggle', refreshCaptionMode);
  byId('caption-fullscreen').addEventListener('click', togglePlayerFullscreen);
  byId('exit-caption-fullscreen').addEventListener('click', togglePlayerFullscreen);
  document.addEventListener('fullscreenchange', refreshCaptionMode);
  for (const type of ['enterpictureinpicture', 'leavepictureinpicture', 'webkitbeginfullscreen', 'webkitendfullscreen']) {
    player.addEventListener(type, refreshCaptionMode);
  }
  for (const type of ['seeked', 'pause', 'playing']) player.addEventListener(type, renderCaptionLayer);
  [...byId('caption-target').children].forEach((button, slot) => {
    button.addEventListener('click', () => {
      captionSlot = slot;
      updateCaptionControls();
      renderCaptionLayer();
    });
  });
  for (const prop of ['x', 'y', 'color']) {
    const input = byId('caption-' + prop);
    input.addEventListener('input', () => updateStyle({ [prop]: prop === 'color' ? input.value : input.valueAsNumber }, false));
    input.addEventListener('change', rememberTracks);
  }
  for (const prop of ['background', 'pinyin']) {
    const input = byId('caption-' + prop);
    input.addEventListener('change', () => updateStyle({ [prop]: input.checked }));
  }
  for (const button of document.querySelectorAll('.caption-colors [data-color]')) {
    button.style.setProperty('--swatch', button.dataset.color);
    button.addEventListener('click', () => updateStyle({ color: button.dataset.color }));
  }
  byId('caption-reset').addEventListener('click', () => updateStyle(defaultCaptionStyle(captionSlot === 1)));
  for (const [slot, line] of [...layer.children].entries()) {
    line.addEventListener('pointerdown', event => {
      if (!editingCaptions() || event.button || draggingCaption) return;
      event.preventDefault();
      captionSlot = slot;
      const style = playingSession.captionStyles[slot];
      draggingCaption = { id: event.pointerId, x: event.clientX, y: event.clientY, startX: style.x, startY: style.y };
      line.setPointerCapture(event.pointerId);
      updateCaptionControls();
      renderCaptionLayer();
    });
    line.addEventListener('pointermove', event => {
      const drag = draggingCaption;
      if (drag?.id !== event.pointerId) return;
      const move = (start, delta, space) => space <= 0 ? start : Math.max(0, Math.min(100, Math.round(start + delta * 100 / space)));
      updateStyle({
        x: move(drag.startX, event.clientX - drag.x, layer.clientWidth - line.offsetWidth),
        y: move(drag.startY, event.clientY - drag.y, layer.clientHeight - line.offsetHeight),
      }, false);
    });
    line.addEventListener('lostpointercapture', event => {
      if (draggingCaption?.id !== event.pointerId) return;
      draggingCaption = null;
      rememberTracks();
    });
  }
}
