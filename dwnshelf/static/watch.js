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
  else refreshCaptionMode();
}

function setPanelOpen(open) {
  byId('watch-side').hidden = !open;
  byId('watch-panel-toggle').setAttribute('aria-expanded', String(open));
  refreshCaptionMode();
}

function resetWatch() {
  hideMediaInfo();
  clearAudioArt();
  watchRequest?.abort();
  watchRequest = null;
  watchData = null;
  resetTracks();
  byId('player-queue').replaceChildren();
  byId('watch-related').replaceChildren();
  byId('watch-related').hidden = true;
  byId('next-video').replaceChildren();
}

function renderChapters() {
  const panel = byId('pane-chapters');
  const { synopsis, chapters } = watchData;
  const intro = synopsis ? `<p>${escapeHtml(synopsis)}</p>` : '';
  const cues = chapters.map((chapter) => `<button class="watch-cue" data-seek="${chapter.start_time}">
    <span>${formatDuration(chapter.start_time)}</span><strong>${escapeHtml(chapter.title)}</strong></button>`).join('');
  const song = musicPlayer.activeId() && state.currentVideo;
  const info = song ? [song.year, song.disc > 1 && 'Disc ' + song.disc, song.track && 'Track ' + song.track]
    .filter(Boolean).join(' · ') : '';
  const release = song?.artist ? `<div class="playing-release">
    <button data-playing-view="artist">${icons.users}${escapeHtml(song.artist)}</button>
    ${song.album_id ? `<button data-playing-view="album">${icons.album}${escapeHtml(song.album_title)}</button>` : ''}
    ${info ? `<small>${escapeHtml(info)}</small>` : ''}
  </div>` : '';
  panel.innerHTML = release + intro + cues || '<p>Save a bookmark to jump back to a moment later.</p>';
  renderSuggestions();
  document.querySelector('[data-panel="chapters"]').textContent = chapters.length ? 'Chapters' : 'About';
  highlightCue();
}

