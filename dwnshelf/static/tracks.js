// Only live cues and temporary URLs belong to the current play session.
const cueTiming = new WeakMap();
const subtitleOffsets = new WeakMap();

function trackName(track, index, audio = false) {
  let language = track.language;
  if (language === 'und') language = audio ? 'Audio' : 'Subtitles';
  else {
    try { language = new Intl.DisplayNames(undefined, { type: 'language' }).of(language) || language; }
    catch { /* Keep non-standard language codes. */ }
  }
  const format = track.format === 'MOV_TEXT' ? 'MP4' : track.format === 'SUBRIP' ? 'SRT' : track.format;
  return [language, track.kind, track.channels && `${track.channels} ch`, format,
    track.index != null ? (audio ? `#${index + 1}` : `Embedded ${index + 1}`) : 'Sidecar',
  ].filter(Boolean).join(' · ');
}

function resetTracks() {
  stopAudioTrack();
  resetCaptionLayer();
  for (const element of player.querySelectorAll('track')) {
    element.track.mode = 'disabled';
    element.remove();
    if (element.src.startsWith('blob:')) URL.revokeObjectURL(element.src);
  }
  for (const id of ['audio-select', 'track-select', 'transcript']) byId(id).replaceChildren();
  byId('second-track-select').replaceChildren(new Option('Off', ''));
  byId('show-subtitles').checked = false;
  byId('show-subtitles').disabled = true;
  byId('find-cue').value = byId('subtitle-files').value = '';
  byId('track-sync').open = false;
  byId('add-subtitles').disabled = true;
  byId('forget-subtitles').hidden = true;
  byId('track-status').textContent = 'Checking for tracks…';
  byId('track-status').hidden = false;
  for (const id of ['audio-options', 'track-select', 'track-sync', 'second-track-row', 'track-transcript']) byId(id).hidden = true;
}

function trackOptions() {
  const count = byId('track-select').length;
  updateSecondTrack();
  byId('show-subtitles').disabled = !count;
  byId('track-select').hidden = byId('track-transcript').hidden = !count;
  byId('second-track-row').hidden = count < 2;
  byId('add-subtitles').disabled = false;
  byId('forget-subtitles').hidden = !playingSession?.localFiles?.length;
  byId('caption-style').hidden = !count;
  byId('track-status').hidden = !byId('track-status').textContent;
  updateTimingControls();
}

function addTrack(label, language, src, signal, key) {
  const element = document.createElement('track');
  element.dataset.key = key;
  element.kind = 'subtitles';
  element.label = label;
  element.srclang = language;
  element.src = src;
  const index = String(byId('track-select').length);
  for (const id of ['track-select', 'second-track-select']) byId(id).add(new Option(label, index));
  element.addEventListener('load', () => {
    if (signal.aborted) return;
    applyCueTiming(element);
    if (element === selectedTrack()) renderTranscript();
    renderCaptionLayer();
  });
  element.addEventListener('error', () => {
    if (signal.aborted) return;
    if (element === selectedTrack()) renderTranscript();
    if (element === secondTrack()) toast('Could not read the second subtitle track.', true);
  });
  preserveTrackSelection();
  player.appendChild(element);
  element.track.addEventListener('cuechange', renderCaptionLayer, { signal });
}

// Chrome can enable every newly inserted track. WebKit can also replace a
// selection later when its own in-band tracks arrive. Keep our selection
// through that batch, then honor changes from the native controls again.
function preserveTrackSelection() {
  const session = playingSession;
  if (!session || session.addingTracks) return;
  session.addingTracks = true;
  requestAnimationFrame(() => {
    if (session !== playingSession) return;
    session.addingTracks = false;
    if (byId('show-subtitles').checked || !byId('pane-captions').hidden) activateTranscript();
    else if (session.savedTracks && !session.savedTracks.shown) {
      for (const track of player.textTracks) {
        if (['captions', 'subtitles', 'forced'].includes(track.kind) && track.mode === 'showing') track.mode = 'disabled';
      }
    }
  });
}

