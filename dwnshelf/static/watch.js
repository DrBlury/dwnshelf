// The panel never replaces the media element. A new play session owns its network
// requests, tracks and cue list, so jumping through the queue cannot mix titles.
let watchData = null;
let watchRequest = null;
let cueLimit = 200;

function watchPane(name) {
  document.querySelectorAll('.watch-tabs button').forEach((tab) => {
    const active = name === tab.dataset.panel;
    tab.setAttribute('aria-pressed', String(active));
    byId('pane-' + tab.dataset.panel).hidden = !active;
  });
  const sidebar = byId('watch-side');
  sidebar.scrollTop = 0;
  if (name === 'captions') activateTranscript();
}

function setPanelOpen(open) {
  byId('watch-side').hidden = !open;
  byId('watch-panel-toggle').setAttribute('aria-expanded', String(open));
}

function resetWatch() {
  hideMediaInfo();
  clearAudioArt();
  watchRequest?.abort();
  watchRequest = null;
  watchData = null;
  player.querySelectorAll('track').forEach((element) => element.remove());
  byId('find-cue').value = '';
  byId('track-select').replaceChildren();
  byId('transcript').replaceChildren();
  byId('player-queue').replaceChildren();
  byId('watch-related').replaceChildren();
  byId('watch-related').hidden = true;
  byId('next-video').replaceChildren();
  document.querySelector('[data-panel="captions"]').hidden = true;
}

function renderChapters() {
  const panel = byId('pane-chapters');
  const { synopsis, chapters } = watchData;
  const intro = synopsis ? `<p>${escapeHtml(synopsis)}</p>` : '';
  const cues = chapters.map((chapter) => `<button class="watch-cue" data-seek="${chapter.start_time}">
    <span>${formatDuration(chapter.start_time)}</span><strong>${escapeHtml(chapter.title)}</strong></button>`).join('');
  panel.innerHTML = intro + cues || '<p>Save a bookmark to jump back to a moment later.</p>';
  renderSuggestions();
  document.querySelector('[data-panel="chapters"]').textContent = chapters.length ? 'Chapters' : 'About';
  highlightCue();
}

function renderSuggestions() {
  const panel = byId('watch-related');
  const suggestions = watchData?.related?.slice(0, 6) || [];
  panel.hidden = !suggestions.length;
  if (panel.hidden) return;
  const queued = new Set(playingSession.queue.map((item) => item.id));
  panel.innerHTML = `<h3>More to watch</h3>${suggestions.map((video) => {
    const title = escapeHtml(video.title);
    const inQueue = queued.has(video.id);
    const action = inQueue ? 'Remove from queue' : 'Add to queue';
    return `<div class="suggestion-row">
      <button class="suggestion" data-suggest="${video.id}">
        <img data-cover src="${localThumbnailUrl(video)}" alt="" loading="lazy">
        <span><strong>${title}</strong><small>${escapeHtml([video.creator_name, timeLeft(video) || formatDuration(video.duration_seconds)].filter(Boolean).join(' · '))}</small></span>
      </button>
      <button class="icon-button" data-queue-add="${video.id}" aria-pressed="${inQueue}" title="${action}" aria-label="${action} · ${title}">
        ${inQueue ? icons.check : icons.plus}
      </button></div>`;
  }).join('')}`;
}

function renderBookmarks() {
  byId('pane-bookmarks').innerHTML = watchData.bookmarks.map((mark) => bookmarkRow(mark, false)).join('') ||
    '<p>Select Bookmark during playback to save the current timestamp.</p>';
}

async function refreshWatchData(session) {
  if (!session || session !== playingSession) return;
  const signal = watchRequest.signal;
  const revision = session.detailsRevision = (session.detailsRevision || 0) + 1;
  try {
    const data = await api(`/api/videos/${state.currentVideo.id}/details`, { signal });
    if (signal.aborted || revision !== session.detailsRevision) return;
    watchData = data;
    renderChapters();
    renderBookmarks();
  } catch (error) {
    if (signal.aborted) return;
    byId('pane-chapters').textContent = error.message;
    byId('pane-bookmarks').textContent = error.message;
  }
}

