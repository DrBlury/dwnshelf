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

function featuredTitles() {
  const recent = [...state.recentVideos].sort((a, b) =>
    String(b.upload_date || '').localeCompare(String(a.upload_date || '')));
  // Keep the newest two, then offer one distinct pick per visible personal shelf.
  const picks = new Map();
  const add = (items, label = 'From your library', icon = 'film') => {
    const video = items.find(item => !picks.has(item.id));
    if (video) picks.set(video.id, { video, label, icon });
  };
  add(recent);
  add(recent);
  add(state.continuing, 'Continue watching', 'history');
  add(state.homeLater, 'Watch later', 'later');
  add(state.starred, 'From your favorites', 'star');
  for (const item of recent) {
    if (picks.size >= 5) break;
    add([item]);
  }
  return [...picks.values()];
}

function renderSpotlight() {
  const target = byId('spotlight');
  const picks = featuredTitles();
  target.hidden = !picks.length || !state.homeLayout.featured;
  byId('quick-start').hidden = !!picks.length;
  byId('home-feature').hidden = !picks.length;
  if (target.hidden) { target.replaceChildren(); return; }
  const index = Math.max(0, picks.findIndex(item => item.video.id === state.featuredId));
  const { video, label, icon } = picks[index];
  state.featuredId = video.id;
  const position = video.position_seconds;
  const playLabel = position ? `Resume at ${formatDuration(position)}` : video.audio_format ? 'Listen now' : 'Play now';
  const metadata = [creatorButton(video), video.upload_date && formatDate(video.upload_date),
    timeLeft(video) || (video.duration_seconds && formatDuration(video.duration_seconds))].filter(Boolean);
  const slideControl = (delta, label, icon) => `<button type="button" class="spot-arrow" aria-label="${label}" data-feature="${picks[(index + delta + picks.length) % picks.length].video.id}">${icons[icon]}</button>`;
  target.innerHTML = `
    <img class="spot-image" alt="" src="${localThumbnailUrl(video)}" data-fallback="${escapeHtml(video.thumbnail_url || '')}" fetchpriority="high" referrerpolicy="no-referrer" />
    <div class="spot-copy">
      <div class="spot-label">${icons[icon]} ${label}</div>
      <h2 aria-live="polite" title="${escapeHtml(video.title)}">${escapeHtml(video.title)}</h2>
      <div class="spot-meta">${metadata.join('<i></i>')}</div>
      ${video.summary ? `<p class="spot-synopsis">${escapeHtml(video.summary)}</p>` : ''}
      <div class="spot-actions">
        <a class="open-video primary" data-video="${video.id}" href="${videoHref(video.id)}">${icons.play} ${playLabel}</a>
        <button class="spot-details" data-details="${video.id}" aria-label="More info">${icons.info}<span>More info</span></button>
        ${laterButton(video)}
        ${favoriteButton(video)}
      </div>
    </div>
    ${picks.length > 1 ? `<div class="spot-controls">
      ${slideControl(-1, 'Previous feature', 'left')}
      ${picks.map((item, i) => `<button class="spot-dot" aria-label="Feature ${i + 1} of ${picks.length}" aria-pressed="${i === index}" title="${escapeHtml(item.video.title)}" data-feature="${item.video.id}"></button>`).join('')}
      ${slideControl(1, 'Next feature', 'right')}
    </div>` : ''}`;
}

