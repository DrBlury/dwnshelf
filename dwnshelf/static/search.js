// Global search shares the existing navigation and playback handlers.
let searchSession = null;

function closeSearch() {
  if (!searchSession) return;
  const { focus, request, delay } = searchSession;
  searchSession = null;
  clearTimeout(delay);
  request?.abort();
  byId('search-modal').hidden = true;
  byId('global-search').value = '';
  byId('search-results').replaceChildren();
  state.searchResults = [];
  focus?.focus({ preventScroll: true });
}

function setupSearch() {
  const modal = byId('search-modal');
  const input = byId('global-search');
  const form = byId('global-search-form');
  const results = byId('search-results');
  const groups = byId('search-groups');
  const status = byId('search-status');
  const submit = byId('search-submit');
  // Only keep searches the viewer acted on, for the lifetime of this page.
  let recent = [];
  window.addEventListener('pagehide', () => { recent = []; closeSearch(); });

  function rememberSearch() {
    const query = input.value.trim();
    if (!query) return;
    recent = [query, ...recent.filter((term) => term.toLowerCase() !== query.toLowerCase())].slice(0, 5);
  }

  function quickAccess() {
    const shortcuts = [
      ['in_progress', 'history', 'Continue watching'], ['watch-later', 'later', 'Watch later'],
      ['my-collections', 'stack', 'Collections & smart shelves'], ['bookmarks', 'bookmark', 'Your bookmarks'],
    ];
    const items = recent.map((term, index) => `<div class="search-row">
      <button type="button" class="search-destination" data-recent="${index}">${icons.history}<span>${escapeHtml(term)}</span></button>
      <button type="button" class="icon-button" data-forget="${index}" aria-label="Remove search for ${escapeHtml(term)}">${icons.close}</button>
    </div>`).join('');
    return (items ? `<section><div class="search-row"><h3>Recent searches in this tab</h3>
      <button type="button" class="text-button" data-clear-recent>Clear all</button></div>${items}</section>` : '')
      + `<section><h3>Quick access</h3><div class="search-shortcuts">${shortcuts.map(([name, icon, label]) =>
        `<button type="button" class="search-destination" data-shortcut="${name}"><i>${icons[icon]}</i><strong>${label}</strong></button>`
      ).join('')}</div></section>`;
  }

  function renderMatches(data, query) {
    // Match literal text before escaping so highlights never split HTML entities.
    const pattern = new RegExp('(' + query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'giu');
    const highlight = (value) => query.length < 2 ? escapeHtml(value) :
      String(value).split(pattern).map((part, index) =>
        index % 2 ? `<mark>${escapeHtml(part)}</mark>` : escapeHtml(part)).join('');
    const link = (attr, icon, name, subtitle = '') => `<button type="button" class="search-destination" ${attr}>
      <i>${icons[icon]}</i><span><strong>${highlight(name)}</strong>${subtitle ? `<small>${highlight(subtitle)}</small>` : ''}</span>${icons.right}</button>`;
    function title(video) {
      const timing = video.watched ? 'Watched' : timeLeft(video) || formatDuration(video.duration_seconds);
      return `<div class="search-row">
        <a class="open-video search-result" data-video="${video.id}" href="${videoHref(video.id)}">
          <img loading="lazy" src="${localThumbnailUrl(video)}" alt="">
          <span><strong>${highlight(video.title)}</strong><small>${highlight(video.creator_name || 'Unknown creator')} · ${timing}</small></span>
          ${icons.play}</a>
        <button type="button" class="icon-button" data-append-video="${video.id}" title="Add to queue" aria-label="Add ${escapeHtml(video.title)} to queue">${icons.plus}</button>
        <button type="button" class="icon-button" data-details="${video.id}" title="View details" aria-label="View details for ${escapeHtml(video.title)}">${icons.info}</button>
      </div>`;
    }
    const matches = [
      ['creators', 'Creators', (item) => link(`data-creator-browse="${item.id}"`, 'users', item.name)],
      ['videos', 'Titles', title],
      ['series', 'Series', (item) => link(`data-series="${item.id}"`, 'film', item.title, countEpisodes(item.episodes))],
      ['albums', 'Albums', (item) => link(`data-album="${item.id}"`, 'album', item.title, item.artist)],
      ['collections', 'Collections', (item) => link(`data-collection="${item.id}"`, 'stack', item.name)],
      ['shelves', 'Smart shelves', (item) => link(`data-found-shelf="${item.id}"`, 'pin', item.name)],
      ['tags', 'Tags', (tag) => link(`data-tag-browse="${escapeHtml(tag.name)}"`, 'tag', '#' + tag.name)],
      ['bookmarks', 'Bookmarks', (mark) => link(`data-at="${mark.video_id}" data-seconds="${mark.position_ms / 1000}"`,
        'bookmark', mark.label, `${mark.title} · ${formatDuration(mark.position_ms / 1000)}`)],
    ].filter(([key]) => data[key]?.length);

    state.searchResults = data.videos;
    searchSession.shelves = data.shelves;
    if (!data.videos.length) {
      submit.dataset.searchCatalog = '';
      submit.firstElementChild.textContent = 'Search full catalog';
    }
    if (!matches.length) {
      status.textContent = 'No matches in your library.';
      results.innerHTML = `<div class="search-message"><strong>No matches in your library</strong>
        <p>Try a shorter search or include titles you haven’t downloaded yet.</p></div>`;
      return;
    }
    results.innerHTML = matches.map(([key, label, render]) =>
      `<section data-group="${key}"><h3>${label}</h3>${data[key].map(render).join('')}</section>`).join('');
    if (matches.length > 1) {
      groups.innerHTML = '<button type="button" data-filter="all" aria-pressed="true">All</button>' +
        matches.map(([key, label]) => `<button type="button" data-filter="${key}" aria-pressed="false">${label} <span>${data[key].length}</span></button>`).join('');
      groups.hidden = false;
      groups.scrollLeft = 0;
    }
    const count = matches.reduce((total, [key]) => total + data[key].length, 0);
    status.textContent = `Showing ${count} suggestion${count === 1 ? '' : 's'}. Use the arrow keys to browse.`;
  }

  function search() {
    if (!searchSession) return;
    clearTimeout(searchSession.delay);
    searchSession.request?.abort();
    const query = input.value.trim();
    state.searchResults = [];
    groups.hidden = true;
    groups.replaceChildren();
    byId('search-clear').hidden = !input.value;
    delete submit.dataset.searchCatalog;
    submit.firstElementChild.textContent = query ? 'See all matching titles' : 'Browse library';
    results.scrollTop = 0;
    status.textContent = '';
    if (!query) {
      results.innerHTML = quickAccess();
      return;
    }
    results.innerHTML = '<p class="search-message">Searching…</p>';
    const controller = new AbortController();
    searchSession.request = controller;
    searchSession.delay = setTimeout(async () => {
      try {
        const data = await api(`/api/search?q=${encodeURIComponent(query)}`, { signal: controller.signal });
        if (!controller.signal.aborted) renderMatches(data, query);
      } catch (error) {
        if (controller.signal.aborted) return;
        status.textContent = 'Search failed. Try again.';
        results.innerHTML = `<div class="search-message"><strong>Couldn’t load results</strong><p>${escapeHtml(error.message)}</p>
          <button type="button" class="secondary" data-retry-search>Try again</button></div>`;
      }
    }, 160);
  }

  function edit(query) {
    input.value = query;
    input.focus();
    search();
  }
  function show() {
    if (!searchSession) {
      searchSession = { focus: document.activeElement };
      modal.hidden = false;
      resize();
      search();
    }
    input.focus();
    input.select();
  }
  // The on-screen keyboard can shrink the visible viewport without changing 100dvh.
  function resize() {
    if (!modal.hidden && window.visualViewport) modal.style.height = `${window.visualViewport.height}px`;
  }
  window.visualViewport?.addEventListener('resize', resize);
  byId('search-launch').addEventListener('click', show);
  byId('search-close').addEventListener('click', closeSearch);
  byId('search-clear').addEventListener('click', () => edit(''));
  input.addEventListener('input', search);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const q = input.value.trim();
    rememberSearch();
    closeSearch();
    browseVideos('searchCatalog' in submit.dataset ? { q, include: '1' } : { q });
  });
  groups.addEventListener('click', (event) => {
    const filter = event.target.closest('button');
    if (!filter) return;
    for (const button of groups.children) button.setAttribute('aria-pressed', String(button === filter));
    for (const group of results.children) group.hidden = filter.dataset.filter !== 'all' && group.dataset.group !== filter.dataset.filter;
    results.scrollTop = 0;
    filter.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  });
  form.addEventListener('keydown', (event) => {
    if (event.isComposing || event.altKey || event.metaKey || event.ctrlKey) return;
    if (groups.contains(event.target) && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
      event.preventDefault();
      const buttons = [...groups.children];
      const index = buttons.indexOf(event.target) + (event.key === 'ArrowLeft' ? -1 : 1);
      const next = buttons[(index + buttons.length) % buttons.length];
      next.focus();
      next.click();
      return;
    }
    if (!['ArrowUp', 'ArrowDown'].includes(event.key)) return;
    const entries = [input, ...results.querySelectorAll(':scope > section:not([hidden]) :is(.search-result, .search-destination), .search-message button')];
    const current = event.target.closest('.search-row')?.querySelector('.search-result, .search-destination') || event.target;
    const index = Math.max(0, entries.indexOf(current));
    event.preventDefault();
    entries[(index + (event.key === 'ArrowUp' ? -1 : 1) + entries.length) % entries.length].focus();
  });
  results.addEventListener('click', (event) => {
    const button = event.target.closest('button, a');
    if (!button) return;
    const data = button.dataset;
    if ('recent' in data) return edit(recent[data.recent]);
    if ('forget' in data || 'clearRecent' in data) {
      if ('forget' in data) recent.splice(Number(data.forget), 1);
      else recent = [];
      return edit('');
    }
    if ('retrySearch' in data) return edit(input.value);
    rememberSearch();
    if (data.foundShelf) {
      const shelf = searchSession.shelves.find((item) => item.id === Number(data.foundShelf));
      closeSearch();
      if (shelf) browseVideos(shelf.filters);
    }
    if (data.at || data.shortcut) closeSearch();
    if (data.shortcut === 'bookmarks') {
      state.historyTab = 'bookmarks';
      byId('history-search').value = '';
      resetPage('history');
      goToShelf('history');
    } else if (data.shortcut) goToShelf(data.shortcut);
  });
  document.addEventListener('keydown', (event) => {
    const shortcut = (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k';
    if (!shortcut && (event.key !== '/' || event.metaKey || event.ctrlKey || event.target.matches('input, textarea, select, [contenteditable]'))) return;
    if (event.altKey || event.isComposing || document.querySelector('.modal-backdrop:not([hidden], #search-modal), .sidebar.open')) return;
    event.preventDefault();
    show();
  });
}