function handleBookmarkUpdate(id, session) {
  if (session && state.currentVideo?.id === id && session === playingSession) {
    setPanelOpen(true);
    watchPane('bookmarks');
    refreshWatchData(session);
  }
  reloadDetails();
  if (currentView() === 'history') refresh();
}

function editMoment(mark = null) {
  const session = playingSession;
  if (!mark && (!session || !Number.isFinite(player.duration))) {
    toast('Wait until the video has loaded.', true);
    return;
  }
  const id = mark?.video_id || state.currentVideo.id;
  const position = mark?.position_ms ?? Math.floor(player.currentTime * 1000);
  const existing = mark || watchData?.bookmarks.find((item) => item.position_ms === position);
  const time = formatDuration(position / 1000);
  const resume = session && !isMiniPlayer() && !player.paused;
  if (resume) player.pause();
  startCatalogForm({
    title: existing ? 'Rename bookmark' : 'Bookmark this moment',
    copy: `${time} · ${mark?.title || state.currentVideo?.title}`,
    fields: `<label>Bookmark name<input name="label" required maxlength="160" placeholder="What happens here?" value="${escapeHtml(existing?.label || '')}"></label>`,
    submit: existing ? 'Save name' : 'Save bookmark',
    action: async ({ label }) => {
      await api(`/api/videos/${id}/bookmarks`, {
        method: 'PUT', body: JSON.stringify({ position_ms: position, label }),
      });
      toast(`Bookmark saved at ${time}`);
      handleBookmarkUpdate(id, session);
    },
    onClose: () => { if (resume && session === playingSession) player.play().catch(() => {}); },
  });
}

function removeMoment(mark) {
  const session = playingSession;
  const videoId = mark.video_id || state.currentVideo?.id;
  showConfirm({
    title: `Delete “${mark.label}”?`,
    message: `Only this bookmark at ${formatDuration(mark.position_ms / 1000)} will be removed. Your media and playback progress will stay in place.`,
    acceptLabel: 'Delete bookmark',
    action: async () => {
      await api(`/api/bookmarks/${mark.id}`, { method: 'DELETE' });
      handleBookmarkUpdate(videoId, session);
      toast('Bookmark deleted');
    },
  });
}

function trackName(track, index) {
  let language = track.language === 'und' ? 'Subtitles' : track.language;
  if (track.language !== 'und') {
    try { language = new Intl.DisplayNames(undefined, { type: 'language' }).of(track.language) || language; }
    catch (_) { /* A local track can use a non-standard language code. */ }
  }
  return [language, track.kind && track.kind.toUpperCase(), track.format].filter(Boolean).join(' · ');
}

async function loadTracks(id, signal) {
  try {
    const tracks = await api(`/api/videos/${id}/tracks`, { signal });
    if (signal.aborted || !tracks.length) return;
    document.querySelector('[data-panel="captions"]').hidden = false;
    const select = byId('track-select');
    byId('show-subtitles').checked = false;
    for (const [index, track] of tracks.entries()) {
      const element = document.createElement('track');
      element.kind = 'subtitles';
      element.label = trackName(track, index);
      element.srclang = track.language;
      element.src = `/api/videos/${id}/tracks/${track.key}`;
      select.add(new Option(element.label, String(index)));
      element.addEventListener('load', () => {
        if (!signal.aborted && element === selectedTrack()) renderTranscript();
      });
      element.addEventListener('error', () => {
        if (!signal.aborted && element === selectedTrack()) byId('transcript').textContent = 'This subtitle track could not be read.';
      });
      player.appendChild(element);
    }
    devicePlayback.applyTracks(tracks);
  } catch (error) {
    if (!signal.aborted) toast('Could not load subtitles. ' + error.message, true);
  }
}

function selectedTrack() {
  return player.querySelectorAll('track')[byId('track-select').selectedIndex];
}

function activateTranscript() {
  const selected = selectedTrack();
  if (!selected) return;
  for (const node of player.querySelectorAll('track')) {
    node.track.mode = node === selected ? (byId('show-subtitles').checked ? 'showing' : 'hidden') : 'disabled';
  }
  cueLimit = 200;
  renderTranscript();
}

