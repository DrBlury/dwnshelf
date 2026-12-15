// A series is an ordered set of episodes. Episode assignments are shared,
// while the recommended starting point follows the viewer.
function episodeCode(item) {
  return `S${String(item.season).padStart(2, '0')}E${String(item.number).padStart(2, '0')}`;
}

function countEpisodes(n) {
  return `${n.toLocaleString()} ${n === 1 ? 'episode' : 'episodes'}`;
}

function seasonName(season) {
  return season === 0 ? 'Specials' : `Season ${season}`;
}

function setSeriesParams(params) {
  if (state.seriesId) params.set('series', state.seriesId);
  if (state.seriesId && state.season != null) params.set('season', state.season);
}

function browseSeries(id, season = null) {
  state.seriesId = id || null;
  state.season = season;
  state.seriesPage = null;
  state.episodes = [];
  state.libraryMode = 'series';
  state.librarySearch.series = byId('library-search').value = '';
  state.selected.clear();
  resetPage('series');
  showView('library');
  renderLibraryMode();
  window.scrollTo(0, 0);
  refresh({ force: true });
}

function seriesImage(item, kind, lazy = true) {
  const id = item.cover_id || item.id;
  const version = item.thumbnail_version || 0;
  return `<span class="series-image" aria-hidden="true">${icons.film}
    <img alt="" data-cover data-thumbnail-key="${kind}:${id}:${version}"
      src="${localThumbnailUrl({ id, thumbnail_version: version })}" ${lazy ? 'loading="lazy"' : ''}>
    ${kind === 'episode' ? watchBadge(item) + `<span class="episode-play">${icons.play}</span>` : ''}
  </span>`;
}

function seriesTile(show) {
  const summary = [`${show.seasons} ${show.seasons === 1 ? 'season' : 'seasons'}`, countEpisodes(show.episodes)];
  const count = show.episodes - show.watched;
  return `<button type="button" class="series-tile" data-series="${show.id}">
    <span class="series-frame">
      ${seriesImage(show, 'series')}
      <span class="series-left">${count ? `${count} left` : icons.check + ' Watched'}</span>
    </span>
    <strong>${escapeHtml(show.title)}</strong><small>${summary.join(' · ')}</small>
  </button>`;
}

function nextEpisodeTile(item) {
  return `<article class="next-tile">
    <button class="series-tile" type="button" data-episode-start="${item.id}" data-queue-series="${item.series_id}">
      <span class="sr-only">Play</span>${seriesImage(item, 'episode')}
      <strong>${escapeHtml(item.title)}</strong>
    </button>
    <button class="text-button" type="button" data-series="${item.series_id}">
      ${escapeHtml(item.series_title)} · ${episodeCode(item)}
    </button>
  </article>`;
}

function episodeRow(item, current) {
  const title = escapeHtml(item.title);
  const marker = episodeCode(item);
  const facts = [marker, item.duration_seconds && formatDuration(item.duration_seconds),
    item.watched ? 'Watched' : timeLeft(item)].filter(Boolean);
  return `<div class="episode-row${current ? ' next-episode' : ''}">
    <button class="episode-main" type="button" data-episode-start="${item.id}">
      <span class="sr-only">${item.position_seconds ? 'Resume' : 'Play'}</span>
      ${seriesImage(item, 'episode')}
      <span class="episode-copy">
        <small>${facts.join(' · ')}</small>
        <strong>${title}</strong>
        ${item.summary ? `<span>${escapeHtml(item.summary)}</span>` : ''}
      </span>
    </button>
    <button class="icon-button episode-status${item.watched ? ' active' : ''}" type="button"
      title="${item.watched ? 'Mark unwatched' : 'Mark watched'}"
      aria-label="${item.watched ? 'Mark unwatched' : 'Mark watched'} · ${marker}"
      data-mark="${item.watched ? 'unwatched' : 'watched'}" data-video="${item.id}">${icons.check}</button>
    <button class="icon-button" type="button" data-details="${item.id}" aria-label="Details for ${title}" title="Details">${icons.info}</button>
  </div>`;
}

