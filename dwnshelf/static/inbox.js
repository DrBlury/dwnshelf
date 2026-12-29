// Adding a source can start a large transfer. Lock each form until the request settles.
function setupSources() {
  const forms = document.querySelectorAll('#quick-add-form, #modal-add-form, [data-plugin-add-form]');
  for (const form of forms) {
    const input = form.querySelector('input[type="url"]');
    const automatic = form.querySelector('input[type="checkbox"]');
    const message = document.createElement('p');
    message.className = 'source-problem';
    message.hidden = true;
    message.setAttribute('role', 'alert');
    form.append(message);
    input.addEventListener('input', () => { message.hidden = true; });
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (form.inert) return;
      message.hidden = true;
      form.inert = true;
      form.setAttribute('aria-busy', 'true');
      try {
        await addSource(input.value.trim(), automatic.checked, form.dataset.pluginAddForm);
        input.value = '';
      } catch (error) {
        message.textContent = error.message;
        message.hidden = false;
      } finally {
        form.inert = false;
        form.removeAttribute('aria-busy');
        if (!message.hidden) input.focus();
      }
    });
  }
  byId('welcome-import').addEventListener('click', () => {
    showView('settings');
    refresh();
    byId('import-yaml').focus({ preventScroll: true });
    byId('import-yaml').scrollIntoView({ block: 'center' });
  });
}

function updateWelcome() {
  const count = Number(state.stats.new_videos || 0);
  byId('review-new').hidden = !count;
  byId('review-new').textContent = count === 1 ? 'Review new video' : `Review ${count.toLocaleString()} new videos`;
  document.querySelectorAll('.worker-notice').forEach((item) => { item.hidden = state.health.worker_enabled !== false; });
}

// Keep picks local to the current inbox visit. The API accepts up to 500 IDs.
const inboxSelection = new Map();
const inboxLimit = 500;
let inboxAnchor = null;

function setInboxCreator(value) {
  // The URL may be restored before creator options have arrived.
  const creator = byId('new-videos-creator');
  const id = Number(value);
  creator.querySelector('[data-pending-creator]')?.remove();
  creator.value = Number.isSafeInteger(id) && id > 0 ? String(id) : '';
  if (creator.selectedIndex < 0) {
    const option = new Option(`Creator #${id}`, String(id), false, true);
    option.dataset.pendingCreator = '';
    creator.add(option);
  }
}

function restoreInboxFilters(params) {
  state.newVideosSearch = (params.get('q') || '').slice(0, 200);
  setInboxCreator(params.get('creator'));
  for (const key of ['status', 'sort', 'duration']) {
    const select = byId('new-videos-' + key);
    select.value = params.get(key) || '';
    if (select.selectedIndex < 0) select.selectedIndex = 0;
  }
}

function saveInboxFilters(params) {
  if (state.newVideosSearch) params.set('q', state.newVideosSearch);
  for (const key of ['status', 'sort', 'duration', 'creator']) {
    const select = byId('new-videos-' + key);
    if (select.selectedIndex > 0) params.set(key, select.value);
  }
}

function canQueue(video) {
  return Boolean(video.source_url) && ['discovered', 'failed'].includes(video.status);
}

function inboxCheckbox(video) {
  if (!canQueue(video)) return '';
  return `<label class="video-card-select"><input type="checkbox" data-inbox-id="${video.id}"
    aria-label="Select ${escapeHtml(video.title)}" ${inboxSelection.has(video.id) ? 'checked' : ''}></label>`;
}

function inboxContext(items, shown) {
  const elsewhere = items.filter(item => !shown.has(item.id)).length;
  const known = items.filter(item => item.duration_seconds != null);
  const total = known.reduce((sum, item) => sum + item.duration_seconds, 0);
  return [
    elsewhere && `${elsewhere} off this page`,
    known.length && formatDuration(total) + (known.length < items.length ? '+' : ''),
  ].filter(Boolean).join(' · ');
}

function chooseInbox(videos, select) {
  const additions = videos.filter(video => !inboxSelection.has(video.id));
  if (select && inboxSelection.size + additions.length > inboxLimit) {
    toast(`Choose up to ${inboxLimit} videos at a time. Review your selection or clear some first.`, true);
  } else {
    for (const video of videos) {
      if (select) inboxSelection.set(video.id, video);
      else inboxSelection.delete(video.id);
    }
  }
  updateInboxSelection();
}

function updateInboxSelection() {
  // A refresh can change a visible title's status. Off-page picks are
  // rechecked together with the visible ones when opening the review.
  for (const video of state.newVideos) {
    if (!inboxSelection.has(video.id)) continue;
    if (canQueue(video)) inboxSelection.set(video.id, video);
    else inboxSelection.delete(video.id);
  }
  const available = state.newVideos.filter(canQueue);
  const count = inboxSelection.size;
  byId('select-inbox').hidden = !available.length;
  byId('select-inbox').textContent = available.every(item => inboxSelection.has(item.id)) ? 'Deselect shown' : 'Select shown';
  byId('inbox-actions').hidden = !count;
  byId('inbox-count').textContent = `${count} selected`;
  byId('inbox-context').textContent = inboxContext([...inboxSelection.values()], new Set(available.map(item => item.id)));
  byId('new-videos-grid').querySelectorAll('[data-inbox-id]').forEach((input) => {
    input.checked = inboxSelection.has(Number(input.dataset.inboxId));
  });
}

function clearInboxSelection() {
  inboxAnchor = null;
  inboxSelection.clear();
  updateInboxSelection();
}

