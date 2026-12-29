// Keep each request below the body limit, even for lossless audio.
async function sendMusicFile(file, signal, progress) {
  const size = 1024 * 1024;
  if (!file.size || file.size > 512 * size) throw new Error('Choose a nonempty file up to 512 MiB.');
  let upload;
  try {
    for (let offset = 0; offset < file.size; offset += size) {
      signal.throwIfAborted();
      const end = Math.min(file.size, offset + size);
      const last = end === file.size;
      const params = new URLSearchParams({ filename: file.name, offset, last });
      if (upload) params.set('upload', upload);
      // Let the first chunk return its cleanup token and the last report
      // whether it was published, even if the user stopped the batch.
      const result = await api('/api/music/import?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' },
        body: file.slice(offset, end), signal: upload && !last ? signal : undefined,
      });
      if (last && result.id) return result;
      upload = result.upload || upload;
      if (last || !result.upload || result.offset !== end) {
        throw new Error('The transfer was interrupted. Try again.');
      }
      if (!signal.aborted) progress(end);
    }
  } catch (error) {
    if (upload) {
      // Cleanup must not hold up the next file when the server is offline.
      api('/api/music/import/' + encodeURIComponent(upload), { method: 'DELETE', keepalive: true }).catch(() => {});
    }
    throw error;
  }
}