function renderSeries() {
  const target = byId('series-content');
  const page = state.seriesPage;
  const back = `<button type="button" class="text-button series-back" data-series="">${icons.left} All series</button>`;
  if (!page || !!state.seriesId !== ('series' in page) || (page.series && page.series.id !== state.seriesId)) {
    target.innerHTML = '<p class="muted" role="status">Loading series…</p>';
    return;
  }
  renderPagination('series');
  document.querySelector('[data-pagination="series"]').hidden = page.total <= state.pagination.series.size;
  const empty = (title, help) => `<div class="panel empty-state">${icons.film}<h3>${title}</h3><p>${help}</p></div>`;
  if (!state.seriesId) {
    preserveThumbnailNodes(target, () => {
      target.innerHTML = page.total
        ? `<div class="series-grid">${page.items.map(seriesTile).join('')}</div>`
        : state.librarySearch.series ? empty('No matching series', 'Try a different series name.')
          : empty('Group your episodes', 'Scan files named like “Northbound S01E03.mp4” or open a title’s details and choose Add to series.');
    });
    return;
  }
  const show = page.series;
  if (!show) {
    target.innerHTML = back + empty('Series unavailable', 'Its episodes may have been moved or renamed.');
    return;
  }
  const active = page.seasons.find(item => item.season === state.season);
  const scope = state.season == null ? show : active;
  const next = page.next;
  const title = state.season == null ? 'All seasons' : seasonName(state.season);
  const label = next?.watched ? 'Watch again' : next?.position_seconds ? 'Resume' : 'Play';
  const selector = (season, name) => `<button type="button" data-season="${season ?? ''}"
    aria-pressed="${season === state.season}">${name}</button>`;
  const seasonButtons = page.seasons.map(item => selector(item.season, seasonName(item.season))).join('');
  const summary = scope ? [
    state.season != null ? title : `${show.seasons} ${show.seasons === 1 ? 'season' : 'seasons'}`,
    countEpisodes(scope.episodes), `${scope.watched} watched`,
  ].join(' · ') : title;
  const expanded = state.season == null ? 'series' : 'season';
  const keyboardFocus = target.contains(document.activeElement) ? document.activeElement.dataset : null;
  preserveThumbnailNodes(target, () => {
    target.innerHTML = `${back}
      <section class="series-hero">
        ${seriesImage(next || show, 'feature', false)}
        <div class="series-title">
          <h2>${escapeHtml(show.title)}</h2>
          <div>${summary}</div>
          ${next ? `<p>${episodeCode(next)} · ${escapeHtml(next.title)}</p>
            <button type="button" class="primary" data-episode-start="${next.id}">
              ${icons.play}${label}${next.position_seconds ? ` at ${formatDuration(next.position_seconds)}` : ''}
            </button>` : ''}
        </div>
      </section>
      <div class="season-row">
        <div class="season-list" role="group" aria-label="Choose a season">
          ${selector(null, 'All seasons')}${seasonButtons}
        </div>
        ${scope && scope.episodes <= 500 ? `<button type="button" class="text-button" data-episode-review="${scope.watched === scope.episodes ? 'unplayed' : 'watched'}">
          ${icons.check}Mark ${expanded} ${scope.watched === scope.episodes ? 'unplayed' : 'watched'}</button>` : ''}
      </div>
      <div class="episode-list">${page.items.map(item => episodeRow(item, item.id === next?.id)).join('') ||
        empty('No episodes here', state.librarySearch.series ? 'Try another title or clear the search.' : 'Choose a different season.')}</div>`;
  });
  const selected = target.querySelector('[data-season][aria-pressed="true"]');
  if (selected) selected.parentElement.scrollLeft = Math.max(0, selected.offsetLeft - 8);
  if (keyboardFocus?.video) target.querySelector(`[data-video="${keyboardFocus.video}"]`)?.focus({ preventScroll: true });
}