function renderTranscript() {
  const track = selectedTrack();
  if (!track) return;
  const target = byId('transcript');
  if (track.readyState === 3) { target.textContent = 'This subtitle track could not be read.'; return; }
  if (track.readyState !== 2) { target.textContent = 'Loading transcript…'; return; }
  const query = byId('find-cue').value.trim().toLocaleLowerCase();
  const lines = [];
  for (const cue of Array.from(track.track.cues || [])) {
    const text = cue.getCueAsHTML ? cue.getCueAsHTML().textContent : cue.text;
    if (query && !text.toLocaleLowerCase().includes(query)) continue;
    if (lines.length === cueLimit) {
      lines.push('<button id="more-cues" class="text-button">Show more lines</button>');
      break;
    }
    lines.push(`<button class="watch-cue" data-seek="${cue.startTime}" data-end="${cue.endTime}">
      <span>${formatDuration(cue.startTime)}</span><strong>${escapeHtml(text)}</strong></button>`);
  }
  target.innerHTML = lines.join('') || '<p>No matching lines.</p>';
  highlightCue();
}

function highlightCue() {
  const now = player.currentTime;
  const pane = document.querySelector('.watch-pane:not([hidden])');
  if (!pane || byId('watch-side').hidden) return;
  const previous = pane.querySelector('.current-cue');
  let active;
  for (const item of pane.querySelectorAll('.watch-cue')) {
    if (Number(item.dataset.seek) > now) break;
    if (!item.dataset.end || Number(item.dataset.end) > now) active = item;
  }
  if (active !== previous) {
    previous?.classList.remove('current-cue');
    active?.classList.add('current-cue');
  }
}

function renderQueue() {
  const queue = playingSession.queue;
  const more = queue.slice(2, playingSession.queueLimit + 2);
  const remaining = queue.length - 2;
  const expanded = byId('player-queue').querySelector('details')?.open;
  byId('player-next').hidden = queue.length < 2;
  const save = byId('save-queue');
  save.disabled = queue.length > 500;
  save.title = save.disabled ? 'Save up to 500 titles at a time' : 'Save the current title and queue to a collection';
  if (queue.length > 1) {
    const next = queue[1];
    byId('next-video').innerHTML = `<img alt="" src="${localThumbnailUrl(next)}"><span><small>Up next</small>
      <strong>${escapeHtml(next.title)}</strong></span>${icons.right}`;
  }
  const target = byId('player-queue');
  target.hidden = !more.length;
  target.innerHTML = more.length ? `<details ${expanded ? 'open' : ''}><summary>${remaining} more in queue</summary>${more.map((item, index) => `
    <div><button data-queue-play="${index + 2}">${icons.play}${escapeHtml(item.title)}</button>
    <button class="icon-button" data-queue-move="${index + 2}" title="Play next" aria-label="Move ${escapeHtml(item.title)} up next">${icons.pin}</button>
    <button class="icon-button" data-queue-drop="${index + 2}" title="Remove from queue" aria-label="Remove ${escapeHtml(item.title)} from queue">${icons.close}</button></div>`).join('')}
    ${remaining > more.length ? '<button id="show-more-queue">Show more titles</button>' : ''}</details>` : '';
  renderSuggestions();
  syncMiniPlayer();
  devicePlayback.update();
}

function prepareWatch(video) {
  byId('media-info').textContent = 'Media info';
  byId('player-later').innerHTML = laterButton(video, true);
  byId('pane-chapters').textContent = 'Loading details…';
  byId('pane-bookmarks').textContent = 'Loading bookmarks…';
  byId('bookmark-now').disabled = true;
  byId('watch-cover').disabled = true;
  byId('watch-pip').hidden = !document.pictureInPictureEnabled || !player.requestPictureInPicture;
  player.playbackRate = Number(byId('playback-speed').value);
  watchRequest = new AbortController();
  watchPane('chapters');
  renderQueue();
  refreshWatchData(playingSession);
  loadTracks(video.id, watchRequest.signal);
}

