// Library browsing and playback. Loaded before app.js, initialized once the shell is ready.
const byId = (id) => document.getElementById(id);
const videoLists = ['videos', 'favorites', 'newVideos', 'recentVideos', 'continuing', 'starred', 'searchResults', 'homeLater', 'later', 'smartItems', 'historyItems', 'albumTracks', 'episodes'];

function visibleVideo(id) {
  const view = currentView();
  if (detailSession?.data) {
    const found = [detailSession.data.video, ...detailSession.data.related].find((item) => item.id === Number(id));
    if (found) return found;
  }
  const active = { 'watch-later': 'later', history: 'historyItems', library: ({ albums: 'albumTracks', series: 'episodes' })[state.libraryMode] || 'videos', favorites: 'favorites', 'new-videos': 'newVideos' }[view];
  const lists = active ? [active] : ['recentVideos', 'continuing', 'starred', 'homeLater', 'smartItems'];
  if (!byId('search-modal').hidden) lists.unshift('searchResults');
  for (const key of lists) {
    if (key === 'historyItems' && state.bookmarks) continue;
    const video = state[key].find((item) => item.id === Number(id));
    if (video) return video;
  }
}

function watchBadge(video) {
  if (video.watched) return `<span class="watched-mark" title="Watched" role="img" aria-label="Watched">${icons.check}</span>`;
  if (!video.position_seconds || !video.playback_duration) return '';
  const percent = Math.min(100, Math.round(video.position_seconds / video.playback_duration * 100));
  return `<span class="play-progress" role="progressbar" aria-label="Watched" aria-valuenow="${percent}"><i style="width:${percent}%"></i></span>`;
}

function timeLeft(video) {
  if (!video.position_seconds || !video.playback_duration) return '';
  return `${formatDuration(video.playback_duration - video.position_seconds)} left`;
}

function renderSpotlight() {
  const target = byId('spotlight');
  const picks = [...state.recentVideos].sort((a, b) =>
    String(b.upload_date || '').localeCompare(String(a.upload_date || ''))).slice(0, 5);
  target.hidden = !picks.length || !state.homeLayout.featured;
  byId('quick-start').hidden = !!picks.length;
  if (target.hidden) { target.replaceChildren(); return; }
  const video = picks.find((item) => item.id === state.featuredId) || picks[0];
  state.featuredId = video.id;
  const index = picks.indexOf(video);
  const position = video.position_seconds;
  const metadata = [creatorButton(video), video.upload_date && formatDate(video.upload_date),
    video.duration_seconds && formatDuration(video.duration_seconds)].filter(Boolean);
  const slideControl = (delta, label, icon) => `<button type="button" class="spot-arrow" aria-label="${label}" data-feature="${picks[(index + delta + picks.length) % picks.length].id}">${icons[icon]}</button>`;
  target.innerHTML = `
    <img class="spot-image" alt="" src="${localThumbnailUrl(video)}" data-fallback="${escapeHtml(video.thumbnail_url || '')}" fetchpriority="high" referrerpolicy="no-referrer" />
    <div class="spot-copy">
      <div class="spot-label">${icons.film} From your library</div>
      <h2 title="${escapeHtml(video.title)}">${escapeHtml(video.title)}</h2>
      <div class="spot-meta">${metadata.join('<i></i>')}</div>
      ${video.summary ? `<p class="spot-synopsis">${escapeHtml(video.summary)}</p>` : ''}
      <div class="spot-actions">
        <a class="open-video primary" data-video="${video.id}" href="${videoHref(video.id)}">${icons.play} ${position ? `Resume at ${formatDuration(position)}` : 'Play now'}</a>
        <button class="spot-details" data-details="${video.id}" aria-label="More info">${icons.info}<span>More info</span></button>
        ${laterButton(video)}
        ${favoriteButton(video)}
      </div>
    </div>
    ${picks.length > 1 ? `<div class="spot-controls">
      ${slideControl(-1, 'Previous feature', 'left')}
      ${picks.map((item, i) => `<button class="spot-dot" aria-label="Feature ${i + 1} of ${picks.length}" aria-pressed="${i === index}" data-feature="${item.id}"></button>`).join('')}
      ${slideControl(1, 'Next feature', 'right')}
    </div>` : ''}`;
}

function updateShelf(track) {
  const max = track.scrollWidth - track.clientWidth;
  const arrows = track.parentElement.querySelector('.shelf-arrows');
  arrows.hidden = max < 2;
  arrows.firstElementChild.disabled = track.scrollLeft < 2;
  arrows.lastElementChild.disabled = track.scrollLeft >= max - 2;
}

function renderShelf(id, title, action, content) {
  const shelf = byId(id);
  const scrollLeft = shelf.querySelector('.shelf-track')?.scrollLeft || 0;
  shelf.hidden = !content;
  if (!content) { shelf.replaceChildren(); return; }
  preserveThumbnailNodes(shelf, () => {
    shelf.innerHTML = `<div class="shelf-heading">
      <h2>${title}</h2>
      <button class="text-button" data-see-all="${action}" aria-label="See all · ${title}">See all ${icons.right}</button>
      <div class="shelf-arrows">
        <button class="icon-button" data-slide="-1" aria-label="Previous · ${title}">${icons.left}</button>
        <button class="icon-button" data-slide="1" aria-label="Next · ${title}">${icons.right}</button>
      </div>
    </div><div class="shelf-track">${content}</div>`;
  });
  const track = shelf.querySelector('.shelf-track');
  track.scrollLeft = scrollLeft;
  track.addEventListener('scroll', () => updateShelf(track), { passive: true });
  updateShelf(track);
}