async function useEpisodes(button) {
  const params = new URLSearchParams({ limit: 500 });
  const fromHome = button.dataset.queueSeries;
  if (fromHome) params.set('series', fromHome);
  else setSeriesParams(params);
  const review = button.dataset.episodeReview;
  if (!review) params.set('start', button.dataset.episodeStart);
  button.disabled = true;
  try {
    const page = await api(`/api/series?${params}`);
    const inView = fromHome ? currentView() === 'dashboard' : currentView() === 'library' && state.libraryMode === 'series';
    if (!button.isConnected || !inView ||
        (!playerModal.hidden && !isMiniPlayer()) || detailSession) return;
    if (!page.items.length || (!review && page.items[0].id !== Number(button.dataset.episodeStart))) {
      return toast('This episode is no longer available.', true);
    }
    if (review) {
      if (page.total !== page.items.length) return toast('Choose a smaller season to review.', true);
      button.disabled = false;
      button.focus({ preventScroll: true });
      reviewLibraryAction(page.items, review);
      return;
    }
    if (page.total > page.items.length) toast('Queued the next 500 episodes.');
    playVideos(page.items, false);
  } catch (error) {
    toast(error.message, true);
  } finally { button.disabled = false; }
}

function editEpisode(id) {
  const data = detailSession?.data;
  if (!data || data.video.id !== id) return;
  const item = data.episode || data.episode_detected;
  const match = data.episode_detected;
  const detected = match ? `${escapeHtml(match.title)} · ${episodeCode(match)}` : 'No match';
  startCatalogForm({
    title: data.episode ? 'Edit series' : 'Add to series',
    copy: `This changes where “${data.video.title}” appears for everyone. Its file stays in place.`,
    fields: `<label>Group this title<select name="mode">
        <option value="set">Assign to a series</option>
        <option value="standalone">Keep as a standalone title</option>
        <option value="auto">Use automatic matching</option>
      </select></label>
      <fieldset id="episode-fields">
        <label>Series name<input name="title" type="text" list="series-options" maxlength="200" value="${escapeHtml(item?.title || '')}" required></label>
        <datalist id="series-options"></datalist>
        <div class="episode-numbers">
          <label>Season<input name="season" type="number" min="0" max="9999" step="1" value="${item?.season ?? 1}" required></label>
          <label>Episode<input name="number" type="number" min="1" max="99999" step="1" value="${item?.number || 1}" required></label>
        </div>
        <small class="muted">Use season 0 for specials.</small>
      </fieldset>
      <small class="muted">Automatic match · ${detected}</small>`,
    focus: '[name="title"]',
    submit: 'Save changes',
    action: async ({ mode, title, season, number }) => {
      const body = mode === 'set' ? { mode, title: title.trim(), season: Number(season), number: Number(number) } : { mode };
      if (mode === 'set' && !body.title) throw new Error('Enter a series name.');
      await api(`/api/videos/${id}/episode`, { method: 'PUT', body: JSON.stringify(body) });
      toast('Series updated');
      reloadDetails();
      await refresh({ force: true });
    },
    onClose: () => { clearTimeout(timer); request?.abort(); },
  });
  const form = byId('catalog-form');
  const names = byId('series-options');
  const fields = byId('episode-fields');
  const input = form.elements.namedItem('title');
  let timer, request;
  form.elements.mode.addEventListener('change', (event) => {
    fields.hidden = fields.disabled = event.target.value !== 'set';
  });
  async function suggest() {
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    try {
      const response = await api(`/api/series?limit=20&q=${encodeURIComponent(input.value.trim())}`, { signal });
      if (!signal.aborted && names.isConnected) names.replaceChildren(...response.items.map(show => new Option(show.title, show.title)));
    } catch { /* The name can still be entered manually. */ }
  }
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(suggest, 200);
  });
  suggest();
}

function setupSeries() {
  byId('episodes-rail').addEventListener('click', event => {
    const button = event.target.closest('[data-episode-start]');
    if (button) useEpisodes(button);
  });
  byId('series-content').addEventListener('click', async (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    if ('season' in button.dataset) {
      const raw = button.dataset.season;
      const season = raw === '' ? null : Number(raw);
      if (state.season === season && !state.librarySearch.series && state.pagination.series.page === 1) return;
      state.season = season;
      state.librarySearch.series = byId('library-search').value = '';
      resetPage('series');
      syncViewUrl('push');
      await refresh({ force: true });
      if (currentView() === 'library' && state.libraryMode === 'series' && document.activeElement === document.body) {
        byId('series-content').querySelector('[data-season][aria-pressed="true"]')?.focus({ preventScroll: true });
      }
    } else if (button.dataset.episodeStart || button.dataset.episodeReview) useEpisodes(button);
  });
}