function showWatchShortcuts() {
  const keys = [['Space / K', 'Play or pause'], ['J / L', 'Back or forward 10 seconds'],
    ['M', 'Mute or unmute'], ['B', 'Bookmark this moment'], ['C', 'Toggle subtitles'],
    ['F', 'Full screen'], ['I', 'Mini player'], ['N', 'Play next'], ['?', 'Show shortcuts'], ['Esc', 'Close player']];
  startCatalogForm({
    title: 'Player shortcuts', copy: 'Available while the player is open.',
    fields: `<div class="key-guide">${keys.map(([key, action]) => `<div><span>${action}</span><kbd>${key}</kbd></div>`).join('')}</div>`,
    submit: 'Done', action: async () => {},
  });
}

function watchKey(event) {
  if (playerModal.hidden || !playingSession || event.defaultPrevented || event.metaKey || event.altKey || event.ctrlKey) return;
  if ([...document.querySelectorAll('.modal-backdrop:not([hidden])')].at(-1) !== playerModal) return;
  if (event.target.closest('input, select, textarea, [contenteditable]')) return;
  const key = event.key.toLowerCase();
  if (key === ' ' && event.target.closest('button, summary, a')) return;
  const toggle = () => player.paused ? player.play().catch(() => {}) : player.pause();
  const shortcuts = {
    ' ': toggle, k: toggle, j: () => { player.currentTime = Math.max(0, player.currentTime - 10); },
    l: () => { if (Number.isFinite(player.duration)) player.currentTime = Math.min(player.duration, player.currentTime + 10); },
    m: () => { player.muted = !player.muted; },
    f: () => {
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      else if (player.requestFullscreen) player.requestFullscreen().catch(() => {});
      else player.webkitEnterFullscreen?.();
    },
    i: () => setMiniPlayer(true),
    n: playNext,
    b: () => editMoment(),
    c: () => {
      if (!selectedTrack()) return;
      byId('show-subtitles').checked = !byId('show-subtitles').checked;
      devicePlayback.saveTracks();
    },
    '?': showWatchShortcuts,
  };
  if (!Object.hasOwn(shortcuts, key)) return;
  event.preventDefault();
  if (!event.repeat || ['l', 'j'].includes(key)) shortcuts[key]();
}

async function saveCover(id, position = null) {
  const restoring = position === null;
  const { thumbnail_version } = await api(`/api/videos/${id}/poster`, restoring
    ? { method: 'DELETE' }
    : { method: 'PUT', body: JSON.stringify({ position_ms: position }) });
  if (state.currentVideo?.id === id) {
    state.currentVideo.thumbnail_version = thumbnail_version;
    player.poster = localThumbnailUrl(state.currentVideo);
    devicePlayback.update();
    if (watchData) watchData.video.poster_ms = position;
  }
  toast(restoring ? 'Original artwork restored' : 'Library cover updated');
  reloadDetails();
  await refresh({ force: true });
}

function chooseCover() {
  const session = playingSession;
  if (!session || catalogForm || !player.videoWidth) return;
  const wasPlaying = !player.paused;
  player.pause();
  const id = state.currentVideo.id;
  const position = Math.floor(player.currentTime * 1000);
  const canRestore = watchData?.video.poster_ms != null;
  let restore = false;
  startCatalogForm({
    title: 'Choose library cover',
    copy: `Use the frame at ${formatDuration(player.currentTime)} for everyone in the library. You can restore the original artwork at any time.`,
    fields: `<canvas id="cover-frame" aria-label="Selected frame preview"></canvas>
      ${canRestore ? '<button class="text-button" type="button" id="restore-poster">Restore original artwork</button>' : ''}`,
    submit: 'Use this frame',
    focus: '[type="submit"]',
    action: () => saveCover(id, restore ? null : position),
    onClose: () => {
      if (playingSession === session && wasPlaying) player.play().catch(() => {});
    },
  });
  const canvas = byId('cover-frame');
  const scale = Math.min(1, 960 / player.videoWidth, 540 / player.videoHeight);
  canvas.width = Math.max(1, Math.round(player.videoWidth * scale));
  canvas.height = Math.max(1, Math.round(player.videoHeight * scale));
  canvas.getContext('2d')?.drawImage(player, 0, 0, canvas.width, canvas.height);
  byId('restore-poster')?.addEventListener('click', () => {
    restore = true;
    byId('catalog-form').requestSubmit();
    restore = false;
  });
}

