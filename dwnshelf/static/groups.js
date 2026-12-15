// Browsing a channel or collection never changes the underlying files.
function renderGroupHeader(group) {
  const panel = byId('library-context');
  const creator = state.creators.find((item) => item.id === state.creatorId);
  const channel = !state.collectionId && !state.sourceId && creator;
  panel.hidden = state.libraryMode !== 'all' || !(state.collectionId || state.sourceId || channel);
  if (panel.hidden) return;
  const title = group?.name || (state.sourceId ? state.sourceTitle || 'Source' : channel?.name || 'Collection unavailable');
  const parent = state.collectionId ? 'Collections' : state.sourceId ? 'Sources' : 'Creators';
  const back = state.collectionId ? 'data-see-all="my-collections"' : state.sourceId ? 'data-see-all="sources"' : 'data-show-creators';
  const count = group?.video_count ?? channel?.available_count;
  const meta = [];
  if (count != null) meta.push(`${count.toLocaleString()} ${count === 1 ? 'title' : 'titles'}`);
  if (group?.duration_seconds) meta.push(formatDuration(group.duration_seconds));
  if (channel) meta.push(...creatorPlatforms(channel));
  const cover = group ? group.covers[0] : channel?.cover || (!state.collectionId && state.videos.find((item) => item.status === 'available'));
  const art = cover ? `<img data-cover src="${localThumbnailUrl(cover)}" alt="">` : icons[group ? 'stack' : 'film'];
  panel.innerHTML = `<div class="group-info">
      <span class="group-cover">${art}</span>
      <div class="group-copy">
        <button class="text-button" ${back}>${icons.left} ${parent}</button>
        <h2>${escapeHtml(title)}</h2>
        ${meta.length ? `<span>${escapeHtml(meta.join(' · '))}</span>` : ''}
        ${group?.description ? `<p>${escapeHtml(group.description)}</p>` : ''}
      </div>
    </div>
    <div class="group-actions">
      ${group ? `
        ${count ? `<button type="button" class="primary" data-play-group>${icons.play} Play all</button>` : ''}
        <button type="button" class="${count ? 'secondary' : 'primary'}" data-add-group>${icons.plus} Add titles</button>
        ${count > 1 ? `<button type="button" class="secondary" data-arrange-group>${icons.list} Arrange</button>` : ''}
        <button class="icon-button" id="rename-collection" title="Edit collection" aria-label="Edit collection">${icons.edit}</button>
        <button class="icon-button" id="delete-collection" title="Delete collection…" aria-label="Delete collection">${icons.trash}</button>` :
        '<button class="secondary" data-browse-all>All media</button>'}
    </div>`;
}

// Load by collection order independent of the current Library page or filters.
async function playCollection(group, button) {
  button.disabled = true;
  const queue = new Map();
  try {
    let offset = 0;
    while (true) {
      const params = new URLSearchParams({ status: 'available', collection_id: group.id,
        sort: 'collection', paginated: 'true', limit: 500, offset });
      const { items, total } = await api(`/api/videos?${params}`);
      if (currentView() !== 'library' || state.collectionId !== group.id || (!playerModal.hidden && !isMiniPlayer())) return;
      for (const item of items) queue.set(item.id, item);
      offset += items.length;
      if (!items.length || offset >= total) break;
      button.textContent = `${offset.toLocaleString()} of ${total.toLocaleString()}`;
    }
    if (!queue.size) toast('No playable titles remain in this collection.');
    else playVideos([...queue.values()], false);
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.innerHTML = `${icons.play} Play all`;
  }
}

