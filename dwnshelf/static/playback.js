// File details and on-demand playback alternatives. A copy never replaces the source.
let mediaPanel = null;

function clearAudioArt() {
  byId('audio-art').querySelectorAll('img').forEach((image) => {
    image.removeAttribute('src');
    image.hidden = false;
  });
  byId('audio-art').hidden = true;
  playerFrame.classList.remove('listening', 'is-playing');
}

function showAudioArt(codec) {
  const video = state.currentVideo;
  if (!playingSession || !video || player.videoWidth) return;
  const art = byId('audio-art');
  player.removeAttribute('poster');
  byId('audio-title').textContent = video.title;
  byId('audio-artist').textContent = video.creator_name || '';
  byId('audio-codec').textContent = `Audio · ${playingSession.copy ? 'AAC' : codec.toUpperCase()}`;
  art.querySelectorAll('img').forEach((image) => {
    image.onerror = () => { image.hidden = true; };
    image.src = localThumbnailUrl(video);
  });
  byId('watch-cover').disabled = true;
  byId('watch-pip').hidden = true;
  playerFrame.classList.add('listening');
  art.hidden = false;
}

function hideMediaInfo() {
  mediaPanel?.controller.abort();
  clearTimeout(mediaPanel?.timer);
  mediaPanel = null;
  byId('media-panel').hidden = true;
  byId('media-info').setAttribute('aria-expanded', 'false');
}

function mediaTracks(data) {
  const track = data.tracks || {};
  if (!track.video && track.audio) showAudioArt(track.audio);
  const labels = [
    data.extension?.toUpperCase(), formatBytes(data.bytes),
    track.video?.toUpperCase(), track.width && track.height && `${track.width} × ${track.height}`,
    track.audio && [track.audio.toUpperCase(), track.channels && `${track.channels} ch`].filter(Boolean).join(' · '),
  ].filter(Boolean);
  byId('media-tracks').innerHTML = labels.map((text) => `<span>${escapeHtml(text)}</span>`).join('');
}

function copyStatus(panel, data) {
  if (mediaPanel !== panel) return;
  clearTimeout(panel.timer);
  const working = data.status === 'preparing';
  const ready = data.status === 'ready';
  const copy = Boolean(playingSession.copy);
  byId('media-label').textContent = 'Original file';
  byId('prepare-copy').hidden = !(data.status === 'idle' || data.status === 'failed');
  byId('prepare-copy').textContent = data.status === 'failed' ? 'Try again' : 'Prepare MP4';
  byId('switch-copy').hidden = !ready && !copy;
  byId('switch-copy').textContent = copy ? 'Play original' : 'Play MP4';
  byId('stop-copy').hidden = byId('media-progress').hidden = !working;
  byId('media-progress').value = data.progress || 0;
  let message = data.message;
  if (working) {
    message = `Preparing MP4 · ${Math.floor(data.progress * 100)}%. You can close the player and follow progress in Activity.`;
    panel.timer = setTimeout(() => refreshCopy(panel), 1200);
  } else if (ready) {
    message = `Browser copy · ${formatBytes(data.copy_bytes)}${copy ? ' · Playing this version' : ' · Ready to play'}`;
  } else if (data.status === 'disabled') {
    message = 'Browser copies are disabled on this server.';
  } else if (!message && !byId('audio-art').hidden) {
    message = 'Trouble playing audio? Prepare a shared AAC copy in an MP4 file. The original stays in place.';
  } else if (!message) {
    message = 'Trouble playing this file? Prepare a shared MP4 up to 720p. This uses server storage and leaves the original in place.';
  }
  byId('media-message').textContent = message;
  if (panel.working && !working && !isMiniPlayer() && ready) byId('switch-copy').focus({ preventScroll: true });
  panel.working = working;
}

async function refreshCopy(panel, action = '') {
  if (!panel || mediaPanel !== panel || panel.busy) return;
  clearTimeout(panel.timer);
  const buttons = [byId('prepare-copy'), byId('stop-copy')];
  panel.busy = true;
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const signal = panel.controller.signal;
    if (action) await api(panel.path + (action === 'cancel' ? '/cancel' : ''), { method: 'POST', signal });
    const data = await api(panel.path + (panel.inspected ? '' : '?inspect=true'), { signal });
    if (mediaPanel !== panel) return;
    if (!panel.inspected) {
      mediaTracks(data);
      panel.inspected = true;
    }
    copyStatus(panel, data);
    if (action && ['settings', 'jobs'].includes(currentView())) refresh();
  } catch (error) {
    if (mediaPanel !== panel) return;
    byId('media-message').textContent = error.message;
    if (panel.working) panel.timer = setTimeout(() => refreshCopy(panel), 3600);
  } finally {
    panel.busy = false;
    if (mediaPanel === panel) buttons.forEach((button) => { button.disabled = false; });
  }
}