const homeSections = {
  continue: { id: 'continue-rail', title: 'Continue watching' },
  later: { id: 'later-rail', title: 'Watch later' },
  pinned: { id: 'custom-rails', title: 'Pinned smart shelves' },
  recent: { id: 'recent-rail', title: 'Recently added' },
  episodes: { id: 'episodes-rail', title: 'Next episodes' },
  collections: { id: 'collection-rail', title: 'Collections' },
  favorites: { id: 'favorite-rail', title: 'Favorites' },
};

function customizeHome() {
  const keys = Object.keys(homeSections);
  const draft = { ...state.homeLayout, shelves: [...state.homeLayout.shelves] };
  const enabled = new Set(draft.shelves);
  const order = [...draft.shelves, ...keys.filter((key) => !enabled.has(key))];
  const moves = ['up', 'down'];
  const toggle = (id, name, checked) => `<label class="check-row">
    <input type="checkbox" data-show="${id}" ${checked ? 'checked' : ''}>${name}
  </label>`;
  function rows() {
    return order.map((key, i) => {
      const { title } = homeSections[key];
      return `<div class="home-row">${toggle(key, title, enabled.has(key))}
          ${moves.map((direction) => `<button type="button" class="icon-button"
             data-order="${key}" data-direction="${direction}" aria-label="Move ${title} ${direction}"
             ${(direction === 'up' ? !i : i === order.length - 1) ? 'disabled' : ''}>${icons[direction]}</button>`).join('')}
        </div>`;
    }).join('');
  }

  startCatalogForm({
    title: 'Customize Overview',
    copy: 'Choose what you see and move your favorite shelves to the top. Empty shelves stay hidden.',
    fields: `<div class="layout-options">
      ${toggle('featured', 'Featured titles', draft.featured)}
      <div id="home-order">${rows()}</div>
      ${toggle('activity', 'Library activity and queue', draft.activity)}
      <button id="reset-home" type="button" class="text-button">Restore default layout</button>
      <span class="sr-only" aria-live="polite" id="home-moved"></span>
    </div>`,
    submit: 'Save layout',
    action: async () => {
      draft.shelves = order.filter((key) => enabled.has(key));
      await api('/api/home/layout', { method: 'PUT', body: JSON.stringify(draft) });
      await refresh();
    },
  });
  const targets = byId('home-order');
  targets.parentElement.addEventListener('change', ({ target }) => {
    const key = target.dataset.show;
    if (key === 'activity' || key === 'featured') draft[key] = target.checked;
    else if (target.checked) enabled.add(key);
    else enabled.delete(key);
  });
  targets.addEventListener('click', (event) => {
    const button = event.target.closest('[data-order]');
    if (!button) return;
    const { order: key, direction } = button.dataset;
    const index = order.indexOf(key);
    const next = index + (direction === 'up' ? -1 : 1);
    order.splice(next, 0, ...order.splice(index, 1));
    targets.innerHTML = rows();
    const row = targets.children[next];
    (row.querySelector(`[data-direction="${direction}"]:enabled`) || row.querySelector('button:enabled')).focus();
    byId('home-moved').textContent = `${homeSections[key].title} moved to position ${next + 1} of ${order.length}`;
  });
  byId('reset-home').addEventListener('click', () => {
    draft.featured = draft.activity = true;
    order.splice(0, order.length, ...keys);
    for (const key of keys) enabled.add(key);
    targets.innerHTML = rows();
    targets.parentElement.querySelectorAll('input').forEach((input) => { input.checked = true; });
    byId('home-moved').textContent = 'Default layout restored. Choose Save layout to apply it.';
  });
}

function renderHome() {
  const cards = (videos) => videos.map((video) => videoCard(video, { shelf: true })).join('');
  byId('home-loading').hidden = true;
  byId('customize-home').hidden = false;
  byId('home-activity').hidden = !state.homeLayout.activity && state.recentVideos.length > 0;
  renderSpotlight();
  const rails = byId('home-rails');
  for (const [index, key] of state.homeLayout.shelves.entries()) {
    const target = byId(homeSections[key].id);
    if (rails.children[index] !== target) rails.insertBefore(target, rails.children[index]);
  }
  renderShelf('continue-rail', 'Continue watching', 'in_progress', cards(state.continuing));
  renderShelf('later-rail', 'Watch later', 'watch-later', cards(state.homeLater));
  renderPinned(cards);
  renderShelf('recent-rail', 'Recently added', 'all', state.homeLayout.shelves.includes('recent') ? cards(state.recentVideos) : '');
  renderShelf('episodes-rail', 'Next episodes', 'series', state.nextEpisodes.map(nextEpisodeTile).join(''));
  renderShelf('collection-rail', 'Collections', 'my-collections', state.homeCollections.map(collectionCard).join(''));
  renderShelf('favorite-rail', 'Favorites', 'favorites', cards(state.starred));
  byId('no-shelves').hidden = !state.recentVideos.length || !byId('spotlight').hidden ||
    Boolean(rails.querySelector('.shelf:not([hidden])'));
}

function collectionCard(group) {
  const covers = group.covers.map((video) => `<img alt="" loading="lazy" src="${localThumbnailUrl(video)}" />`);
  return `<button class="collection-card" data-collection="${group.id}">
    <span class="collage covers-${covers.length}">${covers.join('') || icons.stack}
      <small>${icons.stack} ${group.video_count.toLocaleString()}</small>
    </span>
    <strong>${escapeHtml(group.name)}</strong>
    <span>${group.video_count === 1 ? '1 title' : `${group.video_count.toLocaleString()} titles`}
      ${group.duration_seconds ? ` · ${formatDuration(group.duration_seconds)}` : ''}</span>
  </button>`;
}