function collectionPicker(group, arranging) {
  if (catalogForm) return;
  const selected = new Set();
  const limit = 24;
  let offset = 0;
  let changed = false;
  let updating = false;
  let controller;
  let timer;
  startCatalogForm({
    title: arranging ? `Arrange ${group.name}` : `Add to ${group.name}`,
    copy: arranging ? 'The first title supplies the cover. Drag rows or use the arrows. Changes save immediately.' :
      'Select titles in playback order. Titles already in this collection are hidden.',
    fields: `<div class="pick-videos">
      ${arranging ? '' : '<input type="search" id="pick-query" aria-label="Find titles" placeholder="Search title, creator or ID" maxlength="200">'}
      <div class="pick-list" id="pick-list"></div>
      <div class="pick-paging">
        <span role="status" id="pick-status"></span>
        <button type="button" class="icon-button" data-pick-page="-1" aria-label="Previous titles" disabled>${icons.left}</button>
        <button type="button" class="icon-button" data-pick-page="1" aria-label="Next titles" disabled>${icons.right}</button>
      </div></div>`,
    submit: arranging ? 'Done' : 'Add titles',
    action: async () => {
      if (arranging) return;
      if (!selected.size) throw new Error('Choose at least one title.');
      await saveCollectionChange(group.id, [...selected], false);
      changed = true;
      toast(`Added ${selected.size} ${selected.size === 1 ? 'title' : 'titles'} to ${group.name}`);
    },
    onClose: () => {
      clearTimeout(timer);
      controller?.abort();
      if (changed) refresh({ force: true });
    },
  });
  const form = byId('catalog-form');
  const submit = form.querySelector('[type="submit"]');
  const list = byId('pick-list');
  const status = byId('pick-status');
  const previous = form.querySelector('[data-pick-page="-1"]');
  const next = form.querySelector('[data-pick-page="1"]');
  const query = byId('pick-query');
  const error = byId('catalog-error');
  if (arranging) byId('catalog-cancel').hidden = true;
  else submit.disabled = true;

  function row(video, index, total) {
    const title = escapeHtml(video.title);
    const description = [video.creator_name, formatDuration(video.duration_seconds)].filter(Boolean);
    const preview = `<img alt="" data-cover loading="lazy" src="${localThumbnailUrl(video)}">
      <span class="pick-title"><strong>${title}</strong><small>${escapeHtml(description.join(' · '))}</small></span>`;
    if (!arranging) {
      return `<label class="pick-row">${preview}<input type="checkbox" value="${video.id}" ${selected.has(video.id) ? 'checked' : ''}></label>`;
    }
    const position = index + offset + 1;
    return `<div class="arrange-row" draggable="true" data-id="${video.id}" data-position="${position}">
      <span class="pick-number">${position}</span>${preview}
      <div class="pick-actions">
        <button type="button" class="icon-button" data-move="first" title="Move to first" aria-label="Make ${title} the cover" ${position === 1 ? 'disabled' : ''}>${icons.first}</button>
        <button type="button" class="icon-button" data-move="up" title="Move up" aria-label="Move ${title} up" ${position === 1 ? 'disabled' : ''}>${icons.up}</button>
        <button type="button" class="icon-button" data-move="down" title="Move down" aria-label="Move ${title} down" ${position === total ? 'disabled' : ''}>${icons.down}</button>
      </div></div>`;
  }

  async function load(focusId, direction) {
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    const params = new URLSearchParams({ paginated: 'true', status: 'available', offset, limit });
    if (arranging) {
      params.set('collection_id', group.id);
      params.set('sort', 'collection');
    } else {
      params.set('exclude_collection_id', group.id);
      params.set('q', query.value.trim());
    }
    previous.disabled = next.disabled = true;
    list.setAttribute('aria-busy', 'true');
    status.textContent = 'Loading…';
    try {
      const { items, total } = await api(`/api/videos?${params}`, { signal });
      if (signal.aborted) return;
      if (offset > 0 && !items.length) {
        offset = 0;
        return load();
      }
      list.innerHTML = items.map((item, index) => row(item, index, total)).join('') ||
        `<p class="muted">${query?.value ? 'No matching titles.' : 'No titles available.'}</p>`;
      previous.disabled = !offset;
      next.disabled = offset + items.length >= total;
      status.textContent = total ? `${offset + 1}–${offset + items.length} of ${total}` : '';
      const moved = focusId && list.querySelector(`[data-id="${focusId}"]`);
      if (moved) {
        const button = moved.querySelector(`[data-move="${direction}"]:enabled`) || moved.querySelector(':enabled');
        button?.focus({ preventScroll: true });
        moved.scrollIntoView({ block: 'nearest' });
      } else list.scrollTop = 0;
    } catch (reason) {
      if (!signal.aborted) status.textContent = reason.message;
    } finally {
      if (!signal.aborted) list.removeAttribute('aria-busy');
    }
  }

  async function move(id, position, direction) {
    if (updating || !id || !position) return;
    updating = true;
    list.inert = true;
    error.hidden = true;
    try {
      await api(`/api/collections/${group.id}/videos/${id}`, { method: 'PATCH', body: JSON.stringify({ position }) });
      changed = true;
      if (!list.isConnected) { refresh(); return; }
      offset = Math.floor((position - 1) / limit) * limit;
      list.inert = false;
      await load(id, direction);
    } catch (reason) {
      error.textContent = reason.message;
      error.hidden = false;
    } finally {
      updating = false;
      list.inert = false;
    }
  }

  let dragged;
  list.addEventListener('dragstart', (event) => {
    dragged = event.target.closest('.arrange-row');
    if (!dragged) return;
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', dragged.dataset.id);
  });
  list.addEventListener('dragover', (event) => {
    const target = event.target.closest('.arrange-row');
    if (!target || !dragged) return;
    event.preventDefault();
    list.querySelector('.drop-here')?.classList.remove('drop-here');
    target.classList.add('drop-here');
  });
  list.addEventListener('dragend', () => {
    dragged = null;
    list.querySelector('.drop-here')?.classList.remove('drop-here');
  });
  list.addEventListener('drop', (event) => {
    event.preventDefault();
    const target = event.target.closest('.arrange-row');
    if (target && dragged && target !== dragged) move(dragged.dataset.id, Number(target.dataset.position), 'up');
  });
  list.addEventListener('click', (event) => {
    const direction = event.target.closest('[data-move]')?.dataset.move;
    if (!direction) return;
    const { id, position } = event.target.closest('.arrange-row').dataset;
    move(id, direction === 'first' ? 1 : Number(position) + (direction === 'up' ? -1 : 1), direction);
  });
  list.addEventListener('change', ({ target }) => {
    const id = Number(target.value);
    if (target.checked && selected.size === 500) {
      target.checked = false;
      status.textContent = 'Add up to 500 titles at a time.';
      return;
    }
    if (target.checked) selected.add(id);
    else selected.delete(id);
    submit.disabled = !selected.size;
    submit.textContent = selected.size ? `Add ${selected.size} selected` : 'Add titles';
  });
  for (const button of [previous, next]) {
    button.addEventListener('click', () => {
      if (updating) return;
      offset += Number(button.dataset.pickPage) * limit;
      load();
    });
  }
  query?.addEventListener('input', () => {
    controller?.abort();
    clearTimeout(timer);
    offset = 0;
    timer = setTimeout(load, 180);
  });
  load();
}