function setupWatch() {
  setupMiniPlayer();
  byId('save-queue').addEventListener('click', () => {
    if (!playingSession || playingSession.queue.length > 500) return;
    editCollection(playingSession.queue.map((item) => item.id), null, true);
  });
  document.addEventListener('keydown', watchKey);
  byId('bookmark-now').addEventListener('click', () => editMoment());
  byId('watch-keys').addEventListener('click', showWatchShortcuts);
  byId('watch-cover').addEventListener('click', chooseCover);
  player.addEventListener('loadeddata', () => { byId('watch-cover').disabled = !player.videoWidth; });
  byId('watch-link').addEventListener('click', () => copyLink(`${videoHref(state.currentVideo.id)}?t=${player.currentTime.toFixed(2)}`));
  byId('watch-panel-toggle').addEventListener('click', () => setPanelOpen(byId('watch-side').hidden));
  byId('watch-pip').addEventListener('click', async () => {
    try {
      if (document.pictureInPictureElement) await document.exitPictureInPicture();
      else await player.requestPictureInPicture();
    } catch (_) { toast('Picture in picture is unavailable for this video.', true); }
  });
  player.addEventListener('loadedmetadata', () => { byId('bookmark-now').disabled = false; });
  player.addEventListener('timeupdate', highlightCue);
  player.textTracks.addEventListener('change', () => {
    const tracks = [...player.querySelectorAll('track')];
    const index = tracks.findIndex((element) => element.track.mode === 'showing');
    byId('show-subtitles').checked = index >= 0;
    if (index >= 0 && byId('track-select').selectedIndex !== index) {
      byId('track-select').selectedIndex = index;
      renderTranscript();
    }
  });
  byId('track-select').addEventListener('change', devicePlayback.saveTracks);
  byId('show-subtitles').addEventListener('change', devicePlayback.saveTracks);
  byId('find-cue').addEventListener('input', () => { cueLimit = 200; renderTranscript(); });
  document.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    const data = button.dataset;
    if (data.renameMoment || data.deleteMoment) {
      const marks = button.closest('#player-modal') ? watchData?.bookmarks : state.historyItems;
      const mark = marks?.find((item) => item.id === Number(data.renameMoment || data.deleteMoment));
      if (mark) data.renameMoment ? editMoment(mark) : removeMoment(mark);
      return;
    }
    if (!playingSession) return;
    if (data.panel) watchPane(data.panel);
    else if (button.id === 'more-cues') { cueLimit += 200; renderTranscript(); }
    else if (data.seek != null) {
      player.currentTime = Number(data.seek);
      player.play().catch(() => {});
    } else if (button.id === 'show-more-queue') {
      playingSession.queueLimit += 50;
      renderQueue();
    } else if (data.suggest || data.queueAdd) {
      const id = Number(data.suggest || data.queueAdd);
      const video = watchData?.related.find((item) => item.id === id);
      if (!video) return;
      const queue = playingSession.queue;
      const position = queue.findIndex((item) => item.id === video.id);
      if (position > 0) queue.splice(position, 1);
      if (data.suggest) {
        openPlayer(video, [video, ...queue.slice(1)], byId('autoplay').checked);
        return;
      }
      if (position < 0) queue.push(video);
      toast(position < 0 ? 'Added to queue' : 'Removed from queue');
      renderQueue();
      byId('watch-related').querySelector(`[data-queue-add="${id}"]`)?.focus({ preventScroll: true });
    } else if (data.queuePlay) {
      const queue = playingSession.queue.slice(Number(data.queuePlay));
      if (queue.length) openPlayer(queue[0], queue, byId('autoplay').checked);
    } else if (data.queueMove || data.queueDrop) {
      const queue = playingSession.queue;
      const [item] = queue.splice(Number(data.queueMove || data.queueDrop), 1);
      if (item && data.queueMove) queue.splice(1, 0, item);
      renderQueue();
      const list = byId('player-queue').querySelector('details');
      if (list) list.open = true;
    }
  });
}

