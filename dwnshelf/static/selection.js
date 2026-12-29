// The library keeps selections while paging, filtering or switching layouts.
// Source and collection changes start a new selection.
let selectionAnchor = null;

function selectedTitles() {
  return [...state.selected.values()];
}

function syncSelection() {
  document.querySelectorAll('#library-videos-view .video-select').forEach(box => {
    box.checked = state.selected.has(Number(box.dataset.video));
  });
  updateBulkBar();
}

function chooseTitles(items, checked) {
  const available = items.filter(item => item.status === 'available');
  const additions = available.filter(item => !state.selected.has(item.id));
  if (checked && additions.length + state.selected.size > 500) {
    toast('Select up to 500 titles at a time. Review your selection to make room.', true);
  } else {
    for (const item of available) {
      if (checked) state.selected.set(item.id, item);
      else state.selected.delete(item.id);
    }
  }
  syncSelection();
}

function handleTitleClick(event) {
  const box = event.target.closest('.video-select');
  if (!box) return;
  const anchor = state.videos.findIndex(item => item.id === selectionAnchor);
  selectionAnchor = Number(box.dataset.video);
  const target = state.videos.findIndex(item => item.id === selectionAnchor);
  if (target < 0) return;
  const items = event.shiftKey && anchor >= 0
    ? state.videos.slice(Math.min(anchor, target), Math.max(anchor, target) + 1)
    : [state.videos[target]];
  chooseTitles(items, box.checked);
}

// Refresh the whole selection in one request. Changes are a draft until submit.
function reviewSelection(label = 'Update selection', proceed = null) {
  const ids = [...state.selected.keys()];
  if (!ids.length || catalogForm) return;
  const controller = new AbortController();
  const { signal } = controller;
  let items = [];
  let applied = false;
  startCatalogForm({
    title: 'Review selection',
    copy: 'Review all selected titles. Uncheck any you want to leave out.',
    fields: `<div class="pick-videos">
        <div id="selection-summary" role="status">Checking titles…</div>
        <div id="selection-list" class="pick-list"></div>
      </div>`,
    submit: label,
    focus: '#catalog-cancel',
    action: () => {
      const chosen = checked();
      if (proceed && !chosen.length) throw new Error('Choose a title first.');
      state.selected = new Map(chosen.map(item => [item.id, item]));
      syncSelection();
      applied = true;
    },
    onClose: () => {
      controller.abort();
      if (applied && proceed) queueMicrotask(() => proceed(selectedTitles()));
      else if (applied && !state.selected.size) byId('select-visible-button').focus();
    },
  });
  const list = byId('selection-list');
  const summary = byId('selection-summary');
  const submit = byId('catalog-form').querySelector('[type=submit]');
  submit.disabled = true;
  function checked() {
    const selected = new Set([...list.querySelectorAll('input:checked')].map(box => Number(box.value)));
    return items.filter(item => selected.has(item.id));
  }
  function update() {
    const chosen = checked();
    const missing = ids.length - items.length;
    summary.textContent = titleSummary(chosen) + (missing ? ` · ${missing} no longer available` : '');
    submit.disabled = Boolean(proceed && !chosen.length);
  }
  list.addEventListener('change', update);
  api('/api/library/selection/preview', {
    method: 'POST', signal, body: JSON.stringify({ video_ids: ids }),
  }).then(results => {
    if (signal.aborted) return;
    items = results;
    list.innerHTML = titleChecklist(items);
    update();
  }).catch(error => { if (!signal.aborted) summary.textContent = error.message; });
}

function setupSelectionActions() {
  byId('library-videos-view').addEventListener('click', handleTitleClick);
  byId('select-visible').addEventListener('change', event => chooseTitles(state.videos, event.target.checked));
  byId('select-visible-button').addEventListener('click', () => chooseTitles(state.videos, !byId('select-visible').checked));
  byId('clear-selection-button').addEventListener('click', () => {
    state.selected.clear();
    syncSelection();
    byId('select-visible-button').focus({ preventScroll: true });
  });
  byId('review-selection').addEventListener('click', () => reviewSelection());
  byId('bulk-play').addEventListener('click', () => playVideos(selectedTitles(), false));
  byId('bulk-enqueue').addEventListener('click', () => {
    if (!isMiniPlayer() || !playingSession) return;
    const queued = new Set(playingSession.queue.map(item => item.id));
    const additions = selectedTitles().filter(item => !queued.has(item.id));
    playingSession.queue.push(...additions);
    renderQueue();
    toast(additions.length ? `Added ${additions.length} to the queue` : 'Already in the queue');
  });
  byId('selection-more').addEventListener('click', event => {
    const action = event.target.closest('[data-apply-selection]')?.dataset.applySelection;
    if (!action) return;
    byId('selection-more').querySelector('summary').focus();
    reviewLibraryAction(selectedTitles(), action);
  });
  // Deletion and watch/favorite changes already have a mandatory full preview.
  byId('bulk-delete-button').addEventListener('click', () => reviewMediaDeletion([...state.selected.keys()]));
  function bindAction(id, label, action) {
    const button = byId(id);
    button.addEventListener('click', () => {
      const remove = button.dataset.remove === 'true';
      const run = items => {
        if (items.length) action(items.map(item => item.id), remove).catch(error => toast(error.message, true));
      };
      const visible = new Set(state.videos.map(item => item.id));
      if (selectedTitles().some(item => !visible.has(item.id))) reviewSelection(label || button.title, run);
      else run(selectedTitles());
    });
  }
  bindAction('bulk-later', null, (ids, remove) => changeLater(ids, !remove, byId('bulk-later')));
  bindAction('bulk-collect', 'Choose collection', ids => editCollection(ids));
  bindAction('bulk-tags', 'Edit tags', async ids => bulkTags(ids));
  bindAction('bulk-uncollect', 'Remove from collection', async ids => {
    if (!activeCollection()) return;
    await saveCollectionChange(state.collectionId, ids, true);
    state.selected.clear();
    toast('Removed from collection');
    await refresh();
  });
  bindAction('bulk-thumbnail-button', 'Regenerate thumbnails', ids => queueRepair(ids, 'none', 'regenerate', 'Thumbnail regeneration queued'));
  bindAction('bulk-duration-button', 'Refresh lengths', ids => queueRepair(ids, 'refresh', 'none', 'Length refresh queued'));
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
