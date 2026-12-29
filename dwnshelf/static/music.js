// Music uses the shared view router and refresh controller. The playback queue
// belongs to the player, so browsing another album never replaces what is playing.
const music = (() => {
  const tabs = ['home', 'all', 'albums', 'artists', 'playlists', 'liked', 'recent'];
  const parents = { album: 'albums', artist: 'artists', playlist: 'playlists' };
  const names = { all: 'Songs', albums: 'Albums', artists: 'Artists', playlists: 'Playlists',
    liked: 'Liked songs', recent: 'Recently played' };
  const sorts = { default: 'Default order', title: 'Title', artist: 'Artist', album: 'Album',
    newest: 'Recently added', duration: 'Longest first' };
  let view = 'home', detail = '', query = '', sort = 'default';
  let data, searchDelay, queueRequest;
  const likesPending = new Set();
  const search = () => byId('music-search');
  const content = () => byId('music-content');
  const esc = value => escapeHtml(value ?? '');
  const songCount = n => `${n.toLocaleString()} ${n === 1 ? 'song' : 'songs'}`;
  const length = secs => secs > 0 ? ' · ' + formatDuration(secs) : '';
  const currentList = () => view === 'playlist' && data.lists.find(list => list.id === Number(detail));

  function restore(params) {
    leave();
    view = params.get('view');
    detail = params.get(view) || '';
    if (!tabs.includes(view) && !(view === 'album' && /^[a-f0-9]{24}$/.test(detail))
        && !(view === 'artist' && detail.trim() && detail.length <= 200)
        && !(view === 'playlist' && Number.isSafeInteger(+detail) && +detail > 0)) view = 'home';
    query = search().value = view === 'home' ? '' : (params.get('q') || '').slice(0, 200);
    sort = Object.hasOwn(sorts, params.get('sort')) ? params.get('sort') : 'default';
  }

  function save(params) {
    if (view !== 'home') params.set('view', view);
    if (parents[view]) params.set(view, detail);
    if (query) params.set('q', query);
    if (sort !== 'default') params.set('sort', sort);
  }

  function leave() {
    clearTimeout(searchDelay);
    queueRequest?.abort();
  }

  function go(destination, id = '', ordering = 'default') {
    leave();
    view = destination;
    detail = String(id);
    query = search().value = '';
    sort = ordering;
    resetPage('music');
    window.scrollTo(0, 0);
    syncViewUrl('push');
    return refresh();
  }

  function source() {
    const params = { view, sort, q: query };
    if (parents[view]) params[view] = detail;
    return params;
  }
  const tracksUrl = (params, limit, offset = 0) =>
    '/api/music/tracks?' + new URLSearchParams({ ...params, limit, offset });

  function request(load) {
    if (data && (view !== data.view || detail !== data.detail)) {
      content().replaceChildren();
      data = null;
    }
    load('musicLists', '/api/music/playlists');
    if (!musicPlayer.activeId()) load('musicResume', '/api/music/resume');
    const limit = state.pagination.music.size;
    const offset = pageOffset('music');
    if (view === 'home') {
      load('musicInfo', '/api/music/summary');
      load('musicAlbums', '/api/music/albums?limit=8');
      load('musicRecent', tracksUrl({ view: 'recent' }, 8));
      load('musicPage', tracksUrl({ sort: 'newest' }, 8));
    } else if (['albums', 'artists'].includes(view)) {
      load('musicPage', `/api/music/${view}?` + new URLSearchParams({ q: query, limit, offset }), 'music');
    } else if (view !== 'playlists') {
      load('musicPage', tracksUrl(source(), limit, offset), 'music',
        view === 'playlist' ? { items: [], total: 0, missing: true } : null);
    }
  }

  function art(item, icon = 'music') {
    const id = item?.cover_id ?? (item?.audio_format && item.id);
    return `<span class="music-art">${icons[icon]}${id ?
      `<img loading="lazy" decoding="async" alt="" src="${localThumbnailUrl({ id, thumbnail_version: item.thumbnail_version })}">` : ''}</span>`;
  }

  function nav(destination, id, label, cls = 'song-link') {
    return `<button class="${cls}" data-music-view="${destination}" data-key="${esc(id)}">${esc(label)}</button>`;
  }

  function control(action, label, icon, disabled = false) {
    return `<button class="icon-button" data-song-action="${action}" title="${esc(label)}" aria-label="${esc(label)}"
      ${disabled ? 'disabled' : ''}>${icons[icon]}</button>`;
  }

  function newList() {
    return `<button class="secondary" data-music-new>${icons.plus} New playlist</button>`;
  }

  function card(item, kind) {
    const name = kind === 'album' ? item.title : item.name;
    return `<button class="music-card music-${kind}" data-music-view="${kind}" data-key="${esc(kind === 'artist' ? name : item.id)}">
      ${art(item, kind === 'playlist' ? 'list' : 'album')}
      <strong>${esc(name)}</strong><small>${kind === 'album' ? esc(item.artist) : songCount(item.count)}</small></button>`;
  }

  function hero({ item, kind, title, caption, line, actions, icon = 'album', spotlight = false }) {
    const sleeve = spotlight
      ? `<button class="music-sleeve" data-music-view="album" data-key="${esc(item.id)}" aria-label="Open album ${esc(title)}" title="Open album">${art(item, icon)}</button>`
      : `<div class="music-sleeve">${art(item, icon)}</div>`;
    return `<div class="music-hero">
      ${item?.cover_id ? `<img class="music-wash" alt="" src="${localThumbnailUrl({id:item.cover_id, thumbnail_version:item.thumbnail_version})}">` : ''}
      ${sleeve}
      <div class="music-copy"><span>${esc(kind)}</span><h2>${esc(title)}</h2>
      ${caption ? `<p>${esc(caption)}</p>` : ''}<small>${esc(line)}</small>
      <div class="music-buttons">${actions}</div></div></div>`;
  }

  function playButtons(featured = false) {
    return `<button class="primary" data-music-play="${featured ? 'featured' : 'current'}">${icons.play} Play${featured ? ' album' : ''}</button>
      <button class="secondary" data-music-play="${featured ? 'shuffle-album' : 'shuffle'}">${icons.shuffle} Shuffle</button>`;
  }

  function songRows(items, offset = 0) {
    const reorder = view === 'playlist' && !query && sort === 'default';
    return `<div class="music-rows" role="list" aria-label="Songs">${items.map((item, index) => {
      const title = esc(item.title);
      const n = view === 'album' && item.track ? item.track : offset + index + 1;
      const liked = item.liked ? 'Unlike' : 'Like';
      return `<div class="music-row${reorder ? ' reorderable' : ''}" role="listitem" data-song="${item.id}">
        <span class="song-index">${n}</span>
        <button class="song-start" aria-label="Play ${title}" data-song-action="play">
          ${art(item)}<span class="song-control">${icons.play}</span>
        </button>
        <div class="song-title">
          <button class="song-name" data-song-action="play">${title}</button>
          ${nav('artist', item.artist, item.artist)}
        </div>
        <div class="song-album">${item.album_id ? nav('album', item.album_id, item.album_title) : '—'}</div>
        <span class="song-duration">${item.duration_seconds ? formatDuration(item.duration_seconds) : '—'}</span>
        ${reorder ? `<span class="song-move">${control('up', 'Move up', 'up', item.playlist_position <= 1)}
          ${control('down', 'Move down', 'down', item.playlist_position >= data.page.total)}</span>` : ''}
        <button class="icon-button song-like" data-song-action="like" aria-label="${liked} ${title}" title="${liked}" aria-pressed="${item.liked}">${icons.heart}</button>
        ${control('add', 'Add to playlist', 'plus')}
        <button class="icon-button" data-song-action="more" aria-label="More options for ${title}" title="More options" aria-haspopup="dialog">
          <svg viewBox="0 0 24 24"><path d="M5 12h.1M12 12h.1M19 12h.1" stroke-width="3.5"/></svg>
        </button>
      </div>`;
    }).join('')}</div>`;
  }

  function empty(title, copy, action = '') {
    return `<section class="music-empty panel"><span>${icons.music}</span><h2>${esc(title)}</h2>
      <p>${esc(copy)}</p>${action}</section>`;
  }

  function heading(title, destination, id = '') {
    return `<div class="music-heading"><h2>${title}</h2>${nav(destination, id, 'See all', 'text-button')}</div>`;
  }

  function home() {
    const { info, albums, lists, recent, page } = data;
    if (!info.tracks) return empty('Bring your music to Dwnshelf',
      'Add audio from this device or scan the library folder on your server.',
      `<button class="primary" data-music-import>${icons.plus} Add music</button>`);
    const album = albums.items[0];
    const total = songCount(info.tracks) + length(info.duration_seconds);
    const feature = album ? hero({
      item: album, kind: 'Album spotlight', title: album.title, caption: album.artist,
      line: (album.year ? album.year + ' · ' : '') + songCount(album.count) + length(album.duration_seconds),
      actions: playButtons(true), spotlight: true,
    }) : hero({ item: {cover_id: page.items[0]?.id}, kind: 'Your library', title: 'All songs',
      line: total, actions: playButtons(), icon: 'music' });
    const quick = (dest, icon, title, subtitle) => `<button data-music-view="${dest}" class="music-quick">
      <span>${icons[icon]}</span><div><strong>${title}</strong><small>${subtitle}</small></div>${icons.right}</button>`;
    return `<div class="music-start">${feature}
      <div class="music-links">
        ${quick('liked', 'heart', 'Liked songs', songCount(info.liked))}
        ${quick('playlists', 'list', 'Playlists', lists.length ? lists.length + (lists.length === 1 ? ' playlist' : ' playlists') : 'Make your first playlist')}
        ${quick('all', 'music', 'All songs', total)}
      </div></div>
      ${recent.items.length ? heading('Recently played', 'recent') + `<div class="music-strip">${recent.items.map(item =>
        `<button class="music-card" data-recent-song="${item.id}">${art(item)}<strong>${esc(item.title)}</strong><small>${esc(item.artist)}</small></button>`).join('')}</div>` : ''}
      ${lists.length ? heading('Your playlists', 'playlists') + `<div class="music-strip">${lists.slice(0, 8).map(item => card(item, 'playlist')).join('')}</div>` : ''}
      ${heading('Recently added', 'all', 'newest')}${songRows(page.items)}
      ${albums.items.length > 1 ? heading('Albums', 'albums') + `<div class="music-strip">${albums.items.map(item => card(item, 'album')).join('')}</div>` : ''}`;
  }

  function browse() {
    const { page, lists } = data;
    const list = currentList();
    if (view === 'playlist' && (!list || page.missing)) return empty('Playlist unavailable', 'It may have been deleted.', nav('playlists', '', 'View playlists', 'secondary'));
    const noMatches = empty('No matches', 'Try another search.', '<button class="secondary" data-music-clear>Clear search</button>');
    if (['playlists', 'artists', 'albums'].includes(view)) {
      const kind = view.slice(0, -1);
      const items = view === 'playlists'
        ? pageItems('music', lists.filter(item => (item.name + ' ' + item.description).toLocaleLowerCase().includes(query.toLocaleLowerCase())))
        : page.items;
      const blank = {
        playlists: ['Create a playlist', 'Choose songs and put them in the order you want.'],
        albums: ['No albums yet', 'Add songs with album tags or edit song info to group them.'],
        artists: ['No artists yet', 'Add music to start browsing by artist.'],
      }[view];
      return `<div class="music-heading"><h2>${names[view]}</h2>${view === 'playlists' ? newList() : ''}</div>` +
        (items.length ? `<div class="music-grid">${items.map(item => card(item, kind)).join('')}</div>` :
          query ? noMatches : empty(...blank, view === 'playlists' ? '' : nav('all', '', 'View songs', 'secondary')));
    }
    const first = page.items[0];
    const count = songCount(page.total) + length(page.duration_seconds);
    const label = list?.name || (view === 'artist' ? detail : view === 'album' ? first?.album_title || 'Album' : names[view]);
    const actions = (first ? playButtons() : '') + (list ? `<button class="secondary" data-music-pick>${icons.plus} Add songs</button>
       <button class="secondary" data-edit-list aria-label="Edit playlist" title="Edit playlist">${icons.edit}</button>` : '') +
      (first && !list && page.total <= 500 ? `<button class="secondary" data-music-batch="save">${icons.plus} Add to playlist</button>` : '') +
      (first ? `<button class="secondary" data-music-batch="queue" hidden>${icons.list} Add to queue</button>` : '');
    const item = list || (first && { cover_id: first.id, thumbnail_version: first.thumbnail_version });
    const cover = parents[view] || view === 'liked' ? hero({
      item: view === 'liked' ? null : item, kind: view === 'liked' ? 'Your library' : view,
      title: label, caption: list?.description || (view === 'album' ? first?.album_artist : ''),
      line: count, actions, icon: list ? 'list' : view === 'liked' ? 'heart' : 'album',
    }) : '';
    const blank = { recent: 'Play a song to start your listening history.', liked: 'Tap the heart next to a song to save it here.',
      playlist: 'Choose Add songs to start filling this playlist.' }[view];
    return (parents[view] ? nav(parents[view], '', '‹ ' + names[parents[view]], 'text-button music-back') : '') + cover +
      `<div class="music-heading">
        ${cover ? '<h3>Songs</h3>' : `<div><h2>${esc(label)}</h2><small>${count}</small></div>`}
        ${!cover && first ? playButtons() : ''}
        ${view === 'all' ? newList() : ''}
        ${first ? `<select id="music-sort" aria-label="Sort songs">${Object.entries(sorts).map(([key, text]) =>
          `<option value="${key}" ${key === sort ? 'selected' : ''}>${key === 'default' && list ? 'Playlist order' : text}</option>`).join('')}</select>` : ''}
      </div>` + (first ? songRows(page.items, pageOffset('music')) :
        query ? noMatches : empty('No songs here yet', blank || 'Add songs to build your music library.',
          view === 'all' ? '<button class="primary" data-music-import>Add music</button>' : nav('all', '', 'Browse songs', 'secondary')));
  }

  function playback() {
    if (currentView() !== 'music') return;
    const active = musicPlayer.activeId();
    const enqueue = content().querySelector('[data-music-batch=queue]');
    if (enqueue) enqueue.hidden = !active;
    for (const row of content().querySelectorAll('[data-song]')) {
      const current = Number(row.dataset.song) === active;
      const playing = current && musicPlayer.isPlaying();
      row.classList.toggle('is-current', current);
      const button = row.querySelector('.song-start');
      const icon = playing ? icons.pause : icons.play;
      if (button.dataset.playing === String(playing)) continue;
      button.dataset.playing = playing;
      button.querySelector('.song-control').innerHTML = icon;
      button.setAttribute('aria-label', (playing ? 'Pause ' : 'Play ') + row.querySelector('.song-name').textContent);
    }
  }

  function render(result, options) {
    musicResume.render(result.musicResume);
    const next = { view, detail, lists: result.musicLists, page: result.musicPage, albums: result.musicAlbums,
      info: result.musicInfo, recent: result.musicRecent };
    const updated = changed('music', [view, detail, query, sort, next]);
    if (options.background && !updated) return;
    data = next;
    if (view === 'home') setPageTotal('music', 0);
    else if (data.page) applyPage('music', data.page);
    const tab = parents[view] || (view === 'recent' ? 'home' : view);
    for (const button of byId('music-nav').children) {
      if (button.dataset.musicView === tab) {
        button.setAttribute('aria-current', 'page');
        const rect = button.getBoundingClientRect();
        const navBox = button.parentElement.getBoundingClientRect();
        if (rect.left < navBox.left || rect.right > navBox.right) button.parentElement.scrollLeft += rect.left - navBox.left - 10;
      } else button.removeAttribute('aria-current');
    }
    search().placeholder = `Search ${(names[view] || (parents[view] ? 'this ' + view : 'music')).toLowerCase()}`;
    const focus = document.activeElement;
    const focusedId = focus.closest('[data-song]')?.dataset.song;
    const selector = focusedId && focus.dataset.songAction
      ? `[data-song="${focusedId}"] [data-song-action="${focus.dataset.songAction}"]` : focus.id === 'music-sort' ? '#music-sort' : '';
    content().innerHTML = view === 'home' ? home() : browse();
    if (selector) content().querySelector(selector)?.focus({ preventScroll: true });
    renderPagination('music');
    playback();
  }

  // Freeze one order across pages, even if a recent play changes the shelf.
  async function resolve(ids, signal, status) {
    const songs = new Map();
    for (let offset = 0; offset < ids.length; offset += 500) {
      const batch = ids.slice(offset, offset + 500);
      const rows = await api('/api/music/resolve', {
        signal, method: 'POST', body: JSON.stringify({ video_ids: batch }),
      });
      signal.throwIfAborted();
      for (const song of rows) songs.set(song.id, song);
      status.firstElementChild.textContent = `Preparing queue · ${(offset + batch.length).toLocaleString()} of ${ids.length.toLocaleString()}`;
    }
    return songs;
  }

  // An interrupted shuffle must never replace a newer playback request.
  async function useSongs(params, { startId, shuffle = false, action = 'play' } = {}) {
    queueRequest?.abort();
    if (startId && musicPlayer.activeId() === startId) return musicPlayer.toggle();
    const controller = queueRequest = new AbortController();
    const { signal } = controller;
    const status = byId('music-load');
    try {
      const loaded = !params ? null : view !== 'home' ? data.page :
        params.view === 'recent' ? data.recent : params.sort === 'newest' ? data.page : null;
      let items = loaded?.items;
      if (action === 'save' || !loaded || items.length !== loaded.total) {
        status.hidden = false;
        status.firstElementChild.textContent = action === 'save' ? 'Selecting songs…' : 'Preparing queue…';
        const saved = params ? null : await api('/api/music/resume?full=true', { signal });
        if (!params && !saved) throw new Error('This queue is no longer available.');
        const ids = saved ? saved.video_ids :
          (await api('/api/music/order?' + new URLSearchParams(params), { signal })).ids;
        signal.throwIfAborted();
        if (action === 'save') {
          if (!ids.length || ids.length > 500) throw new Error('Choose up to 500 songs. Try narrowing your search.');
          return musicEditor.addSongs(ids, songCount(ids) + ' · ' + content().querySelector('h2').textContent, data.lists);
        }
        const songs = await resolve(ids, signal, status);
        signal.throwIfAborted();
        items = ids.map(id => songs.get(id)).filter(Boolean);
        if (saved) {
          if (!songs.has(saved.id)) throw new Error('This song is no longer available.');
          const index = ids.slice(0, saved.index).filter(id => songs.has(id)).length;
          return musicPlayer.resume(items, index, saved.seconds, saved.shuffle, saved.repeat);
        }
      }
      const index = startId ? items.findIndex(item => item.id === startId) : shuffle ? Math.floor(Math.random() * items.length) : 0;
      if (index < 0 || !items.length) throw new Error('Songs changed. Refresh and try again.');
      if (action === 'queue') {
        if (musicPlayer.activeId()) musicPlayer.enqueue(items);
        return;
      }
      musicPlayer.play(items, index, shuffle);
    } catch (error) {
      if (!signal.aborted) {
        toast(error.message, true);
        if (!params) refresh();
      }
    } finally {
      if (queueRequest === controller) status.hidden = true;
    }
  }

  async function flipLike(item) {
    if (!item || likesPending.has(item.id)) return;
    likesPending.add(item.id);
    try {
      const { liked } = await api(`/api/music/likes/${item.id}`, {
        method: 'PUT', body: JSON.stringify({ liked: !item.liked }),
      });
      item.liked = liked;
      window.dispatchEvent(new CustomEvent('musiclike', { detail: { id: item.id, liked } }));
      toast(liked ? 'Saved to Liked songs' : 'Removed from Liked songs');
      if (currentView() === 'music') await refresh();
    } catch (error) { toast(error.message, true); }
    finally { likesPending.delete(item.id); }
  }

  function onClick(event) {
    const button = event.target.closest('button');
    if (!button) return;
    const d = button.dataset;
    if ('musicCancel' in d) { queueRequest?.abort(); return; }
    if ('musicResume' in d) return useSongs(null);
    if (d.musicForget) { queueRequest?.abort(); return musicResume.forget(d.musicForget); }
    if (d.musicView) return go(d.musicView, d.key, d.key === 'newest' ? 'newest' : 'default');
    if ('musicImport' in d) return openMusicImport();
    if ('musicClear' in d) { search().value = ''; search().dispatchEvent(new Event('input')); return; }
    if (!data) return;
    const list = currentList();
    if ('musicNew' in d) return musicEditor.editList();
    if ('editList' in d && list) return musicEditor.editList(list);
    if ('musicPick' in d && list) return musicEditor.pick(list);
    if (d.recentSong) return useSongs({ view: 'recent' }, { startId: Number(d.recentSong) });
    if (d.musicBatch) return useSongs(source(), { action: d.musicBatch });
    if (d.musicPlay) {
      if (d.musicPlay === 'featured' || d.musicPlay === 'shuffle-album') {
        return useSongs({ view: 'album', album: data.albums.items[0].id }, { shuffle: d.musicPlay === 'shuffle-album' });
      }
      return useSongs(view === 'home' ? { sort: 'newest' } : source(), { shuffle: d.musicPlay === 'shuffle' });
    }
    const row = button.closest('[data-song]');
    if (!row) return;
    const item = data.page.items.find(item => item.id === Number(row.dataset.song));
    if (!item) return;
    switch (d.songAction) {
      case 'play': return useSongs(view === 'home' ? { sort: 'newest' } : source(), { startId: item.id });
      case 'like': return flipLike(item);
      case 'add': return musicEditor.add(item, data.lists);
      case 'more': return musicEditor.more(item, list, data.lists);
      case 'up':
      case 'down': return musicEditor.move(item, list, item.playlist_position + (d.songAction === 'up' ? -1 : 1));
    }
  }

  function setup() {
    musicResume.setup();
    byId('music').addEventListener('click', onClick);
    byId('music').addEventListener('error', event => {
      if (event.target.matches?.('img')) event.target.remove();
    }, true);
    content().addEventListener('change', event => {
      if (event.target.id !== 'music-sort') return;
      leave();
      sort = event.target.value;
      resetPage('music');
      syncViewUrl('push');
      refresh();
    });
    search().addEventListener('input', () => {
      leave();
      if (refreshView === 'music') refreshController?.abort();
      if (view === 'home') view = 'all';
      query = search().value;
      resetPage('music');
      syncViewUrl();
      searchDelay = setTimeout(() => refresh(), 180);
    });
    window.addEventListener('musicplayback', playback);
  }

  return { setup, request, render, restore, save, leave, go, art, flipLike };
})();
