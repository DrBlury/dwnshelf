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

const inboxSelection = new Set();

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
  clearInboxSelection();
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

function updateInboxSelection() {
  const available = new Set(state.newVideos.filter(canQueue).map((video) => video.id));
  for (const id of inboxSelection) if (!available.has(id)) inboxSelection.delete(id);
  const count = inboxSelection.size;
  byId('select-inbox').hidden = !available.size;
  byId('select-inbox').textContent = count === available.size ? 'Deselect shown' : 'Select shown';
  byId('inbox-actions').hidden = !count;
  byId('inbox-count').textContent = `${count} selected`;
  byId('new-videos-grid').querySelectorAll('[data-inbox-id]').forEach((input) => {
    input.checked = inboxSelection.has(Number(input.dataset.inboxId));
  });
}

function clearInboxSelection() {
  inboxSelection.clear();
  updateInboxSelection();
}

async function queueInbox(videoIds) {
  const result = await api('/api/videos/bulk-download', {
    method: 'POST', body: JSON.stringify({ video_ids: videoIds }),
  });
  for (const id of videoIds) inboxSelection.delete(id);
  const message = result.queued === 1 ? '1 download queued' : `${result.queued} downloads queued`;
  toast(message + (result.already_active ? ` · ${result.already_active} already active` : ''));
  await refresh();
}

function reviewDownloads() {
  const videos = state.newVideos.filter((video) => inboxSelection.has(video.id) && canQueue(video));
  if (!videos.length) return;
  const count = videos.length;
  const summary = `${count} video${count === 1 ? '' : 's'}`;
  startCatalogForm({
    title: `Download ${summary}?`,
    copy: state.health.worker_enabled
      ? 'Follow progress in Activity. Your subscription settings will stay the same.'
      : 'Background work is paused. These videos will wait in the queue until the worker starts.',
    fields: `<ul class="inbox-review">${videos.map((video) => `<li>
      <span>${escapeHtml(video.title)}</span><small>${escapeHtml(video.creator_name || 'Unknown creator')} · ${formatDuration(video.duration_seconds)}</small>
    </li>`).join('')}</ul>`,
    submit: 'Queue downloads',
    action: () => queueInbox(videos.map((video) => video.id)),
  });
}

function setupInbox() {
  byId('new-videos-grid').addEventListener('change', ({ target }) => {
    const id = Number(target.dataset.inboxId);
    if (!id) return;
    if (target.checked) inboxSelection.add(id);
    else inboxSelection.delete(id);
    updateInboxSelection();
  });
  byId('select-inbox').addEventListener('click', () => {
    const ids = state.newVideos.filter(canQueue).map((video) => video.id);
    if (inboxSelection.size === ids.length) inboxSelection.clear();
    else for (const id of ids) inboxSelection.add(id);
    updateInboxSelection();
  });
  byId('clear-inbox').addEventListener('click', clearInboxSelection);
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