function setupHomeNavigation() {
  const spot = byId('spotlight');
  const hasModifier = event => event.altKey || event.ctrlKey || event.metaKey || event.shiftKey;
  function step(direction, focus = false) {
    const arrow = spot.querySelector(direction > 0 ? '.spot-arrow:last-child' : '.spot-arrow:first-child');
    if (!arrow) return;
    state.featuredId = Number(arrow.dataset.feature);
    renderSpotlight();
    if (focus) spot.querySelector('.spot-dot[aria-pressed="true"]').focus({ preventScroll: true });
  }
  spot.addEventListener('keydown', event => {
    if (hasModifier(event) || !['ArrowRight', 'ArrowLeft'].includes(event.key)) return;
    event.preventDefault();
    step(event.key === 'ArrowRight' ? 1 : -1, true);
  });
  let origin;
  spot.addEventListener('touchstart', event => {
    origin = event.touches.length === 1 && !event.target.closest('button, a') ? event.touches[0] : null;
  }, { passive: true });
  spot.addEventListener('touchcancel', () => { origin = null; });
  spot.addEventListener('touchend', event => {
    if (!origin) return;
    const dx = event.changedTouches[0].clientX - origin.clientX;
    const dy = event.changedTouches[0].clientY - origin.clientY;
    origin = null;
    if (Math.abs(dx) > Math.max(50, Math.abs(dy) * 2)) step(dx < 0 ? 1 : -1);
  }, { passive: true });
  byId('home-rails').addEventListener('keydown', event => {
    if (hasModifier(event) || event.target.closest('.row-menu')) return;
    const card = event.target.closest('.shelf-track > *');
    if (!card) return;
    const track = card.parentElement;
    const next = {
      ArrowRight: card.nextElementSibling, ArrowLeft: card.previousElementSibling,
      Home: track.firstElementChild, End: track.lastElementChild,
    }[event.key];
    if (!(next instanceof HTMLElement)) return;
    const target = next.matches('button') ? next : next.querySelector('a, button');
    if (!target) return;
    event.preventDefault();
    target.focus({ preventScroll: true });
    next.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  });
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
  byId('library-mix').hidden = !state.videos.some(video => video.status === 'available');
  for (const [key, active] of [['later', state.filterLater], ['favorite', state.filterFavorite]]) {
    byId('filter-' + key).setAttribute('aria-pressed', String(active));
  }
  updateShelfHint();
  const extra = [state.filterLater, state.filterFavorite, state.includeNotDownloaded, byId('library-creator').value, byId('library-duration').value, byId('library-format').value, byId('library-curation').value, state.selectedTag].filter(Boolean).length;
  byId('filter-toggle').lastElementChild.textContent = extra ? `Filters (${extra})` : 'Filters';
  const filtering = extra || state.creatorId || state.librarySearch.all || state.selectedTag || byId('library-watch').value;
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
  if (state.collectionId !== positiveId('collection') || state.sourceId !== positiveId('source')) {
    state.selected.clear();
  }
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
  setFiltersOpen(Boolean(state.editShelfId || state.includeNotDownloaded));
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
  if (musicPlayer.activeId()) {
    musicPlayer.updateTrack({ id: video.id, title: title || original, original_title: title ? original : null });
  } else if (state.currentVideo?.id === video.id) {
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

// Keep menus within the viewport, including the last row of a scrollable table.
function setupVideoMenus() {
  const openMenu = () => document.querySelector('.row-menu[open]');
  function positionMenu(menu) {
    const anchor = menu.querySelector('summary').getBoundingClientRect();
    const box = menu.querySelector('div');
    const topEdge = document.querySelector('.topbar').getBoundingClientRect().bottom + 6;
    const tabs = document.querySelector('.phone-tabs').getBoundingClientRect();
    const dock = musicPlayer.activeId() && isMiniPlayer() && playerModal.getBoundingClientRect();
    const bottomEdge = (dock ? dock.top : tabs.height ? tabs.top : innerHeight) - 6;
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
  setupHomeNavigation();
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
  if (musicPlayer.activeId()) return musicPlayer.next();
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
    player.playbackRate = musicPlayer.activeId() ? 1 : Number(byId('playback-speed').value);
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
    if (sleepTimer.stopAfterTitle()) return;
    if (musicPlayer.activeId()) return musicPlayer.finished();
    if (byId('autoplay').checked) playNext();
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) checkpoint(); });
  window.addEventListener('pagehide', () => checkpoint());
}