function renderSuggestions() {
  const panel = byId('watch-related');
  const suggestions = musicPlayer.activeId() ? [] : watchData?.related?.slice(0, 6) || [];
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
    onClose: () => { if (resume && session === playingSession && !session.sleepPaused) player.play().catch(() => {}); },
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
      <span>${formatDuration(cue.startTime)}</span><strong>${captionMarkup(text, playingSession?.captionStyles?.[0].pinyin)}</strong></button>`);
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

function updateQueueDuration() {
  const queue = playingSession?.queue;
  if (!queue || queue.length < 2) return;
  const label = queue.length === 2 ? '1 title' : `${queue.length - 1} titles`;
  let total = 0;
  for (const item of queue.slice(1)) {
    const duration = Number(item.playback_duration || item.duration_seconds);
    if (!duration) { total = 0; break; }
    const resume = musicPlayer.activeId() ? 0 : item.position_seconds;
    total += resume > 0 && resume < duration ? duration - resume : duration;
  }
  byId('queue-duration').textContent = total ? `${label} · ${formatDuration(total / player.playbackRate)}` : label;
}

function showQueue() {
  if (!playingSession || playingSession.queue.length < 2 || document.body.classList.contains('tv-mode')) return;
  setPanelOpen(true);
  const list = byId('player-queue').querySelector('details');
  if (list) list.open = true;
  byId('next-video').focus({ preventScroll: true });
  byId('player-next').scrollIntoView({ block: 'start' });
}

// Keep the last edit reversible until playback advances or the queue changes again.
function editQueue(index, move = false) {
  const { queue } = playingSession;
  const previous = queue.slice();
  const removed = index ? queue.splice(index, 1) : queue.splice(1);
  if (!removed.length) return;
  if (move) queue.splice(1, 0, removed[0]);
  const message = move ? 'Moved up next' : index ? 'Removed from queue' : 'Queue cleared';
  const undoPin = move && musicPlayer.pinNext(removed[0]);
  renderQueue({ previous, message, undoPin });
  const focus = index && queue.length > index ?
    document.querySelector(`[data-queue-${move ? 'move' : 'drop'}="${index}"]`) : null;
  (focus || byId('undo-queue')).focus({ preventScroll: !!focus });
}

function renderQueue(edit = null, changed = true) {
  const queue = playingSession.queue;
  playingSession.queueEdit = edit;
  byId('queue-edit').hidden = !edit;
  byId('queue-change').textContent = edit?.message || '';
  byId('watch-queue').hidden = queue.length < 2;
  byId('queue-count').textContent = queue.length - 1;
  updateQueueDuration();
  const more = queue.slice(2, playingSession.queueLimit + 2);
  const remaining = queue.length - 2;
  const expanded = byId('player-queue').querySelector('details')?.open;
  byId('player-next').hidden = queue.length < 2;
  const save = byId('save-queue');
  save.disabled = queue.length > 500;
  const playlist = musicPlayer.activeId() && queue.every(item => item.audio_format);
  save.textContent = playlist ? 'Save playlist' : 'Save queue';
  save.title = save.disabled ? 'Save up to 500 titles at a time' : playlist ?
    'Save the current song and queue as a personal playlist' : 'Save the current title and queue to a collection';
  if (queue.length > 1) {
    const next = queue[1];
    byId('next-video').innerHTML = `<img data-cover alt="" src="${localThumbnailUrl(next)}"><span><small>Up next</small>
      <strong>${escapeHtml(next.title)}</strong></span>${icons.right}`;
  }
  const target = byId('player-queue');
  target.hidden = !more.length;
  target.innerHTML = more.length ? `<details ${expanded ? 'open' : ''}><summary>${remaining} more in queue</summary>${more.map((item, index) => `
    <div><button data-queue-play="${index + 2}">${icons.play}<span>${escapeHtml(item.title)}
      <small>${escapeHtml([item.artist || item.creator_name, (!musicPlayer.activeId() && timeLeft(item)) || (item.duration_seconds && formatDuration(item.duration_seconds))].filter(Boolean).join(' · '))}</small></span></button>
    <button class="icon-button" data-queue-move="${index + 2}" title="Play next" aria-label="Move ${escapeHtml(item.title)} up next">${icons.pin}</button>
    <button class="icon-button" data-queue-drop="${index + 2}" title="Remove from queue" aria-label="Remove ${escapeHtml(item.title)} from queue">${icons.close}</button></div>`).join('')}
    ${remaining > more.length ? '<button id="show-more-queue">Show more titles</button>' : ''}</details>` : '';
  renderSuggestions();
  if (musicPlayer.activeId()) {
    musicPlayer.sync();
    if (changed) musicPlayer.queueChanged();
  } else syncMiniPlayer();
  devicePlayback.update();
}

function prepareWatch(video) {
  sleepTimer.update();
  byId('media-info').textContent = 'Media info';
  byId('player-later').innerHTML = laterButton(video, true);
  byId('pane-chapters').textContent = 'Loading details…';
  byId('pane-bookmarks').textContent = 'Loading bookmarks…';
  byId('bookmark-now').disabled = true;
  byId('watch-cover').disabled = true;
  byId('watch-pip').hidden = !document.pictureInPictureEnabled || !player.requestPictureInPicture;
  player.playbackRate = musicPlayer.activeId() ? 1 : Number(byId('playback-speed').value);
  watchRequest = new AbortController();
  watchPane('chapters');
  renderQueue();
  refreshWatchData(playingSession);
  loadTracks(video.id, watchRequest.signal);
}

function showWatchShortcuts() {
  const song = musicPlayer.activeId();
  const keys = [['Space / K', 'Play or pause'], ['J / L', 'Back or forward 10 seconds'],
    ['0 – 9', 'Jump to 0% through 90%'], song ? ['P', 'Previous track'] : ['[ / ]', 'Slower or faster'],
    ['M', 'Mute or unmute'], ['B', 'Bookmark this moment'], ['C', 'Toggle subtitles'],
    ...(song ? [] : [['F', 'Full screen']]), ['I', 'Mini player'], ['N', 'Play next'], ['Q', 'Jump to queue'],
    ['T', 'Sleep timer'], ['?', 'Show shortcuts'], ['Esc', song ? 'Minimize player' : 'Close player']];
  startCatalogForm({
    title: 'Player shortcuts', copy: 'Use these keys in the player when you’re outside a form field.',
    fields: `<div class="key-guide">${keys.map(([key, action]) => `<div><span>${action}</span><kbd>${key}</kbd></div>`).join('')}</div>`,
    submit: 'Done', action: async () => {},
  });
}

function seekPlayer(seconds) {
  if (Number.isFinite(player.duration)) player.currentTime = Math.max(0, Math.min(player.duration, seconds));
}

function stepPlaybackSpeed(direction) {
  if (musicPlayer.activeId()) return;
  const select = byId('playback-speed');
  const index = select.selectedIndex + direction;
  if (!select.options[index]) return;
  select.selectedIndex = index;
  select.dispatchEvent(new Event('change'));
  toast(`Playback speed · ${select.value}×`);
}

function watchKey(event) {
  if (playerModal.hidden || !playingSession || event.defaultPrevented || event.isComposing || event.metaKey || event.altKey || event.ctrlKey) return;
  if ([...document.querySelectorAll('.modal-backdrop:not([hidden])')].at(-1) !== playerModal) return;
  if (event.target.closest('input, select, textarea, [contenteditable]')) return;
  const key = event.key.toLowerCase();
  if (key === ' ' && event.target.closest('button, summary, a')) return;
  if (/^[0-9]$/.test(key)) {
    event.preventDefault();
    seekPlayer(player.duration * Number(key) / 10);
    return;
  }
  const toggle = () => player.paused ? player.play().catch(() => {}) : player.pause();
  const shortcuts = {
    ' ': toggle, k: toggle, j: () => seekPlayer(player.currentTime - 10), l: () => seekPlayer(player.currentTime + 10),
    '[': () => stepPlaybackSpeed(-1), ']': () => stepPlaybackSpeed(1),
    t: sleepTimer.open, q: musicPlayer.activeId() ? musicPlayer.openQueue : showQueue,
    m: () => { player.muted = !player.muted; },
    ...(musicPlayer.activeId() ? { p: musicPlayer.previous } : { f: togglePlayerFullscreen }),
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
  if (event.repeat && !['l', 'j'].includes(key)) return;
  // A dialog outside a fullscreen media element would be invisible.
  if (['t', 'q', 'b', '?', 'i'].includes(key) && [player, playerFrame].includes(document.fullscreenElement)) {
    const session = playingSession;
    document.exitFullscreen().then(() => {
      if (playingSession === session) shortcuts[key]();
    }).catch(() => {});
  } else shortcuts[key]();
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
      if (playingSession === session && wasPlaying && !session.sleepPaused) player.play().catch(() => {});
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
  musicPlayer.setup();
  setupMiniPlayer();
  byId('watch-back').addEventListener('click', () => seekPlayer(player.currentTime - 10));
  byId('watch-forward').addEventListener('click', () => seekPlayer(player.currentTime + 10));
  byId('watch-sleep').addEventListener('click', sleepTimer.open);
  player.addEventListener('play', () => { if (playingSession) playingSession.sleepPaused = false; });
  player.addEventListener('ratechange', updateQueueDuration);
  byId('watch-queue').addEventListener('click', showQueue);
  byId('clear-queue').addEventListener('click', () => editQueue(0));
  byId('undo-queue').addEventListener('click', () => {
    if (!playingSession?.queueEdit) return;
    if (playingSession.queueEdit.undoPin) playingSession.queueEdit.undoPin();
    playingSession.queue = playingSession.queueEdit.previous;
    renderQueue();
    byId('next-video').focus();
  });
  byId('save-queue').addEventListener('click', () => {
    if (!playingSession || playingSession.queue.length > 500) return;
    const ids = playingSession.queue.map(item => item.id);
    if (musicPlayer.activeId() && playingSession.queue.every(item => item.audio_format)) musicEditor.editList(null, [...new Set(ids)]);
    else editCollection(ids, null, true);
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
  setupTracks();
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
      renderQueue(playingSession.queueEdit, false);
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
      if (musicPlayer.activeId()) return musicPlayer.jump(Number(data.queuePlay));
      const queue = playingSession.queue.slice(Number(data.queuePlay));
      if (queue.length) openPlayer(queue[0], queue, byId('autoplay').checked);
    } else if (data.queueMove || data.queueDrop) {
      editQueue(Number(data.queueMove || data.queueDrop), !!data.queueMove);
    }
  });
}

// Keep the same video node, playback position and queue while browsing.
function isMiniPlayer() {
  return playerModal.classList.contains('mini-player');
}

function syncMiniPlayer() {
  if (!isMiniPlayer() || !playingSession) return;
  if (musicPlayer.activeId()) return musicPlayer.sync();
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
  const timer = sleepTimer.remaining();
  byId('mini-caption').textContent = player.error ? 'Playback error' : timer ? `Sleep · ${timer}` :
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
  player.controls = !mini && !musicPlayer.activeId();
  refreshCaptionMode();
  if (!restoreFocus) return;
  if (mini) {
    if (detailSession) closeDetails();
    if (location.pathname.startsWith('/videos/')) syncViewUrl();
    document.title = `${pageCopy[currentView()]} — ${window.dwnshelfSite.name}`;
    syncMiniPlayer();
    byId(musicPlayer.activeId() ? 'music-player-expand' : 'mini-expand').focus({ preventScroll: true });
  } else {
    document.title = `${state.currentVideo.title} — ${window.dwnshelfSite.name}`;
    if (musicPlayer.activeId()) {
      musicPlayer.sync();
      byId('music-player-toggle').focus({ preventScroll: true });
    } else player.focus({ preventScroll: true });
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
