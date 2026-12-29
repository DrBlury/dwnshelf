// The dock uses the same media element and editable queue as the full player.
// Only the part before the current song is kept separately for Previous.
const musicPlayer = (() => {
  let run = null;
  const control = name => byId('music-player-' + name);
  const activeId = () => run?.id ?? null;
  const isPlaying = () => !!run && !player.paused && !player.ended;
  const canAdvance = () => playingSession?.queue.length > 1 || run?.repeat === 'all';

  function notify() {
    window.dispatchEvent(new CustomEvent('musicplayback', { detail: { id: activeId(), playing: isPlaying() } }));
  }

  function snapshot() {
    if (!run || !playingSession) return null;
    return {
      items: [...run.history, ...playingSession.queue],
      index: run.history.length, shuffle: run.shuffle, repeat: run.repeat,
    };
  }

  function queueChanged() {
    if (run && !run.opening) window.dispatchEvent(new Event('musicqueuechange'));
  }

  function updateTrack(update) {
    if (!playingSession) return;
    const current = state.currentVideo;
    // Include previous songs and pending Undo so moving backward or restoring a
    // removed title never resurrects an old name, artist or like.
    for (const list of [run?.history, playingSession.queue, playingSession.queueEdit?.previous]) {
      for (const item of list || []) {
        if (item.id === update.id) Object.assign(item, update);
      }
    }
    if (current.id === update.id) {
      Object.assign(current, update);
      if (!update.title) return sync();
      byId('player-title').textContent = byId('audio-title').textContent = current.title;
      byId('audio-artist').textContent = current.artist || current.creator_name || '';
      if (!isMiniPlayer()) document.title = `${current.title} — ${window.dwnshelfSite.name}`;
      if (watchData) renderChapters();
    }
    if (update.title) renderQueue(playingSession.queueEdit, false);
  }

  function label(button, text) {
    button.setAttribute('aria-label', text);
    button.title = text;
  }

  function progress() {
    if (!run) return;
    const seek = control('seek');
    const duration = Number.isFinite(player.duration) && player.duration > 0 ? player.duration : 0;
    const time = duration ? player.currentTime : 0;
    seek.disabled = !duration;
    seek.max = duration || 1;
    seek.value = time;
    seek.style.setProperty('--played', (duration ? time / duration * 100 : 0) + '%');
    const current = formatDuration(time);
    const total = duration ? formatDuration(duration) : '–:––';
    control('time').textContent = current;
    control('duration').textContent = total;
    seek.setAttribute('aria-valuetext', current + ' of ' + total);
  }

  function volume() {
    const muted = player.muted || !player.volume;
    control('volume').value = muted ? 0 : player.volume;
    control('volume').style.setProperty('--played', (muted ? 0 : player.volume * 100) + '%');
    control('mute').classList.toggle('muted', muted);
    label(control('mute'), muted ? 'Unmute' : 'Mute');
  }

  function sync() {
    if (!run || !playingSession) return;
    const track = state.currentVideo;
    const artist = track.artist || track.creator_name || 'Unknown artist';
    const src = localThumbnailUrl(track);
    const cover = control('image');
    if (cover.getAttribute('src') !== src) {
      cover.hidden = false;
      cover.src = src;
    }
    const timer = sleepTimer.remaining();
    control('title').textContent = track.title;
    control('artist').textContent = player.error ? 'Playback error · Open player' : timer ? 'Sleep · ' + timer : artist;
    control('action').textContent = (isMiniPlayer() ? 'Expand' : 'Minimize') + ' music player';
    control('expand').title = control('action').textContent + ' (I)';
    const playing = isPlaying();
    if (control('toggle').dataset.playing !== String(playing)) {
      control('toggle').dataset.playing = String(playing);
      control('toggle').innerHTML = playing ? icons.pause : icons.play;
      label(control('toggle'), playing ? 'Pause' : 'Play');
    }
    control('like').setAttribute('aria-pressed', String(!!track.liked));
    label(control('like'), track.liked ? 'Remove from liked songs' : 'Like track');
    control('shuffle').setAttribute('aria-pressed', String(run.shuffle));
    control('repeat').dataset.mode = run.repeat;
    control('repeat').setAttribute('aria-pressed', String(run.repeat !== 'off'));
    label(control('repeat'), 'Repeat ' + run.repeat);
    control('next').disabled = !canAdvance();
    byId('music-queue-empty').hidden = playingSession.queue.length > 1;
    progress();
    volume();
  }

  function stop() {
    if (!run) return;
    window.dispatchEvent(new Event('musicstopping'));
    run = null;
    document.body.classList.remove('music-playing');
    control('add').hidden = control('bar').hidden = byId('music-queue-empty').hidden = true;
    control('image').removeAttribute('src');
    player.controls = !isMiniPlayer();
    notify();
  }

  function visit(queue, mini = isMiniPlayer(), seconds = 0) {
    // A user may append a video while browsing the regular library.
    if (!queue[0].audio_format) {
      openPlayer(queue[0], queue, true, true, undefined, mini);
      return;
    }
    run.id = queue[0].id;
    run.opening = true;
    openPlayer(queue[0], queue, true, true, seconds, mini, true);
    run.opening = false;
    control('like').disabled = false;
    if (queue[0].liked == null) loadSongInfo(playingSession, queue[0]);
    notify();
  }

  // Library and global search can append ordinary audio rows without music
  // metadata. Resolve only the playing song and ignore late answers after Next.
  async function loadSongInfo(session, track) {
    control('like').disabled = true;
    try {
      const [song] = await api('/api/music/resolve', {
        method: 'POST', signal: watchRequest.signal, body: JSON.stringify({ video_ids: [track.id] }),
      });
      if (session === playingSession && song && track.liked == null) updateTrack(song);
    } catch { /* The original library row still supports local playback. */ }
    finally { if (session === playingSession) control('like').disabled = false; }
  }

  function shuffled(items) {
    const copy = items.slice();
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  }

  // A restored queue already has a play order. Only explicit Shuffle should
  // randomize it, and only explicit Resume should seek into the selected song.
  function resume(items, index = 0, seconds = 0, shuffle = false, repeat = 'off') {
    if (!Number.isInteger(index) || !items[index]?.audio_format) return false;
    run = {
      id: items[index].id, history: items.slice(0, index), shuffle: !!shuffle,
      repeat: ['all', 'one'].includes(repeat) ? repeat : 'off',
      order: shuffle ? items.slice() : null,
    };
    document.body.classList.add('music-playing');
    control('add').hidden = control('bar').hidden = false;
    visit(items.slice(index), true, Number.isFinite(seconds) && seconds > 0 ? seconds : 0);
    return true;
  }

  function play(items, index = 0, shuffle = false) {
    if (!shuffle) return resume(items, index);
    if (!items[index]?.audio_format) return false;
    const rest = [...items.slice(index + 1), ...items.slice(0, index)];
    resume([items[index], ...shuffled(rest)], 0, 0, true);
    run.order = [items[index], ...rest];
    return true;
  }

  function toggle() {
    if (!run) return;
    if (player.error) {
      setMiniPlayer(false);
      showMediaInfo('This browser could not play the track.');
    } else if (player.paused) {
      const current = run;
      player.play().catch(error => {
        if (error.name !== 'AbortError' && run === current) toast('Could not start playback. Open the player for media options.', true);
      });
    } else player.pause();
  }

  function jump(index) {
    const queue = playingSession.queue;
    if (!queue[index]) return;
    // Keep the outgoing music snapshot intact until video playback takes over.
    if (queue[index].audio_format) {
      for (let i = 0; i < index; i++) run.history.push(queue[i]);
    }
    visit(queue.slice(index));
  }

  function next() {
    if (!run) return;
    if (playingSession.queue.length > 1) jump(1);
    else if (run.repeat === 'all') {
      const queue = [...run.history, ...playingSession.queue];
      run.history = [];
      visit(queue);
    }
  }

  function previous() {
    if (!run) return;
    if (run.history.length) visit([run.history.pop(), ...playingSession.queue]);
    else if (run.repeat === 'all' && playingSession.queue.length > 1) {
      if (playingSession.queue.at(-1).audio_format) run.history = playingSession.queue.slice(0, -1);
      visit(playingSession.queue.slice(-1));
    } else seekPlayer(0);
  }

  function finished() {
    if (run.repeat === 'one') {
      seekPlayer(0);
      player.play().catch(() => {});
    } else next();
  }

  function toggleShuffle() {
    const [current, ...future] = playingSession.queue;
    run.shuffle = !run.shuffle;
    if (run.shuffle) {
      // Include previously played songs: Previous may add them back to the
      // upcoming queue before the listener switches shuffle off.
      run.order = [...run.history, ...playingSession.queue];
      playingSession.queue = [current, ...shuffled(future)];
    } else {
      // Only sort the still-queued tracks. Removed tracks stay removed.
      const order = new Map(run.order.map((item, index) => [item, index]));
      future.sort((a, b) => (order.get(a) ?? Infinity) - (order.get(b) ?? Infinity));
      playingSession.queue = [current, ...future];
      run.order = null;
    }
    renderQueue();
  }

  function pinNext(item) {
    if (!run?.shuffle) return;
    const previous = run.order;
    run.order = [item, ...previous.filter(track => track !== item)];
    return () => { run.order = previous; };
  }

  function enqueue(items, next = false) {
    if (!items.length) return;
    if (!run) return play(items);
    const [current, ...future] = playingSession.queue;
    const blocked = new Set([current.id, ...(next ? [] : future.map(item => item.id))]);
    const additions = items.filter(item => {
      if (!item.audio_format || blocked.has(item.id)) return false;
      blocked.add(item.id);
      return true;
    });
    if (!additions.length) return toast('Already in the queue');
    const ids = new Set(additions.map(item => item.id));
    const insert = tracks => next ? [...additions, ...tracks.filter(item => !ids.has(item.id))] : [...tracks, ...additions];
    playingSession.queue = [current, ...insert(future)];
    if (run.shuffle) run.order = insert(run.order);
    renderQueue();
    toast(next ? 'Playing next' : 'Added to queue');
  }

  function openQueue() {
    if (isMiniPlayer()) setMiniPlayer(false);
    if (playingSession.queue.length > 1) showQueue();
    else {
      setPanelOpen(true);
      byId('music-queue-empty').focus();
    }
  }

  function setup() {
    byId('pane-chapters').addEventListener('click', event => {
      const view = event.target.closest('[data-playing-view]')?.dataset.playingView;
      if (!view || !run) return;
      const key = view === 'album' ? state.currentVideo.album_id : state.currentVideo.artist;
      if (!key) return;
      setMiniPlayer(true);
      if (currentView() !== 'music') showView('music', { updateUrl: false });
      music.go(view, key);
      byId('music-nav').querySelector(`[data-music-view="${view}s"]`).focus({ preventScroll: true });
    });
    control('image').addEventListener('error', () => { control('image').hidden = true; });
    control('toggle').addEventListener('click', toggle);
    control('close').addEventListener('click', closePlayer);
    control('expand').addEventListener('click', () => setMiniPlayer(!isMiniPlayer()));
    control('next').addEventListener('click', next);
    control('previous').addEventListener('click', previous);
    control('shuffle').addEventListener('click', toggleShuffle);
    control('repeat').addEventListener('click', () => {
      run.repeat = { off: 'all', all: 'one', one: 'off' }[run.repeat];
      devicePlayback.update();
      sync();
      queueChanged();
    });
    control('queue').addEventListener('click', openQueue);
    control('like').addEventListener('click', () => music.flipLike(state.currentVideo));
    control('add').addEventListener('click', async () => {
      const current = playingSession;
      try {
        const lists = await api('/api/music/playlists');
        if (playingSession === current && !isMiniPlayer() && !catalogForm) musicEditor.add(state.currentVideo, lists);
      } catch (error) { toast(error.message, true); }
    });
    window.addEventListener('musiclike', ({ detail: { id, liked } }) => {
      if (!run) return;
      updateTrack({ id, liked });
    });
    control('mute').addEventListener('click', () => {
      if (!player.volume) { player.volume = 1; player.muted = false; }
      else player.muted = !player.muted;
    });
    control('volume').addEventListener('input', event => {
      player.volume = event.target.valueAsNumber;
      player.muted = !player.volume;
    });
    control('seek').addEventListener('input', event => { seekPlayer(event.target.valueAsNumber); progress(); });
    player.addEventListener('timeupdate', progress);
    player.addEventListener('durationchange', progress);
    player.addEventListener('volumechange', volume);
    for (const name of ['play', 'pause', 'ended', 'error']) {
      player.addEventListener(name, () => {
        if (run) { sync(); notify(); }
      });
    }
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && run && !isMiniPlayer() &&
          !document.querySelector('.modal-backdrop:not(#player-modal):not([hidden])')) {
        event.preventDefault();
        event.stopPropagation();
        setMiniPlayer(true);
      }
    }, true);
  }

  return {
    setup, play, enqueue, activeId, isPlaying, toggle, sync, stop, next, previous, canAdvance,
    finished, jump, openQueue, snapshot, resume, queueChanged, pinNext, updateTrack,
  };
})();
