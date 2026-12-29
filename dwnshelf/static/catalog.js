// Library details, curation and viewer-owned lists.
let detailSession = null;
let catalogForm = null;

function startCatalogForm({ title, copy, fields, submit, action, focus, onClose }) {
  if (catalogForm) return;
  const form = byId('catalog-form');
  catalogForm = { action, onClose, focus: document.activeElement };
  byId('catalog-heading').textContent = title;
  byId('catalog-copy').textContent = copy;
  form.innerHTML = `${fields}<p id="catalog-error" role="alert" hidden></p>
    <div class="button-row"><button type="submit" class="primary">${submit}</button>
    <button type="button" class="secondary" id="catalog-cancel">Cancel</button></div>`;
  byId('catalog-cancel').addEventListener('click', closeCatalogForm);
  byId('catalog-modal').hidden = false;
  form.querySelector(focus || 'input, textarea, select, button').focus();
}

function closeCatalogForm() {
  if (!catalogForm || catalogForm.saving) return;
  byId('catalog-modal').hidden = true;
  byId('catalog-form').replaceChildren();
  catalogForm.focus?.focus({ preventScroll: true });
  catalogForm.onClose?.();
  catalogForm = null;
}

async function submitCatalogForm(event) {
  event.preventDefault();
  if (!catalogForm || catalogForm.saving) return;
  const session = catalogForm;
  session.saving = true;
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form));
  form.inert = true;
  byId('catalog-error').hidden = true;
  try {
    await session.action(data);
  } catch (error) {
    byId('catalog-error').textContent = error.message;
    byId('catalog-error').hidden = false;
  } finally {
    form.inert = false;
    session.saving = false;
  }
  if (byId('catalog-error').hidden) closeCatalogForm();
  else form.querySelector('input, textarea, select, button')?.focus();
}

function laterButton(video, labeled = false) {
  const saved = Boolean(video.saved_at);
  const title = saved ? (labeled ? 'Saved · Remove from Watch later' : 'Remove from Watch later') : 'Watch later';
  return `<button type="button" class="later-action${labeled ? ' secondary' : ''}" aria-label="${title}" title="${title}"
    aria-pressed="${saved}" data-later="${video.id}" data-saved="${saved}">${icons.later}${labeled ? (saved ? 'Saved' : 'Watch later') : ''}</button>`;
}

