// Music library dialogs reuse the shell's focus trap, error status and Escape handling.
const musicEditor = (() => {
  const base = '/api/music/playlists';
  const write = (path, method, fields) => api(path, { method, body: JSON.stringify(fields) });
  const selected = (list, song) => `${base}/${list.id}/tracks/${song.id}`;

  function editList(list = null, ids = []) {
    let created;
    startCatalogForm({
      title: list ? 'Edit playlist' : 'New playlist',
      copy: ids.length ? 'The selected songs will be added to your new playlist.' : 'Playlists are saved to your listening profile.',
      fields: `<label>Name<input name="name" required maxlength="100" value="${escapeHtml(list?.name || '')}" placeholder="Playlist name"></label>
        <label>Description<textarea name="description" rows="3" maxlength="500" placeholder="Optional">${escapeHtml(list?.description || '')}</textarea></label>
        ${list ? '<button id="music-delete-list" type="button" class="text-button danger">Delete playlist…</button>' : ''}`,
      submit: list ? 'Save changes' : 'Create playlist',
      action: async ({ name, description }) => {
        if (list) {
          await write(`${base}/${list.id}`, 'PATCH', { name, description });
          await refresh();
        } else {
          created = await write(base, 'POST', { name, description, video_ids: ids });
        }
      },
      onClose: () => {
        if (!created) return;
        toast(`Created playlist “${created.name}”`);
        if (currentView() === 'music') music.go('playlist', created.id);
      },
    });
    byId('music-delete-list')?.addEventListener('click', () => {
      closeCatalogForm();
      showConfirm({
        title: 'Delete playlist?', message: `“${list.name}” will be deleted from your profile. All music files stay in the library.`,
        acceptLabel: 'Delete playlist',
        action: async () => {
          await write(`${base}/${list.id}`, 'DELETE');
          await music.go('playlists');
          toast('Playlist deleted');
        },
      });
    });
  }

  function add(item, lists) {
    return addSongs([item.id], item.title, lists);
  }

  function addSongs(ids, label, lists) {
    if (!lists.length) return editList(null, ids);
    startCatalogForm({
      title: 'Add to playlist', copy: label,
      fields: `<label>Playlist<select name="playlist">${lists.map(list =>
        `<option value="${list.id}">${escapeHtml(list.name)} (${list.count})</option>`).join('')}</select></label>
        <button type="button" class="secondary" id="music-create-with-song">${icons.plus} New playlist</button>`,
      submit: ids.length === 1 ? 'Add song' : 'Add songs',
      action: async ({ playlist }) => {
        const previous = lists.find(list => list.id === Number(playlist));
        const result = await write(`${base}/${playlist}/tracks`, 'POST', { video_ids: ids });
        const count = result.count - previous.count;
        toast(count > 0 ? `Added ${count} ${count === 1 ? 'song' : 'songs'} to ${result.name}` : 'Already in this playlist');
        await refresh();
      },
    });
    byId('music-create-with-song').onclick = () => { closeCatalogForm(); editList(null, ids); };
  }

  function pick(list) {
    let request, timer, page = 0;
    const ids = new Set();
    startCatalogForm({
      title: 'Add songs', copy: `Choose up to 500 songs for “${list.name}”. Duplicates are skipped.`,
      fields: `<input type="search" id="music-pick-query" aria-label="Find songs" placeholder="Search songs, albums or artists" maxlength="200">
        <div id="music-picker"></div>
        <div id="music-pick-controls">
          <button type="button" class="icon-button" aria-label="Previous songs">${icons.left}</button>
          <span role="status"></span>
          <button type="button" class="icon-button" aria-label="Next songs">${icons.right}</button>
        </div>`,
      submit: 'Add songs',
      action: async () => {
        if (!ids.size) throw new Error('Choose a song to add.');
        const result = await write(`${base}/${list.id}/tracks`, 'POST', { video_ids: [...ids] });
        const count = result.count - list.count;
        toast(count > 0 ? `Added ${count} ${count === 1 ? 'song' : 'songs'}` : 'Already in this playlist');
        await refresh();
      },
      onClose: () => { clearTimeout(timer); request?.abort(); },
    });
    const input = byId('music-pick-query');
    const rows = byId('music-picker');
    const [prev, status, next] = byId('music-pick-controls').children;
    const submit = byId('catalog-form').querySelector('[type=submit]');
    const size = 40;
    function update() {
      submit.disabled = !ids.size;
      submit.textContent = ids.size ? `Add ${ids.size} ${ids.size === 1 ? 'song' : 'songs'}` : 'Add songs';
    }
    async function load() {
      request?.abort();
      request = new AbortController();
      const { signal } = request;
      prev.disabled = next.disabled = true;
      status.textContent = 'Searching…';
      rows.replaceChildren();
      try {
        const params = new URLSearchParams({ q: input.value, offset: size * page, limit: size });
        const result = await api('/api/music/tracks?' + params, { signal });
        if (signal.aborted) return;
        rows.innerHTML = result.items.map(item => `<label>${music.art(item)}
          <span><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.artist)}</small></span>
          <input type="checkbox" value="${item.id}" ${ids.has(item.id) ? 'checked' : ''}></label>`).join('');
        rows.scrollTop = 0;
        prev.disabled = !page;
        next.disabled = (page + 1) * size >= result.total;
        status.textContent = result.total ? `${page * size + 1}–${page * size + result.items.length} of ${result.total}` : 'No songs found';
      } catch (error) {
        if (!signal.aborted) status.textContent = error.message;
      }
    }
    input.oninput = () => {
      page = 0;
      request?.abort();
      clearTimeout(timer);
      timer = setTimeout(load, 160);
    };
    input.onkeydown = event => { if (event.key === 'Enter') event.preventDefault(); };
    prev.onclick = () => { page--; load(); };
    next.onclick = () => { page++; load(); };
    rows.onchange = event => {
      const field = event.target;
      if (field.checked && ids.size === 500) {
        field.checked = false;
        toast('Add up to 500 songs at once.', true);
      } else if (field.checked) ids.add(Number(field.value));
      else ids.delete(Number(field.value));
      update();
    };
    update();
    load();
  }

  async function move(item, list, position) {
    try {
      await write(selected(list, item), 'PUT', { position });
      await refresh();
    } catch (error) { toast(error.message, true); }
  }

  function editSong(item) {
    const path = `/api/music/tracks/${item.id}/metadata`;
    const field = (name, label, max, required = false) => `<label>${label}
      <input name="${name}" maxlength="${max}" value="${escapeHtml(item[name] || '')}" ${required ? 'required' : ''}></label>`;
    const number = (name, label, min = 1, max = 99999) => `<label>${label}
      <input type="number" name="${name}" min="${min}" max="${max}" value="${item[name] || ''}"></label>`;
    async function save(values) {
      const update = await write(path, values ? 'PUT' : 'DELETE', values);
      musicPlayer.updateTrack(update);
      toast(values ? 'Song info updated' : 'Original song info restored');
      await refresh();
    }
    startCatalogForm({
      title: 'Edit song info',
      copy: 'Changes apply to the shared catalog. The original audio file stays untouched.',
      fields: `${field('title', 'Song title', 300, true)}${field('artist', 'Artist', 200, true)}
        ${field('album_title', 'Album', 200)}${field('album_artist', 'Album artist', 200)}
        <div class="music-numbers">${number('disc', 'Disc')}${number('track', 'Track')}${number('year', 'Year', 1000, 2999)}</div>
        ${item.edited ? '<button id="music-reset" class="text-button" type="button">Restore original info…</button>' : ''}`,
      submit: 'Save changes',
      action: values => {
        for (const key of ['track', 'disc', 'year']) values[key] = Number(values[key]) || null;
        return save(values);
      },
    });
    byId('music-reset')?.addEventListener('click', () => {
      closeCatalogForm();
      showConfirm({ title: 'Restore original song info?', message: 'This removes your edits to the title, artist and album for everyone.',
        acceptLabel: 'Restore', action: () => save(null) });
    });
  }

  function more(item, list, lists) {
    const choices = [
      ['next', 'Play next', 'next', () => musicPlayer.enqueue([item], true)],
      ['queue', 'Add to queue', 'list', () => musicPlayer.enqueue([item])],
      ['add', 'Add to playlist', 'plus', () => add(item, lists)],
      ['artist', 'Go to artist', 'users', () => music.go('artist', item.artist)],
      ...(item.album_id ? [['album', 'Go to album', 'album', () => music.go('album', item.album_id)]] : []),
      ['edit', 'Edit song info', 'edit', () => editSong(item)],
      ['info', 'Details and tags', 'info', () => openDetails(item.id)],
    ];
    if (list) {
      choices.push(['position', 'Move to position', 'up', () => startCatalogForm({
        title: 'Move song', copy: item.title, submit: 'Move song',
        fields: `<label>Position in playlist<input type="number" required min="1" max="${list.count}" value="${item.playlist_position}" name="position"></label>`,
        action: async ({position}) => {
          await write(selected(list, item), 'PUT', {position: Number(position)});
          await music.go('playlist', list.id);
        },
      })]);
      choices.push(['remove', 'Remove from playlist', 'unstack', () => showConfirm({
        title: 'Remove from playlist?', message: `“${item.title}” will stay in your library.`, acceptLabel: 'Remove',
        action: async () => {
          await write(selected(list, item), 'DELETE');
          await refresh();
        },
      })]);
    }
    startCatalogForm({
      title: item.title, copy: [item.artist, item.album_title, item.media_format?.toUpperCase()].filter(Boolean).join(' · '),
      fields: `<div class="music-options">${choices.map(([key, title, icon]) =>
        `<button type="button" data-music-option="${key}">${icons[icon]} ${title}</button>`).join('')}</div>`,
      submit: 'Done', action: () => {},
    });
    byId('catalog-form').querySelector('.button-row').hidden = true;
    byId('catalog-form').querySelector('.music-options').onclick = event => {
      const key = event.target.closest('button')?.dataset.musicOption;
      const choice = choices.find(entry => entry[0] === key);
      if (choice) { closeCatalogForm(); choice[3](); }
    };
  }

  return { editList, pick, move, add, addSongs, more };
})();
