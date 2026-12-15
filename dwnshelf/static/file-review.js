// Run only on an explicit request. Closing the report leaves the check running.
const fileReview = (() => {
  const size = 24;
  const path = '/api/library/file-check';
  const labels = { empty: 'Empty file', unavailable: 'Unavailable', changed: 'Changed or unreadable' };
  let timer, request, working = false, submitting = false, matches = false, offset = 0;
  let previousCheck = '';

  function renderItems(data) {
    const total = matches ? data.duplicates : data.issues;
    byId('review-results').hidden = !data.issues && !data.duplicates;
    byId('review-issues').setAttribute('aria-pressed', String(!matches));
    byId('review-matches').setAttribute('aria-pressed', String(matches));
    byId('review-issues').textContent = `Needs attention · ${data.issues}`;
    byId('review-matches').textContent = `Identical files · ${data.duplicates}`;
    const hint = byId('review-guidance');
    if (matches) {
      hint.textContent = total
        ? `${data.groups} matching ${data.groups === 1 ? 'set' : 'sets'} · ${formatBytes(data.extra_bytes)} in extra copies. Compare titles and collections before deciding what to keep.`
        : 'No identical copies found.';
    } else {
      hint.textContent = total
        ? 'Check your storage connection. Restore missing or damaged files, then scan the library again to pick up changes.'
        : 'No missing, empty or changed files found.';
    }
    const list = byId('review-list');
    list.innerHTML = data.items.map(item => {
      const label = item.match_id ? `Set ${item.match_id} · ${formatBytes(item.bytes)}` : labels[item.issue];
      const facts = [item.creator_name, item.media_format?.toUpperCase(), `#${item.id}`].filter(Boolean).join(' · ');
      return `<button type="button" data-details="${item.id}">
        <span><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(facts)}</small></span>
        <span class="review-issue">${escapeHtml(label)}</span>${icons.right}</button>`;
    }).join('');
    list.scrollTop = 0;
    document.querySelector('.review-pages').hidden = total <= size;
    byId('review-prev').disabled = offset === 0;
    byId('review-next').disabled = offset + size >= total;
    byId('review-range').textContent = `${offset + 1}–${offset + data.items.length} of ${total}`;
  }

  function tick() {
    clearTimeout(timer);
    if (working && currentView() === 'library' && !byId('library-tools').hidden && !document.hidden) {
      timer = setTimeout(reload, 1400);
    }
  }

  async function reload() {
    clearTimeout(timer);
    request?.abort();
    request = new AbortController();
    const { signal } = request;
    const open = byId('file-review').open;
    const button = byId('review-start');
    const status = byId('review-status');
    const summary = byId('review-summary');
    const progress = byId('review-progress');
    const selected = matches;
    const pageOffset = offset;
    try {
      const data = await api(`${path}?matches=${matches}&offset=${offset}&limit=${open ? size : 0}`, { signal });
      if (signal.aborted) return;
      delete button.dataset.retry;
      working = ['files', 'compare', 'stopping'].includes(data.phase);
      button.textContent = working ? 'Stop check' : data.last ? 'Check again' : 'Check files';
      button.disabled = submitting || data.phase === 'stopping';
      progress.hidden = !working;
      if (working) {
        const { done, total } = data;
        progress.value = total ? done / total : 0;
        summary.textContent = data.phase === 'stopping' ? 'Stopping…' :
          data.phase === 'files' ? `Checking files · ${done.toLocaleString()} of ${total.toLocaleString()}` :
          `Comparing · ${formatBytes(done)} of ${formatBytes(total)}`;
        status.textContent = 'You can leave this page and check back later.';
        byId('review-results').hidden = true;
        tick();
        return;
      }
      const result = data.last ? `${data.issues} ${data.issues === 1 ? 'needs' : 'need'} attention · ${data.duplicates} identical files` : 'Missing files and duplicate copies';
      summary.textContent = data.last && !data.issues && !data.duplicates ? 'No issues found' : result;
      const stamp = data.last ? new Date(data.last.completed_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '';
      const comparison = data.last?.compared ? ` · ${data.last.compared.toLocaleString()} compared` : '';
      const latest = data.last ? `Last check ${stamp} · ${data.last.checked.toLocaleString()} checked${comparison}` : '';
      const notice = data.phase === 'failed' ? 'Could not finish the check. ' : data.phase === 'cancelled' ? 'Check cancelled. ' : '';
      status.textContent = notice + latest;
      if (!data.last || !open) return;
      if (previousCheck !== data.last.completed_at) {
        offset = 0;
        matches = !data.issues && !!data.duplicates;
        previousCheck = data.last.completed_at;
      }
      if (offset > 0 && !data.items.length) { offset = 0; return reload(); }
      if (matches !== selected || pageOffset !== offset) return reload();
      renderItems(data);
    } catch (error) {
      if (signal.aborted) return;
      status.textContent = error.message;
      summary.textContent = 'Could not read the file report';
      button.disabled = false;
      button.textContent = 'Retry';
      button.dataset.retry = '1';
    }
  }

  async function action() {
    const button = byId('review-start');
    if (button.dataset.retry) {
      delete button.dataset.retry;
      return reload();
    }
    if (submitting) return;
    clearTimeout(timer);
    request?.abort();
    submitting = button.disabled = true;
    try {
      await api(path + (working ? '/cancel' : ''), { method: 'POST' });
      offset = 0;
      previousCheck = '';
    } catch (error) { toast(error.message, true); }
    finally { submitting = false; reload(); }
  }

  function setup() {
    byId('review-start').addEventListener('click', action);
    byId('file-review').addEventListener('toggle', reload);
    byId('review-issues').addEventListener('click', () => { matches = false; offset = 0; reload(); });
    byId('review-matches').addEventListener('click', () => { matches = true; offset = 0; reload(); });
    byId('review-prev').addEventListener('click', () => { offset = Math.max(0, offset - size); reload(); });
    byId('review-next').addEventListener('click', () => { offset += size; reload(); });
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && currentView() === 'library' && !byId('library-tools').hidden) reload();
    });
  }
  return { setup, reload };
})();