async function queueInbox(videoIds, reviewedIds = videoIds) {
  const result = await api('/api/videos/bulk-download', {
    method: 'POST', body: JSON.stringify({ video_ids: videoIds }),
  });
  for (const id of reviewedIds) inboxSelection.delete(id);
  updateInboxSelection();
  const message = result.queued === 1 ? '1 download queued' : `${result.queued} downloads queued`;
  toast(message + (result.already_active ? ` · ${result.already_active} already active` : ''));
  await refresh();
}

async function reviewDownloads() {
  if (catalogForm || !inboxSelection.size) return;
  const selection = new Map(inboxSelection);
  const shown = new Set(state.newVideos.map(item => item.id));
  const controller = new AbortController();
  let included = [];
  startCatalogForm({
    title: 'Review downloads',
    copy: state.health.worker_enabled
      ? 'Follow progress in Activity. Your subscription settings will stay the same.'
      : 'Background work is paused. These videos will wait in the queue until the worker starts.',
    fields: `<div id="download-review">
      <div class="review-tools">
        <div class="inbox-summary" role="status"><strong>Checking availability…</strong><small></small></div>
        <button type="button" class="mini-action" id="review-page-only" hidden>This page only</button>
      </div>
      <ul class="inbox-review" aria-label="Selected videos"></ul>
    </div>`,
    submit: 'Queue downloads',
    focus: '#catalog-cancel',
    onClose: () => controller.abort(),
    action: () => {
      if (!included.length) throw new Error('Choose a video to download.');
      return queueInbox(included.map(item => item.id), selection.keys());
    },
  });
  const review = byId('download-review');
  const submit = byId('catalog-form').querySelector('[type="submit"]');
  submit.disabled = true;
  let items;
  try {
    items = await api('/api/videos/download-preview', {
      method: 'POST', body: JSON.stringify({ video_ids: [...selection.keys()] }), signal: controller.signal,
    });
  } catch (error) {
    if (!controller.signal.aborted) {
      review.querySelector('strong').textContent = 'Could not check availability';
      byId('catalog-error').textContent = error.message;
      byId('catalog-error').hidden = false;
    }
    return;
  }
  if (controller.signal.aborted) return;
  items = items.filter(item => selection.has(item.id));
  const blocked = {
    active: 'Already in the queue', downloaded: 'Already downloaded', disabled: 'Source plugin disabled',
    missing: 'Removed from the catalog', unavailable: 'No longer available',
  };
  const list = review.querySelector('ul');
  const pageOnly = byId('review-page-only');
  list.innerHTML = items.map(item => {
    const ready = item.state === 'ready';
    const title = item.title || selection.get(item.id).title;
    const note = ready ? (shown.has(item.id) ? '' : 'Off this page') : blocked[item.state];
    if (!ready) inboxSelection.delete(item.id);
    return `<li><label>
      <input type="checkbox" value="${item.id}" ${ready ? 'checked' : 'disabled'}>
      <span>${escapeHtml(title)}
        <small>${escapeHtml(item.creator_name || 'Unknown creator')} · ${formatDuration(item.duration_seconds)}</small>
        ${note ? `<small class="review-note">${note}</small>` : ''}
      </span>
    </label></li>`;
  }).join('');
  updateInboxSelection();
  const boxes = [...list.querySelectorAll('input')];
  const update = () => {
    included = items.filter((item, index) => item.state === 'ready' && boxes[index].checked);
    review.querySelector('strong').textContent = `${included.length} of ${items.length} selected`;
    review.querySelector('small').textContent = inboxContext(included, shown);
    pageOnly.hidden = !included.some(item => !shown.has(item.id)) || !included.some(item => shown.has(item.id));
    submit.disabled = !included.length;
  };
  list.addEventListener('change', update);
  pageOnly.addEventListener('click', () => {
    for (const box of boxes) if (!shown.has(Number(box.value))) box.checked = false;
    update();
    list.querySelector(':checked')?.focus();
  });
  update();
  if (document.activeElement === byId('catalog-cancel')) list.querySelector(':checked')?.focus();
}

function setupInbox() {
  byId('toggle-inbox-filters').addEventListener('click', ({ currentTarget }) => {
    currentTarget.setAttribute('aria-expanded', String(currentTarget.getAttribute('aria-expanded') !== 'true'));
  });
  byId('new-videos-grid').addEventListener('click', ({ target, shiftKey }) => {
    if (!target.matches('[data-inbox-id]')) return;
    const available = state.newVideos.filter(canQueue);
    const end = available.findIndex(item => item.id === Number(target.dataset.inboxId));
    const start = shiftKey && inboxAnchor?.isConnected
      ? available.findIndex(item => item.id === Number(inboxAnchor.dataset.inboxId)) : end;
    inboxAnchor = target;
    chooseInbox(available.slice(Math.min(start, end), Math.max(start, end) + 1), target.checked);
  });
  byId('select-inbox').addEventListener('click', () => {
    inboxAnchor = null;
    const available = state.newVideos.filter(canQueue);
    chooseInbox(available, available.some(item => !inboxSelection.has(item.id)));
  });
  byId('clear-inbox').addEventListener('click', () => {
    clearInboxSelection();
    byId(byId('select-inbox').hidden ? 'new-videos-search' : 'select-inbox').focus();
  });
  byId('download-selected').addEventListener('click', reviewDownloads);
  byId('reset-inbox').addEventListener('click', () => {
    restoreInboxFilters(new URLSearchParams());
    byId('new-videos-search').value = '';
    resetPage('newVideos');
    syncViewUrl();
    refresh();
  });
  document.addEventListener('click', (event) => {
    if (!event.target.closest('[data-track-download]')) return;
    byId('transfer-search').value = byId('transfer-status').value = '';
    resetPage('transfers');
    showView('jobs');
    refresh();
  });
}
