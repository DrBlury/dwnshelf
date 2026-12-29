// Checkpoint the queue only after audio starts. Opening Music never starts sound.
const musicResume = (() => {
  const path = '/api/music/resume';
  const panel = () => byId('music-resume');
  let saved, pending, lastCheck = 0, warned = false, displayed = null;

  function revision() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)),
      byte => byte.toString(16).padStart(2, '0')).join('');
  }

  function write(action) {
    // Preserve ordering across seeks, fast skips, edits and player close.
    const request = (pending ? pending.then(action) : action())
      .catch(() => {
        if (!warned) toast('Could not save your listening queue.', true);
        warned = true;
      })
      .finally(() => { if (pending === request) pending = null; });
    pending = request;
  }

  function checkpoint(edited = false) {
    if (!musicPlayer.activeId() || !playingSession?.started || player.ended ||
        !Number.isFinite(player.currentTime)) return;
    lastCheck = Date.now();
    const seconds = Math.round(player.currentTime * 100) / 100;
    let queue = saved?.queue;
    let position = saved?.position;
    if (edited || playingSession !== saved?.session) {
      // Library can append ordinary videos. They belong to the live queue only.
      const { items, index, shuffle, repeat } = musicPlayer.snapshot();
      const audio = items.filter(item => item.audio_format);
      const current = items.slice(0, index).filter(item => item.audio_format).length;
      const start = Math.max(0, Math.min(current - 100, audio.length - 50000));
      const ids = audio.slice(start, start + 50000).map(item => item.id);
      if (!queue || ids.length !== queue.ids.length || ids.some((id, i) => id !== queue.ids[i])) {
        queue = { revision: revision(), ids };
      }
      position = { revision: queue.revision, index: current - start, shuffle, repeat };
    }
    const replace = saved?.queue !== queue;
    if (!replace && position === saved.position && position.seconds === seconds) return;
    position = { ...position, seconds };
    saved = { session: playingSession, queue, position };
    write(async () => {
      if (queue.obsolete) return;
      const body = JSON.stringify(replace ? { ...position, video_ids: queue.ids } : position);
      try {
        const response = await api(path, { method: replace ? 'PUT' : 'PATCH', body, keepalive: body.length < 60000 });
        // Another tab may have started a newer session or dismissed this one.
        queue.obsolete = !response.saved;
        warned = false;
      } catch (error) {
        if (saved?.queue === queue) saved = null;
        queue.obsolete = true;
        throw error;
      }
    });
  }

  function render(row) {
    if (musicPlayer.activeId()) row = null;
    const key = row ? JSON.stringify(row) : null;
    if (key === displayed) return;
    displayed = key;
    panel().hidden = !row;
    if (!row) return panel().replaceChildren();
    const progress = row.seconds >= 1 ? formatDuration(row.seconds) + ' · ' : '';
    panel().innerHTML = `<button type="button" data-music-resume>
      ${music.art({ cover_id: row.id, thumbnail_version: row.thumbnail_version })}
      <span><strong>Resume listening</strong><small>${escapeHtml(row.title)}</small></span>
      <span class="resume-position">${progress}Song ${row.index + 1} of ${row.count}</span>
      <span class="resume-play">${icons.play}</span>
    </button>
    <button class="icon-button" data-music-forget="${row.revision}" title="Dismiss saved queue" aria-label="Dismiss saved queue">${icons.close}</button>`;
  }

  async function forget(key) {
    try {
      await api(path + '?revision=' + key, { method: 'DELETE' });
      render(null);
      refresh();
    } catch (error) { toast(error.message, true); }
  }

  function setup() {
    player.addEventListener('playing', () => checkpoint());
    player.addEventListener('pause', () => checkpoint());
    player.addEventListener('seeked', () => checkpoint());
    player.addEventListener('timeupdate', () => {
      if (!player.paused && Date.now() - lastCheck >= 10000) checkpoint();
    });
    player.addEventListener('ended', () => {
      if (!saved || !player.ended || musicPlayer.canAdvance() || saved.position.repeat !== 'off') return;
      const key = saved.queue.revision;
      saved = null;
      write(() => api(path + '?revision=' + key, { method: 'DELETE', keepalive: true }));
    });
    window.addEventListener('musicqueuechange', () => checkpoint(true));
    window.addEventListener('musicstopping', () => {
      checkpoint();
      saved = null;
    });
    window.addEventListener('musicplayback', async event => {
      if (event.detail.id) return render(null);
      await pending;
      if (!musicPlayer.activeId() && currentView() === 'music') refresh();
    });
    document.addEventListener('visibilitychange', () => { if (document.hidden) checkpoint(); });
    window.addEventListener('pagehide', () => checkpoint());
  }

  return { setup, render, forget };
})();