function renderCollections() {
  const query = byId('collection-search').value.trim().toLocaleLowerCase();
  const groups = state.collections.filter((item) => item.name.toLocaleLowerCase().includes(query));
  renderSmartShelves(query);
  byId('collections-empty').hidden = !!state.collections.length;
  byId('collection-grid').innerHTML = groups.map(collectionCard).join('') ||
    (state.collections.length ? '<p class="muted">No matching collections.</p>' : '');
}

function activeCollection() {
  return state.collections.find((item) => item.id === state.collectionId);
}

function renderLibraryContext() {
  const group = activeCollection();
  const source = state.sourceId;
  renderGroupHeader(group);
  byId('bulk-uncollect').hidden = !group;
  const canPlayMany = state.videos.filter((v) => v.status === 'available').length >= 2;
  byId('play-shown').hidden = !canPlayMany || group?.video_count === state.videos.length;
  byId('play-shown').nextElementSibling.hidden = !canPlayMany;
  for (const [key, active] of [['later', state.filterLater], ['favorite', state.filterFavorite]]) {
    byId('filter-' + key).setAttribute('aria-pressed', String(active));
  }
  updateShelfHint();
  const extra = [state.filterLater, state.filterFavorite, state.includeNotDownloaded, byId('library-creator').value, byId('library-duration').value, byId('library-format').value, byId('library-curation').value, state.selectedTag].filter(Boolean).length;
  byId('filter-toggle').lastElementChild.textContent = extra ? `Filters (${extra})` : 'Filters';
  const filtering = extra || state.creatorId || state.librarySearch.all || state.selectedTag || byId('library-watch').value;
  byId('clear-filters').hidden = !filtering;
  byId('empty-library-copy').textContent = filtering ? 'Try another search or clear the filters.' :
    group ? 'Choose Add titles above to pick something from your library.' :
    'Add a source or scan your existing library.';
  byId('empty-library-browse').hidden = !group && !filtering && !source;
}

function setFiltersOpen(open) {
  byId('more-filters').hidden = !open;
  byId('filter-toggle').setAttribute('aria-expanded', String(open));
  updateShelfHint();
}

function applyLibraryFilters(params) {
  const positiveId = (name) => {
    const id = Number(params.get(name));
    return Number.isSafeInteger(id) && id > 0 ? id : null;
  };
  state.creatorId = positiveId('creator');
  state.collectionId = positiveId('collection');
  state.editShelfId = positiveId('editShelf');
  state.sourceId = positiveId('source');
  state.sourceTitle = '';
  byId('library-sort').querySelector('[value="collection"]').hidden = !state.collectionId;
  state.selectedTag = (params.get('tag') || '').slice(0, 100);
  byId('library-tag').value = state.selectedTag;
  state.includeNotDownloaded = params.has('include');
  state.filterLater = params.has('later');
  state.filterFavorite = params.has('favorite');
  for (const key of ['sort', 'status', 'watch', 'duration', 'creator', 'format', 'curation']) {
    const select = byId(`library-${key}`);
    select.value = params.get(key) || (key === 'sort' && state.collectionId ? 'collection' : '');
    if (select.selectedIndex < 0 || select.selectedOptions[0].hidden) select.selectedIndex = 0;
  }
  setFiltersOpen(Boolean(state.filterLater || state.filterFavorite || state.includeNotDownloaded || state.creatorId || byId('library-duration').value || byId('library-format').value || byId('library-curation').value || state.editShelfId));
  state.selected.clear();
}

function saveLibraryFilters(params) {
  if (state.editShelfId) params.set('editShelf', state.editShelfId);
  if (state.creatorId) params.set('creator', state.creatorId);
  if (state.collectionId) params.set('collection', state.collectionId);
  if (state.sourceId) params.set('source', state.sourceId);
  if (state.selectedTag) params.set('tag', state.selectedTag);
  if (state.includeNotDownloaded) params.set('include', '1');
  if (state.filterLater) params.set('later', '1');
  if (state.filterFavorite) params.set('favorite', '1');
  for (const key of ['watch', 'duration', 'sort', 'status', 'format', 'curation']) {
    const select = byId(`library-${key}`);
    const isDefault = key === 'sort' && state.collectionId ? select.value === 'collection' : select.selectedIndex <= 0;
    if (!isDefault && (key !== 'status' || state.includeNotDownloaded)) params.set(key, select.value);
  }
}

function browseVideos(filters = {}) {
  const params = new URLSearchParams(filters);
  byId('library-tools').hidden = true;
  byId('library-tools-button').setAttribute('aria-expanded', 'false');
  applyLibraryFilters(params);
  resetPage('library');
  state.libraryMode = 'all';
  state.librarySearch.all = params.get('q') || '';
  byId('library-search').value = state.librarySearch.all;
  showView('library');
  renderLibraryMode();
  window.scrollTo(0, 0);
  refresh({ force: true });
}

function goToShelf(name) {
  if (name.startsWith('shelf-')) return openShelf(Number(name.slice(6)));
  if (name === 'series') return browseSeries();
  if (name === 'all') return browseVideos();
  if (name === 'in_progress') return browseVideos({ watch: name, sort: 'played' });
  showView(name);
  refresh({ force: true });
}

let titleEditor = null;
function editTitle(video) {
  if (!video) return;
  if (!playerModal.hidden && !isMiniPlayer()) player.pause();
  titleEditor = { video, focus: document.activeElement };
  byId('title-modal').hidden = false;
  byId('display-title').value = video.title;
  byId('restore-title').hidden = !video.original_title;
  byId('restore-title').title = video.original_title || '';
  byId('display-title').focus();
  byId('display-title').select();
}

function closeTitleEditor() {
  if (!titleEditor || titleEditor.saving) return;
  byId('title-modal').hidden = true;
  titleEditor.focus?.focus();
  titleEditor = null;
}