function setupGroups() {
  byId('album-content').addEventListener('click', event => {
    const button = event.target.closest('[data-album-action]');
    if (button) startAlbum(button);
  });
  byId('library-context').addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    const group = activeCollection();
    if ('showCreators' in button.dataset) setLibraryMode('creators');
    if (!group) return;
    if ('playGroup' in button.dataset) playCollection(group, button);
    if ('addGroup' in button.dataset) collectionPicker(group, false);
    if ('arrangeGroup' in button.dataset) collectionPicker(group, true);
  });
}

// Albums reflect file tags. Collections stay independently editable.
function browseAlbum(id) {
  state.albumId = id || null;
  state.albumPage = null;
  state.albumTracks = [];
  state.libraryMode = 'albums';
  state.librarySearch.albums = byId('library-search').value = '';
  state.selected.clear();
  resetPage('albums');
  showView('library');
  renderLibraryMode();
  window.scrollTo(0, 0);
  refresh({ force: true });
}

function albumArt(album) {
  const url = localThumbnailUrl({ id: album.cover_id, thumbnail_version: album.thumbnail_version });
  return `<span class="album-art">${icons.album}<img src="${url}" alt="" data-cover loading="lazy"
    data-thumbnail-key="album:${album.cover_id}:${album.thumbnail_version}"></span>`;
}

