// The same title list is used for previewing a mix and editing a multiselect.
function titleChecklist(items) {
  return items.map(item => `<label class="pick-row">
    <img alt="" data-cover loading="lazy" src="${localThumbnailUrl(item)}">
    <span class="pick-title"><strong>${escapeHtml(item.title)}</strong>
      <small>${escapeHtml(item.creator_name || 'Unknown creator')} · ${formatDuration(item.duration_seconds)}</small></span>
    <input type="checkbox" checked value="${item.id}">
  </label>`).join('');
}

function titleSummary(items) {
  const count = items.length;
  const duration = count && items.every(item => item.duration_seconds > 0)
    ? formatDuration(items.reduce((total, item) => total + item.duration_seconds, 0)) : '';
  return `${count} ${count === 1 ? 'title' : 'titles'}${duration ? ' · ' + duration : ''}`;
}

function openMix() {
  if (catalogForm) return;
  const current = currentView() === 'library' ? currentFilters() : {};
  delete current.sort;
  const hasFilters = Object.keys(current).length > 0;
  let controller, timer, start;
  let items = [];
  startCatalogForm({
    title: 'Make a mix',
    copy: 'Choose how much time you have. Only complete titles with known lengths are included.',
    fields: `<div id="mix" class="pick-videos">
      <div class="mix-budget">
        <label for="mix-minutes">Minutes</label>
        <input id="mix-minutes" type="number" inputmode="numeric" min="1" max="240" required value="30">
        ${[5, 15, 30, 60].map(value => `<button class="secondary" type="button" data-minutes="${value}" aria-label="${value} minutes">${value}</button>`).join('')}
      </div>
      <div class="mix-options">
        <label>Choose from<select id="mix-scope">
          ${hasFilters ? '<option value="current">Current results</option>' : ''}
          <option value="all">Whole library</option>
          <option value="later">Watch later</option>
          <option value="favorite">Favorites</option>
        </select></label>
        <label>Media<select id="mix-format">
          <option value="">All media</option><option value="video">Video</option><option value="audio">Audio</option>
        </select></label>
      </div>
      <div id="mix-rules" hidden>${escapeHtml(filterText(current))}</div>
      <div class="mix-preview">
        <label class="check-row"><input type="checkbox" id="mix-unplayed">Unplayed only</label>
        <button id="mix-refresh" type="button" class="text-button">${icons.shuffle} Reshuffle</button>
      </div>
      <div id="mix-status" role="status"></div>
      <div id="mix-list" class="pick-list"></div>
    </div>`,
    submit: `${icons.play} Play mix`,
    focus: '#mix-scope',
    action: () => {
      const queue = chosen();
      if (!queue.length) throw new Error('Choose a title first.');
      start = queue;
    },
    onClose: () => {
      clearTimeout(timer);
      controller?.abort();
      if (start) playVideos(start, false);
    },
  });
  const list = byId('mix-list');
  const status = byId('mix-status');
  const submit = byId('catalog-form').querySelector('[type=submit]');
  const minutes = byId('mix-minutes');
  const scope = byId('mix-scope');
  const format = byId('mix-format');
  const unplayed = byId('mix-unplayed');
  const presets = byId('mix').querySelectorAll('[data-minutes]');
  function chosen() {
    const ids = new Set([...list.querySelectorAll('input:checked')].map(box => Number(box.value)));
    return items.filter(item => ids.has(item.id));
  }
  function updateSummary() {
    const queue = chosen();
    submit.disabled = !queue.length;
    status.textContent = items.length ? titleSummary(queue)
      : 'Nothing fits yet. Try more time or a wider selection.';
  }
  function rebuild(delay = 0) {
    clearTimeout(timer);
    controller?.abort();
    list.replaceChildren();
    items = [];
    submit.disabled = true;
    const filters = scope.value === 'current' ? { ...current } : {};
    if (scope.value === 'later' || scope.value === 'favorite') filters[scope.value] = true;
    byId('mix-rules').hidden = scope.value !== 'current';
    format.closest('label').hidden = Boolean(filters.format);
    unplayed.closest('label').hidden = Boolean(filters.watch);
    if (!filters.format && format.value) filters.format = format.value;
    if (!filters.watch && unplayed.checked) filters.watch = 'unplayed';
    presets.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.minutes === minutes.value)));
    if (!minutes.validity.valid) {
      status.textContent = 'Enter a whole number from 1 to 240 minutes.';
      return;
    }
    const body = JSON.stringify({ minutes: minutes.valueAsNumber, filters });
    status.textContent = 'Finding titles…';
    timer = setTimeout(async () => {
      controller = new AbortController();
      const { signal } = controller;
      try {
        const results = await api('/api/library/mix', { method: 'POST', signal, body });
        if (signal.aborted) return;
        items = results;
        list.innerHTML = titleChecklist(items);
        list.scrollTop = 0;
        updateSummary();
      } catch (error) {
        if (!signal.aborted) status.textContent = error.message + ' Choose Reshuffle to try again.';
      }
    }, delay);
  }
  minutes.addEventListener('input', () => rebuild(250));
  for (const button of presets) button.addEventListener('click', () => {
    minutes.value = button.dataset.minutes;
    rebuild();
  });
  for (const field of [scope, format, unplayed]) field.addEventListener('change', () => rebuild());
  byId('mix-refresh').addEventListener('click', () => rebuild());
  list.addEventListener('change', updateSummary);
  rebuild();
}

document.querySelectorAll('[data-mix]').forEach(button => button.addEventListener('click', openMix));