async function changeLater(ids, saved, button) {
  if (button.disabled || !ids.length) return;
  button.disabled = true;
  try {
    await api('/api/watch-later', { method: 'PUT', body: JSON.stringify({ video_ids: ids, saved }) });
    if (ids.includes(state.currentVideo?.id)) {
      state.currentVideo.saved_at = saved ? new Date().toISOString() : null;
      byId('player-later').innerHTML = laterButton(state.currentVideo, true);
    }
    if (button.id === 'bulk-later') state.selected.clear();
    toast(saved ? 'Saved to Watch later' : 'Removed from Watch later');
    reloadDetails();
    await refresh();
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
}

function renderLater() {
  const grid = byId('later-grid');
  const empty = byId('later-empty');
  document.querySelector('[data-page="watch-later"] .button-row').hidden = !state.later.length;
  document.querySelector('[data-shuffle="later"]').hidden = state.later.length < 2;
  empty.hidden = !!state.later.length;
  empty.innerHTML = byId('later-search').value ? '<h3>No matching titles</h3><p>Try a different title or creator.</p>' :
    `${icons.later}<h3>Save something for later</h3><p>Choose Watch later on any title to find it here.</p>
    <button class="secondary" data-browse-all>Browse library</button>`;
  preserveThumbnailNodes(grid, () => {
    grid.innerHTML = state.later.map((video) => videoCard(video, { actions: true })).join('');
  });
  renderPagination('later');
}

function bookmarkRow(bookmark, showVideo) {
  const time = formatDuration(bookmark.position_ms / 1000);
  const action = showVideo ? `data-at="${bookmark.video_id}" data-seconds="${bookmark.position_ms / 1000}"`
    : `data-seek="${bookmark.position_ms / 1000}"`;
  return `<div class="moment">
    <button class="moment-main" ${action}>
      ${showVideo ? `<img data-cover loading="lazy" alt="" src="${localThumbnailUrl({ id: bookmark.video_id, thumbnail_version: bookmark.thumbnail_version })}"/>` : ''}
      <span class="moment-time">${time}</span>
      <span class="moment-copy"><strong>${escapeHtml(bookmark.label)}</strong>
        ${showVideo ? `<small>${escapeHtml(bookmark.title)}</small>` : ''}</span>
    </button>
    <button class="icon-button" data-rename-moment="${bookmark.id}" title="Rename bookmark" aria-label="Rename bookmark">${icons.edit}</button>
    <button class="icon-button" data-delete-moment="${bookmark.id}" title="Delete bookmark" aria-label="Delete bookmark">${icons.trash}</button>
  </div>`;
}

function renderHistory() {
  document.querySelectorAll('[data-history]').forEach((tab) => {
    const active = tab.dataset.history === state.historyTab;
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-pressed', String(active));
  });
  byId('history-search').placeholder = state.bookmarks ? 'Find a bookmark or title' : 'Search history';
  byId('history-search').setAttribute('aria-label', byId('history-search').placeholder);
  const timeline = byId('history-list');
  const items = state.historyItems;
  renderPagination('history');
  if (!items.length) {
    const filtered = !!byId('history-search').value;
    const [title, message] = filtered ? ['No matches', 'Try another search.'] : {
      bookmarks: ['Save a moment', 'Use Bookmark in the player to save a timestamp and a note.'],
      in_progress: ['Nothing in progress', 'Unfinished titles will appear here when you pause playback.'],
      watched: ['Nothing watched yet', 'Finish a title or mark it watched to see it here.'],
      played: ['Your history starts here', 'Titles you play or mark as watched will show up here.'],
    }[state.historyTab];
    timeline.innerHTML = `<div class="empty-state">${state.bookmarks ? icons.bookmark : icons.history}
      <h3>${title}</h3><p>${message}</p>
      ${filtered ? '' : '<button class="secondary" data-browse-all>Browse library</button>'}</div>`;
    return;
  }
  const rows = new Map();
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  for (const item of items) {
    const date = formatDate(state.bookmarks ? item.updated_at : item.last_played_at);
    if (!rows.has(date)) rows.set(date, []);
    rows.get(date).push(item);
  }
  preserveThumbnailNodes(timeline, () => {
    timeline.innerHTML = [...rows.entries()].map(([date, videos]) => {
      const heading = date === formatDate(today) ? 'Today' : date === formatDate(yesterday) ? 'Yesterday' : date;
      const body = state.bookmarks ? videos.map((item) => bookmarkRow(item, true)).join('')
        : videos.map((video) => videoCard(video, { actions: true })).join('');
      return `<section><h2>${heading}</h2><div class="${state.bookmarks ? 'moment-list' : 'video-card-grid'}">${body}</div></section>`;
    }).join('');
  });
}

function filterText(filters) {
  const parts = [];
  if (filters.q) parts.push(`“${filters.q}”`);
  if (filters.tag) parts.push(`#${filters.tag}`);
  if (filters.creator) parts.push(state.creators.find((item) => item.id === Number(filters.creator))?.name || 'One creator');
  if (filters.collection) parts.push(state.collections.find((item) => item.id === Number(filters.collection))?.name || 'One collection');
  if (filters.source) parts.push(state.sourceId === Number(filters.source) && state.sourceTitle || 'One source');
  if (filters.favorite) parts.push('Favorites');
  if (filters.later) parts.push('Watch later');
  for (const key of ['watch', 'curation', 'format', 'duration', 'sort']) {
    const option = [...byId('library-' + key).options].find((item) => item.value === filters[key]);
    if (option) parts.push(option.textContent);
  }
  return parts.join(' · ') || 'All local media';
}

function currentFilters() {
  const params = new URLSearchParams();
  saveLibraryFilters(params);
  const filters = Object.fromEntries(params);
  delete filters.include;
  delete filters.editShelf;
  delete filters.status;
  if (state.librarySearch.all) filters.q = state.librarySearch.all;
  if (state.collectionId) filters.sort = byId('library-sort').value;
  return filters;
}

function editingShelf() {
  return state.shelves.find((item) => item.id === state.editShelfId);
}

function updateShelfHint() {
  const filters = currentFilters();
  const editing = editingShelf();
  const chips = [];
  for (const [key, value] of Object.entries(filters)) {
    if (['collection', 'source'].includes(key) || (key === 'sort' && value === 'collection')) continue;
    chips.push([key, filterText({ [key]: value })]);
  }
  if (state.includeNotDownloaded) {
    const status = byId('library-status');
    chips.push(['include', status.value ? status.selectedOptions[0].textContent : 'Include not downloaded']);
  }
  byId('shelf-hint').hidden = state.libraryMode !== 'all' || (!editing && !chips.length && byId('more-filters').hidden);
  byId('end-shelf-edit').hidden = !editing;
  byId('save-shelf-label').textContent = editing ? 'Update shelf' : 'Save smart shelf';
  byId('shelf-context').textContent = editing ? `Editing “${editing.name}”` : chips.length ? '' : filterText(filters);
  byId('active-filters').innerHTML = chips.map(([key, text]) => `<button type="button" class="filter-chip"
    ${key === 'tag' ? 'id="library-tag-filter"' : ''} data-remove-filter="${key}"
    aria-label="Remove filter ${escapeHtml(text)}" title="${escapeHtml(text)}"><span>${escapeHtml(text)}</span>${icons.close}</button>`).join('');
  byId('clear-filters').hidden = !chips.length;
}

function removeLibraryFilter(key) {
  if (key === 'q') state.librarySearch.all = byId('library-search').value = '';
  else if (key === 'tag') state.selectedTag = byId('library-tag').value = '';
  else if (key === 'favorite') state.filterFavorite = false;
  else if (key === 'later') state.filterLater = false;
  else if (key === 'include') {
    state.includeNotDownloaded = false;
    byId('library-status').value = '';
  } else {
    if (key === 'creator') state.creatorId = null;
    byId('library-' + key).value = key === 'sort' ? (state.collectionId ? 'collection' : 'downloaded') : '';
  }
  resetPage('library');
  syncViewUrl();
  updateShelfHint();
  byId('filter-toggle').focus({ preventScroll: true });
  refresh();
}

function renderPinned(cards) {
  const container = byId('custom-rails');
  const active = new Set();
  for (const shelf of state.pinned) {
    const id = 'pinned-' + shelf.id;
    active.add(id);
    if (!byId(id)) {
      const section = document.createElement('section');
      section.className = 'shelf';
      section.id = id;
      container.appendChild(section);
    }
    renderShelf(id, escapeHtml(shelf.name), 'shelf-' + shelf.id, cards(shelf.items));
  }
  for (const section of [...container.children]) if (!active.has(section.id)) section.remove();
}

function renderSmartShelves(query) {
  const shelves = state.shelves.filter((shelf) => shelf.name.toLocaleLowerCase().includes(query));
  byId('saved-shelves').innerHTML = shelves.map((shelf) => `<div class="smart-card">
    <button class="smart-browse" data-shelf="${shelf.id}">
      <span class="smart-symbol">${shelf.pinned ? icons.pin : icons.sliders}</span>
      <span><strong>${escapeHtml(shelf.name)}</strong><small>${escapeHtml(filterText(shelf.filters))}</small></span>
    </button>
    <button class="icon-button" data-edit-shelf="${shelf.id}" title="Edit shelf" aria-label="Edit ${escapeHtml(shelf.name)}">${icons.edit}</button>
  </div>`).join('') || `<p class="muted">${query ? 'No matching shelves.' : 'Save your Library filters as a shelf. Matching titles appear automatically.'}</p>`;
}

function openShelf(id) {
  const shelf = (currentView() === 'my-collections' ? state.shelves : state.pinned).find((item) => item.id === id);
  if (shelf) browseVideos(shelf.filters);
}

function editShelf(shelf, replacement = null) {
  const filters = replacement || shelf?.filters || currentFilters();
  const summary = filterText(filters);
  startCatalogForm({
    title: shelf ? 'Edit smart shelf' : 'Save smart shelf',
    copy: 'Only local titles matching these filters will appear. Shelves follow your viewing profile.',
    fields: `<div class="rule-preview">${escapeHtml(summary)}</div>
      <label>Shelf name<input type="text" name="name" required maxlength="100" placeholder="Weekend queue" value="${escapeHtml(shelf?.name || '')}"></label>
      <label class="check-row"><input type="checkbox" name="pinned" ${shelf?.pinned !== false ? 'checked' : ''}>Pin to Overview</label>
      ${shelf && !replacement ? '<div class="button-row"><button type="button" class="secondary" id="edit-shelf-filters">Change filters</button><button type="button" class="text-button danger" id="remove-shelf">Delete shelf…</button></div>' : ''}`,
    submit: shelf ? 'Save changes' : 'Save shelf',
    action: async ({ name, pinned }) => {
      await api('/api/shelves' + (shelf ? '/' + shelf.id : ''), {
        method: shelf ? 'PUT' : 'POST',
        body: JSON.stringify({ name, filters, pinned: Boolean(pinned) }),
      });
      if (replacement) { state.editShelfId = null; syncViewUrl(); }
      toast(shelf ? 'Shelf updated' : 'Shelf saved in Collections');
      await refresh();
    },
  });
  byId('edit-shelf-filters')?.addEventListener('click', () => {
    closeCatalogForm();
    browseVideos({ ...shelf.filters, editShelf: shelf.id });
    byId('library-search').focus();
  });
  byId('remove-shelf')?.addEventListener('click', () => showConfirm({
    title: `Delete “${shelf.name}”?`,
    message: 'Your videos, viewing history and collections will stay in place.',
    acceptLabel: 'Delete shelf',
    action: async () => {
      await api('/api/shelves/' + shelf.id, { method: 'DELETE' });
      closeCatalogForm();
      await refresh();
    },
  }));
}

function openDetailRoute(route) {
  const id = Number(route.params.get('details'));
  if (Number.isSafeInteger(id) && id > 0) openDetails(id, false);
}

function closeDetails(updateUrl = true) {
  if (!detailSession) return;
  const previous = detailSession;
  detailSession = null;
  previous.request?.abort();
  byId('details-modal').hidden = true;
  byId('details-content').replaceChildren();
  previous.focus?.focus({ preventScroll: true });
  if (updateUrl) syncViewUrl('replace');
}

function dismissDetails() {
  if (!detailSession) return;
  if (history.state?.libraryDetails) {
    closeDetails(false);
    history.back();
  } else closeDetails();
}

function openDetails(id, push = true) {
  const focus = detailSession?.focus || document.activeElement;
  stopHoverPreview();
  detailSession?.request?.abort();
  detailSession = { id, focus };
  if (push) history.pushState({ libraryDetails: true }, '', viewUrl(currentView()));
  byId('details-content').innerHTML = '<div class="detail-message"><h2 id="detail-heading">Loading video…</h2></div>';
  byId('details-modal').hidden = false;
  byId('details-close').focus({ preventScroll: true });
  document.querySelector('.details-modal').scrollTop = 0;
  reloadDetails();
}

async function reloadDetails() {
  const session = detailSession;
  if (!session) return;
  session.request?.abort();
  const controller = new AbortController();
  session.request = controller;
  try {
    const data = await api(`/api/videos/${session.id}/details`, { signal: controller.signal });
    if (controller.signal.aborted) return;
    session.data = data;
    renderDetails(data);
  } catch (error) {
    if (controller.signal.aborted) return;
    byId('details-content').innerHTML = `<div class="detail-message"><h2 id="detail-heading">Title unavailable</h2>
      <p>${escapeHtml(error.message)}</p><button class="secondary" id="detail-retry">Try again</button></div>`;
    byId('detail-retry').addEventListener('click', reloadDetails);
  }
}

function renderDetails(data) {
  const { video, synopsis, chapters, related, collections, bookmarks } = data;
  const tags = [...new Set([...data.tags, ...data.source_tags])];
  const active = byId('details-content').contains(document.activeElement) ? document.activeElement.className : null;
  const timestamp = video.position_seconds ? `Resume at ${formatDuration(video.position_seconds)}` : video.audio_format ? 'Listen now' : 'Play now';
  const facts = [video.upload_date && formatDate(video.upload_date), video.duration_seconds && formatDuration(video.duration_seconds),
    video.media_format?.toUpperCase(), video.file_size_bytes && formatBytes(video.file_size_bytes), video.watched && 'Watched'].filter(Boolean);
  const episode = data.episode ? `<button data-series="${data.episode.id}">${icons.film}${escapeHtml(data.episode.title)} · ${episodeCode(data.episode)}</button>` : '';
  const album = data.album ? `<button data-album="${data.album.id}">${icons.album}${escapeHtml(data.album.title)}${data.album.track ? ' · ' + data.album.track : ''}</button>` : '';
  const links = collections.map((group) => `<button data-collection="${group.id}">${icons.stack}${escapeHtml(group.name)}</button>`).join('');
  const tagButtons = tags.map((tag) => `<button data-tag-browse="${escapeHtml(tag)}">#${escapeHtml(tag)}</button>`).join('');
  const cue = (time, label) => `<button class="detail-chapter" data-at="${video.id}" data-seconds="${time}">
    <span>${formatDuration(time)}</span><strong>${escapeHtml(label)}</strong>${icons.play}</button>`;
  const target = byId('details-content');
  preserveThumbnailNodes(target, () => {
    target.innerHTML = `<div class="detail-art">
        <img class="spot-image" alt="" src="${localThumbnailUrl(video)}" data-thumbnail-key="info:${video.id}:${video.thumbnail_version}"
          data-fallback="${escapeHtml(video.thumbnail_url || '')}" referrerpolicy="no-referrer">
        <div class="detail-head">
          <div class="detail-byline">${creatorButton(video)}</div>
          <h2 id="detail-heading">${escapeHtml(video.title)}</h2>
          <div class="detail-facts">${facts.map((value) => `<span>${value}</span>`).join('')}</div>
        </div>
        ${watchBadge(video)}
      </div>
      <div class="detail-body">
        <div class="detail-actions">
          <button class="primary detail-play" data-at="${video.id}">${icons.play}${timestamp}</button>
          ${laterButton(video, true)}
          <button class="secondary" data-append-video="${video.id}">${icons.plus} Queue</button>
          <button class="secondary detail-collect" data-collect="${video.id}">${icons.stack}Collections</button>
          ${favoriteButton(video)}
          <button class="icon-button" aria-label="Copy details link" title="Copy details link" data-copy-detail="${video.id}">${icons.link}</button>
        </div>
        ${synopsis ? `<p class="synopsis">${escapeHtml(synopsis)}</p>` : ''}
        <div class="detail-tags">${episode}${album}${links}${tagButtons}</div>
        <div class="detail-tools">
          <button class="text-button" data-notes="${video.id}">${icons.edit} Edit details &amp; tags</button>
          <button class="text-button" data-edit-episode="${video.id}">${data.episode || data.episode_edited ? 'Edit series' : 'Add to series'}</button>
          <button class="text-button" data-edit-title="${video.id}">Edit title</button>
          <button class="text-button" data-mark="${video.watched ? 'unwatched' : 'watched'}" data-video="${video.id}">${video.watched ? 'Mark unwatched' : 'Mark watched'}</button>
          ${video.poster_ms != null ? `<button type="button" class="text-button" data-restore-cover="${video.id}">Restore original cover</button>` : ''}
          ${video.source_url ? `<a class="text-button" href="${escapeHtml(video.source_url)}" target="_blank" rel="noopener noreferrer">Original ↗</a>` : ''}
        </div>
        ${bookmarks.length ? `<h3>Your bookmarks</h3><div class="detail-cues">${bookmarks.map((mark) => cue(mark.position_ms / 1000, mark.label)).join('')}</div>` : ''}
        ${chapters.length ? `<h3>Chapters</h3><div class="detail-cues">${chapters.map((chapter) => cue(chapter.start_time, chapter.title)).join('')}</div>` : ''}
        ${related.length ? `<h3>Related titles</h3><div class="related-grid">${related.map((item) => `
          <button data-details="${item.id}">
            <span class="related-cover"><img data-cover alt="" loading="lazy" src="${localThumbnailUrl(item)}">${watchBadge(item)}</span>
            <strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.creator_name || 'Unknown creator')}</small>
          </button>`).join('')}</div>` : ''}
      </div>`;
  });
  if (active) [...target.querySelectorAll('button')].find((item) => item.className === active)?.focus({ preventScroll: true });
}

function tagInput(tags) {
  return `<label>Library tags<input name="tags" type="text" maxlength="5100" placeholder="Travel, Weekend, Coastal" value="${escapeHtml(tags.join(', '))}" /></label>
    <small class="muted">Separate tags with commas. Imported tags stay in place.</small>`;
}

function parseTags(text) {
  return [...new Set(text.split(',').map((tag) => tag.trim()).filter(Boolean))];
}

async function editNotes(id) {
  const detail = detailSession?.id === id ? detailSession.data : null;
  let data;
  try { data = detail || await api(`/api/videos/${id}/details`); }
  catch (error) { toast(error.message, true); return; }
  startCatalogForm({
    title: 'Edit details & tags',
    copy: `These changes to “${data.video.title}” are shared with everyone in this library.`,
    fields: `<label>Synopsis<textarea name="synopsis" rows="5" maxlength="2000" placeholder="What’s this about?">${escapeHtml(data.synopsis)}</textarea></label>
      ${tagInput(data.tags)}`,
    submit: 'Save details',
    action: async ({ synopsis, tags }) => {
      await api(`/api/videos/${id}/notes`, {
        method: 'PUT', body: JSON.stringify({ synopsis, tags: parseTags(tags) }),
      });
      lastTagsLoad = 0;
      toast('Details saved');
      reloadDetails();
      await refresh({ force: true });
    },
  });
}

function bulkTags(ids) {
  startCatalogForm({
    title: 'Edit tags',
    copy: `Apply this change to ${ids.length} selected title${ids.length === 1 ? '' : 's'} for everyone in the library.`,
    fields: `<label>Action<select name="action"><option value="add">Add tags</option><option value="remove">Remove tags</option></select></label>${tagInput([])}`,
    focus: 'input',
    submit: 'Apply tags',
    action: async ({ action, tags }) => {
      const parsed = parseTags(tags);
      if (!parsed.length) throw new Error('Enter at least one tag.');
      await api('/api/tags', { method: 'PUT', body: JSON.stringify({ action, tags: parsed, video_ids: ids }) });
      lastTagsLoad = 0;
      state.selected.clear();
      toast('Library tags updated');
      await refresh({ force: true });
    },
  });
}

async function copyLink(path) {
  const link = new URL(path, location.origin).href;
  try {
    await navigator.clipboard.writeText(link);
    toast('Copied library link');
  } catch (_) {
    startCatalogForm({
      title: 'Copy link', copy: 'Only people with access to this library can open the link.',
      fields: `<label>Library link<input type="text" readonly value="${escapeHtml(link)}"></label>`,
      submit: 'Done', action: async () => {},
    });
    byId('catalog-form').querySelector('input').select();
  }
}

async function playAt(id, seconds) {
  let video = visibleVideo(id);
  if (!video || video.status !== 'available') {
    try { video = await api(`/api/videos/${id}`); }
    catch (error) { toast(error.message, true); return; }
  }
  if (video.status !== 'available') { toast('Video unavailable', true); return; }
  openPlayer(video, [], false, true, seconds);
}

function playList(key, shuffle) {
  playVideos(state[key], shuffle);
}

function playVideos(items, shuffle) {
  const queue = items.filter((video) => video.status === 'available');
  if (shuffle) {
    for (let i = queue.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [queue[i], queue[j]] = [queue[j], queue[i]];
    }
  }
  if (queue.length) openPlayer(queue[0], queue, true);
}

function setCompactNavigation(compact) {
  document.body.classList.toggle('compact-nav', compact);
  const button = byId('collapse-nav');
  button.title = compact ? 'Expand navigation' : 'Collapse navigation';
  button.setAttribute('aria-label', button.title);
  document.querySelectorAll('.sidebar .nav-item').forEach((item) => {
    item.title = pageCopy[item.dataset.view] || item.textContent.trim();
  });
}

function setupCatalog() {
  try { setCompactNavigation(localStorage.getItem('dwnshelf.compactNav') === 'true'); }
  catch (_) { setCompactNavigation(false); }
  byId('collapse-nav').addEventListener('click', () => {
    const compact = !document.body.classList.contains('compact-nav');
    setCompactNavigation(compact);
    try { localStorage.setItem('dwnshelf.compactNav', String(compact)); } catch (_) {}
    requestAnimationFrame(() => document.querySelectorAll('.shelf-track').forEach(updateShelf));
  });
  byId('retry-view').addEventListener('click', () => refresh({ force: true }));
  byId('catalog-form').addEventListener('submit', submitCatalogForm);
  byId('catalog-close').addEventListener('click', closeCatalogForm);
  byId('details-close').addEventListener('click', dismissDetails);
  byId('active-filters').addEventListener('click', event => {
    const chip = event.target.closest('[data-remove-filter]');
    if (chip) removeLibraryFilter(chip.dataset.removeFilter);
  });
  byId('save-shelf').addEventListener('click', () => {
    const shelf = editingShelf();
    if (shelf) editShelf(shelf, currentFilters());
    else editShelf();
  });
  byId('end-shelf-edit').addEventListener('click', () => browseVideos(editingShelf()?.filters));
  setupLibraryReport();
  for (const [id, key] of [['filter-favorite', 'filterFavorite'], ['filter-later', 'filterLater']]) {
    byId(id).addEventListener('click', () => {
      state[key] = !state[key];
      resetPage('library');
      syncViewUrl();
      refresh();
    });
  }
  for (const key of ['later', 'history']) {
    let timer;
    byId(key + '-search').addEventListener('input', () => {
      resetPage(key);
      syncViewUrl();
      clearTimeout(timer);
      timer = setTimeout(refresh, 200);
    });
  }
  document.addEventListener('click', (event) => {
    if (event.target === byId('catalog-modal')) closeCatalogForm();
    if (event.target === byId('details-modal')) dismissDetails();
    const button = event.target.closest('button, [data-details]');
    if (!button) return;
    const data = button.dataset;
    if (data.details) {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      closeSearch();
      openDetails(Number(data.details));
    } else if (data.history) {
      if (data.history === state.historyTab) return;
      state.historyTab = data.history;
      resetPage('history');
      syncViewUrl('push');
      refresh({ force: true });
    } else if (data.later) changeLater([Number(data.later)], data.saved !== 'true', button);
    else if (data.at) playAt(Number(data.at), data.seconds == null ? undefined : Number(data.seconds));
    else if (data.copyDetail) copyLink(`/#dashboard?details=${data.copyDetail}`);
    else if (data.editEpisode) editEpisode(Number(data.editEpisode));
    else if (data.notes) editNotes(Number(data.notes));
    else if (data.restoreCover) showConfirm({
      title: 'Restore original cover?', message: 'This replaces the chosen frame with the original artwork for everyone in the library.',
      acceptLabel: 'Restore cover', action: () => saveCover(Number(data.restoreCover)),
    });
    else if (data.playList || data.shuffle) playList(data.playList || data.shuffle, !!data.shuffle);
    else if (data.shelf) openShelf(Number(data.shelf));
    else if (data.editShelf) editShelf(state.shelves.find((item) => item.id === Number(data.editShelf)));
    else if ('chooseFilters' in data) {
      browseVideos();
      setFiltersOpen(true);
      byId('library-search').focus();
    }
  });
}

let libraryReportRequest = null;

async function loadLibraryReport() {
  fileReview.reload();
  libraryReportRequest?.abort();
  libraryReportRequest = new AbortController();
  const { signal } = libraryReportRequest;
  const panel = byId('library-report');
  panel.setAttribute('aria-busy', 'true');
  if (!panel.children.length) panel.textContent = 'Reading the catalog…';
  try {
    const data = await api('/api/library/report', { signal });
    if (signal.aborted) return;
    const percent = data.available ? Math.round(data.watched * 100 / data.available) : 0;
    const sizes = data.known_sizes === data.available ? 'On disk' : `Known size · ${data.known_sizes} files`;
    panel.innerHTML = `<div class="report-totals">
        <button data-report="largest"><span>${sizes} ${icons.arrow}</span><strong>${formatBytes(data.bytes)}</strong></button>
        <div><span>Known runtime</span><strong>${formatDuration(data.duration_seconds)}</strong></div>
        <button data-report="watched">
          <span>Watched ${icons.arrow}</span>
          <strong>${percent}% <small>${data.watched.toLocaleString()} of ${data.available.toLocaleString()}</small></strong>
          <progress value="${percent}" max="100" aria-label="Videos watched"></progress>
        </button>
      </div>
      <div class="report-filters">${[...byId('library-curation').options].slice(1).map((option) => {
        const count = data[option.value];
        return `<button data-report="${option.value}" ${count ? '' : 'disabled'}>
          <span>${escapeHtml(option.textContent)}</span>
          <strong>${count.toLocaleString()}</strong>${count ? icons.right : icons.check}
        </button>`;
      }).join('')}</div>`;
  } catch (error) {
    if (!signal.aborted) panel.textContent = error.message;
  } finally { if (!signal.aborted) panel.removeAttribute('aria-busy'); }
}

function setupLibraryReport() {
  fileReview.setup();
  byId('library-report').addEventListener('click', (event) => {
    const report = event.target.closest('button')?.dataset.report;
    if (report === 'largest') browseVideos({ sort: 'largest' });
    else if (report === 'watched') browseVideos({ watch: 'watched', sort: 'played' });
    else if (report) browseVideos({ curation: report });
  });
  const input = byId('library-tag');
  input.addEventListener('focus', async () => {
    try {
      if (Date.now() - lastTagsLoad > 60000) {
        const tags = await api('/api/tags');
        state.tags = tags;
        lastTagsLoad = Date.now();
      }
      byId('tag-options').replaceChildren(...state.tags.slice(0, 1000).map((tag) => new Option(tag.name, tag.name)));
    } catch (error) { toast(error.message, true); }
  });
  input.addEventListener('input', () => {
    state.selectedTag = input.value.trim();
    resetPage('library');
    syncViewUrl();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(refresh, 200);
  });
}