async function loadTracks(id, signal) {
  resetTracks();
  const session = playingSession;
  const saved = trackWrites.get(id);
  if (saved) await saved.done;
  if (signal.aborted) return;
  let data;
  try {
    data = await api(`/api/videos/${id}/tracks?include_audio=true`, { signal });
  } catch {
    data = { subtitles: [], audio: [], inspected: false };
  }
  if (signal.aborted) return;
  readTrackPreferences(session, data);
  const messages = [];
  try { session.localFiles = await deviceSubtitleFiles(data.scope); }
  catch { messages.push('Local subtitle storage is unavailable.'); }
  if (signal.aborted) return;
  const tracks = data.subtitles.filter((track) => track.supported !== false);
  if (!data.inspected) messages.push('Could not inspect embedded tracks.');
  if (tracks.length < data.subtitles.length) messages.push('Only text subtitles can be displayed.');
  if (!tracks.length && !session.localFiles.length) messages.push('Add SRT, WebVTT, ASS or SSA files from this device.');
  byId('track-status').textContent = messages.join(' ');
  let embedded = 0;
  for (const track of tracks) {
    const index = track.index == null ? 0 : embedded++;
    addTrack(trackName(track, index), track.language, `/api/videos/${id}/tracks/${track.key}`, signal, track.key);
  }
  for (const file of session.localFiles) appendDeviceFile(file, signal);
  restoreTrackPreferences(data);
  trackOptions();
}