async function saveTitle(restore) {
  if (!titleEditor || titleEditor.saving) return;
  const { video } = titleEditor;
  const original = video.original_title || video.title;
  const value = byId('display-title').value.trim();
  if (!restore && !value) { byId('display-title').focus(); return; }
  const title = restore || value === original ? null : value;
  titleEditor.saving = true;
  byId('title-form').inert = true;
  try {
    await api(`/api/videos/${video.id}/title`, { method: 'PUT', body: JSON.stringify({ title }) });
  } catch (error) { toast(error.message, true); return; }
  finally {
    byId('title-form').inert = false;
    titleEditor.saving = false;
  }
  if (state.currentVideo?.id === video.id) {
    state.currentVideo.title = title || original;
    state.currentVideo.original_title = title ? original : null;
    byId('player-title').textContent = state.currentVideo.title;
    devicePlayback.update();
    if (isMiniPlayer()) syncMiniPlayer();
    else document.title = `${state.currentVideo.title} — ${window.dwnshelfSite.name}`;
  }
  closeTitleEditor();
  toast(title ? 'Title saved' : 'Original title restored');
  reloadDetails();
  await refresh();
}

let editor = null;
function closeCollectionEditor() {
  if (!editor || editor.saving) return;
  byId('collection-modal').hidden = true;
  editor.focus?.focus();
  editor = null;
}

async function editCollection(ids = [], collection = null, fromQueue = false) {
  const session = { ids, collection, fromQueue, focus: document.activeElement };
  editor = session;
  const selected = ids.length > 0;
  if (!playerModal.hidden && !isMiniPlayer()) player.pause();
  byId('collection-title').textContent = collection ? 'Edit collection' : selected ? 'Add to collection' : 'New collection';
  byId('collection-hint').textContent = selected
    ? `${ids.length} title${ids.length === 1 ? '' : 's'} selected. Choose a collection or create one.`
    : 'Collections are shared by everyone with access to this library.';
  byId('collection-name').value = collection?.name || '';
  byId('collection-description').value = collection?.description || '';
  if (fromQueue) {
    byId('collection-title').textContent = 'Save queue to a collection';
    byId('collection-hint').textContent = `Save the current title and ${ids.length - 1} up next in this order. Existing entries keep their place. Collections are shared.`;
  }
  byId('collection-description-label').hidden = selected;
  byId('collection-label').textContent = selected ? 'New collection name' : 'Collection name';
  byId('collection-save').textContent = collection ? 'Save changes' : selected ? 'Create and add' : 'Create collection';
  const choices = byId('collection-choices');
  choices.replaceChildren();
  byId('collection-modal').hidden = false;
  byId(selected ? 'collection-close' : 'collection-name').focus();
  if (!selected) return;
  choices.textContent = 'Loading collections…';
  try {
    const groups = await api('/api/collections' + (ids.length === 1 ? `?video_id=${ids[0]}` : ''));
    if (session !== editor || editor.saving) return;
    choices.innerHTML = groups.map((group) => `<button type="button" data-membership="${group.id}" data-remove="${Boolean(group.contains_video)}">
      ${group.contains_video ? icons.check : icons.plus}<strong>${escapeHtml(group.name)}</strong>
      <span>${group.contains_video ? 'Remove' : 'Add'}</span></button>`).join('');
    if (!groups.length && document.activeElement === byId('collection-close')) byId('collection-name').focus();
  } catch (error) {
    if (editor === session) choices.textContent = error.message;
  }
}

async function saveCollectionChange(groupId, ids, remove) {
  return api(`/api/collections/${groupId}/videos`, {
    method: 'PUT', body: JSON.stringify({ action: remove ? 'remove' : 'add', video_ids: ids }),
  });
}

async function submitCollection(groupId = null, remove = false) {
  if (!editor || editor.saving) return;
  const { ids, collection, fromQueue } = editor;
  const name = byId('collection-name').value.trim();
  const description = byId('collection-description').value.trim();
  let created = null;
  if (!groupId && !name) { byId('collection-name').focus(); return; }
  editor.saving = true;
  const controls = byId('collection-modal').querySelectorAll('button, input, textarea');
  controls.forEach((element) => { element.disabled = true; });
  try {
    if (groupId) {
      await saveCollectionChange(groupId, ids, remove);
    } else if (collection) {
      await api(`/api/collections/${collection.id}`, { method: 'PATCH', body: JSON.stringify({ name, description }) });
    } else {
      created = await api('/api/collections', { method: 'POST', body: JSON.stringify({ name, description, video_ids: ids }) });
    }
  } catch (error) { toast(error.message, true); return; }
  finally {
    editor.saving = false;
    controls.forEach((element) => { element.disabled = false; });
  }
  closeCollectionEditor();
  if (ids.length && !fromQueue && currentView() === 'library') { state.selected.clear(); renderLibrary(); }
  if (currentView() === 'my-collections') byId('collection-search').value = '';
  reloadDetails();
  toast(fromQueue ? 'Queue saved to collection' : collection ? 'Collection updated' : remove ? 'Removed from collection' : ids.length ? 'Added to collection' : 'Collection created');
  if (created && !ids.length && currentView() === 'my-collections') return browseVideos({ collection: created.id });
  await refresh();
}

function reviewCollectionDeletion() {
  const group = activeCollection();
  if (!group) return;
  showConfirm({
    title: `Delete “${group.name}”?`,
    message: 'All titles and files will stay in your library.',
    acceptLabel: 'Delete collection',
    action: async () => {
      await api(`/api/collections/${group.id}`, { method: 'DELETE' });
      state.collectionId = null;
      state.selected.clear();
      toast('Collection deleted');
      goToShelf('my-collections');
    },
  });
}