// Keep the same video node, playback position and queue while browsing.
function isMiniPlayer() {
  return playerModal.classList.contains('mini-player');
}

function syncMiniPlayer() {
  if (!isMiniPlayer() || !playingSession) return;
  const toggle = byId('mini-toggle');
  const label = player.paused ? 'Play' : 'Pause';
  if (toggle.title !== label) {
    toggle.innerHTML = player.paused ? icons.play : icons.pause;
    toggle.setAttribute('aria-label', label);
    toggle.title = label;
  }
  const remaining = playingSession.queue.length - 1;
  byId('mini-next').hidden = !remaining;
  byId('mini-title').textContent = state.currentVideo.title;
  byId('mini-caption').textContent = player.error ? 'Playback error' :
    remaining ? `${remaining} in queue` : state.currentVideo.creator_name || 'Now playing';
  byId('mini-progress').value = Number.isFinite(player.duration) && player.duration ? player.currentTime / player.duration : 0;
}

function setMiniPlayer(mini, restoreFocus = true) {
  playerModal.classList.toggle('modal-backdrop', !mini);
  playerModal.classList.toggle('mini-player', mini);
  document.body.classList.toggle('has-mini', mini);
  const surface = playerModal.querySelector('.player-modal');
  surface.setAttribute('role', mini ? 'region' : 'dialog');
  if (mini) surface.removeAttribute('aria-modal');
  else surface.setAttribute('aria-modal', 'true');
  player.controls = !mini;
  if (!restoreFocus) return;
  if (mini) {
    if (detailSession) closeDetails();
    if (location.pathname.startsWith('/videos/')) syncViewUrl();
    document.title = `${pageCopy[currentView()]} — ${window.dwnshelfSite.name}`;
    syncMiniPlayer();
    byId('mini-expand').focus({ preventScroll: true });
  } else {
    document.title = `${state.currentVideo.title} — ${window.dwnshelfSite.name}`;
    player.focus({ preventScroll: true });
    surface.scrollTop = 0;
  }
}

function setupMiniPlayer() {
  byId('minimize-player').addEventListener('click', () => setMiniPlayer(true));
  byId('mini-expand').addEventListener('click', () => setMiniPlayer(false));
  byId('mini-close').addEventListener('click', closePlayer);
  byId('mini-next').addEventListener('click', playNext);
  byId('mini-toggle').addEventListener('click', () => {
    if (player.paused) player.play().catch(() => setMiniPlayer(false));
    else player.pause();
  });
  for (const name of ['playing', 'pause', 'ended', 'error', 'loadedmetadata']) {
    player.addEventListener(name, syncMiniPlayer);
  }
  player.addEventListener('timeupdate', () => {
    if (isMiniPlayer() && player.duration) byId('mini-progress').value = player.currentTime / player.duration;
  });
  player.addEventListener('click', () => { if (isMiniPlayer()) setMiniPlayer(false); });
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-append-video]');
    if (!isMiniPlayer() || !button || !playingSession) return;
    const video = visibleVideo(Number(button.dataset.appendVideo));
    if (!video) return;
    if (playingSession.queue.some((item) => item.id === video.id)) {
      toast(video.id === state.currentVideo.id ? 'Now playing' : 'Already in the queue');
      return;
    }
    playingSession.queue.push(video);
    renderQueue();
    toast(`Added “${video.title}” to the queue`);
  });
  document.addEventListener('keydown', (event) => {
    if (isMiniPlayer() && !event.repeat && !event.metaKey && !event.ctrlKey && !event.altKey &&
        event.key.toLowerCase() === 'i' && !document.querySelector('.modal-backdrop:not([hidden]), .sidebar.open') &&
        !event.target.matches('input, textarea, select, [contenteditable]')) {
      event.preventDefault();
      setMiniPlayer(false);
    }
  });
}
