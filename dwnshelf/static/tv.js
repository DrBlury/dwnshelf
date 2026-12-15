// A distance-friendly browser for the existing catalog. Only one page of
// artwork is present at a time. Playback still uses the shared media session.
const tvMode = (() => {
  const pageSize = 36;
  const strip = byId('tv-strip');
  const shelves = byId('tv-shelves');
  const scene = document.querySelector('.tv-scene');
  const play = byId('tv-play');
  const base = [
    { name: 'All media', query: {} },
    { name: 'Continue watching', query: { watch_state: 'in_progress', sort: 'played' } },
    { name: 'Watch later', query: { watch_later: true, sort: 'saved' } },
    { name: 'Collections', groups: true },
    { name: 'Favorites', query: { favorite: true, sort: 'favorited' } },
    { name: 'Audio', query: { file_format: 'audio' } },
    { name: 'Series', groups: true, series: true },
  ];
  let active = false;
  let sections = base, section = 0, group = null;
  let offset = 0, index = 0, total = 0, items = [];
  let request, pins, failed, ownFullscreen, pointerTimer;
  const selected = () => items[index];
  const browsingGroups = () => sections[section].groups && !group;
  const titleOf = (item) => browsingGroups() ? item.name : item.title;
  const coverOf = (item) => browsingGroups() ? item.covers[0] : item;

  function pinnedSection(view) {
    const keys = { creator: 'creator_id', source: 'source_id', collection: 'collection_id',
      watch: 'watch_state', later: 'watch_later', format: 'file_format' };
    const query = {};
    for (const [key, value] of Object.entries(view.filters)) {
      if (key === 'duration') {
        const [type, seconds] = value.split(':');
        query[`${type}_duration_seconds`] = seconds;
      } else query[keys[key] || key] = value;
    }
    return { name: view.name, query, pinned: true };
  }

  function navigation() {
    shelves.innerHTML = sections.map((entry, i) => `<button data-tv-shelf="${i}"
      aria-pressed="${section === i}">${entry.pinned ? icons.pin : ''}<span>${escapeHtml(entry.name)}</span></button>`).join('');
    shelves.children[section].scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }

  function renderTile(item, i) {
    const cover = coverOf(item);
    const label = titleOf(item);
    return `<button class="tv-tile" data-tv-item="${i}" tabindex="-1" aria-label="${escapeHtml(label)}">
      <span class="tv-cover">${icons[browsingGroups() ? 'stack' : 'film']}
        ${cover ? `<img data-cover src="${localThumbnailUrl(cover)}" alt="" loading="lazy">` : ''}
        ${browsingGroups() ? '' : watchBadge(item)}
      </span>
      <span class="tv-name">${escapeHtml(label)}</span>
    </button>`;
  }

  function showScene(cover) {
    const url = cover && localThumbnailUrl(cover);
    if (scene.dataset.image === url) return;
    scene.dataset.image = url || '';
    scene.replaceChildren();
    if (!cover) return;
    const image = new Image();
    image.alt = '';
    image.onload = () => image.classList.add('loaded');
    image.onerror = () => image.remove();
    image.src = url;
    scene.append(image);
  }

  function focusTitle(next, focus = true) {
    if (!items[next]) return;
    const previous = strip.children[index];
    if (previous) { previous.tabIndex = -1; previous.removeAttribute('aria-current'); }
    index = next;
    const item = selected();
    const tile = strip.children[index];
    tile.tabIndex = 0;
    tile.setAttribute('aria-current', 'true');
    if (focus) tile.focus({ preventScroll: true });
    tile.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    showScene(coverOf(item));
    const collection = browsingGroups();
    const series = !!sections[section].series;
    const byline = collection ? (series ? 'Series' : 'Shared collection') : group?.name || item.creator_name || 'From your library';
    const facts = collection && series ? [countEpisodes(item.episodes), `${item.completed} watched`] :
      collection ? [`${item.video_count} ${item.video_count === 1 ? 'title' : 'titles'}`] :
      [series && episodeCode(item), group && item.creator_name, item.upload_date && formatDate(item.upload_date), item.media_format?.toUpperCase()];
    if (item.duration_seconds) facts.push(formatDuration(item.duration_seconds));
    if (item.watched) facts.push('Watched');
    byId('tv-byline').textContent = byline;
    byId('tv-title').textContent = titleOf(item);
    byId('tv-info').textContent = facts.filter(Boolean).join('   ·   ');
    byId('tv-description').textContent = (collection ? item.description : item.summary) || '';
    byId('tv-counter').textContent = `${(offset + index + 1).toLocaleString()} / ${total.toLocaleString()}`;
    byId('tv-previous').disabled = offset + index <= 0;
    byId('tv-next').disabled = offset + index + 1 >= total;
    byId('tv-action').textContent = collection ? 'Open' : 'Play';
    play.hidden = false;
    const start = item.position_seconds > 0 ? `Resume at ${formatDuration(item.position_seconds)}` : 'Play now';
    play.classList.toggle('tv-collection', collection);
    play.innerHTML = collection ? `${icons.stack} ${series ? 'Browse episodes' : 'Browse collection'}` : `${icons.play} ${start}`;
  }

  function message(title, description = '') {
    showScene(null);
    strip.replaceChildren();
    byId('tv-title').textContent = title;
    byId('tv-description').textContent = description;
    for (const id of ['tv-info', 'tv-counter', 'tv-byline']) byId(id).textContent = '';
    for (const id of ['tv-previous', 'tv-next']) byId(id).disabled = true;
    byId('tv-action').textContent = failed ? 'Retry' : 'Select';
    play.hidden = !failed;
    if (failed) play.textContent = 'Try again';
  }

  async function load(position = 0, recommended = false) {
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    const entry = sections[section];
    failed = false;
    items = [];
    index = 0;
    offset = Math.floor(position / pageSize) * pageSize;
    navigation();
    play.hidden = true;
    strip.inert = true;
    byId('tv').setAttribute('aria-busy', 'true');
    const loading = setTimeout(() => { if (!signal.aborted) message('Loading…'); }, 250);
    try {
      if (entry.series) {
        const params = new URLSearchParams({ limit: pageSize, offset });
        if (group) params.set('series', group.id);
        const page = await api(`/api/series?${params}`, { signal });
        if (signal.aborted) return;
        total = page.total;
        if (recommended && page.next) {
          position = page.next.position;
          if (position >= pageSize) return load(position);
        }
        items = group ? page.items : page.items.map(show => ({
          id: show.id, name: show.title, episodes: show.episodes, completed: show.watched,
          covers: [{ id: show.cover_id, thumbnail_version: show.thumbnail_version }],
        }));
      } else if (browsingGroups()) {
        const list = (await api('/api/collections', { signal })).filter((item) => item.video_count);
        if (signal.aborted) return;
        total = list.length;
        items = list.slice(offset, offset + pageSize);
      } else {
        const filters = group ? { collection_id: group.id, sort: 'collection' } : entry.query;
        const params = new URLSearchParams({ status: 'available', sort: 'downloaded', paginated: true, limit: pageSize, offset, ...filters });
        const page = await api(`/api/videos?${params}`, { signal });
        if (signal.aborted) return;
        total = page.total;
        items = page.items;
      }
      if (!items.length && offset) return load(Math.max(0, total - 1));
      if (!items.length) {
        const label = group?.name || entry.name;
        message(`No titles in ${label}`, 'Choose another shelf or return to Overview.');
        shelves.children[section].focus();
        return;
      }
      strip.inert = false;
      strip.innerHTML = items.map(renderTile).join('');
      focusTitle(Math.min(position - offset, items.length - 1));
    } catch (error) {
      if (signal.aborted) return;
      failed = true;
      message('Couldn’t load this shelf', error.message);
      play.focus();
    } finally {
      clearTimeout(loading);
      if (!signal.aborted) byId('tv').removeAttribute('aria-busy');
    }
  }

  function selectSection(i) {
    group = null;
    section = (i + sections.length) % sections.length;
    load();
  }

  function move(delta) {
    if (!items.length) return;
    const position = offset + index + delta;
    if (position < 0 || position >= total) return;
    if (items[index + delta]) focusTitle(index + delta);
    else load(position);
  }

  function select() {
    if (failed) return load();
    if (!selected()) return;
    if (browsingGroups()) {
      group = { ...selected(), position: index + offset };
      load(0, !!sections[section].series);
    } else openPlayer(selected(), items.slice(index), !!sections[section].series);
  }

  function back() {
    if (!playerModal.hidden) { closePlayer(); return; }
    if (group) {
      const position = group.position;
      group = null;
      load(position);
      return;
    }
    exit();
  }

  function exit() {
    showView('dashboard', { updateUrl: false });
    syncViewUrl('replace');
    byId('open-tv').focus();
    refresh();
  }

  async function fullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (document.fullscreenEnabled) {
        await document.documentElement.requestFullscreen();
        ownFullscreen = true;
      }
    } catch { toast('Full screen is unavailable in this browser.', true); }
  }

  function keydown(event) {
    if (!active || event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
    if (document.querySelector('.modal-backdrop:not(#player-modal):not([hidden])')) return;
    const key = event.key;
    const leave = ['Escape', 'Backspace', 'BrowserBack', 'GoBack'].includes(key);
    const enter = key === 'Enter' || key === 'Select';
    let action;
    if (leave) action = back;
    else if (key.toLowerCase() === 'f') action = fullscreen;
    else if (!playerModal.hidden) {
      if (!byId('media-panel').hidden) return;
      if (enter && !event.target.closest('button')) action = () => player.paused ? player.play().catch(() => {}) : player.pause();
      if (key === 'ArrowLeft' || key === 'ArrowRight') action = () => {
        if (Number.isFinite(player.duration)) player.currentTime = Math.max(0, Math.min(player.duration, player.currentTime + (key === 'ArrowRight' ? 10 : -10)));
      };
      // The mini player has no browsing surface while TV playback is open.
      if (key.toLowerCase() === 'i') action = () => {};
    } else if (key === 'ArrowLeft' || key === 'ArrowRight') {
      action = () => move(key === 'ArrowRight' ? 1 : -1);
    } else if (key === 'ArrowUp' || key === 'ArrowDown') {
      action = () => selectSection(section + (key === 'ArrowDown' ? 1 : -1));
    } else if (key === 'Home' || key === 'End') {
      action = () => move(key === 'Home' ? -offset - index : total - offset - index - 1);
    } else if (enter && (!event.target.closest('button') || event.target.closest('.tv-tile'))) action = select;
    if (action) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (!event.repeat || key.startsWith('Arrow')) action();
    }
  }

  function activate(enabled) {
    if (active === enabled) return;
    active = enabled;
    document.body.classList.toggle('tv-mode', active);
    if (!active) {
      request?.abort();
      pins?.abort();
      if (ownFullscreen && document.fullscreenElement) document.exitFullscreen().catch(() => {});
      ownFullscreen = false;
      sections = base;
      items = [];
      group = null;
      message('Loading library…');
      return;
    }
    if (isMiniPlayer()) closePlayer();
    selectSection(0);
    pins = new AbortController();
    const { signal } = pins;
    api('/api/shelves', { signal }).then((views) => {
      if (signal.aborted) return;
      sections = base.concat(views.filter((view) => view.pinned).map(pinnedSection));
      const hadFocus = shelves.contains(document.activeElement);
      navigation();
      if (hadFocus) shelves.children[section].focus();
    }).catch(() => { /* Core shelves remain available. */ });
  }

  function playing(video) {
    if (!active) return;
    const next = browsingGroups() ? -1 : items.findIndex((item) => item.id === video.id);
    if (next !== -1) focusTitle(next, false);
    byId('tv-playing').textContent = video.title;
    byId('tv-playing').hidden = false;
  }

  function closed() {
    clearTimeout(pointerTimer);
    playerModal.classList.remove('tv-pointer');
    byId('tv-playing').hidden = true;
    if (!active || browsingGroups() || !selected() || selected().id !== state.currentVideo?.id) return;
    Object.assign(selected(), state.currentVideo);
    strip.children[index].outerHTML = renderTile(selected(), index);
    focusTitle(index);
  }

  function setup() {
    byId('open-tv').addEventListener('click', () => { showView('tv'); refresh(); });
    byId('tv-exit').addEventListener('click', exit);
    playerModal.addEventListener('pointermove', () => {
      if (!active) return;
      playerModal.classList.add('tv-pointer');
      clearTimeout(pointerTimer);
      pointerTimer = setTimeout(() => playerModal.classList.remove('tv-pointer'), 1800);
    });
    byId('tv-full').hidden = !document.fullscreenEnabled;
    byId('tv-full').addEventListener('click', fullscreen);
    document.addEventListener('fullscreenchange', () => {
      if (!document.fullscreenElement) ownFullscreen = false;
      byId('tv-full').setAttribute('aria-pressed', String(Boolean(document.fullscreenElement)));
    });
    byId('tv-previous').addEventListener('click', () => move(-1));
    byId('tv-next').addEventListener('click', () => move(1));
    shelves.addEventListener('click', (event) => {
      const button = event.target.closest('[data-tv-shelf]');
      if (button) selectSection(Number(button.dataset.tvShelf));
    });
    strip.addEventListener('click', (event) => {
      const tile = event.target.closest('[data-tv-item]');
      if (tile) { focusTitle(Number(tile.dataset.tvItem)); select(); }
    });
    play.addEventListener('click', select);
    document.addEventListener('keydown', keydown, true);
  }

  return { setup, activate, playing, closed };
})();