let searchFocus = null;
let searchRequest = null;
let searchDelay;
function closeSearch() {
  if (byId('search-modal').hidden) return;
  clearTimeout(searchDelay);
  searchRequest?.abort();
  byId('search-modal').hidden = true;
  searchFocus?.focus();
  searchFocus = null;
}

let searchShelves = [];
function searchMarkup(results) {
  function group(label, items, render) {
    return items.length ? `<section><h3>${label}</h3>${items.map(render).join('')}</section>` : '';
  }
  const link = (data, icon, name, subtitle = '') => `<button type="button" class="search-destination" ${data}>
    <i>${icons[icon]}</i><span><strong>${escapeHtml(name)}</strong>${subtitle ? `<small>${escapeHtml(subtitle)}</small>` : ''}</span>${icons.right}</button>`;
  if (!results) {
    return group('Quick access', [
      ['in_progress', 'history', 'Continue watching'], ['watch-later', 'later', 'Watch later'],
      ['my-collections', 'stack', 'Collections & smart shelves'], ['bookmarks', 'bookmark', 'Your bookmarks'],
    ], ([name, icon, label]) => link(`data-shortcut="${name}"`, icon, label));
  }
  return group('Creators', results.creators, (item) => link(`data-creator-browse="${item.id}"`, 'users', item.name))
    + group('Series', results.series || [], (item) => link(`data-series="${item.id}"`, 'film', item.title, countEpisodes(item.episodes)))
    + group('Albums', results.albums || [], (item) => link(`data-album="${item.id}"`, 'album', item.title, item.artist))
    + group('Collections', results.collections, (item) => link(`data-collection="${item.id}"`, 'stack', item.name))
    + group('Smart shelves', results.shelves, (item) => link(`data-found-shelf="${item.id}"`, 'pin', item.name))
    + group('Tags', results.tags, (tag) => link(`data-tag-browse="${escapeHtml(tag.name)}"`, 'filter', '#' + tag.name))
    + group('Bookmarks', results.bookmarks, (mark) => link(`data-at="${mark.video_id}" data-seconds="${mark.position_ms / 1000}"`,
      'bookmark', mark.label, `${mark.title} · ${formatDuration(mark.position_ms / 1000)}`))
    + group('Titles', results.videos, (video) => `<a class="open-video search-result" data-video="${video.id}" href="${videoHref(video.id)}">
        <img loading="lazy" src="${localThumbnailUrl(video)}" alt="">
        <span><strong>${escapeHtml(video.title)}</strong><small>${escapeHtml(video.creator_name || 'Unknown creator')} · ${timeLeft(video) || formatDuration(video.duration_seconds)}</small></span>
        ${icons.play}</a>`) || '<p class="muted">No matching titles, creators, series, albums, collections, tags or bookmarks.</p>';
}