function openMusicImport() {
  if (catalogForm) return;
  const controller = new AbortController();
  const { signal } = controller;
  let entries = [], running = false;
  startCatalogForm({
    title: 'Add music',
    copy: 'Import audio into the shared server library. Files with identical contents are skipped.',
    fields: `<div class="music-drop">
        ${icons.import}<strong>Choose files or drop them here</strong>
        <span>AAC, FLAC, M4A, MP3, OGG, OPUS or WAV<br>Up to 512 MiB per song</span>
        <input id="music-files" type="file" aria-label="Choose audio files" multiple accept=".aac,.flac,.m4a,.mp3,.ogg,.opus,.wav">
      </div>
      <div role="status" aria-atomic="true" id="music-import-status"></div>
      <div id="music-transfer" hidden>
        <progress id="music-import-progress" aria-label="Import progress"></progress>
        <span></span>
      </div>
      <ul id="music-import-files" aria-label="Import files" hidden></ul>
      <div class="music-import-scan">
        <strong>Already on your server?</strong>
        <p>Scan the configured library folder for new music.${state.health.worker_enabled ? '' : ' Scans wait until the worker starts.'}</p>
        <button class="secondary" type="button" id="music-scan">${icons.scan} Scan library</button>
      </div>`,
    submit: 'Import songs', focus: '#music-files',
    // Keep cancellation available throughout a transfer.
    action: () => {},
    onClose: () => {
      controller.abort();
      if (running) toast('Import stopped. Completed songs stay in the library.');
    },
  });
  const form = byId('catalog-form');
  const input = byId('music-files');
  const drop = input.parentElement;
  const scan = form.querySelector('.music-import-scan');
  const status = byId('music-import-status');
  const transfer = byId('music-transfer');
  const progress = byId('music-import-progress');
  const list = byId('music-import-files');
  const submit = form.querySelector('[type=submit]');
  const cancel = byId('catalog-cancel');
  submit.type = 'button';
  submit.disabled = true;

  function summary() {
    const count = state => entries.filter(item => item.state === state).length;
    return [
      `${count('added')} added`, `${count('duplicate')} already in library`,
      count('failed') ? `${count('failed')} failed` : '',
    ].filter(Boolean).join(' · ');
  }
  function review() {
    const failed = entries.filter(item => item.state === 'failed').length;
    const pending = entries.filter(item => item.state === 'pending').length;
    const selected = entries.length > 0;
    input.disabled = drop.hidden = false;
    transfer.hidden = true;
    drop.classList.toggle('compact', selected);
    drop.querySelector('strong').textContent = selected ? 'Choose different files' : 'Choose files or drop them here';
    scan.hidden = selected;
    submit.disabled = !selected;
    submit.hidden = false;
    submit.textContent = failed ? `Retry failed (${failed})` : selected && !pending ? 'View songs' : 'Import songs';
    cancel.textContent = selected && !pending ? 'Close' : 'Cancel';
    list.hidden = !selected;
    list.innerHTML = entries.map(({ file, state, message }) => {
      const removable = state === 'pending' || state === 'failed';
      return `<li class="${state}">
        <div><strong>${escapeHtml(file.name)}</strong><span>${escapeHtml(message)}</span></div>
        ${removable ? `<button type="button" class="icon-button" aria-label="Remove ${escapeHtml(file.name)} from import">${icons.close}</button>`
          : state === 'added' ? icons.check : icons.library}
      </li>`;
    }).join('');
    status.textContent = !selected ? '' : pending
      ? `${pending} selected · ${formatBytes(entries.reduce((n, item) => n + item.file.size, 0))}`
      : summary();
  }
  function choose(selection) {
    if (running || !selection.length) return;
    entries = [...selection].map(file => ({ file, state: 'pending', message: formatBytes(file.size) }));
    input.value = '';
    review();
  }
  input.onchange = () => choose(input.files);
  drop.ondragover = event => { event.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = event => {
    event.preventDefault();
    drop.classList.remove('over');
    choose(event.dataTransfer.files);
  };
  list.onclick = event => {
    const button = event.target.closest('button');
    if (!button || running) return;
    const index = [...list.children].indexOf(button.closest('li'));
    entries.splice(index, 1);
    review();
    (list.children[index]?.querySelector('button') || (entries.length ? submit : input)).focus();
  };
  byId('music-scan').onclick = () => { closeCatalogForm(); scanLibrary(); };
  submit.onclick = async () => {
    if (running || !entries.length) return;
    // Keep completed rows, including duplicates, out of every retry.
    const work = entries.filter(item => ['pending', 'failed'].includes(item.state));
    if (work.length) {
      running = true;
      submit.hidden = input.disabled = drop.hidden = true;
      transfer.hidden = false;
      cancel.textContent = 'Stop import';
      cancel.focus({ preventScroll: true });
      list.querySelectorAll('button').forEach(button => button.hidden = true);
      progress.max = work.length;
      const rows = new Map(entries.map((item, index) => [item, list.children[index]]));
      for (const [index, item] of work.entries()) {
        const { file } = item;
        const row = rows.get(item);
        row.className = 'importing';
        const label = `Importing ${index + 1} of ${work.length}`;
        status.textContent = `${label} · ${file.name}`;
        function report(bytes) {
          progress.value = index + bytes / (file.size || 1);
          const percentage = Math.floor(100 * progress.value / progress.max) + '%';
          progress.setAttribute('aria-valuetext', `${label}, ${percentage} complete`);
          transfer.lastElementChild.textContent = percentage;
          row.querySelector('span').textContent = `${formatBytes(bytes)} of ${formatBytes(file.size)}`;
        }
        report(0);
        list.scrollTop = row.offsetTop - (list.clientHeight - row.offsetHeight) / 2;
        try {
          const result = await sendMusicFile(file, signal, report);
          item.state = result.duplicate ? 'duplicate' : 'added';
          item.message = result.duplicate ? 'Already in library' : 'Added';
        } catch (error) {
          item.state = 'failed';
          item.message = error.message || 'The transfer was interrupted.';
        }
        if (signal.aborted) {
          // A final chunk already being checked by the server can still finish.
          refresh();
          return;
        }
        row.querySelector('span').textContent = item.message;
        row.className = item.state;
      }
      running = false;
      if (entries.some(item => item.state === 'failed')) {
        review();
        list.scrollTop = list.querySelector('.failed').offsetTop;
        submit.focus({ preventScroll: true });
        if (work.some(item => item.state === 'added')) refresh();
        return;
      }
    }
    closeCatalogForm();
    toast(summary());
    await music.go('all', '', 'newest');
  };
}