function showMediaInfo(error = '', details = null) {
  if (!playingSession || !state.currentVideo) return;
  hideMediaInfo();
  const id = state.currentVideo.id;
  const panel = mediaPanel = {
    path: `/api/videos/${id}/browser-copy`, controller: new AbortController(), inspected: Boolean(details),
  };
  byId('media-info').setAttribute('aria-expanded', 'true');
  byId('media-panel').hidden = false;
  byId('player-error').hidden = !error;
  byId('player-error').textContent = error;
  byId('media-tracks').replaceChildren();
  byId('save-original').href = `/api/videos/${id}/stream?download=true`;
  byId('media-label').textContent = 'Original file';
  byId('media-message').textContent = 'Reading media details…';
  for (const id of ['prepare-copy', 'stop-copy', 'switch-copy', 'media-progress']) byId(id).hidden = true;
  if (details) {
    byId('prepare-copy').disabled = byId('stop-copy').disabled = false;
    mediaTracks(details);
    copyStatus(panel, details);
  } else refreshCopy(panel);
  if (!isMiniPlayer()) byId('media-panel').scrollIntoView({ block: 'nearest' });
}

function switchVersion() {
  if (!playingSession || !state.currentVideo) return;
  const id = state.currentVideo.id;
  const session = playingSession;
  const time = player.currentTime || session.seconds || state.currentVideo.position_seconds || 0;
  player.pause();
  session.started = false;
  session.copy = !session.copy;
  clearAudioArt();
  session.seconds = time;
  byId('media-info').textContent = session.copy ? 'Playing MP4 · Media info' : 'Media info';
  byId('watch-cover').disabled = byId('bookmark-now').disabled = true;
  hideMediaInfo();
  player.poster = localThumbnailUrl(state.currentVideo);
  player.src = `/api/videos/${id}/${session.copy ? 'browser-copy/' : ''}stream`;
  player.focus();
  player.play().catch(() => { /* Keep the native Play control available. */ });
}

function renderCacheSize(summary) {
  const active = summary.active;
  if (summary.unavailable) {
    byId('copy-cache').hidden = false;
    byId('copy-summary').textContent = 'Cache unavailable. Check storage and permissions.';
    byId('clear-copies').disabled = true;
    document.querySelector('#copy-cache .cache-meter i').style.width = '0%';
    return;
  }
  byId('copy-cache').hidden = !summary.limit_bytes && !summary.files;
  const size = summary.limit_bytes ? `${formatBytes(summary.bytes)} of ${formatBytes(summary.limit_bytes)}` : formatBytes(summary.bytes);
  byId('copy-summary').textContent = `${size} · ${summary.files} ${summary.files === 1 ? 'file' : 'files'}`;
  document.querySelector('#copy-cache .cache-meter i').style.width =
    Math.min(100, 100 * summary.bytes / (summary.limit_bytes || 1)) + '%';
  byId('clear-copies').disabled = !summary.files || !!active;
}

function renderCopyUsage(summary) {
  if ('files' in summary) renderCacheSize(summary);
  const active = summary.active;
  const box = byId('copy-activity');
  box.hidden = !active;
  if (!active) return;
  box.querySelector('p').textContent = `${active.title} · ${Math.floor(100 * active.progress)}%`;
  box.querySelector('progress').value = active.progress;
  box.querySelector('button').dataset.stopCopy = active.id;
}