function quickSearch() {
  clearTimeout(searchDelay);
  searchRequest?.abort();
  const controller = new AbortController();
  searchRequest = controller;
  const query = byId('global-search').value.trim();
  const target = byId('search-results');
  searchShelves = [];
  state.searchResults = [];
  target.scrollTop = 0;
  target.innerHTML = query ? '<p class="muted">Searching…</p>' : searchMarkup();
  if (!query) return;
  searchDelay = setTimeout(async () => {
    try {
      const results = await api(`/api/search?q=${encodeURIComponent(query)}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      state.searchResults = results.videos;
      searchShelves = results.shelves;
      target.innerHTML = searchMarkup(results);
    } catch (error) { if (!controller.signal.aborted) target.textContent = error.message; }
  }, 160);
}

function setupSearch() {
  const input = byId('global-search');
  const results = byId('search-results');
  byId('search-launch').addEventListener('click', showSearch);
  input.addEventListener('input', quickSearch);
  byId('search-close').addEventListener('click', closeSearch);
  byId('global-search-form').addEventListener('submit', (event) => {
    event.preventDefault();
    closeSearch();
    browseVideos({ q: input.value.trim() });
  });
  byId('global-search-form').addEventListener('keydown', (event) => {
    if (!['ArrowUp', 'ArrowDown'].includes(event.key) || event.isComposing) return;
    const entries = [input, ...results.querySelectorAll('a, button')];
    const index = entries.indexOf(event.target);
    if (index < 0) return;
    event.preventDefault();
    entries[(index + (event.key === 'ArrowUp' ? -1 : 1) + entries.length) % entries.length].focus();
  });
  results.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    const { shortcut, foundShelf, at } = button.dataset;
    if (at || shortcut || foundShelf) closeSearch();
    if (shortcut === 'bookmarks') {
      state.bookmarks = true;
      byId('history-search').value = '';
      resetPage('history');
      goToShelf('history');
    } else if (shortcut) goToShelf(shortcut);
    if (foundShelf) {
      const shelf = searchShelves.find((item) => item.id === Number(foundShelf));
      if (shelf) browseVideos(shelf.filters);
    }
  });
  document.addEventListener('keydown', (event) => {
    const shortcut = (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k';
    if (!shortcut && (event.key !== '/' || event.metaKey || event.ctrlKey || event.target.matches('input, textarea, select, [contenteditable]'))) return;
    if (event.altKey || event.isComposing || document.querySelector('.modal-backdrop:not([hidden]), .sidebar.open')) return;
    event.preventDefault();
    showSearch();
  });
}

function showSearch() {
  searchFocus = document.activeElement;
  byId('search-modal').hidden = false;
  byId('global-search').focus();
  byId('global-search').select();
  quickSearch();
}

// Keep menus within the viewport, including the last row of a scrollable table.
function setupVideoMenus() {
  const openMenu = () => document.querySelector('.row-menu[open]');
  function positionMenu(menu) {
    const anchor = menu.querySelector('summary').getBoundingClientRect();
    const box = menu.querySelector('div');
    const topEdge = document.querySelector('.topbar').getBoundingClientRect().bottom + 6;
    const tabs = document.querySelector('.phone-tabs').getBoundingClientRect();
    const bottomEdge = (tabs.height ? tabs.top : innerHeight) - 6;
    const above = anchor.top - topEdge - 4;
    const below = bottomEdge - anchor.bottom - 4;
    if (anchor.top > bottomEdge || anchor.bottom < topEdge) {
      menu.open = false;
      return;
    }
    const upwards = below < box.scrollHeight + 2 && above > below;
    // Keep even the first and last actions clear of fixed navigation on a phone.
    // On small screens use the available space even if the menu covers its trigger.
    const room = innerWidth <= 780 ? bottomEdge - topEdge : Math.max(100, above, below);
    box.style.maxHeight = Math.min(bottomEdge - topEdge, room) + 'px';
    const top = upwards ? anchor.top - box.offsetHeight - 4 : anchor.bottom + 4;
    box.style.top = `${Math.max(topEdge, Math.min(top, bottomEdge - box.offsetHeight))}px`;
    box.style.left = `${Math.min(innerWidth - box.offsetWidth - 8, Math.max(8, anchor.right - box.offsetWidth))}px`;
  }
  document.addEventListener('toggle', (event) => {
    if (event.target.matches('.row-menu[open]')) positionMenu(event.target);
  }, true);
  document.addEventListener('click', (event) => {
    const trigger = event.target.closest('.row-menu > summary')?.closest('details');
    const menu = openMenu();
    if (menu && menu !== trigger) menu.open = false;
    if (!trigger || event.defaultPrevented) return;
    // Native toggle events arrive after the next task. Position before first paint.
    event.preventDefault();
    trigger.open = !trigger.open;
    if (trigger.open) {
      trigger.querySelector('div').scrollTop = 0;
      positionMenu(trigger);
    }
  });
  document.addEventListener('keydown', (event) => {
    const menu = openMenu();
    if (menu && event.key === 'Escape') {
      menu.open = false;
      menu.querySelector('summary').focus();
    }
  });
  const reposition = () => {
    const menu = openMenu();
    if (menu) positionMenu(menu);
  };
  window.addEventListener('resize', reposition);
  window.addEventListener('scroll', reposition, true);
}

function setupLibrary() {
  byId('customize-home').addEventListener('click', customizeHome);
  document.querySelector('[data-customize]').addEventListener('click', customizeHome);
  setupVideoMenus();
  setupSelectionActions();
  byId('player-edit-title').addEventListener('click', () => editTitle(state.currentVideo));
  byId('title-close').addEventListener('click', closeTitleEditor);
  byId('restore-title').addEventListener('click', () => saveTitle(true));
  byId('title-form').addEventListener('submit', (event) => {
    event.preventDefault();
    saveTitle(false);
  });
  setupSearch();
  byId('new-collection').addEventListener('click', () => editCollection());
  byId('collection-search').addEventListener('input', () => { renderCollections(); syncViewUrl(); });
  byId('collection-close').addEventListener('click', closeCollectionEditor);
  byId('collection-form').addEventListener('submit', (event) => {
    event.preventDefault();
    submitCollection();
  });
  byId('bulk-collect').addEventListener('click', () => editCollection([...state.selected]));
  byId('bulk-uncollect').addEventListener('click', async () => {
    if (!activeCollection()) return;
    try {
      await saveCollectionChange(state.collectionId, [...state.selected], true);
      state.selected.clear();
      toast('Removed from collection');
      await refresh();
    } catch (error) { toast(error.message, true); }
  });
  byId('filter-toggle').addEventListener('click', () => setFiltersOpen(byId('more-filters').hidden));
  byId('clear-filters').addEventListener('click', () => {
    const params = {};
    if (state.collectionId) params.collection = state.collectionId;
    if (state.sourceId) params.source = state.sourceId;
    if (state.editShelfId) params.editShelf = state.editShelfId;
    browseVideos(params);
  });
  byId('play-shown').addEventListener('click', () => playList('videos', false));
  document.querySelectorAll('[data-scan]').forEach((button) => button.addEventListener('click', scanLibrary));
  window.addEventListener('resize', () => {
    if (currentView() === 'dashboard') document.querySelectorAll('.shelf-track').forEach(updateShelf);
  });
  document.addEventListener('click', (event) => {
    if (event.target === byId('collection-modal')) closeCollectionEditor();
    if (event.target === byId('title-modal')) closeTitleEditor();
    if (event.target === byId('search-modal')) closeSearch();
    const button = event.target.closest('button');
    if (!button) return;
    const data = button.dataset;
    if (data.feature) {
      const label = button.getAttribute('aria-label');
      state.featuredId = Number(data.feature);
      renderSpotlight();
      byId('spotlight').querySelector(`[aria-label="${label}"]`)?.focus({ preventScroll: true });
    } else if (data.slide) {
      const track = button.closest('.shelf').querySelector('.shelf-track');
      track.scrollBy({ left: Number(data.slide) * track.clientWidth, behavior: hoverPreviewAutoPlay ? 'smooth' : 'instant' });
    } else if (data.seeAll) goToShelf(data.seeAll);
    else if ('series' in data) { closeDetails(); closeSearch(); browseSeries(data.series); }
    else if ('album' in data) { closeDetails(); closeSearch(); browseAlbum(data.album); }
    else if (data.collection) { closeDetails(); closeSearch(); browseVideos({ collection: data.collection }); }
    else if (data.sourceBrowse) browseVideos({ source: data.sourceBrowse, include: '1' });
    else if ('browseAll' in data) browseVideos();
    else if (data.collect) editCollection([Number(data.collect)]);
    else if (data.editTitle) editTitle(visibleVideo(data.editTitle));
    else if (data.membership) submitCollection(Number(data.membership), data.remove === 'true');
    else if (button.id === 'rename-collection') editCollection([], activeCollection());
    else if (button.id === 'delete-collection') reviewCollectionDeletion();
    else if (data.mark) markVideo(Number(data.video), data.mark === 'watched');
  });
  setupPlayback();
}

let playingSession = null;
const pendingSaves = new Map();

function persistPlayback(id, values) {
  // A slow checkpoint must never land after a newer pause, reset or completion.
  const write = () => api(`/api/videos/${id}/playback`, {
    method: 'PUT', keepalive: true, body: JSON.stringify(values),
  });
  const previous = pendingSaves.get(id);
  const saving = (previous ? previous.then(write) : write())
    .then(() => true)
    .catch((error) => { toast(`Could not save playback. ${error.message}`, true); return false; })
    .finally(() => { if (pendingSaves.get(id) === saving) pendingSaves.delete(id); });
  pendingSaves.set(id, saving);
  return saving;
}

function renderWatchAction() {
  const button = byId('player-watched');
  const watched = Boolean(state.currentVideo.watched);
  button.innerHTML = `${icons.check} ${watched ? 'Mark unwatched' : 'Mark watched'}`;
  button.setAttribute('aria-pressed', String(watched));
}

async function markVideo(id, watched) {
  const current = state.currentVideo?.id === id;
  if (current) {
    playingSession.started = false;
    player.pause();
  }
  if (await persistPlayback(id, { watched })) {
    if (state.currentVideo?.id === id) {
      state.currentVideo.watched = watched;
      state.currentVideo.position_seconds = 0;
      renderWatchAction();
    }
    reloadDetails();
    toast(watched ? 'Marked watched' : 'Marked unwatched');
    await refresh();
  }
}

function checkpoint(completed = false) {
  const session = playingSession;
  if (!session?.started || !state.currentVideo) return;
  const { currentTime, duration } = player;
  if (!Number.isFinite(duration) || duration <= 0 || !Number.isFinite(currentTime)) return;
  if (!completed && (currentTime < 0.5 || currentTime >= duration || currentTime === session.savedPosition)) return;
  const values = { watched: completed, position_seconds: completed ? 0 : currentTime, duration_seconds: duration };
  session.savedPosition = currentTime;
  session.savedAt = Date.now();
  if (completed) session.started = false;
  const video = state.currentVideo;
  video.watched = completed;
  video.position_seconds = values.position_seconds;
  video.playback_duration = duration;
  renderWatchAction();
  persistPlayback(video.id, values).then((ok) => {
    if (!ok) session.savedPosition = null;
    else if (completed || player.paused || session !== playingSession) {
      reloadDetails();
      refresh();
    }
  });
}

function releasePlayback() {
  if (!playingSession) return;
  checkpoint(player.ended);
  resetWatch();
  playingSession = null;
  player.pause();
}

function startPlayback(video, queue, autoplay, start, seconds) {
  if (!queue.length) queue = [video];
  playingSession = { queue, seconds, queueLimit: 50, started: false, savedAt: Date.now(), savedPosition: null };
  byId('player-error').hidden = true;
  byId('player-modal').scrollTop = 0;
  document.querySelector('.player-modal').scrollTop = 0;
  document.querySelector('.file-actions').open = false;
  renderWatchAction();
  byId('autoplay').checked = autoplay;
  prepareWatch(video);
  if (start) player.play().catch(() => { /* Native controls remain available. */ });
}

function playNext() {
  const next = playingSession?.queue.slice(1);
  if (next?.length) openPlayer(next[0], next, byId('autoplay').checked, true, undefined, isMiniPlayer());
}

function playFromCard(link) {
  const video = visibleVideo(link.dataset.video);
  if (!video) return;
  const container = link.closest('.shelf-track, #search-results, .library-table, .video-card-grid');
  const links = container?.querySelectorAll('a.open-video[data-video]') || [];
  const ids = [...new Set([...links].map((node) => node.dataset.video))];
  const queue = ids.slice(ids.indexOf(link.dataset.video)).map(visibleVideo).filter(Boolean);
  closeSearch();
  openPlayer(video, queue);
}

function setupPlayback() {
  byId('player-collect').addEventListener('click', () => editCollection([state.currentVideo.id]));
  byId('player-watched').addEventListener('click', () => markVideo(state.currentVideo.id, !state.currentVideo.watched));
  byId('next-video').addEventListener('click', playNext);
  byId('player-restart').addEventListener('click', () => {
    if (!playingSession) return;
    playingSession.started = false;
    state.currentVideo.position_seconds = 0;
    state.currentVideo.watched = false;
    renderWatchAction();
    persistPlayback(state.currentVideo.id, { watched: false }).then(() => refresh());
    player.currentTime = 0;
    player.play().catch(() => {});
    if (!player.paused) playingSession.started = true;
  });
  player.addEventListener('loadedmetadata', () => {
    if (!state.currentVideo) return;
    const position = playingSession?.seconds ?? state.currentVideo.position_seconds;
    if (playingSession) playingSession.seconds = null;
    player.playbackRate = Number(byId('playback-speed').value);
    if (position > 0 && position < player.duration) player.currentTime = position;
    const video = state.currentVideo;
    byId('player-duration').textContent = [
      formatDuration(player.duration), video.upload_date && formatDate(video.upload_date),
      video.file_size_bytes && formatBytes(video.file_size_bytes),
    ].filter(Boolean).join(' · ');
  });
  player.addEventListener('playing', () => {
    if (playingSession) playingSession.started = true;
  });
  player.addEventListener('timeupdate', () => {
    if (!player.paused && playingSession && Date.now() - playingSession.savedAt >= 10000) checkpoint();
  });
  player.addEventListener('pause', () => { if (!player.ended) checkpoint(); });
  player.addEventListener('ended', () => {
    checkpoint(true);
    if (byId('autoplay').checked) playNext();
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) checkpoint(); });
  window.addEventListener('pagehide', () => checkpoint());
}

let selectionAnchor = null;

function selectedTitles() {
  return state.videos.filter((item) => item.status === 'available' && state.selected.has(item.id));
}

function handleRangeSelection(event) {
  const box = event.target.closest('.video-select');
  if (!box || !event.shiftKey || !selectionAnchor) return;
  const boxes = [...byId('library-videos-view').querySelectorAll('.video-select')];
  const anchor = boxes.findIndex((item) => item.dataset.video === selectionAnchor);
  const target = boxes.indexOf(box);
  if (anchor < 0 || target < 0) return;
  for (const item of boxes.slice(Math.min(anchor, target), Math.max(anchor, target) + 1)) {
    item.checked = box.checked;
    if (box.checked) state.selected.add(Number(item.dataset.video));
    else state.selected.delete(Number(item.dataset.video));
  }
}

function handleSelectionChange(event) {
  const checkbox = event.target.closest('.video-select');
  if (!checkbox) return;
  selectionAnchor = checkbox.dataset.video;
  const id = Number(selectionAnchor);
  if (checkbox.checked) state.selected.add(id);
  else state.selected.delete(id);
  updateBulkBar();
}

function updateSelectionActions(count) {
  if (!count) {
    selectionAnchor = null;
    byId('selection-more').open = false;
    return;
  }
  const titles = selectedTitles();
  const length = titles.reduce((total, item) => total + (item.duration_seconds || 0), 0);
  byId('selection-duration').textContent = length && titles.every(item => item.duration_seconds)
    ? ` · ${formatDuration(length)}` : '';
  const remove = titles.every(item => item.saved_at);
  const label = remove ? 'Remove from Watch later' : 'Watch later';
  const later = byId('bulk-later');
  later.title = label;
  later.setAttribute('aria-label', label);
  later.lastElementChild.textContent = label;
  later.dataset.remove = String(remove);
  const more = byId('selection-more');
  more.querySelector('[data-apply-selection="watched"]').hidden = titles.every(item => item.watched);
  more.querySelector('[data-apply-selection="unplayed"]').hidden = !titles.some(item => item.watched || item.position_seconds);
  more.querySelector('[data-apply-selection="favorite"]').hidden = titles.every(item => item.favorite);
  more.querySelector('[data-apply-selection="unfavorite"]').hidden = !titles.some(item => item.favorite);
}

function setupSelectionActions() {
  byId('bulk-play').addEventListener('click', () => playVideos(selectedTitles(), false));
  byId('bulk-enqueue').addEventListener('click', () => {
    if (!isMiniPlayer() || !playingSession) return;
    const queued = new Set(playingSession.queue.map(item => item.id));
    const additions = selectedTitles().filter(item => !queued.has(item.id));
    playingSession.queue.push(...additions);
    renderQueue();
    toast(additions.length ? `Added ${additions.length} to the queue` : 'Already in the queue');
  });
  byId('selection-more').addEventListener('click', (event) => {
    const action = event.target.closest('[data-apply-selection]')?.dataset.applySelection;
    if (!action) return;
    byId('selection-more').querySelector('summary').focus();
    reviewLibraryAction(selectedTitles(), action);
  });
}

function reviewLibraryAction(items, action) {
  const ids = items.map(item => item.id);
  const viewing = action === 'watched' || action === 'unplayed';
  const title = {
    watched: 'Mark watched', unplayed: 'Mark unplayed',
    favorite: 'Add to favorites', unfavorite: 'Remove from favorites',
  }[action];
  const audience = viewing
    ? 'This updates your viewing profile and clears saved playback positions. Bookmarks stay in place.'
    : 'Favorites are shared with everyone who uses this library.';
  startCatalogForm({
    title,
    copy: `${ids.length} ${ids.length === 1 ? 'title' : 'titles'} selected. ${audience}`,
    fields: `<ul class="inbox-review">${items.map(item => `<li><span>${escapeHtml(item.title)}</span>
      <small>${escapeHtml(item.creator_name || 'Unknown creator')}</small></li>`).join('')}</ul>`,
    submit: title,
    action: async () => {
      if (viewing) {
        if (ids.includes(state.currentVideo?.id)) player.pause();
        await Promise.all(ids.map(id => pendingSaves.get(id)));
      }
      await api('/api/library/selection', { method: 'PUT', body: JSON.stringify({ action, video_ids: ids }) });
      if (ids.includes(state.currentVideo?.id)) {
        if (viewing) {
          playingSession.started = false;
          playingSession.savedPosition = null;
          state.currentVideo.position_seconds = 0;
          state.currentVideo.watched = action === 'watched';
          renderWatchAction();
        } else {
          const favorite = state.currentVideo.favorite = action === 'favorite';
          const button = byId('player-favorite-button');
          button.classList.toggle('active', favorite);
          button.setAttribute('aria-pressed', String(favorite));
          button.lastElementChild.textContent = favorite ? 'Favorited' : 'Favorite';
        }
      }
      if (playingSession) {
        for (const entry of playingSession.queue) {
          if (!ids.includes(entry.id)) continue;
          if (viewing) Object.assign(entry, { position_seconds: 0, watched: action === 'watched' });
          else entry.favorite = action === 'favorite';
        }
      }
      state.selected.clear();
      updateBulkBar();
      toast(viewing ? 'Watch status updated' : 'Favorites updated');
      await refresh();
    },
  });
}