// Local file picker content stays in the browser, including when login is enabled.
async function localCaptions(file) {
  if (!/\.(vtt|srt|ass|ssa)$/i.test(file.name) || !file.size || file.size > 4 * 1024 * 1024) {
    throw new Error('Choose a non-empty SRT, WebVTT, ASS or SSA file up to 4 MiB.');
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  const encoding = bytes[0] === 255 && bytes[1] === 254 ? 'utf-16le'
    : bytes[0] === 254 && bytes[1] === 255 ? 'utf-16be' : 'utf-8';
  const text = new TextDecoder(encoding, { fatal: true }).decode(bytes).replace(/\r\n?/g, '\n');
  if (/\.vtt$/i.test(file.name)) {
    if (!/^WEBVTT(?:[ \t\n]|$)/.test(text) || !text.includes('-->')) throw new Error('Invalid WebVTT.');
    return text;
  }
  const lines = [];
  if (/\.(ass|ssa)$/i.test(file.name)) {
    for (const line of text.split('\n')) {
      if (!line.startsWith('Dialogue:')) continue;
      const columns = line.split(',');
      const caption = columns.slice(9).join(',');
      if (/\{[^{}]*\\p[1-9]/.test(caption)) continue;
      const times = columns.slice(1, 3).map((field) => field.trim().match(/^(\d{1,3}:[0-5]\d:[0-5]\d)\.(\d{2})$/));
      const dialogue = caption.replace(/\{[^{}]*\}/g, '').replace(/\\[Nn]/g, '\n').replace(/\\h/g, ' ').trim();
      if (!dialogue || !times[0] || !times[1]) continue;
      const timing = times.map((match) => match[1].padStart(8, '0') + '.' + match[2] + '0');
      lines.push(timing.join(' --> ') + '\n' + escapeHtml(dialogue));
    }
    if (!lines.length) throw new Error('No readable dialogue.');
    return 'WEBVTT\n\n' + lines.join('\n\n') + '\n';
  }
  for (const block of text.trim().split(/\n[ \t]*\n/)) {
    const parts = block.split('\n');
    if (/^\s*\d+\s*$/.test(parts[0])) parts.shift();
    const times = parts.shift()?.trim().match(/^(\d{1,3}:[0-5]\d:[0-5]\d)[,.](\d{3})\s*-->\s*(\d{1,3}:[0-5]\d:[0-5]\d)[,.](\d{3})(?:\s+.*)?$/);
    if (!times || !parts.length) continue;
    const caption = escapeHtml(parts.join('\n').replace(/<\/?(?:i|b|u)>/gi, ''));
    lines.push(`${times[1].padStart(8, '0')}.${times[2]} --> ${times[3].padStart(8, '0')}.${times[4]}\n${caption}`);
  }
  if (!lines.length) throw new Error('No readable SRT cues.');
  return 'WEBVTT\n\n' + lines.join('\n\n') + '\n';
}

async function openSubtitles() {
  const files = Array.from(byId('subtitle-files').files);
  byId('subtitle-files').value = '';
  if (!files.length || !watchRequest) return;
  const { signal } = watchRequest;
  const additions = [];
  for (const file of files) {
    if (player.querySelectorAll('track[src^="blob:"]').length + additions.length >= 16) {
      toast('You can add up to 16 local subtitle files per title.', true);
      break;
    }
    try {
      const text = await localCaptions(file);
      if (signal.aborted) return;
      const language = file.name.match(/\.((?!(?:sdh|cc)\.)[a-z]{2,3}(?:[-_][a-z0-9]{2,8})*)(?:\.(?:forced|sdh|cc))?\.[a-z]{3}$/i)?.[1]?.replaceAll('_', '-') || 'und';
      additions.push({ name: file.name, language, text, key: localTrackKey() });
    } catch (error) {
      if (signal.aborted) return;
      toast(file.name + ' · ' + error.message, true);
    }
  }
  if (signal.aborted || !additions.length) return;
  const first = byId('track-select').length;
  playingSession.localFiles.push(...additions);
  try {
    await deviceSubtitleFiles(playingSession.trackScope, playingSession.localFiles);
  } catch {
    if (!signal.aborted) toast('Could not save local subtitles. These files will last for this session.', true);
  }
  if (signal.aborted) return;
  for (const file of additions) appendDeviceFile(file, signal);
  byId('track-status').textContent = '';
  byId('track-select').selectedIndex = first;
  byId('show-subtitles').checked = true;
  activateTranscript();
  trackOptions();
  rememberTracks();
}

function selectedTrack() {
  return player.querySelectorAll('track')[byId('track-select').selectedIndex];
}

function secondTrack() {
  const value = byId('second-track-select').value;
  return value === '' ? null : player.querySelectorAll('track')[Number(value)];
}

function applyCueTiming(element) {
  if (!element || element.readyState !== 2) return;
  const offset = (subtitleOffsets.get(element) || 0) / 1000;
  const second = secondTrack();
  const line = element === second ? 1 : second && element === selectedTrack() ? -2 : null;
  let changed = false;
  // Cue lists are live and can reorder while editing. Always start from the
  // original timestamps, even after shifting a cue across the beginning.
  for (const cue of Array.from(element.track.cues || [])) {
    let base = cueTiming.get(cue);
    if (!base) {
      if (!offset && line === null) continue;
      base = { start: cue.startTime, end: cue.endTime, line: cue.line, snap: cue.snapToLines };
      cueTiming.set(cue, base);
    }
    const start = Math.max(0, base.start + offset);
    const end = Math.max(0, base.end + offset);
    const snap = line !== null || base.snap;
    const targetLine = line ?? base.line;
    if (cue.startTime !== start || cue.endTime !== end) {
      cue.startTime = start;
      cue.endTime = end;
      changed = true;
    }
    if (cue.snapToLines !== snap || cue.line !== targetLine) {
      cue.snapToLines = snap;
      cue.line = targetLine;
      changed = true;
    }
  }
  // Chromium can retain the old layout for active cues until the next seek.
  if (changed && element.track.mode === 'showing' && element.track.activeCues?.length) {
    element.track.mode = 'hidden';
    element.track.mode = 'showing';
  }
}

function updateSecondTrack() {
  const select = byId('second-track-select');
  if (select.value === byId('track-select').value) select.value = '';
  for (const option of select.options) option.disabled = option.value !== '' && option.value === byId('track-select').value;
}

function activateTranscript() {
  const selected = selectedTrack();
  if (!selected) return;
  updateSecondTrack();
  syncCaptionModes();
  for (const node of player.querySelectorAll('track')) applyCueTiming(node);
  updateTimingControls();
  updateCaptionControls();
  renderCaptionLayer();
  cueLimit = 200;
  renderTranscript();
}

function syncCaptionModes() {
  const selected = selectedTrack();
  if (!selected) return;
  const second = secondTrack();
  const enabled = byId('show-subtitles').checked;
  const custom = customCaptions();
  // Do not also render a browser's built-in in-band subtitle stream.
  for (const track of player.textTracks) {
    if (['captions', 'subtitles', 'forced'].includes(track.kind) && track.mode === 'showing' &&
        track !== selected.track && track !== second?.track) track.mode = 'disabled';
  }
  for (const node of player.querySelectorAll('track')) {
    const visible = enabled && (node === selected || node === second);
    const mode = visible ? (custom ? 'hidden' : 'showing') : node === selected ? 'hidden' : 'disabled';
    if (node.track.mode !== mode) node.track.mode = mode;
  }
}

function nativeCaptionChange() {
  if (!playingSession?.tracksReady || playingSession.addingTracks) return;
  const tracks = [...player.querySelectorAll('track')];
  if (!tracks.length) return;
  const showing = tracks.filter((element) => element.track.mode === 'showing');
  if (!showing.length && customCaptions()) return;
  const toggle = byId('show-subtitles');
  const toggled = toggle.checked !== Boolean(showing.length);
  toggle.checked = Boolean(showing.length);
  if (!showing.length || (showing.includes(selectedTrack()) && showing.includes(secondTrack()))) {
    if (toggled) rememberTracks();
    return;
  }
  if (customCaptions()) {
    byId('track-select').selectedIndex = tracks.indexOf(showing[0]);
    activateTranscript();
    rememberTracks();
    return;
  }
  const current = showing.includes(selectedTrack()) ? selectedTrack() : showing[0];
  const second = showing.find((node) => node !== current);
  if (current === selectedTrack() && !secondTrack() && !second) {
    if (toggled) rememberTracks();
    return;
  }
  byId('track-select').selectedIndex = tracks.indexOf(current);
  byId('second-track-select').value = second ? String(tracks.indexOf(second)) : '';
  updateSecondTrack();
  for (const track of tracks) applyCueTiming(track);
  updateTimingControls();
  updateCaptionControls();
  renderTranscript();
  rememberTracks();
}

function updateTimingControls() {
  const values = {
    audio: byId('audio-options').hidden ? null : playingSession?.audioOffset || 0,
    subtitle: selectedTrack() ? subtitleOffsets.get(selectedTrack()) || 0 : null,
    second: secondTrack() ? subtitleOffsets.get(secondTrack()) || 0 : null,
  };
  byId('track-sync').hidden = Object.values(values).every((value) => value === null);
  const adjusted = Object.values(values).some(Boolean);
  byId('sync-state').textContent = adjusted ? 'Adjusted' : '';
  byId('sync-reset').disabled = !adjusted;
  for (const [key, value] of Object.entries(values)) {
    const field = byId(key + '-offset');
    field.closest('.sync-row').hidden = value === null;
    field.value = value ?? 0;
  }
}

function adjustTiming(key, ms) {
  if (!playingSession) return;
  const value = Number.isFinite(ms) ? Math.min(60000, Math.max(-60000, Math.round(ms))) : 0;
  if (key === 'audio') {
    playingSession.audioChoice = byId('audio-select').value;
    playingSession.audioOffset = value;
    playingSession.audioOffsets[playingSession.audioChoice] = value;
    applyAudioTrack();
  } else {
    const element = key === 'subtitle' ? selectedTrack() : secondTrack();
    if (!element) return;
    subtitleOffsets.set(element, value);
    applyCueTiming(element);
    if (key === 'subtitle') renderTranscript();
  }
  updateTimingControls();
  renderCaptionLayer();
  rememberTracks({ audioOnly: key === 'audio' });
}

function setupTracks() {
  byId('watch-tracks').addEventListener('click', () => {
    setPanelOpen(true);
    watchPane('captions');
    const tab = document.querySelector('[data-panel="captions"]');
    tab.focus({ preventScroll: true });
    if (window.matchMedia('(max-width: 1000px)').matches) tab.scrollIntoView({ block: 'start' });
  });
  byId('add-subtitles').addEventListener('click', () => byId('subtitle-files').click());
  byId('subtitle-files').addEventListener('change', openSubtitles);
  byId('forget-subtitles').addEventListener('click', forgetDeviceFiles);
  player.textTracks.addEventListener('addtrack', preserveTrackSelection);
  player.textTracks.addEventListener('change', nativeCaptionChange);
  for (const id of ['track-select', 'second-track-select']) {
    byId(id).addEventListener('change', () => {
      if (byId(id).value !== '') byId('show-subtitles').checked = true;
      devicePlayback.saveTracks();
    });
  }
  byId('show-subtitles').addEventListener('change', devicePlayback.saveTracks);
  for (const [key, label] of [['audio', 'Audio'], ['subtitle', 'Subtitles'], ['second', 'Second subtitle']]) {
    const row = document.createElement('div');
    row.className = 'sync-row';
    row.innerHTML = `<label for="${key}-offset">${label}</label>
      <button type="button" class="icon-button" aria-label="${label} 100 ms earlier">−</button>
      <input id="${key}-offset" aria-label="${label} offset in milliseconds" type="number" step="1" min="-60000" max="60000">
      <button type="button" class="icon-button" aria-label="${label} 100 ms later">+</button>`;
    byId('sync-controls').append(row);
    const input = row.querySelector('input');
    input.addEventListener('change', () => adjustTiming(key, input.valueAsNumber));
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') { event.preventDefault(); input.blur(); }
    });
    row.querySelectorAll('button').forEach((button, index) => {
      button.addEventListener('click', () => adjustTiming(key, input.valueAsNumber + (index ? 100 : -100)));
    });
  }
  byId('sync-reset').addEventListener('click', () => {
    for (const element of player.querySelectorAll('track')) {
      subtitleOffsets.delete(element);
      applyCueTiming(element);
    }
    playingSession.audioOffsets = {};
    playingSession.savedTracks = null;
    adjustTiming('audio', 0);
    renderTranscript();
  });
  setupTrackAudio();
  setupCaptionLayer();
}