function renderAlbums() {
  const target = byId('album-content');
  const page = state.albumPage;
  const detail = !!state.albumId;
  const back = `<button type="button" class="text-button" data-album="">${icons.left} All albums</button>`;
  if (!page || detail !== ('album' in page) || (page.album && page.album.id !== state.albumId)) {
    target.innerHTML = '<p class="muted" role="status">Loading albums…</p>';
    return;
  }
  renderPagination('albums');
  document.querySelector('[data-pagination="albums"]').hidden = page.total <= state.pagination.albums.size;
  const empty = (title, help) => `<div class="panel empty-state">${icons.album}<h3>${title}</h3><p>${help}</p></div>`;
  if (!detail) {
    if (!page.total) {
      target.innerHTML = state.librarySearch.albums ?
        empty('No matching albums', 'Try another artist or album name.') :
        empty('No albums yet', 'Scan music with album and artist tags. Tracks will appear here in disc and track order.');
      return;
    }
    preserveThumbnailNodes(target, () => {
      target.innerHTML = `<div class="album-grid">${page.items.map(item => `
        <button type="button" data-album="${item.id}" class="album-tile">
          ${albumArt(item)}
          <strong>${escapeHtml(item.title)}</strong>
          <span>${escapeHtml(item.artist)}${item.year ? ' · ' + item.year : ''}</span>
        </button>`).join('')}</div>`;
    });
    return;
  }
  const album = page.album;
  if (!album) {
    target.innerHTML = back + empty('Album unavailable', 'The album may have changed since your last scan.');
    return;
  }
  const facts = [album.year, album.discs > 1 && `${album.discs} discs`,
    `${album.tracks} ${album.tracks === 1 ? 'track' : 'tracks'}`, album.duration_seconds && formatDuration(album.duration_seconds)];
  let disc;
  const tracks = page.items.map((item, index) => {
    const heading = disc !== item.disc && (album.discs > 1 || item.disc > 1) ?
      `<h3>Disc ${item.disc}</h3>` : '';
    disc = item.disc;
    const name = escapeHtml(item.title);
    const art = item.audio_format ? '' :
      `<img src="${localThumbnailUrl(item)}" alt="" data-cover loading="lazy" data-thumbnail-key="track:${item.id}:${item.thumbnail_version}">`;
    return `${heading}<div class="album-track">
      <button class="track-play" type="button" data-album-action="track" data-track="${item.id}" title="Play ${name}">
        <span class="sr-only">Play </span>
        <span class="track-number">${item.track || pageOffset('albums') + index + 1}</span>${icons.play}${art}
        <span class="track-copy"><strong>${name}</strong><small>${escapeHtml(item.creator_name || album.artist)}</small></span>
      </button>
      <span class="track-format">${escapeHtml(item.media_format?.toUpperCase() || '')}</span>
      <span class="track-duration">${timeLeft(item) || formatDuration(item.duration_seconds)}</span>
      <button class="icon-button" data-append-video="${item.id}" title="Add to queue" aria-label="Add ${name} to queue">${icons.plus}</button>
      <button class="icon-button" data-details="${item.id}" title="Track details" aria-label="Details for ${name}">${icons.info}</button>
    </div>`;
  }).join('');
  preserveThumbnailNodes(target, () => {
    target.innerHTML = `<section class="album-release">
      <div class="album-header">
        <div class="album-backdrop" aria-hidden="true"><img alt="" data-cover
          src="${localThumbnailUrl({ id: album.cover_id, thumbnail_version: album.thumbnail_version })}"></div>
        ${albumArt(album)}
        <div>${back}
          <h2>${escapeHtml(album.title)}</h2>
          <strong>${escapeHtml(album.artist)}</strong>
          <p>${facts.filter(Boolean).join(' · ')}</p>
          <div class="button-row">
            <button type="button" class="primary" data-album-action="play">${icons.play}Play album</button>
            ${album.tracks > 1 ? `<button type="button" class="secondary" data-album-action="shuffle">${icons.shuffle}Shuffle</button>` : ''}
            ${album.tracks <= 500 ? `<button type="button" class="icon-button" data-album-action="collect" title="Add album to collection" aria-label="Add album to collection">${icons.stack}</button>` : ''}
          </div>
        </div>
      </div>
      <div class="album-tracks">${tracks || empty('No matching tracks', 'Try another track name or clear the search.')}</div>
    </section>`;
  });
}

async function startAlbum(button) {
  const id = state.albumId;
  const action = button.dataset.albumAction;
  const tracks = new Map();
  button.disabled = true;
  try {
    let offset = 0;
    while (true) {
      const result = await api(`/api/albums?album=${id}&limit=500&offset=${offset}`);
      if (state.albumId !== id || currentView() !== 'library' || state.libraryMode !== 'albums'
          || !button.isConnected || (!playerModal.hidden && !isMiniPlayer())) return;
      for (const track of result.items) tracks.set(track.id, track);
      offset += result.items.length;
      if (!result.items.length || offset >= result.total) break;
    }
    if (!tracks.size) return toast('This album is no longer available.', true);
    if (action === 'collect') return editCollection([...tracks.keys()]);
    const items = [...tracks.values()];
    if (action !== 'track') return playVideos(items, action === 'shuffle');
    const chosen = tracks.get(Number(button.dataset.track));
    if (chosen) openPlayer(chosen, items.slice(items.indexOf(chosen)), true);
    else toast('This track is no longer available.', true);
  } catch (error) {
    toast(error.message, true);
  } finally { button.disabled = false; }
}
