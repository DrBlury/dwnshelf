// Track identities survive changes in discovery order. Local files stay in
// this browser. The server sees only a random key for each local subtitle.
const trackWrites = new Map();

function defaultCaptionStyle(second = false) {
  return { x: 50, y: second ? 8 : 83, color: '#ffffff', background: true, pinyin: false };
}

function readTrackPreferences(session, data) {
  const saved = data.preferences;
  session.savedTracks = saved;
  session.trackScope = data.scope;
  session.localFiles = [];
  session.captionStyles = [saved?.primary_style || defaultCaptionStyle(), saved?.secondary_style || defaultCaptionStyle(true)];
  session.audioOffsets = saved?.audio_offsets || {};
  session.audioChoice = saved?.audio || '';
  if (data.inspected && session.audioChoice && !data.audio.some(t => String(t.index) === session.audioChoice)) session.audioChoice = '';
}

function restoreTrackPreferences(data) {
  const session = playingSession;
  const saved = data.preferences;
  setAudioTracks(data.audio);
  if (session.audioChoice) byId('audio-select').value = session.audioChoice;
  session.audioOffset = session.audioOffsets[session.audioChoice] || 0;
  if (session.audioChoice || session.audioOffset) applyAudioTrack();
  const tracks = [...player.querySelectorAll('track')];
  const index = key => tracks.findIndex(node => node.dataset.key === key);
  for (const track of tracks) {
    const ms = saved?.offsets[track.dataset.key];
    if (ms) subtitleOffsets.set(track, ms);
  }
  if (saved) {
    const primary = index(saved.primary);
    const second = index(saved.secondary);
    if (primary < 0 && second >= 0) session.captionStyles.reverse();
    if (primary >= 0 || second >= 0) byId('track-select').selectedIndex = primary >= 0 ? primary : second;
    if (primary >= 0 && second >= 0) byId('second-track-select').value = String(second);
    byId('show-subtitles').checked = saved.shown && (primary >= 0 || second >= 0);
    if ((saved.primary && primary < 0) || (saved.secondary && second < 0)) {
      byId('track-status').textContent = 'A saved subtitle is unavailable. Choose another track or add the file on this device.';
    }
  } else {
    devicePlayback.applyTracks(tracks.map(node => ({ language: node.srclang })));
  }
  session.tracksReady = true;
  if (byId('show-subtitles').checked || !byId('pane-captions').hidden) activateTranscript();
  updateCaptionControls();
}

function rememberTracks({ audioOnly = false } = {}) {
  const session = playingSession;
  if (!session?.tracksReady || !session.trackScope) return;
  const id = state.currentVideo.id;
  // A second browser may lack the first one's local subtitles. Changing the
  // audio there should preserve the original selection, timing and styling.
  if (!audioOnly || !session.savedTracks) {
    const offsets = {};
    for (const node of player.querySelectorAll('track')) {
      const value = subtitleOffsets.get(node);
      if (value) offsets[node.dataset.key] = value;
    }
    session.savedTracks = {
      offsets, shown: byId('show-subtitles').checked,
      primary: selectedTrack()?.dataset.key || null, secondary: secondTrack()?.dataset.key || null,
      primary_style: session.captionStyles[0], secondary_style: session.captionStyles[1],
    };
  }
  const body = JSON.stringify({
    ...session.savedTracks,
    scope: session.trackScope,
    audio: session.audioChoice, audio_offsets: session.audioOffsets,
  });
  // Serialize writes per video and coalesce changes made during a request.
  // A fast close and reopen waits for the last snapshot before reading.
  const current = trackWrites.get(id);
  if (current) { current.next = body; return; }
  const task = { next: body };
  trackWrites.set(id, task);
  task.done = (async () => {
    while (task.next) {
      const body = task.next;
      task.next = null;
      try {
        await api(`/api/videos/${id}/track-preferences`, { method: 'PUT', keepalive: true, body });
      } catch {
        if (!task.next) toast('Could not save track settings for this video.', true);
      }
    }
    trackWrites.delete(id);
  })();
}

function localTrackKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return 'local-' + Array.from(bytes, n => n.toString(16).padStart(2, '0')).join('');
}

async function deviceSubtitleFiles(scope, files) {
  if (!scope) return [];
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open('dwnshelf.subtitles', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('files');
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('files', files ? 'readwrite' : 'readonly');
      const store = tx.objectStore('files');
      const request = !files ? store.get(scope) : files.length ? store.put(files, scope) : store.delete(scope);
      tx.oncomplete = () => resolve(files || request.result || []);
      tx.onabort = () => reject(tx.error);
    });
  } finally { db.close(); }
}

function appendDeviceFile(file, signal) {
  const src = URL.createObjectURL(new Blob([file.text], { type: 'text/vtt' }));
  addTrack(file.name + ' · Local', file.language, src, signal, file.key);
}

async function forgetDeviceFiles() {
  const session = playingSession;
  if (!session?.localFiles?.length) return;
  try { await deviceSubtitleFiles(session.trackScope, []); }
  catch { toast('Could not remove the files from browser storage.', true); return; }
  if (session !== playingSession) return;
  session.localFiles = [];
  const primary = selectedTrack();
  const second = secondTrack();
  for (const element of player.querySelectorAll('track[src^="blob:"]')) {
    const index = [...player.querySelectorAll('track')].indexOf(element);
    byId('track-select').remove(index);
    byId('second-track-select').remove(index + 1);
    element.track.mode = 'disabled';
    element.remove();
    URL.revokeObjectURL(element.src);
  }
  const remaining = [...player.querySelectorAll('track')];
  byId('second-track-select').value = remaining.includes(second) ? String(remaining.indexOf(second)) : '';
  if (!remaining.includes(primary)) {
    if (remaining.includes(second)) session.captionStyles.reverse();
    byId('show-subtitles').checked = remaining.includes(second) && byId('show-subtitles').checked;
    byId('track-select').selectedIndex = Math.max(0, remaining.indexOf(second));
    byId('second-track-select').value = '';
  }
  byId('track-status').textContent = remaining.length ? '' : 'Add SRT, WebVTT, ASS or SSA files from this device.';
  trackOptions();
  activateTranscript();
  renderCaptionLayer();
  rememberTracks();
}