function setupMediaOptions() {
  byId('media-info').addEventListener('click', () => {
    if (mediaPanel) hideMediaInfo();
    else {
      showMediaInfo();
      byId('hide-media-info').focus({ preventScroll: true });
    }
  });
  byId('hide-media-info').addEventListener('click', () => {
    hideMediaInfo();
    byId('media-info').focus();
  });
  byId('prepare-copy').addEventListener('click', () => refreshCopy(mediaPanel, 'prepare'));
  byId('stop-copy').addEventListener('click', () => refreshCopy(mediaPanel, 'cancel'));
  byId('switch-copy').addEventListener('click', switchVersion);
  player.addEventListener('error', () => {
    if (!playingSession || !player.hasAttribute('src') || !player.error) return;
    showMediaInfo(playingSession.copy
      ? 'This browser could not play the MP4 copy.'
      : 'This browser could not play the original file.');
  });
  player.addEventListener('playing', () => playerFrame.classList.add('is-playing'));
  player.addEventListener('pause', () => playerFrame.classList.remove('is-playing'));
  player.addEventListener('loadeddata', async () => {
    // Some browsers silently play audio alone when the video codec is unsupported.
    const session = playingSession;
    if (!session || player.videoWidth || mediaPanel) return;
    if (session.copy) return showAudioArt('aac');
    try {
      const details = await api(`/api/videos/${state.currentVideo.id}/browser-copy?inspect=true`, { signal: watchRequest.signal });
      if (session !== playingSession || player.videoWidth || mediaPanel || !details.tracks) return;
      if (!details.tracks.video) {
        if (details.tracks.audio) showAudioArt(details.tracks.audio);
        return;
      }
      player.pause();
      showMediaInfo('The browser found audio but could not display the picture.', details);
    } catch { /* Audio-only files can keep playing even if probing is unavailable. */ }
  });
  byId('clear-copies').addEventListener('click', () => showConfirm({
    title: 'Clear all browser copies?',
    message: 'This will remove the prepared MP4 versions for everyone and may interrupt playback. Original files, subtitles and viewing progress will stay in place.',
    acceptLabel: 'Clear copies',
    action: async () => {
      renderCopyUsage(await api('/api/browser-copies', { method: 'DELETE' }));
      toast('Browser copies cleared');
    },
  }));
  document.querySelector('[data-stop-copy]').addEventListener('click', async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await api(`/api/videos/${button.dataset.stopCopy}/browser-copy/cancel`, { method: 'POST' });
      await refresh();
    } catch (error) { toast(error.message, true); }
    finally { button.disabled = false; }
  });
}

// No titles, file URLs or viewer information are saved in these browser preferences.
const devicePlayback = (() => {
  const key = 'dwnshelf.playback';
  const speed = byId('playback-speed');
  const deviceSpeed = byId('device-speed');
  const captions = byId('device-captions');
  const sharing = byId('device-controls');
  let language = '', published = false;

  function save() {
    try {
      localStorage.setItem(key, JSON.stringify({
        speed: speed.value, subtitles: captions.checked, language, sharing: sharing.checked,
      }));
    } catch { byId('device-message').textContent = 'This browser could not save the settings. They will apply until you reload.'; }
  }

  function update() {
    if (!navigator.mediaSession || !window.MediaMetadata) return;
    const video = sharing.checked && state.currentVideo;
    if (!video && !published) return;
    // Keep the OS queue action in step with in-app changes and remove it on close.
    try {
      navigator.mediaSession.metadata = video ? new MediaMetadata({
        title: video.title,
        artist: video.creator_name || '',
        album: window.dwnshelfSite.name,
        artwork: [{ src: new URL(localThumbnailUrl(video), location.href).href }],
      }) : null;
      published = Boolean(video);
    } catch { /* Playback is independent of system metadata support. */ }
    try {
      const hasNext = video && playingSession?.queue.length > 1;
      navigator.mediaSession.setActionHandler('nexttrack', hasNext ? playNext : null);
    } catch { /* Some platforms do not expose a Next control. */ }
  }

  function applyTracks(tracks) {
    // Containers often use ISO 639-2 codes such as "eng" for "en" sidecars.
    const canonical = (code) => {
      try { return Intl.getCanonicalLocales(code)[0]; } catch { return code; }
    };
    const preferred = canonical(language);
    const index = tracks.findIndex((track) => canonical(track.language) === preferred);
    if (index >= 0) byId('track-select').selectedIndex = index;
    byId('show-subtitles').checked = captions.checked && tracks.length > 0;
  }

  function saveTracks() {
    if (!selectedTrack()) return;
    language = selectedTrack().srclang;
    captions.checked = byId('show-subtitles').checked;
    save();
    activateTranscript();
    rememberTracks();
  }

  function setRate(rate) {
    deviceSpeed.value = speed.value = rate;
    player.defaultPlaybackRate = player.playbackRate = Number(rate);
  }

  function setup() {
    deviceSpeed.replaceChildren(...Array.from(speed.options, (option) => option.cloneNode(true)));
    let prefs;
    try { prefs = JSON.parse(localStorage.getItem(key)); } catch { /* Device defaults. */ }
    if (Array.from(speed.options).some((option) => prefs?.speed === option.value)) setRate(prefs.speed);
    else setRate('1');
    captions.checked = prefs?.subtitles === true;
    language = typeof prefs?.language === 'string' ? prefs.language : '';
    byId('device-controls-row').hidden = !navigator.mediaSession || !window.MediaMetadata;
    sharing.checked = prefs?.sharing === true && !byId('device-controls-row').hidden;
    for (const select of [speed, deviceSpeed]) {
      select.addEventListener('change', () => { setRate(select.value); save(); });
    }
    captions.addEventListener('change', () => {
      byId('show-subtitles').checked = captions.checked;
      if (selectedTrack()) { activateTranscript(); rememberTracks(); }
      save();
    });
    sharing.addEventListener('change', () => { save(); update(); });
  }

  return { setup, update, applyTracks, saveTracks };
})();
