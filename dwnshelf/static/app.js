const escapeHtml = (value = '') => String(value).replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));

const icons = {
  music: '<svg viewBox="0 0 24 24"><path d="M9 17V5l12-2v12M9 9l12-2"/><ellipse cx="6" cy="18" rx="3" ry="3"/><ellipse cx="18" cy="16" rx="3" ry="3"/></svg>',
  heart: '<svg viewBox="0 0 24 24"><path d="M12 21 3.6 12.5C-1 7.1 6 0 11.2 5.3l.8.8.8-.8C18 0 25 7.1 20.4 12.5Z"/></svg>',
  album: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5"/><circle cx="12" cy="12" r="2"/><path d="M5.5 12A6.5 6.5 0 0112 5.5M18.5 12a6.5 6.5 0 01-6.5 6.5"/></svg>',
  tv: '<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="14" rx="3"/><path d="M8 21h8M12 18v3"/></svg>',
  mini: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M12 12h6v5h-6zM6 7l4 4m0-4v4H6"/></svg>',
  expand: '<svg viewBox="0 0 24 24"><path d="M9 4H4v5m16 0V4h-5m0 16h5v-5M4 15v5h5"/></svg>',
  next: '<svg viewBox="0 0 24 24"><path d="M5 5v14l11-7zM19 5v14"/></svg>',
  photo: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="m3 17 4-3 4 3 6-7 4 5"/></svg>',
  up: '<svg viewBox="0 0 24 24"><path d="M5 15l7-7 7 7"/></svg>',
  down: '<svg viewBox="0 0 24 24"><path d="M5 9l7 7 7-7"/></svg>',
  first: '<svg viewBox="0 0 24 24"><path d="M5 4h14M5 16l7-7 7 7M12 9v12"/></svg>',
  pause: '<svg viewBox="0 0 24 24"><path d="M8 5v14m8-14v14" stroke-width="3.5"/></svg>',
  external: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6m0-6L10 14m0-9H5v14h14v-5"/></svg>',
  tag: '<svg viewBox="0 0 24 24"><path d="M3 4a1 1 0 0 1 1-1h8l10 10-9 9L3 12z"/><circle cx="8" cy="8" r="1.25"/></svg>',
  unstack: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="14" rx="3"/><path d="M8 11h8M6 21h12"/></svg>',
  later: '<svg viewBox="0 0 24 24"><path d="M6 3h12a1 1 0 0 1 1 1v17l-7-4.5L5 21V4a1 1 0 0 1 1-1z"/></svg>',
  history: '<svg viewBox="0 0 24 24"><path d="M3 11a9 9 0 1 1 2.6 7.4M3 5.5V11h5.5M12 7v5l3 2"/></svg>',
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 16v-5m0-3.5v.1"/></svg>',
  shuffle: '<svg viewBox="0 0 24 24"><path d="M3 6h2c3.5 0 4 2.4 5 4M3 18h2c6 0 6-12 12-12h4m-3-3 3 3-3 3m-4 6c1 2 2 3 4 3h3m-3-3 3 3-3 3"/></svg>',
  panel: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/></svg>',
  pin: '<svg viewBox="0 0 24 24"><path d="m15 3 6 6-3 1-4 5-.5 4L5 10.5l4-.5 5-4zM9 15l-6 6"/></svg>',
  edit: '<svg viewBox="0 0 24 24"><path d="m16 4 4 4L8 20H4v-4zM13 7l4 4"/></svg>',
  bookmark: '<svg viewBox="0 0 24 24"><path d="M8 3H4v18l7-4 7 4v-7m-2-12v9m-4.5-4.5h9"/></svg>',
  cc: '<svg viewBox="0 0 24 24"><rect x="2" y="5" width="20" height="14" rx="3"/><path d="M10 10a2.5 2.5 0 1 0 0 4m7-4a2.5 2.5 0 1 0 0 4"/></svg>',
  pip: '<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="2"/><rect x="11" y="11" width="8" height="6" rx="1"/><path d="m5 7 3 3"/></svg>',
  keys: '<svg viewBox="0 0 24 24"><rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 9h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M6 12h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M9 15h6"/></svg>',
  home: '<svg viewBox="0 0 24 24"><path d="M3 10 12 3l9 7v11h-7v-7h-4v7H3z"/></svg>',
  stack: '<svg viewBox="0 0 24 24"><path d="m2 8 10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5"/></svg>',
  left: '<svg viewBox="0 0 24 24"><path d="m15 6-6 6 6 6"/></svg>',
  right: '<svg viewBox="0 0 24 24"><path d="m9 6 6 6-6 6"/></svg>',
  filter: '<svg viewBox="0 0 24 24"><path d="M3 6h18M6 12h12M9 18h6"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="m5 12 4 4L19 6"/></svg>',
  film: '<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="3"/><path d="m10 9 5 3-5 3z"/></svg>',
  grid: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>',
  library: '<svg viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V4H6.5A2.5 2.5 0 0 0 4 6.5v13Z"/><path d="M8 7h8M8 11h6"/></svg>',
  rss: '<svg viewBox="0 0 24 24"><path d="M5 5a14 14 0 0 1 14 14M5 11a8 8 0 0 1 8 8"/><circle cx="5" cy="19" r="1"/></svg>',
  activity: '<svg viewBox="0 0 24 24"><path d="M3 12h4l2.5-7 5 14 2.5-7h4"/></svg>',
  settings: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06-2.83 2.83-.06-.06A1.7 1.7 0 0 0 15 19.4a1.7 1.7 0 0 0-1 .6 1.7 1.7 0 0 0-.4 1.1V21h-4v-.09A1.7 1.7 0 0 0 8.6 19.4a1.7 1.7 0 0 0-1.88.34l-.06.06-2.83-2.83.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.6-1H3v-4h.09A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.88l-.06-.06 2.83-2.83.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.6V3h4v.09A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.88-.34l.06-.06 2.83 2.83-.06.06A1.7 1.7 0 0 0 19.4 9a1.7 1.7 0 0 0 1.6 1h.09v4H21a1.7 1.7 0 0 0-1.6 1Z"/></svg>',
  theme: '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 9 9c0-1.1-.9-2-2-2h-2.2a2 2 0 0 1-2-2V5a2 2 0 0 0-2-2Z"/><circle cx="7.5" cy="12" r=".7"/><circle cx="9.5" cy="7.5" r=".7"/><circle cx="8.8" cy="16.5" r=".7"/></svg>',
  logout: '<svg viewBox="0 0 24 24"><path d="M10 5H5v14h5M14 8l4 4-4 4M8 12h10"/></svg>',
  menu: '<svg viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
  refresh: '<svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  link: '<svg viewBox="0 0 24 24"><path d="M10 13a5 5 0 0 0 7.5.5l2-2a5 5 0 0 0-7-7l-1.2 1.2M14 11a5 5 0 0 0-7.5-.5l-2 2a5 5 0 0 0 7 7l1.2-1.2"/></svg>',
  play: '<svg viewBox="0 0 24 24"><path d="m8 5 11 7-11 7V5Z"/></svg>',
  users: '<svg viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
  drive: '<svg viewBox="0 0 24 24"><path d="M4 6h16l2 6H2l2-6Z"/><path d="M2 12v6h20v-6M6 15h.01M10 15h.01"/></svg>',
  arrow: '<svg viewBox="0 0 24 24"><path d="M5 12h14m-6-6 6 6-6 6"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>',
  scan: '<svg viewBox="0 0 24 24"><path d="M3 7V3h4M17 3h4v4M21 17v4h-4M7 21H3v-4M7 12h10"/></svg>',
  sliders: '<svg viewBox="0 0 24 24"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></svg>',
  folder: '<svg viewBox="0 0 24 24"><path d="M3 5h6l2 2h10v12H3V5Z"/></svg>',
  import: '<svg viewBox="0 0 24 24"><path d="M12 3v12m0 0 5-5m-5 5-5-5M4 21h16"/></svg>',
  list: '<svg viewBox="0 0 24 24"><path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/></svg>',
  close: '<svg viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9ZM10 21h4"/></svg>',
  lock: '<svg viewBox="0 0 24 24"><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg>',
  warning: '<svg viewBox="0 0 24 24"><path d="M12 3 2 21h20L12 3Z"/><path d="M12 9v5M12 18h.01"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6"/></svg>',
  star: '<svg viewBox="0 0 24 24"><path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-2.9-5.6 2.9 1.1-6.2L3 9.6l6.2-.9L12 3Z"/></svg>',
};

let pluginManifests = [];
try {
  pluginManifests = JSON.parse(document.querySelector('#plugin-data')?.textContent || '[]');
} catch (_) { /* invalid plugin metadata disables optional views */ }
const collectionPlugins = pluginManifests.filter((plugin) => plugin.kind === 'source_collection');
document.querySelector('#plugin-navigation').innerHTML = collectionPlugins.map((plugin) => `<button class="nav-item" data-view="${escapeHtml(plugin.view_id)}"><span data-icon="${escapeHtml(plugin.icon || 'folder')}"></span>${escapeHtml(plugin.nav_label)}</button>`).join('');
document.querySelector('#plugin-views').innerHTML = collectionPlugins.map((plugin) => {
  const view = escapeHtml(plugin.view_id); const pluginId = escapeHtml(plugin.plugin_id);
  return `<section class="view" data-page="${view}" data-plugin-view="${pluginId}"><section class="panel plugin-add-panel"><div class="plugin-add-copy"><h2>Add a source</h2><p>${escapeHtml(plugin.description)}</p></div><form class="quick-add" data-plugin-add-form="${pluginId}"><label>${escapeHtml(plugin.input_label)}<span class="input-row"><span data-icon="link"></span><input type="url" placeholder="${escapeHtml(plugin.input_placeholder || 'https://…')}" required autocomplete="off" data-plugin-source-url /><button class="primary" type="submit">Add</button></span></label><label class="check-row"><input type="checkbox" checked data-plugin-auto-download /><span>Download missing videos after the source is catalogued</span></label></form></section><div class="pagination pagination-top panel" data-pagination="${view}"></div><div class="sources-grid" data-plugin-source-grid="${pluginId}"></div><div class="panel empty-state" data-plugin-source-empty="${pluginId}" hidden><span data-icon="${escapeHtml(plugin.icon || 'folder')}"></span><h3>${escapeHtml(plugin.empty_title)}</h3><p>${escapeHtml(plugin.empty_description)}</p></div><div class="pagination panel" data-pagination="${view}"></div></section>`;
}).join('');

document.querySelectorAll('[data-icon]').forEach((element) => { element.innerHTML = icons[element.dataset.icon] || ''; });

const libraryModes = new Set(['all', 'creators', 'series', 'albums', 'tags']);
const videoLayouts = new Set(['list', 'grid']);
const previewFrameCount = 8;
const previewHoverDelayMs = 320;
const previewFrameIntervalMs = 850;
const hoverPreviewSupported = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
const hoverPreviewAutoPlay = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let storedLibraryMode = 'all';
let storedVideoLayout = 'grid';
try {
  storedLibraryMode = localStorage.getItem('dwnshelf.libraryMode') || 'all';
  storedVideoLayout = localStorage.getItem('dwnshelf.videoLayout') || 'grid';
} catch (_) { /* storage unavailable */ }
const paginationDefaults = { library: 30, favorites: 30, newVideos: 30, later: 30, history: 30, creators: 24, series: 24, albums: 24, tags: 50, sources: 24, notifications: 25, jobs: 100, transfers: 25 };
paginationDefaults.music = 50;
collectionPlugins.forEach((plugin) => { paginationDefaults[plugin.view_id] = Number(plugin.page_size) || 24; });
const pagination = Object.fromEntries(Object.entries(paginationDefaults).map(([key, fallback]) => {
  let size = fallback;
  try {
    const stored = Number(localStorage.getItem(`dwnshelf.pageSize.${key}`));
    if (Number.isInteger(stored) && stored >= 1 && stored <= 500) size = stored;
  } catch (_) { /* storage unavailable */ }
  return [key, { page: 1, size, total: 0 }];
}));
const state = {
  stats: {}, health: {}, videos: [], favorites: [], newVideos: [], recentVideos: [], sources: [], pluginSources: {}, notifications: [], creators: [], tags: [], jobs: [], recentJobs: [], downloadJobs: [], downloadJobStatusCounts: {}, settings: {},
  importText: '', previewCount: 0, settingsDirty: false, settingsRevision: 0, selected: new Map(), currentVideo: null, mergeSourceId: null,
  libraryMode: libraryModes.has(storedLibraryMode) ? storedLibraryMode : 'all',
  videoLayout: videoLayouts.has(storedVideoLayout) ? storedVideoLayout : 'grid',
  includeNotDownloaded: false, creatorId: null, collectionId: null, sourceId: null, sourceTitle: '',
  later: [], homeLater: [], historyItems: [], pinned: [], smartItems: [], shelves: [],
  filterLater: false, filterFavorite: false, editShelfId: null, historyTab: 'played',
  get bookmarks() { return this.historyTab === 'bookmarks'; },
  homeLayout: null, homeCollections: [], collections: [], continuing: [], starred: [], searchResults: [], featuredId: null,
  nextEpisodes: [], seriesId: null, season: null, seriesPage: null, episodes: [],
  albumId: null, albumPage: null, albumTracks: [],
  librarySearch: { all: '', creators: '', series: '', albums: '', tags: '' }, newVideosSearch: '', selectedTag: '',
  assetVersion: null, auth: {}, authLoaded: false, cache: {},
  pagination,
};
const renderSignatures = new Map();
const videoSignatureKeys = new Set(videoLists);
let refreshController = null;
let refreshPromise = null;
let refreshView = null;
let lastHealthLoad = 0;
let lastCreatorsLoad = 0;
let lastTagsLoad = 0;
let previewStartTimer = null;
let previewSession = null;
let previewSerial = 0;
const pageCopy = {
  dashboard: 'Overview', tv: 'TV mode', library: 'Library', 'watch-later': 'Watch later', history: 'History', 'my-collections': 'Collections', favorites: 'Favorites',
  'new-videos': 'New videos', sources: 'Sources', jobs: 'Activity',
  notifications: 'Notifications', settings: 'Settings', music: 'Music',
};
collectionPlugins.forEach((plugin) => { pageCopy[plugin.view_id] = plugin.title; });
const paginationViewKeys = { 'watch-later': 'later', history: 'history', favorites: 'favorites', 'new-videos': 'newVideos', sources: 'sources', notifications: 'notifications', jobs: 'jobs' };
paginationViewKeys.music = 'music';
collectionPlugins.forEach((plugin) => { paginationViewKeys[plugin.view_id] = plugin.view_id; });
const formatBytes = (bytes) => {
  if (bytes == null || !Number.isFinite(Number(bytes))) return '—';
  const units = ['B', 'KB', 'MB', 'GB', 'TB']; let value = Number(bytes); let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  return `${value >= 10 || unit === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unit]}`;
};
const formatDuration = (seconds) => {
  if (seconds == null || seconds === '' || !Number.isFinite(Number(seconds)) || Number(seconds) < 0) return 'Unknown';
  const rounded = Math.round(Number(seconds)); const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor((rounded % 3600) / 60); const remaining = rounded % 60;
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${String(remaining).padStart(2, '0')}` : `${minutes}:${String(remaining).padStart(2, '0')}`;
};
const formatDate = (value) => {
  if (!value) return 'Unknown';
  const date = new Date(value.length === 8 ? `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}T00:00:00` : value);
  return Number.isNaN(date.getTime()) ? 'Unknown' : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date);
};
const relativeTime = (value) => {
  if (!value) return 'Just now'; const timestamp = new Date(value).getTime(); if (Number.isNaN(timestamp)) return 'Unknown'; const seconds = Math.round((timestamp - Date.now()) / 1000); const abs = Math.abs(seconds);
  const [amount, unit] = abs < 60 ? [seconds, 'second'] : abs < 3600 ? [Math.round(seconds / 60), 'minute'] : abs < 86400 ? [Math.round(seconds / 3600), 'hour'] : [Math.round(seconds / 86400), 'day'];
  return new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' }).format(amount, unit);
};
const labelJob = (job) => ({ discover_url: 'Inspect source', sync_source: 'Refresh source', download_video: 'Download video', scan_library: 'Scan library', import_ytdl_sub: 'Import ytdl-sub', repair_video: 'Repair video details', repair_library: 'Repair library details', delete_videos: 'Delete video files' }[job.kind] || job.kind);
const platformName = (value = '') => ({ local: 'Local files', imported: 'Imported sources', generic: 'Other platforms' }[String(value).toLowerCase()] || String(value || 'Other').replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase()));
const creatorInitials = (name = '') => String(name).trim().split(/\s+/).slice(0, 2).map((part) => part[0] || '').join('').toUpperCase() || '?';
const creatorPlatforms = (creator) => (creator.platforms?.length ? creator.platforms : [creator.extractor || 'other']).map(platformName);
const videoHref = (videoId) => `/videos/${encodeURIComponent(videoId)}`;
const pageCount = (key) => Math.max(1, Math.ceil(state.pagination[key].total / state.pagination[key].size));
const pageOffset = (key) => (state.pagination[key].page - 1) * state.pagination[key].size;

function setPageTotal(key, total) {
  const pager = state.pagination[key]; pager.total = Math.max(0, Number(total) || 0);
  pager.page = Math.min(Math.max(1, pager.page), pageCount(key));
}

function pageItems(key, items) {
  setPageTotal(key, items.length);
  return items.slice(pageOffset(key), pageOffset(key) + state.pagination[key].size);
}

function applyPage(key, response) {
  setPageTotal(key, response.total);
  return Array.isArray(response.items) ? response.items : [];
}

function applyDurationFilter(params, selector) {
  const [direction, rawSeconds] = document.querySelector(selector).value.split(':', 2);
  const seconds = Number(rawSeconds);
  if (!['min', 'max'].includes(direction) || !Number.isFinite(seconds) || seconds <= 0) return;
  params.set(`${direction}_duration_seconds`, String(seconds));
}

function renderPagination(key) {
  const targets = document.querySelectorAll(`[data-pagination="${key}"]`); if (!targets.length) return;
  const pager = state.pagination[key]; const pages = pageCount(key); const start = pager.total ? pageOffset(key) + 1 : 0; const end = Math.min(pageOffset(key) + pager.size, pager.total);
  const markup = `<span class="pagination-summary">${start.toLocaleString()}–${end.toLocaleString()} of ${pager.total.toLocaleString()}</span><div class="pagination-controls"><button class="pagination-button" type="button" data-page-action="first" aria-label="First page" ${pager.page <= 1 ? 'disabled' : ''}>«</button><button class="pagination-button" type="button" data-page-action="previous" aria-label="Previous page" ${pager.page <= 1 ? 'disabled' : ''}>‹</button><label class="pagination-page">Page <input type="number" min="1" max="${pages}" value="${pager.page}" inputmode="numeric" data-page-number /> <span>of ${pages.toLocaleString()}</span></label><button class="pagination-button" type="button" data-page-action="next" aria-label="Next page" ${pager.page >= pages ? 'disabled' : ''}>›</button><button class="pagination-button" type="button" data-page-action="last" aria-label="Last page" ${pager.page >= pages ? 'disabled' : ''}>»</button><label class="pagination-size">Per page <input type="number" min="1" max="500" value="${pager.size}" inputmode="numeric" list="page-size-options" data-page-size /></label></div>`;
  targets.forEach((target) => {
    target.hidden = pager.total === 0 || (pages === 1 && target.classList.contains('pagination-top'));
    target.classList.toggle('single-page', pages === 1);
    const activeInput = target.contains(document.activeElement) && document.activeElement.matches('[data-page-number], [data-page-size]');
    if (activeInput) {
      target.querySelector('.pagination-summary').textContent = `${start.toLocaleString()}–${end.toLocaleString()} of ${pager.total.toLocaleString()}`;
      target.querySelector('.pagination-page span').textContent = `of ${pages.toLocaleString()}`;
      target.querySelectorAll('[data-page-action]').forEach((button) => {
        button.disabled = ['first', 'previous'].includes(button.dataset.pageAction) ? pager.page <= 1 : pager.page >= pages;
      });
    } else target.innerHTML = markup;
  });
}

function resetPage(key) {
  state.pagination[key].page = 1;
}

function paginationKeyForView(name) {
  if (name === 'library') return state.libraryMode === 'all' ? 'library' : state.libraryMode;
  return paginationViewKeys[name] || null;
}

function currentView() {
  return document.querySelector('.view.active')?.dataset.page || 'dashboard';
}

function readRoute() {
  const [requestedName, query = ''] = location.hash.slice(1).split('?', 2);
  const name = requestedName;
  return { name: Object.hasOwn(pageCopy, name) ? name : 'dashboard', valid: Object.hasOwn(pageCopy, name), params: new URLSearchParams(query) };
}

function restorePaginationFromRoute(route) {
  if (route.name === 'music') music.restore(route.params);
  if (route.name === 'library') {
    // A Library link without a mode can still carry creator, source or tag filters.
    const mode = route.params.get('mode');
    state.libraryMode = libraryModes.has(mode) ? mode : 'all';
    state.librarySearch[state.libraryMode] = (route.params.get('q') || '').slice(0, 200);
    const series = route.params.get('series');
    state.seriesId = mode === 'series' && /^[a-f0-9]{24}$/.test(series) ? series : null;
    const season = route.params.get('season');
    state.season = state.seriesId && /^\d{1,4}$/.test(season) ? Number(season) : null;
    const album = route.params.get('album');
    state.albumId = mode === 'albums' && /^[a-f0-9]{24}$/.test(album) ? album : null;
    if (state.libraryMode === 'all') applyLibraryFilters(route.params);
    else state.selected.clear();
  }
  if (route.name === 'my-collections') byId('collection-search').value = (route.params.get('q') || '').slice(0, 200);
  if (route.name === 'history' || route.name === 'watch-later') {
    byId(route.name === 'history' ? 'history-search' : 'later-search').value = (route.params.get('q') || '').slice(0, 200);
    if (route.name === 'history') {
      const tab = route.params.get('tab');
      state.historyTab = ['bookmarks', 'in_progress', 'watched'].includes(tab) ? tab : 'played';
    }
  }
  if (route.name === 'favorites') byId('favorites-search').value = (route.params.get('q') || '').slice(0, 200);
  if (route.name === 'jobs') {
    byId('transfer-search').value = (route.params.get('q') || '').slice(0, 200);
    byId('transfer-status').value = route.params.get('status') || '';
    if (byId('transfer-status').selectedIndex < 0) byId('transfer-status').value = '';
    const page = Number(route.params.get('downloads'));
    state.pagination.transfers.page = Number.isSafeInteger(page) && page >= 1 && page <= 100000000 ? page : 1;
    const size = Number(route.params.get('downloadSize'));
    if (Number.isInteger(size) && size >= 1 && size <= 500) state.pagination.transfers.size = size;
  }
  if (route.name === 'sources') {
    byId('source-search').value = (route.params.get('q') || '').slice(0, 200);
    byId('source-filter').value = route.params.get('filter') || '';
    if (byId('source-filter').selectedIndex < 0) byId('source-filter').value = '';
  }
  if (route.name === 'new-videos') restoreInboxFilters(route.params);
  const key = paginationKeyForView(route.name); if (!key) return;
  const page = Number(route.params.get('page')); const pageSize = Number(route.params.get('pageSize'));
  state.pagination[key].page = Number.isSafeInteger(page) && page >= 1 && page <= 100_000_000 ? page : 1;
  if (Number.isInteger(pageSize) && pageSize >= 1 && pageSize <= 500) state.pagination[key].size = pageSize;
}

function viewUrl(name) {
  const params = new URLSearchParams(); const key = paginationKeyForView(name);
  if (name === 'music') music.save(params);
  if (name === 'library') {
    params.set('mode', state.libraryMode);
    if (state.libraryMode === 'all') saveLibraryFilters(params);
    if (state.libraryMode === 'series' && state.seriesId) setSeriesParams(params);
    if (state.libraryMode === 'albums' && state.albumId) params.set('album', state.albumId);
    if (state.librarySearch[state.libraryMode]) params.set('q', state.librarySearch[state.libraryMode]);
  }
  if (name === 'history' || name === 'watch-later') {
    const query = byId(name === 'history' ? 'history-search' : 'later-search').value;
    if (query) params.set('q', query);
    if (name === 'history' && state.historyTab !== 'played') params.set('tab', state.historyTab);
  }
  if (name === 'favorites' && byId('favorites-search').value) params.set('q', byId('favorites-search').value);
  if (name === 'jobs') {
    if (byId('transfer-search').value) params.set('q', byId('transfer-search').value);
    if (byId('transfer-status').value) params.set('status', byId('transfer-status').value);
    params.set('downloads', state.pagination.transfers.page);
    params.set('downloadSize', state.pagination.transfers.size);
  }
  if (name === 'sources') {
    if (byId('source-search').value) params.set('q', byId('source-search').value);
    if (byId('source-filter').value) params.set('filter', byId('source-filter').value);
  }
  if (name === 'new-videos') saveInboxFilters(params);
  if (name === 'my-collections' && byId('collection-search').value) params.set('q', byId('collection-search').value);
  if (key) {
    params.set('page', String(state.pagination[key].page));
    params.set('pageSize', String(state.pagination[key].size));
  }
  if (detailSession) params.set('details', detailSession.id);
  const query = params.toString();
  return `/#${name}${query ? `?${query}` : ''}`;
}

function syncViewUrl(mode = 'replace', name = currentView()) {
  const url = viewUrl(name); const current = `${location.pathname}${location.search}${location.hash}`;
  if (url === current) return;
  history[mode === 'push' ? 'pushState' : 'replaceState'](detailSession ? history.state : null, '', url);
}

function updatePagination(key) {
  if (key === 'music') window.scrollTo(0, 0);
  if (paginationKeyForView(currentView()) === key || key === 'transfers') syncViewUrl('push');
  const topPager = document.querySelector(`[data-pagination="${key}"].pagination-top`);
  if (topPager) topPager.scrollIntoView({ block: 'start' });
  renderPagination(key);
  if (key === 'creators' || key === 'tags') renderLibraryMode();
  else {
    const view = document.querySelector('.view.active'); view?.setAttribute('aria-busy', 'true');
    stopHoverPreview();
    refresh({ paginationOnly: true });
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, { priority: 'high', headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }, ...options });
  if (!response.ok) {
    if (response.status === 401 && window.dwnshelfSite?.auth_enabled) {
      const next = `${location.pathname}${location.search}${location.hash}`;
      location.assign(`/login?next=${encodeURIComponent(next)}`);
    }
    let detail = `Request failed (${response.status})`;
    try { const value = await response.json(); detail = Array.isArray(value.detail) ? value.detail.map((item) => item.msg || 'Invalid value').join('; ') : value.detail || detail; } catch (_) { /* no JSON */ }
    throw Object.assign(new Error(detail), { status: response.status });
  }
  return response.json();
}

function toast(message, error = false) {
  const element = document.createElement('div'); element.className = `toast${error ? ' error' : ''}`;
  element.innerHTML = `<i></i><span>${escapeHtml(message)}</span>`; document.querySelector('#toast-stack').appendChild(element);
  setTimeout(() => element.remove(), 4500);
}

function showView(name, { updateUrl = true } = {}) {
  const previous = currentView();
  document.querySelectorAll('.view').forEach((page) => page.classList.toggle('active', page.dataset.page === name));
  document.querySelectorAll('.nav-item[data-view]').forEach((item) => {
    const active = item.dataset.view === name;
    item.classList.toggle('active', active);
    if (active) item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
  });
  document.querySelectorAll('.phone-tabs button').forEach((item) => {
    if (item.dataset.go === name) item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
  });
  document.querySelector('#page-title').textContent = pageCopy[name];
  const addLabel = name === 'music' ? 'Add music' : 'Add source';
  byId('top-add-button').setAttribute('aria-label', addLabel);
  byId('top-add-button').querySelector('.top-add-label').textContent = addLabel;
  if (previous === 'music' && name !== previous) music.leave();
  byId('customize-home').hidden = name !== 'dashboard' || !state.homeLayout;
  tvMode.activate(name === 'tv');
  byId('open-tv').hidden = name !== 'dashboard' || !state.stats.available;
  if (!state.currentVideo || isMiniPlayer()) document.title = `${pageCopy[name]} — ${window.dwnshelfSite.name}`;
  closeSidebar();
  if (previous === 'library' && previous !== name) {
    state.selected.clear();
    updateBulkBar();
  }
  if (previous === 'new-videos' && previous !== name) clearInboxSelection();
  if (previous !== name) window.scrollTo(0, 0);
  if (updateUrl) syncViewUrl('push', name);
  if (name === 'dashboard') document.querySelectorAll('.shelf-track').forEach(updateShelf);
}

function localThumbnailUrl(video) {
  const version = encodeURIComponent(video.thumbnail_version || 0);
  return `/api/videos/${video.id}/thumbnail?v=${version}`;
}

function mediaThumb(video) {
  const fallback = video.thumbnail_url || '';
  const local = video.status === 'available' || Boolean(video.has_local_cover);
  const source = local ? localThumbnailUrl(video) : fallback || `/api/videos/${video.id}/remote-thumbnail`;
  const thumbnailKey = local
    ? `local:${video.id}:${video.thumbnail_version || 0}`
    : `remote:${video.id}:${source}`;
  const preview = video.audio_format ? '' : `data-preview-video="${video.id}" data-preview-version="${escapeHtml(video.file_size_bytes || 0)}" data-preview-duration="${escapeHtml(video.duration_seconds || 0)}"`;
  const content = source ? `<img src="${escapeHtml(source)}" data-thumbnail-key="${escapeHtml(thumbnailKey)}" data-fallback="${escapeHtml(fallback)}" alt="" loading="lazy" decoding="async" fetchpriority="low" referrerpolicy="no-referrer" />` : icons.play;
  return video.status === 'available'
    ? `<a class="media-thumb open-video" href="${videoHref(video.id)}" target="_blank" rel="noopener noreferrer" data-video="${video.id}" ${preview} aria-label="Play ${escapeHtml(video.title)}" title="Play ${escapeHtml(video.title)}">${content}<span class="hover-play">${icons.play}</span>${watchBadge(video)}</a>`
    : video.source_url
      ? `<a class="media-thumb" href="${escapeHtml(video.source_url)}" target="_blank" rel="noopener noreferrer" title="Open original">${content}</a>`
      : `<span class="media-thumb">${content}</span>`;
}

function preserveThumbnailNodes(target, update) {
  const thumbnails = new Map();
  target.querySelectorAll('img[data-thumbnail-key]').forEach((image) => {
    thumbnails.set(image.dataset.thumbnailKey, image);
  });
  update();
  target.querySelectorAll('img[data-thumbnail-key]').forEach((replacement) => {
    const existing = thumbnails.get(replacement.dataset.thumbnailKey);
    if (existing) {
      replacement.replaceWith(existing);
      existing.parentElement?.classList.toggle('portrait-media', hasPortraitDimensions(existing.naturalWidth, existing.naturalHeight));
    }
  });
}

function previewFrameUrl(thumb, index) {
  const videoId = encodeURIComponent(thumb.dataset.previewVideo);
  const version = encodeURIComponent(thumb.dataset.previewVersion || 0);
  return `/api/videos/${videoId}/preview/${index}?v=${version}`;
}

function previewTimeLabel(thumb, index) {
  const duration = Number(thumb.dataset.previewDuration || 0);
  if (!Number.isFinite(duration) || duration <= 0) return `${index + 1} of ${previewFrameCount}`;
  return `${formatDuration(duration * ((index + 1) / (previewFrameCount + 1)))} · ${index + 1} of ${previewFrameCount}`;
}

function hasPortraitDimensions(width, height) {
  const resolvedWidth = Number(width); const resolvedHeight = Number(height);
  return Number.isFinite(resolvedWidth) && Number.isFinite(resolvedHeight)
    && resolvedWidth > 0 && resolvedHeight > 0 && resolvedHeight > resolvedWidth;
}

function positionFloatingPreview(surface, thumb) {
  const bounds = thumb.getBoundingClientRect(); const portrait = surface.classList.contains('portrait-preview');
  const width = portrait ? 180 : 320; const height = portrait ? 320 : 180; const gap = 12; const margin = 12;
  let left = bounds.right + gap;
  if (left + width > window.innerWidth - margin) left = bounds.left - width - gap;
  left = Math.max(margin, Math.min(left, window.innerWidth - width - margin));
  const top = Math.max(margin, Math.min(bounds.top + (bounds.height - height) / 2, window.innerHeight - height - margin));
  surface.style.left = `${Math.round(left)}px`; surface.style.top = `${Math.round(top)}px`;
}

function createPreviewSurface(thumb) {
  const inline = Boolean(thumb.closest('.video-card'));
  let surface;
  if (inline) {
    surface = thumb; surface.classList.add('hover-preview-inline');
  } else {
    surface = document.querySelector('#hover-preview-popover');
    if (!surface) {
      surface = document.createElement('div'); surface.id = 'hover-preview-popover'; surface.className = 'hover-preview-popover';
      document.body.appendChild(surface);
    }
    surface.replaceChildren(); positionFloatingPreview(surface, thumb); surface.classList.add('preview-visible');
  }
  const image = document.createElement('img'); image.className = 'hover-preview-frame'; image.dataset.previewFrame = 'true'; image.alt = '';
  const status = document.createElement('span'); status.className = 'hover-preview-status'; status.textContent = 'Loading preview…';
  const progress = document.createElement('span'); progress.className = 'hover-preview-progress';
  const markers = Array.from({ length: previewFrameCount }, () => { const marker = document.createElement('i'); progress.appendChild(marker); return marker; });
  surface.append(image, status, progress);
  return { surface, image, status, markers, inline, ready: false };
}

function stopHoverPreview(thumb = null) {
  clearTimeout(previewStartTimer); previewStartTimer = null;
  if (!previewSession || (thumb && previewSession.thumb !== thumb)) return;
  clearTimeout(previewSession.frameTimer); clearTimeout(previewSession.resumeTimer); previewSerial += 1;
  const { surface, image, status, markers, inline } = previewSession.elements;
  if (inline) {
    image.remove(); status.remove(); markers[0]?.parentElement?.remove();
    surface.classList.remove('hover-preview-inline', 'preview-loading', 'preview-ready', 'preview-unavailable', 'portrait-preview');
  } else {
    surface.classList.remove('preview-visible', 'preview-loading', 'preview-ready', 'preview-unavailable', 'portrait-preview');
    surface.replaceChildren();
  }
  previewSession = null;
}

function scheduleNextPreviewFrame(session) {
  clearTimeout(session.frameTimer);
  if (!hoverPreviewAutoPlay || !session.autoPlay || session.unavailable) return;
  session.frameTimer = setTimeout(() => {
    if (previewSession !== session) return;
    loadPreviewFrame(session, ((session.currentIndex ?? -1) + 1) % previewFrameCount);
  }, previewFrameIntervalMs);
}

function loadPreviewFrame(session, index) {
  if (previewSession !== session || session.loadingIndex === index || (session.currentIndex === index && session.elements.ready)) return;
  const serial = session.serial; const requestSerial = ++session.requestSerial; session.loadingIndex = index;
  session.elements.surface.classList.add('preview-loading'); session.elements.surface.classList.remove('preview-unavailable');
  session.elements.status.textContent = session.elements.ready ? previewTimeLabel(session.thumb, session.currentIndex) : 'Loading preview…';
  const next = new Image(); next.decoding = 'async';
  next.addEventListener('load', () => {
    if (previewSession !== session || session.serial !== serial || session.requestSerial !== requestSerial) return;
    session.loadingIndex = null; session.currentIndex = index; session.elements.ready = true;
    session.elements.surface.classList.toggle('portrait-preview', hasPortraitDimensions(next.naturalWidth, next.naturalHeight));
    if (!session.elements.inline) positionFloatingPreview(session.elements.surface, session.thumb);
    session.elements.image.src = next.src; session.elements.status.textContent = previewTimeLabel(session.thumb, index);
    session.elements.markers.forEach((marker, markerIndex) => marker.classList.toggle('active', markerIndex === index));
    session.elements.surface.classList.remove('preview-loading'); session.elements.surface.classList.add('preview-ready');
    scheduleNextPreviewFrame(session);
  }, { once: true });
  next.addEventListener('error', () => {
    if (previewSession !== session || session.serial !== serial || session.requestSerial !== requestSerial) return;
    session.loadingIndex = null; session.unavailable = true; session.autoPlay = false;
    session.elements.status.textContent = 'Preview unavailable';
    session.elements.surface.classList.remove('preview-loading'); session.elements.surface.classList.add('preview-unavailable');
  }, { once: true });
  next.src = previewFrameUrl(session.thumb, index);
}

function startHoverPreview(thumb) {
  if (!hoverPreviewSupported || !thumb.isConnected) return;
  stopHoverPreview();
  const session = {
    thumb,
    elements: createPreviewSurface(thumb),
    serial: ++previewSerial,
    requestSerial: 0,
    currentIndex: null,
    loadingIndex: null,
    autoPlay: true,
    unavailable: false,
    frameTimer: null,
    resumeTimer: null,
  };
  previewSession = session; loadPreviewFrame(session, 0);
}

function queueHoverPreview(thumb) {
  if (!hoverPreviewSupported) return;
  clearTimeout(previewStartTimer);
  previewStartTimer = setTimeout(() => startHoverPreview(thumb), previewHoverDelayMs);
}

function previewOwner(target) {
  const direct = target.closest?.('.media-thumb[data-preview-video]');
  const container = target.closest?.('.video-card, .library-table tbody tr');
  const thumb = direct || container?.querySelector('.media-thumb[data-preview-video]');
  return thumb ? { thumb, container: container || thumb } : null;
}

function videoTitle(video) {
  if (video.status === 'available') return `<a class="video-title" href="/#dashboard?details=${video.id}" data-details="${video.id}" title="Details for ${escapeHtml(video.title)}">${escapeHtml(video.title)}</a>`;
  if (video.source_url) return `<a class="video-title" href="${escapeHtml(video.source_url)}" target="_blank" rel="noopener noreferrer" title="Open original">${escapeHtml(video.title)}</a>`;
  return `<span class="video-title">${escapeHtml(video.title)}</span>`;
}

function creatorButton(video) {
  return video.creator_id
    ? `<button class="creator-link" type="button" data-creator-browse="${video.creator_id}">${escapeHtml(video.creator_name || 'Unknown')}</button>`
    : escapeHtml(video.creator_name || 'Unknown');
}

function favoriteButton(video, placement = '') {
  const active = Boolean(video.favorite); const label = active ? `Remove ${video.title} from favorites` : `Add ${video.title} to favorites`;
  return `<button class="favorite-action${active ? ' active' : ''}${placement ? ` ${placement}` : ''}" type="button" data-video="${video.id}" aria-label="${escapeHtml(label)}" aria-pressed="${active}" title="${escapeHtml(label)}">${icons.star}</button>`;
}

function videoCard(video, { actions = false, selectable = false, shelf = false, inbox = false } = {}) {
  const available = video.status === 'available';
  const duration = formatDuration(video.duration_seconds);
  const badge = [video.audio_format && 'Audio', duration !== 'Unknown' && duration].filter(Boolean).join(' · ');
  const selection = selectable && available
    ? `<label class="video-card-select"><input class="video-select" type="checkbox" data-video="${video.id}" aria-label="Select ${escapeHtml(video.title)}" ${state.selected.has(Number(video.id)) ? 'checked' : ''} /></label>`
    : inbox ? inboxCheckbox(video) : '';
  const menu = available && (actions || shelf) ? rowActions(video) : '';
  const remaining = timeLeft(video);
  const date = formatDate(video.upload_date || video.downloaded_at || video.discovered_at);
  const detail = remaining ? `<span class="time-left"><span class="separator"> · </span>${remaining}</span>`
    : shelf ? '' : `<span class="card-date"> · ${date}</span>`;
  return `<article class="video-card">
    <div class="video-card-visual">${mediaThumb(video)}
      ${badge ? `<span class="duration-badge">${badge}</span>` : ''}
      ${selection}${favoriteButton(video, 'on-media')}
    </div>
    <div class="video-card-body">
      <div class="video-card-copy">${videoTitle(video)}
        <span class="video-card-creator">${creatorButton(video)}${detail}</span>
      </div>${menu}
    </div>
    ${available ? '' : `<div class="video-card-footer"><span class="status ${escapeHtml(video.status)}">${escapeHtml(video.status)}</span>${actions ? rowActions(video) : ''}</div>`}
  </article>`;
}

function syncVideoLayout() {
  const grid = state.videoLayout === 'grid';
  document.querySelectorAll('[data-video-layout]').forEach((button) => {
    const active = button.dataset.videoLayout === state.videoLayout;
    button.classList.toggle('active', active); button.setAttribute('aria-pressed', String(active));
  });
  document.querySelector('.library-table-wrap').hidden = grid;
  document.querySelector('#library-card-grid').hidden = !grid;
}

function setVideoLayout(layout) {
  if (!videoLayouts.has(layout) || layout === state.videoLayout) return;
  state.videoLayout = layout;
  try { localStorage.setItem('dwnshelf.videoLayout', layout); } catch (_) { /* storage unavailable */ }
  if (currentView() === 'library' && state.libraryMode === 'all') renderLibrary();
}

function renderStats() {
  byId('open-tv').hidden = currentView() !== 'dashboard' || !state.stats.available;
  ['available', 'sources', 'creators'].forEach((key) => { document.querySelector(`[data-stat="${key}"]`).textContent = Number(state.stats[key] || 0).toLocaleString(); });
  document.querySelector('[data-stat="free"]').textContent = formatBytes(state.stats.disk_free_bytes);
  const count = Number(state.stats.active_jobs || 0); const badge = document.querySelector('#active-job-count'); badge.textContent = count; badge.hidden = count === 0;
  const newCount = Number(state.stats.new_videos || 0); const newBadge = document.querySelector('#new-video-count'); newBadge.textContent = newCount; newBadge.hidden = newCount === 0;
  const favoriteCount = Number(state.stats.favorites || 0); const favoriteBadge = document.querySelector('#favorite-count'); favoriteBadge.textContent = favoriteCount; favoriteBadge.hidden = favoriteCount === 0;
  const notificationCount = Number(state.stats.inaccessible_sources || 0); const notificationBadge = document.querySelector('#notification-count'); notificationBadge.textContent = notificationCount; notificationBadge.hidden = notificationCount === 0;
}

function rowActions(video) {
  if (video.status !== 'available') {
    if (['queued', 'downloading'].includes(video.status)) return '<button class="mini-action" data-track-download>View activity</button>';
    if (!video.source_url) return '<span class="muted">No download link</span>';
    return `<button class="mini-action download-action" data-video="${video.id}">${video.status === 'failed' ? 'Retry' : 'Download'}</button>`;
  }
  return `<details class="row-menu">
    <summary aria-label="Actions for ${escapeHtml(video.title)}">•••</summary>
    <div>
      <button data-details="${video.id}">View details</button>
      <button data-later="${video.id}" data-saved="${Boolean(video.saved_at)}">${video.saved_at ? 'Remove from Watch later' : 'Watch later'}</button>
      <a class="watch-action" href="${videoHref(video.id)}" target="_blank" rel="noopener noreferrer" data-video="${video.id}">${video.audio_format ? 'Listen' : 'Watch'}</a>
      <button data-append-video="${video.id}">Add to queue</button>
      <button data-collect="${video.id}">Add to collection</button>
      <button data-edit-title="${video.id}">Edit title</button>
      <button data-notes="${video.id}">Edit details &amp; tags</button>
      <button data-video="${video.id}" data-mark="${video.watched ? 'unwatched' : 'watched'}">${video.watched ? 'Mark unwatched' : 'Mark watched'}</button>
      ${video.position_seconds ? `<button data-video="${video.id}" data-mark="unwatched">Clear progress</button>` : ''}
      ${video.source_url ? `<a href="${escapeHtml(video.source_url)}" target="_blank" rel="noopener noreferrer">Open original ↗</a>` : ''}
      <button class="thumbnail-action" data-video="${video.id}">Regenerate thumbnail</button>
      <button class="duration-action" data-video="${video.id}">Refresh length</button>
      <button class="delete-action danger" data-video="${video.id}">Delete files…</button>
    </div>
  </details>`;
}

function updateBulkBar() {
  const availableIds = new Set(state.videos.filter((video) => video.status === 'available').map((video) => Number(video.id)));
  const shown = new Map(state.videos.map(item => [item.id, item]));
  let away = 0;
  state.selected.forEach((item, id) => {
    if (!shown.has(id)) away++;
    else if (!availableIds.has(id)) state.selected.delete(id);
    else state.selected.set(id, shown.get(id));
  });
  byId('selected-away').textContent = away ? ` · ${away} off page` : '';
  const count = state.selected.size; document.querySelector('#bulk-actions').hidden = count === 0;
  document.querySelector('#selected-count').textContent = count.toLocaleString();
  updateSelectionActions(count);
  const visible = [...availableIds]; const allSelected = visible.length > 0 && visible.every((id) => state.selected.has(id));
  const selectAll = document.querySelector('#select-visible'); selectAll.checked = allSelected; selectAll.indeterminate = !allSelected && visible.some((id) => state.selected.has(id));
  const selectButton = document.querySelector('#select-visible-button'); selectButton.disabled = visible.length === 0; selectButton.textContent = allSelected ? 'Clear shown' : 'Select shown';
}

function renderLibrary() {
  const tbody = document.querySelector('#library-table-body'); const cards = document.querySelector('#library-card-grid'); const empty = document.querySelector('#library-empty');
  document.querySelector('#library-result-count').textContent = `${state.pagination.library.total.toLocaleString()} result${state.pagination.library.total === 1 ? '' : 's'}`;
  const creatorId = document.querySelector('#library-creator').value; const creator = state.creators.find((item) => String(item.id) === creatorId);
  document.querySelector('#library-list-title').textContent = state.selectedTag ? `Tagged “${state.selectedTag}”` : creator ? creator.name : state.includeNotDownloaded ? 'All titles' : byId('library-format').value === 'audio' ? 'Audio files' : 'In your library';
  empty.hidden = state.videos.length !== 0;
  renderLibraryContext();
  const grid = state.videoLayout === 'grid';
  preserveThumbnailNodes(tbody, () => {
    tbody.innerHTML = grid ? '' : state.videos.map((video) => `<tr><td class="select-cell">${video.status === 'available' ? `<input class="video-select" type="checkbox" data-video="${video.id}" aria-label="Select ${escapeHtml(video.title)}" ${state.selected.has(Number(video.id)) ? 'checked' : ''} />` : ''}</td><td><div class="library-media">${mediaThumb(video)}<div class="media-info">${videoTitle(video)}<span>${escapeHtml(video.media_id || 'Legacy file')}${video.media_format ? ' · ' + escapeHtml(video.media_format.toUpperCase()) : ''}${video.file_size_bytes ? ` · ${formatBytes(video.file_size_bytes)}` : ''}<i class="mobile-duration"> · ${formatDuration(video.duration_seconds)}</i></span></div></div></td><td>${creatorButton(video)}</td><td><span class="duration${video.duration_seconds != null && Number(video.duration_seconds) < 30 ? ' short' : ''}">${formatDuration(video.duration_seconds)}</span></td><td><span class="status ${escapeHtml(video.status)}">${escapeHtml(video.status)}</span></td><td>${formatDate(video.downloaded_at || video.discovered_at)}</td><td class="action-cell"><div class="table-actions">${favoriteButton(video)}${rowActions(video)}</div></td></tr>`).join('');
  });
  preserveThumbnailNodes(cards, () => {
    cards.innerHTML = grid ? state.videos.map((video) => videoCard(video, { actions: true, selectable: true })).join('') : '';
  });
  updateBulkBar();
  syncVideoLayout();
  renderPagination('library');
}

function renderCreators() {
  const librarySelect = document.querySelector('#library-creator'); const selectedLibraryCreator = String(state.creatorId || '');
  librarySelect.innerHTML = `<option value="">All creators (${state.creators.length})</option>${state.creators.map((creator) => `<option value="${creator.id}">${escapeHtml(creator.name)} (${Number(creator.available_count || 0).toLocaleString()})</option>`).join('')}`;
  if ([...librarySelect.options].some((option) => option.value === selectedLibraryCreator)) librarySelect.value = selectedLibraryCreator;
  const newVideosSelect = document.querySelector('#new-videos-creator'); const selectedNewVideosCreator = newVideosSelect.value;
  newVideosSelect.innerHTML = `<option value="">All creators</option>${state.creators.map((creator) => `<option value="${creator.id}">${escapeHtml(creator.name)}</option>`).join('')}`;
  setInboxCreator(selectedNewVideosCreator);
}

function renderCreatorLibrary() {
  const target = document.querySelector('#library-creator-groups'); const empty = document.querySelector('#library-creators-empty');
  const query = state.librarySearch.creators.trim().toLocaleLowerCase();
  const matchingCreators = state.creators.filter((creator) => {
    const searchable = [creator.name, ...creatorPlatforms(creator), ...(creator.accounts || []).map((account) => account.name)].join(' ').toLocaleLowerCase();
    return !query || searchable.includes(query);
  });
  const creators = pageItems('creators', matchingCreators);
  const groups = new Map(); creators.forEach((creator) => { const platform = creator.extractor || 'other'; if (!groups.has(platform)) groups.set(platform, []); groups.get(platform).push(creator); });
  empty.hidden = matchingCreators.length !== 0;
  target.innerHTML = [...groups.entries()].map(([platform, values]) => {
    const total = values.reduce((sum, creator) => sum + Number(creator.video_count || 0), 0);
    return `<section class="creator-platform-group"><header class="platform-heading"><div><span class="platform-mark">${escapeHtml(platformName(platform).slice(0, 1))}</span><div><p class="eyebrow">Primary platform</p><h2>${escapeHtml(platformName(platform))}</h2></div></div><span>${values.length.toLocaleString()} creator${values.length === 1 ? '' : 's'} · ${total.toLocaleString()} video${total === 1 ? '' : 's'}</span></header><div class="creator-grid">${values.map((creator) => {
      const accounts = Number(creator.account_count || 0); const platforms = creatorPlatforms(creator).join(' + ');
      return `<article class="creator-card panel"><button class="creator-browse" type="button" data-creator-browse="${creator.id}">${channelArtwork(creator, 'users')}<span class="creator-avatar">${creator.thumbnail_url ? `<img src="${escapeHtml(creator.thumbnail_url)}" alt="" loading="lazy" referrerpolicy="no-referrer" />` : escapeHtml(creatorInitials(creator.name))}</span><span class="creator-card-copy"><strong>${escapeHtml(creator.name)}</strong><small>${escapeHtml(platforms)}${accounts > 1 ? ` · ${accounts} linked accounts` : ''}</small></span><span class="creator-count"><strong>${Number(creator.available_count || 0).toLocaleString()}</strong><small>available</small></span><span class="creator-arrow">${icons.arrow}</span></button><footer class="creator-card-actions"><button class="mini-action creator-merge-action" type="button" data-creator-merge="${creator.id}">${icons.link} Merge with…</button><button class="mini-action danger creator-delete-action" type="button" data-creator-delete="${creator.id}">Delete…</button></footer></article>`;
    }).join('')}</div></section>`;
  }).join('');
  renderPagination('creators');
}

function renderTagLibrary() {
  const target = document.querySelector('#library-tag-grid'); const empty = document.querySelector('#library-tags-empty');
  const query = state.librarySearch.tags.trim().toLocaleLowerCase(); const matchingTags = state.tags.filter((tag) => !query || tag.name.toLocaleLowerCase().includes(query)); const tags = pageItems('tags', matchingTags);
  document.querySelector('#library-tag-count').textContent = `${matchingTags.length.toLocaleString()} tag${matchingTags.length === 1 ? '' : 's'}`; empty.hidden = matchingTags.length !== 0;
  target.innerHTML = tags.map((tag) => `<button class="tag-card" type="button" data-tag-browse="${escapeHtml(tag.name)}"><span class="tag-label"><i>#</i>${escapeHtml(tag.name)}</span><span><strong>${Number(tag.video_count || 0).toLocaleString()}</strong> video${Number(tag.video_count || 0) === 1 ? '' : 's'}<small>${Number(tag.available_count || 0).toLocaleString()} available</small></span></button>`).join('');
  renderPagination('tags');
}

function renderLibraryMode() {
  const mode = state.libraryMode;
  document.querySelectorAll('[data-library-mode]').forEach((button) => { const active = button.dataset.libraryMode === mode; button.classList.toggle('active', active); button.setAttribute('aria-selected', String(active)); button.tabIndex = active ? 0 : -1; });
  document.querySelector('#library-videos-view').hidden = mode !== 'all'; document.querySelector('#library-creators-view').hidden = mode !== 'creators'; document.querySelector('#library-tags-view').hidden = mode !== 'tags';
  byId('library-series-view').hidden = mode !== 'series';
  byId('library-albums-view').hidden = mode !== 'albums';
  document.querySelectorAll('.video-filter').forEach((control) => { control.hidden = mode !== 'all'; });
  document.querySelector('#library-tools-button').hidden = mode !== 'all';
  if (mode !== 'all') { document.querySelector('#library-tools').hidden = true; document.querySelector('#library-tools-button').setAttribute('aria-expanded', 'false'); }
  const includeButton = document.querySelector('#library-include-not-downloaded');
  includeButton.classList.toggle('active', state.includeNotDownloaded); includeButton.setAttribute('aria-pressed', String(state.includeNotDownloaded));
  document.querySelector('#library-status').hidden = mode !== 'all' || !state.includeNotDownloaded;
  if (mode !== 'all') {
    byId('shelf-hint').hidden = true;
    setFiltersOpen(false);
    byId('library-context').hidden = true;
  }
  const placeholders = { all: 'Search titles', creators: 'Search creators', tags: 'Search tags',
    series: state.seriesId ? 'Find a title or S01E02' : 'Find a series',
    albums: state.albumId ? 'Search tracks on this album' : 'Search albums and artists' };
  if (mode === 'series') renderSeries();
  if (mode === 'albums') renderAlbums();
  document.querySelector('#library-search').placeholder = placeholders[mode];
  if (mode === 'all') renderLibrary(); if (mode === 'creators') renderCreatorLibrary(); if (mode === 'tags') renderTagLibrary();
}

function setLibraryMode(mode) {
  if (!libraryModes.has(mode) || (mode === 'all' && state.libraryMode === mode)) return;
  const input = document.querySelector('#library-search');
  state.librarySearch[state.libraryMode] = input.value;
  if (state.seriesId) { state.seriesId = null; state.season = null; state.librarySearch.series = ''; resetPage('series'); }
  if (state.albumId) { state.albumId = null; state.librarySearch.albums = ''; resetPage('albums'); }
  state.libraryMode = mode; state.selected.clear(); input.value = state.librarySearch[mode];
  try { localStorage.setItem('dwnshelf.libraryMode', mode); } catch (_) { /* storage unavailable */ }
  renderLibraryMode(); if (currentView() === 'library') { syncViewUrl('push', 'library'); refresh({ force: true }); }
}

function channelArtwork(item, icon) {
  return `<span class="channel-art">${icons[icon]}
    ${item.cover ? `<img alt="" src="${localThumbnailUrl(item.cover)}" loading="lazy" decoding="async">` : ''}
  </span>`;
}

function sourceCard(source) {
  const name = escapeHtml(source.title);
  const url = escapeHtml(source.url);
  const status = !source.enabled ? 'Paused' : source.status === 'error' ? 'Needs attention' : 'Active';
  const pauseLabel = source.enabled ? 'Pause scheduled checks' : 'Resume scheduled checks';
  const creator = escapeHtml(source.creator_name || '');
  const kind = escapeHtml(source.kind === 'unknown' ? 'Source' : source.kind);
  const available = Number(source.available_count || 0).toLocaleString();
  const total = Number(source.video_count || 0).toLocaleString();
  return `<article class="panel source-card">
    <button class="source-browse" data-source-browse="${source.id}" aria-label="${status} · Browse videos from ${name}">
      ${channelArtwork(source, source.kind === 'video' ? 'film' : 'rss')}
      <span class="channel-badge" data-status="${status}">${status}</span>
      <span class="source-watch">Browse videos ${icons.right}</span>
    </button>
    <div class="source-info">
      <div class="source-info-name">
        <h3 title="${name}">${name}</h3>
        ${url ? `<a href="${url}" target="_blank" rel="noopener noreferrer" title="${url}" aria-label="Open ${name} at source">${icons.external}</a>` : ''}
      </div>
      <div class="source-kind"><span>${kind}</span>
        ${source.creator_id && creator && creator !== name ? `<button class="creator-link" data-creator-browse="${source.creator_id}">${creator}</button>` : ''}
        <span title="${formatDate(source.last_checked_at)}">${source.last_checked_at ? `Checked ${relativeTime(source.last_checked_at)}` : 'Awaiting first check'}</span>
      </div>
      <div class="source-availability">
        ${icons.film} <strong>${available}</strong> of ${total} available
        ${source.status === 'error' ? '<button class="text-button" data-see-all="notifications">See issue</button>' : ''}
      </div>
    </div>
    <div class="channel-controls">
      <button class="auto-action" data-source="${source.id}" aria-pressed="${!!source.auto_download}" title="Download new videos when this source is checked"><span></span>Auto download</button>
      <button class="mini-action" data-source-pause data-source="${source.id}" aria-pressed="${!source.enabled}" aria-label="${pauseLabel}" title="${pauseLabel}">${source.enabled ? icons.pause : icons.play}</button>
      <button class="mini-action sync-action" data-source="${source.id}" title="Check now" aria-label="Check ${name} now">${icons.refresh}</button>
      <button class="mini-action danger source-delete-action" data-source-delete="${source.id}" title="Delete source…" aria-label="Delete source ${name}">${icons.trash}</button>
    </div>
  </article>`;
}

function renderSourceCollection(items, gridSelector, emptySelector, paginationKey) {
  document.querySelector(emptySelector).hidden = items.length !== 0;
  document.querySelector(gridSelector).innerHTML = items.map(sourceCard).join('');
  renderPagination(paginationKey);
}

function renderSources() {
  const filtered = byId('source-search').value.trim() || byId('source-filter').value;
  const empty = byId('sources-empty');
  empty.querySelector('h3').textContent = filtered ? 'No matching sources' : 'No sources yet';
  empty.querySelector('p').textContent = filtered ? 'Try another search or clear the filters.' : 'Add a video, playlist, or channel URL to begin.';
  byId('empty-add-button').hidden = !!filtered;
  byId('clear-source-filters').hidden = !filtered;
  renderSourceCollection(state.sources, '#sources-grid', '#sources-empty', 'sources');
}

function renderPluginSources(plugin) {
  renderSourceCollection(
    state.pluginSources[plugin.plugin_id] || [],
    `[data-plugin-source-grid="${plugin.plugin_id}"]`,
    `[data-plugin-source-empty="${plugin.plugin_id}"]`,
    plugin.view_id,
  );
}

function renderNewVideosSummary() {
  const empty = document.querySelector('#new-videos-empty'); const count = state.newVideos.length;
  empty.hidden = count !== 0; document.querySelector('#new-videos-grid').hidden = count === 0;
  const total = state.pagination.newVideos.total;
  document.querySelector('#new-videos-result-count').textContent = `${total.toLocaleString()} video${total === 1 ? '' : 's'}`;
  const filtersActive = Boolean(state.newVideosSearch.trim() || document.querySelector('#new-videos-status').value || document.querySelector('#new-videos-creator').value || document.querySelector('#new-videos-duration').value || byId('new-videos-sort').selectedIndex > 0);
  byId('reset-inbox').hidden = !filtersActive;
  document.querySelector('#new-videos-empty-title').textContent = filtersActive ? 'No matching new videos' : 'You are all caught up';
  document.querySelector('#new-videos-empty-copy').textContent = filtersActive ? 'Try a different search or filter.' : 'Check your sources now, or wait for the next scheduled refresh.';
}

function renderNewVideos() {
  const grid = document.querySelector('#new-videos-grid'); renderNewVideosSummary();
  preserveThumbnailNodes(grid, () => {
    grid.innerHTML = state.newVideos.map((video) => videoCard(video, { actions: true, inbox: true })).join('');
  });
  updateInboxSelection();
  renderPagination('newVideos');
}

function renderFavorites() {
  const grid = document.querySelector('#favorites-grid'); const empty = document.querySelector('#favorites-empty');
  const count = state.favorites.length; empty.hidden = count !== 0; grid.hidden = count === 0;
  const filtered = Boolean(byId('favorites-search').value.trim());
  empty.querySelector('h3').textContent = filtered ? 'No matching favorites' : 'No favorites yet';
  empty.querySelector('p').textContent = filtered ? 'Try another search.' : 'Select the star on any title to add it here.';
  byId('favorites-play').hidden = !state.favorites.some((video) => video.status === 'available');
  const total = state.pagination.favorites.total;
  document.querySelector('#favorites-result-count').textContent = `${total.toLocaleString()} favorite${total === 1 ? '' : 's'}`;
  preserveThumbnailNodes(grid, () => {
    grid.innerHTML = state.favorites.map((video) => videoCard(video, { actions: true })).join('');
  });
  renderPagination('favorites');
}

function renderNotifications() {
  const notifications = state.notifications;
  const target = document.querySelector('#notifications-list'); const empty = document.querySelector('#notifications-empty');
  empty.hidden = notifications.length !== 0; target.hidden = notifications.length === 0;
  document.querySelector('#notifications-result-count').textContent = `${state.pagination.notifications.total.toLocaleString()} channel${state.pagination.notifications.total === 1 ? '' : 's'}`;
  document.querySelector('#retry-inaccessible-button').disabled = state.pagination.notifications.total === 0;
  target.innerHTML = notifications.map((source) => `<article class="notification-card"><span class="notification-icon">${icons.warning}</span><div class="notification-copy"><div><span class="status failed">Inaccessible</span><time>${relativeTime(source.last_sync_error_at || source.last_checked_at)}</time></div><h3><a href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a></h3><p>${escapeHtml(source.last_sync_error || 'The most recent source check failed.')}</p><small>${escapeHtml(source.creator_name || 'Unknown creator')} · Last checked ${formatDate(source.last_checked_at)}</small></div><button class="secondary sync-action" data-source="${source.id}"><span data-icon="refresh">${icons.refresh}</span>Retry</button></article>`).join('');
  renderPagination('notifications');
}

function jobMarkup(job, full = false) {
  const title = job.video_title || job.source_title || labelJob(job); const progress = Math.round(Number(job.progress || 0) * 100);
  const detail = `${job.creator_name ? `${job.creator_name} · ` : ''}${job.error || job.message || labelJob(job)}`;
  const activityTime = job.finished_at || job.started_at || job.created_at;
  if (!full) return `<article class="job-row"><div class="job-head"><strong>${escapeHtml(title)}</strong><span class="status ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span></div><div class="progress-track" role="progressbar" aria-label="${escapeHtml(title)} progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><i style="width:${progress}%"></i></div><div class="job-meta"><span>${escapeHtml(detail)}</span><span>${progress}%</span></div></article>`;
  return `<article class="full-job"><span class="job-icon">${job.kind === 'download_video' ? icons.play : job.kind === 'scan_library' ? icons.scan : icons.activity}</span><div class="job-content"><strong>${escapeHtml(title)}</strong><p>${escapeHtml(detail)}</p><div class="progress-track" role="progressbar" aria-label="${escapeHtml(title)} progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><i style="width:${progress}%"></i></div></div><div class="job-side"><span class="status ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span><time>${relativeTime(activityTime)}</time></div></article>`;
}

function downloadJobMarkup(job) {
  const progress = Math.round(Number(job.progress || 0) * 100);
  const statusLabel = ({ running: 'Downloading', queued: 'Waiting', completed: 'Downloaded', failed: 'Failed', cancelled: 'Cancelled' })[job.status] || job.status;
  const statusClass = job.status === 'running' ? 'downloading' : job.status === 'completed' ? 'available' : job.status;
  const source = job.video_status === 'available' || job.has_local_cover
    ? `/api/videos/${encodeURIComponent(job.video_id)}/thumbnail?v=${encodeURIComponent(job.video_thumbnail_version || 0)}`
    : job.video_thumbnail_url || `/api/videos/${encodeURIComponent(job.video_id)}/remote-thumbnail`;
  const playable = job.video_id && job.video_status === 'available';
  const retry = job.video_id && ['failed', 'cancelled'].includes(job.status) && ['failed', 'discovered'].includes(job.video_status);
  const title = escapeHtml(job.video_title || 'Untitled video');
  const cover = job.video_id && job.video_status !== 'ignored'
    ? `<img src="${escapeHtml(source)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : icons.film;
  const thumbnail = playable ? `<button class="download-job-thumb" data-at="${job.video_id}" aria-label="Play ${title}">${cover}${icons.play}</button>` :
    `<span class="download-job-thumb">${cover}</span>`;
  const detail = job.status === 'completed' ? 'Download completed' : job.error || job.message || labelJob(job);
  const when = relativeTime(job.finished_at || job.started_at || job.created_at);
  const facts = [job.video_duration_seconds && formatDuration(job.video_duration_seconds),
    job.video_file_size_bytes && formatBytes(job.video_file_size_bytes), when].filter(Boolean).join(' · ');
  const action = playable ? `<button class="mini-action" data-details="${job.video_id}">Details</button>` :
    retry ? `<button class="mini-action download-action" data-video="${job.video_id}">${icons.refresh} Retry</button>` : '';
  return `<article class="download-job" data-download-job="${escapeHtml(job.id)}">${thumbnail}
    <div class="download-job-main">
      <div class="download-job-heading"><strong title="${title}">${title}</strong>
        <span class="status ${escapeHtml(statusClass)}">${escapeHtml(statusLabel)}</span></div>
      ${job.status !== 'completed' ? `<div class="progress-track" role="progressbar" aria-label="${title} progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><i style="width:${progress}%"></i></div>` : ''}
      <div class="download-job-meta"><span title="${escapeHtml(detail)}">${escapeHtml(playable && job.status === 'completed' ? facts : detail)}</span>
        ${['running', 'queued'].includes(job.status) ? `<span>${progress}%</span>` : ''}</div>
    </div>${action}</article>`;
}

function renderDownloadActivity() {
  const target = document.querySelector('#download-creator-groups');
  if (!target) return;
  const empty = document.querySelector('#download-activity-empty'); const summary = document.querySelector('#download-activity-summary');
  const counts = state.downloadJobStatusCounts;
  const selected = byId('transfer-status').value;
  const shown = state.downloadJobs.length;
  const filtered = Boolean(byId('transfer-status').value || byId('transfer-search').value.trim());
  empty.querySelector('h3').textContent = filtered ? 'No matching downloads' : 'No video downloads yet';
  empty.querySelector('p').textContent = filtered ? 'Try another search or download status.' : 'Downloads will appear here under their creator.';
  renderPagination('transfers');
  const statuses = { running: 'Downloading', queued: 'Waiting', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled' };
  const focused = summary.contains(document.activeElement) && document.activeElement.dataset.transferFilter;
  summary.innerHTML = Object.entries(statuses).map(([key, label]) => {
    const count = counts[key] || 0;
    if (key === 'cancelled' && !count && selected !== key) return '';
    return `<button type="button" data-transfer-filter="${key}" aria-pressed="${selected === key}"
      title="Filter by ${label.toLowerCase()} · ${count.toLocaleString()} in all downloads">
      <strong>${count.toLocaleString()}</strong> ${label}</button>`;
  }).join('');
  if (focused) summary.querySelector(`[data-transfer-filter="${focused}"]`)?.focus({ preventScroll: true });
  empty.hidden = shown !== 0; target.hidden = shown === 0;
  const groups = new Map();
  state.downloadJobs.forEach((job) => {
    const key = String(job.creator_id || job.creator_name || 'unknown');
    if (!groups.has(key)) groups.set(key, { name: job.creator_name || 'Unknown creator', jobs: [], running: 0, queued: 0, completed: 0, failed: 0 });
    const group = groups.get(key); group.jobs.push(job); if (job.status in group) group[job.status] += 1;
  });
  const ordered = [...groups.values()].sort((left, right) => (right.running - left.running) || (right.queued - left.queued) || left.name.localeCompare(right.name));
  target.innerHTML = ordered.map((group) => {
    const active = group.running + group.queued;
    const groupStatus = active ? `${group.running} downloading · ${group.queued} waiting` : `${group.completed} downloaded${group.failed ? ` · ${group.failed} failed` : ''}`;
    return `<section class="download-creator-group"><header><span class="creator-avatar">${escapeHtml(creatorInitials(group.name))}</span><div><h3>${escapeHtml(group.name)}</h3><p>${escapeHtml(groupStatus)}</p></div><span>${group.jobs.length.toLocaleString()} video${group.jobs.length === 1 ? '' : 's'}</span></header><div class="download-job-list">${group.jobs.map(downloadJobMarkup).join('')}</div></section>`;
  }).join('');
}

function renderJobs() {
  const recent = document.querySelector('#recent-jobs'); const latest = state.recentJobs; recent.classList.remove('loading-block');
  recent.innerHTML = latest.length ? latest.map((job) => jobMarkup(job)).join('') : '<div class="empty-state"><h3>Queue is quiet</h3><p>New work will appear here.</p></div>';
  renderDownloadActivity();
  document.querySelector('#jobs-empty').hidden = state.jobs.length !== 0; document.querySelector('#jobs-list').innerHTML = state.jobs.map((job) => jobMarkup(job, true)).join('');
  renderPagination('jobs');
}

function renderSettings() {
  document.querySelector('#download-format').value = state.settings.download_format || 'bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best';
  document.querySelector('#write-subtitles').checked = Boolean(state.settings.write_subtitles); document.querySelector('#sync-interval').value = state.settings.sync_interval_hours ?? 6;
  document.querySelector('#theme-select').value = window.dwnshelfTheme?.choice?.() || 'system';
}

function renderCacheStatus() {
  const target = document.querySelector('#cache-status'); if (!target) return;
  const entries = [['thumbnail', 'Thumbnails'], ['preview', 'Hover previews']];
  target.innerHTML = entries.map(([key, label]) => {
    const value = state.cache[key] || {}; const bytes = Number(value.bytes); const limit = Number(value.limit_bytes);
    const ratio = Number.isFinite(bytes) && Number.isFinite(limit) && limit > 0 ? Math.min(100, (bytes / limit) * 100) : 0;
    const summary = value.ready ? `${formatBytes(bytes)} of ${formatBytes(limit)} · ${Number(value.files || 0).toLocaleString()} files` : 'Measuring cache…';
    return `<div class="cache-status-row"><div><strong>${label}</strong><span>${summary}</span></div><div class="cache-meter" aria-hidden="true"><i style="width:${ratio.toFixed(1)}%"></i></div></div>`;
  }).join('');
  const maintained = document.querySelector('#cache-maintained-at');
  maintained.textContent = state.cache.last_maintained_at ? `Last trimmed ${formatDate(state.cache.last_maintained_at)}` : 'Automatic cache maintenance is starting.';
}

function renderAccount() {
  const card = document.querySelector('#account-card'); const user = state.auth.user;
  card.hidden = !state.auth.enabled || !user;
  if (card.hidden) return;
  document.querySelector('#account-name').textContent = user.name || 'Signed-in user';
  document.querySelector('#account-email').textContent = user.email || state.auth.provider || '';
  document.querySelector('#account-initials').textContent = creatorInitials(user.name || user.email || '?');
  const picture = document.querySelector('#account-picture'); picture.hidden = !user.picture;
  if (user.picture) picture.src = user.picture; else picture.removeAttribute('src');
}

function changed(key, value) {
  const comparable = videoSignatureKeys.has(key) ? videoRenderValue(value) : value;
  const signature = JSON.stringify(comparable); const result = renderSignatures.get(key) !== signature;
  renderSignatures.set(key, signature); return result;
}

function videoRenderValue(value) {
  const project = (video) => {
    const { updated_at, raw_metadata_json, description, metadata_path, ...rendered } = video;
    return rendered;
  };
  if (Array.isArray(value)) return value.map(project);
  if (Array.isArray(value?.items)) return { ...value, items: value.items.map(project) };
  return value;
}

function commitPage(pageKey, stateKey, response) {
  const didChange = changed(stateKey, response);
  state[stateKey] = applyPage(pageKey, response);
  return didChange;
}

async function refresh(options = {}) {
  const view = currentView();
  if (refreshPromise) {
    if (refreshView === view && options.background) return refreshPromise;
    refreshController.abort();
  }

  const controller = new AbortController(); const now = Date.now(); const requests = [];
  refreshController = controller; refreshView = view;
  const collectionPlugin = collectionPlugins.find((plugin) => plugin.view_id === view);
  const request = (key, path, pageKey = null, missing = null) => requests.push([key, (async () => {
    let response;
    try { response = await api(path, { signal: controller.signal }); }
    catch (error) {
      if (missing && error.status === 404) return missing;
      throw error;
    }
    if (pageKey && !controller.signal.aborted) {
      const pager = state.pagination[pageKey];
      const lastPage = Math.max(1, Math.ceil(response.total / pager.size));
      if (pager.page > lastPage) {
        pager.page = lastPage;
        const corrected = new URL(path, location.origin);
        corrected.searchParams.set('offset', String(pageOffset(pageKey)));
        response = await api(`${corrected.pathname}${corrected.search}`, { signal: controller.signal });
      }
    }
    return response;
  })()]);
  const paginatedQuery = (key, extra = {}) => new URLSearchParams({ paginated: 'true', limit: String(state.pagination[key].size), offset: String(pageOffset(key)), ...extra });

  if (!options.paginationOnly) request('stats', '/api/stats');
  if (!options.paginationOnly && (options.force || now - lastHealthLoad > 30_000)) request('health', '/api/health');
  if (!options.paginationOnly && !state.authLoaded) request('auth', '/api/auth');

  if (view === 'settings') request('copies', '/api/browser-copies');
  if (view === 'jobs') request('copies', '/api/browser-copies?usage=false');
  if (view === 'dashboard') {
    request('home', '/api/home');
    request('recentJobs', '/api/jobs?active_first=true&limit=5');
  } else if (view === 'music') {
    music.request(request);
  } else if (view === 'my-collections') {
    request('collections', '/api/collections');
    request('shelves', '/api/shelves');
  } else if (view === 'watch-later') {
    const params = paginatedQuery('later', { status: 'available', watch_later: 'true', sort: 'saved', q: byId('later-search').value });
    request('laterPage', `/api/videos?${params}`, 'later');
  } else if (view === 'history') {
    const params = paginatedQuery('history', { q: byId('history-search').value });
    if (!state.bookmarks) {
      params.set('status', 'available');
      params.set('watch_state', state.historyTab === 'played' ? 'history' : state.historyTab);
      params.set('sort', 'played');
    }
    request('historyPage', `/api/${state.bookmarks ? 'bookmarks' : 'videos'}?${params}`, 'history');
  } else if (view === 'library' && state.libraryMode === 'all') {
    const creator = state.creatorId;
    const status = state.includeNotDownloaded ? document.querySelector('#library-status').value : 'available';
    const params = new URLSearchParams({ q: state.librarySearch.all, status, sort: document.querySelector('#library-sort').value, limit: String(state.pagination.library.size), offset: String(pageOffset('library')), paginated: 'true' });
    if (creator) params.set('creator_id', creator); if (state.selectedTag) params.set('tag', state.selectedTag);
    if (state.collectionId) {
      params.set('collection_id', state.collectionId);
      request('collections', '/api/collections');
    }
    if (state.sourceId) params.set('source_id', state.sourceId);
    if (state.editShelfId) request('shelves', '/api/shelves');
    if (byId('library-format').value) params.set('file_format', byId('library-format').value);
    if (byId('library-curation').value) params.set('curation', byId('library-curation').value);
    if (state.filterLater) params.set('watch_later', 'true');
    if (state.filterFavorite) params.set('favorite', 'true');
    if (byId('library-watch').value) params.set('watch_state', byId('library-watch').value);
    applyDurationFilter(params, '#library-duration');
    request('videoPage', `/api/videos?${params}`, 'library');
    if (!options.paginationOnly && (options.force || now - lastCreatorsLoad > 60_000)) request('creators', '/api/creators');
  } else if (view === 'library' && state.libraryMode === 'series') {
    const params = paginatedQuery('series', { q: state.librarySearch.series });
    setSeriesParams(params);
    request('seriesPage', `/api/series?${params}`, 'series');
  } else if (view === 'library' && state.libraryMode === 'albums') {
    const params = paginatedQuery('albums', { q: state.librarySearch.albums });
    if (state.albumId) params.set('album', state.albumId);
    request('albumPage', `/api/albums?${params}`, 'albums');
  } else if (view === 'library' && state.libraryMode === 'creators') {
    if (options.force || now - lastCreatorsLoad > 60_000) request('creators', '/api/creators');
  } else if (view === 'library' && state.libraryMode === 'tags') {
    if (options.force || now - lastTagsLoad > 60_000) request('tags', '/api/tags');
  } else if (view === 'favorites') {
    request('favoritePage', `/api/videos?${paginatedQuery('favorites', { favorite: 'true', sort: 'favorited', q: byId('favorites-search').value })}`, 'favorites');
  } else if (view === 'new-videos') {
    const params = paginatedQuery('newVideos', { pending_download: 'true', q: state.newVideosSearch, status: document.querySelector('#new-videos-status').value, sort: document.querySelector('#new-videos-sort').value });
    const creator = document.querySelector('#new-videos-creator').value; if (creator) params.set('creator_id', creator);
    applyDurationFilter(params, '#new-videos-duration');
    request('newVideoPage', `/api/videos?${params}`, 'newVideos');
    if (!options.paginationOnly && (options.force || now - lastCreatorsLoad > 60_000)) request('creators', '/api/creators');
  } else if (view === 'sources') {
    const filter = byId('source-filter').value;
    const params = paginatedQuery('sources', { category: 'standard', core_only: 'true', q: byId('source-search').value.trim() });
    if (filter) params.set(filter === 'error' ? 'status' : 'mode', filter);
    request('sourcePage', `/api/sources?${params}`, 'sources');
  } else if (collectionPlugin) {
    request('pluginSourcePage', `/api/sources?${paginatedQuery(collectionPlugin.view_id, { plugin_id: collectionPlugin.plugin_id })}`, collectionPlugin.view_id);
  } else if (view === 'notifications') {
    request('notificationPage', `/api/sources?${paginatedQuery('notifications', { status: 'error' })}`, 'notifications');
  } else if (view === 'jobs') {
    const transfers = paginatedQuery('transfers', { status: byId('transfer-status').value, q: byId('transfer-search').value });
    request('downloadJobPage', `/api/jobs?kind=download_video&active_first=true&${transfers}`, 'transfers');
    request('jobPage', `/api/jobs?${paginatedQuery('jobs', { exclude_kind: 'download_video', active_first: 'true' })}`, 'jobs');
  } else if (view === 'settings') {
    request('settings', '/api/settings'); request('cache', '/api/cache');
  }

  const run = (async () => {
    try {
      const entries = await Promise.all(requests.map(async ([key, promise]) => [key, await promise]));
      if (controller.signal.aborted || currentView() !== view) return;
      const result = Object.fromEntries(entries); let creatorsChanged = false;
      if ('stats' in result) { state.stats = result.stats; renderStats(); }
      if ('auth' in result) { state.auth = result.auth; state.authLoaded = true; renderAccount(); }
      if ('health' in result) {
        if (state.assetVersion && result.health.asset_version && state.assetVersion !== result.health.asset_version) { location.reload(); return; }
        state.assetVersion = result.health.asset_version || state.assetVersion;
        state.health = result.health;
        lastHealthLoad = Date.now(); document.querySelector('#health-dot').classList.add('ok');
        byId('health-dot').classList.toggle('paused', !result.health.worker_enabled);
        document.querySelector('#health-label').textContent = result.health.worker_enabled ? 'Service online' : 'Worker paused';
        const liveBadge = document.querySelector('#activity-live-badge');
        liveBadge.classList.toggle('paused', !result.health.worker_enabled);
        liveBadge.querySelector('span').textContent = result.health.worker_enabled ? 'Live' : 'Paused';
      }
      if ('creators' in result) {
        lastCreatorsLoad = Date.now(); creatorsChanged = changed('creators', result.creators); state.creators = result.creators;
        if (creatorsChanged) renderCreators();
      }
      if ('tags' in result) { lastTagsLoad = Date.now(); const didChange = changed('tags', result.tags); state.tags = result.tags; if (didChange) renderTagLibrary(); }
      if ('cache' in result) { state.cache = result.cache; renderCacheStatus(); }
      if ('copies' in result) renderCopyUsage(result.copies);

      if ('health' in result || 'stats' in result) updateWelcome();
      if ('collections' in result) state.collections = result.collections;
      if (view === 'dashboard') {
        const homeChanged = changed('home', result.home);
        const home = result.home;
        state.homeLayout = home.layout;
        state.homeCollections = home.collections;
        state.pinned = home.pinned;
        state.smartItems = home.pinned.flatMap((shelf) => shelf.items);
        state.recentVideos = home.recent;
        state.continuing = home.continue;
        state.nextEpisodes = home.episodes || [];
        state.starred = home.favorites;
        state.homeLater = home.later;
        const jobsChanged = changed('recentJobs', result.recentJobs); state.recentJobs = result.recentJobs;
        if (homeChanged) renderHome();
        if (jobsChanged) renderJobs();
      } else if (view === 'music') {
        music.render(result, options);
      } else if (view === 'my-collections') {
        state.shelves = result.shelves;
        const shelfChanged = changed('shelves', result.shelves);
        if (changed('collections', result.collections) || shelfChanged || !options.background) renderCollections();
      } else if (view === 'watch-later') {
        if (commitPage('later', 'later', result.laterPage) || !options.background) renderLater();
      } else if (view === 'history') {
        if (commitPage('history', 'historyItems', result.historyPage) || !options.background) renderHistory();
      } else if (view === 'library' && state.libraryMode === 'all') {
        state.sourceTitle = result.videoPage.source_title || '';
        if ('shelves' in result) state.shelves = result.shelves;
        if (!options.background && !byId('library-tools').hidden) loadLibraryReport();
        const videosChanged = commitPage('library', 'videos', result.videoPage);
        const collectionChanged = changed('activeCollection', activeCollection() || null);
        if (videosChanged || creatorsChanged || collectionChanged || !options.background) renderLibraryMode();
      } else if (view === 'library' && state.libraryMode === 'series') {
        state.seriesPage = result.seriesPage;
        const items = applyPage('series', state.seriesPage);
        state.episodes = state.seriesId ? items : [];
        if (changed('seriesPage', state.seriesPage) || !options.background) renderSeries();
      } else if (view === 'library' && state.libraryMode === 'albums') {
        state.albumPage = result.albumPage;
        const items = applyPage('albums', state.albumPage);
        state.albumTracks = state.albumId ? items : [];
        if (changed('albumPage', state.albumPage) || !options.background) renderAlbums();
      } else if (view === 'library' && state.libraryMode === 'creators' && creatorsChanged) renderCreatorLibrary();
      else if (view === 'favorites' && (commitPage('favorites', 'favorites', result.favoritePage) || !options.background)) renderFavorites();
      else if (view === 'new-videos') {
        if (commitPage('newVideos', 'newVideos', result.newVideoPage)) renderNewVideos();
        else renderNewVideosSummary();
      }
      else if (view === 'sources' && (commitPage('sources', 'sources', result.sourcePage) || !options.background)) renderSources();
      else if (collectionPlugin) {
        const signatureKey = `pluginSources:${collectionPlugin.plugin_id}`;
        const didChange = changed(signatureKey, result.pluginSourcePage);
        state.pluginSources[collectionPlugin.plugin_id] = applyPage(collectionPlugin.view_id, result.pluginSourcePage);
        if (didChange) renderPluginSources(collectionPlugin);
      }
      else if (view === 'notifications' && commitPage('notifications', 'notifications', result.notificationPage)) renderNotifications();
      else if (view === 'jobs') {
        const jobsChanged = commitPage('jobs', 'jobs', result.jobPage);
        const downloadsChanged = commitPage('transfers', 'downloadJobs', result.downloadJobPage);
        state.downloadJobStatusCounts = result.downloadJobPage.status_counts || {};
        const countsChanged = changed('downloadCounts', state.downloadJobStatusCounts);
        if (jobsChanged || downloadsChanged || countsChanged || !options.background) renderJobs();
      }
      else if (view === 'settings' && changed('settings', result.settings)) { state.settings = result.settings; if (!state.settingsDirty) renderSettings(); }

      byId('refresh-error').hidden = true;
      if (location.hash) syncViewUrl('replace'); if (options.notify) toast('Library view refreshed');
    } catch (error) {
      if (error.name === 'AbortError') return;
      byId('home-loading').hidden = true;
      byId('refresh-error').hidden = false;
      byId('refresh-error-copy').textContent = error.message;
      document.querySelector('#health-dot').classList.remove('ok'); document.querySelector('#health-label').textContent = 'Service unavailable'; if (options.notify) toast(error.message, true);
    }
  })();
  refreshPromise = run;
  try { return await run; } finally { if (refreshPromise === run) { document.querySelector('.view.active')?.removeAttribute('aria-busy'); refreshPromise = null; refreshController = null; refreshView = null; } }
}

async function addSource(url, autoDownload, pluginId = null) {
  const body = { url, auto_download: autoDownload };
  if (pluginId) body.plugin_id = pluginId;
  const result = await api('/api/sources', { method: 'POST', body: JSON.stringify(body) });
  toast('Source queued for inspection'); closeAddModal(); showView('jobs'); await refresh(); return result;
}

const playerModal = document.querySelector('#player-modal'); const player = document.querySelector('#video-player'); const playerFrame = player.closest('.video-frame'); let playerReturnFocus = null;
function resetPlayerAspect() {
  playerFrame.classList.remove('portrait-player'); playerFrame.style.removeProperty('--media-aspect-ratio');
}
function syncPlayerAspect() {
  const portrait = hasPortraitDimensions(player.videoWidth, player.videoHeight);
  playerFrame.classList.toggle('portrait-player', portrait);
  if (portrait) playerFrame.style.setProperty('--media-aspect-ratio', `${player.videoWidth} / ${player.videoHeight}`);
  else playerFrame.style.removeProperty('--media-aspect-ratio');
}
function openPlayer(video, queue = [], autoplay = false, start = true, seconds, minimized = false, musicMode = false) {
  stopHoverPreview();
  if (!musicMode) musicPlayer.stop();
  if (playerModal.hidden || (isMiniPlayer() && !minimized)) playerReturnFocus = document.activeElement;
  if (!playerModal.hidden) releasePlayback();
  if (isMiniPlayer() !== minimized) setMiniPlayer(minimized, false);
  player.controls = !minimized && !musicMode;
  state.currentVideo = { ...video };
  byId('player-title').textContent = video.title || 'Video';
  const creator = byId('player-creator');
  creator.textContent = video.creator_name || 'Unknown creator';
  creator.dataset.creatorBrowse = video.creator_id || '';
  byId('player-duration').textContent = formatDuration(video.duration_seconds);
  const origin = byId('player-origin');
  origin.hidden = !video.source_url;
  origin.href = video.source_url || '#';
  const favorite = byId('player-favorite-button');
  favorite.dataset.video = video.id;
  favorite.classList.toggle('active', Boolean(video.favorite));
  favorite.setAttribute('aria-pressed', String(Boolean(video.favorite)));
  favorite.querySelector('span:last-child').textContent = video.favorite ? 'Favorited' : 'Favorite';
  resetPlayerAspect();
  player.poster = localThumbnailUrl(video);
  player.src = `/api/videos/${video.id}/stream`;
  playerModal.hidden = false;
  if (!minimized) {
    document.title = `${video.title || 'Video'} — ${window.dwnshelfSite?.name || 'Dwnshelf'}`;
    if ([...document.querySelectorAll('.modal-backdrop:not([hidden])')].at(-1) === playerModal) {
      if (musicMode) byId('music-player-toggle').focus({ preventScroll: true });
      else player.focus();
    }
  }
  startPlayback(video, queue, autoplay, start, seconds);
  if (musicMode && catalogForm && playerModal.contains(catalogForm.focus) && !catalogForm.focus.getClientRects().length) {
    catalogForm.focus = byId('music-player-toggle');
  }
  tvMode.playing(video);
  syncMiniPlayer();
}

async function toggleFavorite(videoId, button) {
  const video = state.currentVideo?.id === Number(videoId) ? state.currentVideo : visibleVideo(videoId);
  if (!video) return;
  const favorite = !Boolean(video.favorite); if (button) button.disabled = true;
  try {
    const updated = await api(`/api/videos/${video.id}`, { method: 'PATCH', body: JSON.stringify({ favorite }) });
    videoLists.forEach((key) => {
      if (key === 'historyItems' && state.bookmarks) return;
      state[key] = state[key].map((item) => Number(item.id) === Number(video.id) ? updated : item);
      renderSignatures.delete(key);
    });
    if (state.currentVideo && Number(state.currentVideo.id) === Number(video.id)) {
      state.currentVideo.favorite = updated.favorite; const playerFavorite = document.querySelector('#player-favorite-button');
      playerFavorite.classList.toggle('active', favorite); playerFavorite.setAttribute('aria-pressed', String(favorite)); playerFavorite.querySelector('span:last-child').textContent = favorite ? 'Favorited' : 'Favorite';
    }
    reloadDetails();
    resetPage('favorites'); toast(favorite ? 'Added to favorites' : 'Removed from favorites'); await refresh();
  } finally {
    if (button?.isConnected) button.disabled = false;
  }
}
function closePlayer() {
  if (playerModal.hidden) return;
  musicPlayer.stop();
  sleepTimer.clear();
  const mini = isMiniPlayer();
  releasePlayback();
  player.removeAttribute('src');
  player.load();
  resetPlayerAspect();
  playerModal.hidden = true;
  tvMode.closed();
  if (mini) setMiniPlayer(false, false);
  state.currentVideo = null;
  devicePlayback.update();
  document.title = `${pageCopy[currentView()]} — ${window.dwnshelfSite.name}`;
  if (!mini) playerReturnFocus?.focus?.({ preventScroll: true });
  playerReturnFocus = null;
  if (/^\/videos\/\d+\/?$/.test(location.pathname)) history.replaceState(null, '', '/#dashboard');
}

async function openLinkedVideo() {
  const match = location.pathname.match(/^\/videos\/(\d+)\/?$/); if (!match) return;
  try {
    const video = await api(`/api/videos/${match[1]}`);
    if (video.status !== 'available') throw new Error('Video is not available to play');
    const params = new URLSearchParams(location.search);
    const t = Number(params.get('t'));
    openPlayer(video, [], false, false, params.has('t') && Number.isFinite(t) && t >= 0 ? t : undefined);
  } catch (error) {
    toast(error.message, true);
  }
}

const confirmModal = document.querySelector('#confirm-modal');
let confirmAction = null, confirmReturnFocus = null, confirmRequest = null;

function closeConfirm() {
  if (confirmModal.hidden) return;
  confirmRequest?.abort();
  confirmRequest = confirmAction = null;
  confirmModal.hidden = true;
  byId('confirm-samples').replaceChildren();
  confirmReturnFocus?.focus?.({ preventScroll: true });
  confirmReturnFocus = null;
}

function showConfirm({ title, message, acceptLabel = 'Confirm', samples = [], action }) {
  byId('confirm-title').textContent = title;
  byId('confirm-message').textContent = message;
  byId('confirm-accept').textContent = acceptLabel;
  byId('confirm-accept').disabled = !action;
  const sampleBox = byId('confirm-samples');
  sampleBox.hidden = samples.length === 0;
  sampleBox.innerHTML = samples.map(sample => {
    const facts = [sample.creator_name || 'Unknown creator', sample.media_format?.toUpperCase(),
      sample.duration_seconds && formatDuration(sample.duration_seconds),
      sample.missing ? 'File missing' : sample.file_size_bytes && formatBytes(sample.file_size_bytes),
      sample.sidecars ? `${sample.sidecars} related file${sample.sidecars === 1 ? '' : 's'}` : null];
    return `<div><strong>${escapeHtml(sample.title)}</strong><span>${escapeHtml(facts.filter(Boolean).join(' · '))}</span></div>`;
  }).join('');
  if (confirmModal.hidden) confirmReturnFocus = document.activeElement;
  confirmAction = action;
  confirmModal.hidden = false;
  sampleBox.tabIndex = sampleBox.scrollHeight > sampleBox.clientHeight ? 0 : -1;
  sampleBox.scrollTop = 0;
  byId('confirm-cancel').focus({ preventScroll: true });
}

async function queueRepair(videoIds, durationMode, thumbnailMode, label) {
  const path = videoIds.length ? '/api/videos/bulk-repair' : '/api/library/repair';
  await api(path, { method: 'POST', body: JSON.stringify({ video_ids: videoIds, duration_mode: durationMode, thumbnail_mode: thumbnailMode }) });
  toast(label); showView('jobs'); await refresh();
}

async function reviewMediaDeletion(ids) {
  if (!ids.length || !confirmModal.hidden) return;
  const request = confirmRequest = new AbortController();
  const post = (body) => ({ method: 'POST', body: JSON.stringify({ video_ids: ids, ...body }) });
  showConfirm({ title: 'Review files', message: 'Checking the selection and its related files…', acceptLabel: 'Checking…' });
  try {
    const data = await api('/api/videos/delete-preview', { ...post(), signal: request.signal });
    if (request.signal.aborted) return;
    const count = data.items.length;
    const media = count - data.missing;
    const related = data.sidecars ? ` and ${data.sidecars} related file${data.sidecars === 1 ? '' : 's'}` : '';
    const impact = media
      ? `Permanently delete ${media} media file${media === 1 ? '' : 's'}${related} (${formatBytes(data.total_bytes)}). Shared subtitles and covers stay in place.`
      : 'No media files were found. Check your storage connection before continuing.';
    const absent = data.missing && media ? ` ${data.missing} of the selected titles have no file on disk.` : '';
    const future = count === 1 ? 'This title will be ignored to prevent another download.' :
      'These titles will be ignored to prevent future downloads.';
    showConfirm({
      title: media ? (count === 1 ? `Delete “${data.items[0].title}”?` : `Delete ${count} selected titles?`) : 'Ignore missing titles?',
      message: `${impact}${absent} ${future}`,
      acceptLabel: !media ? 'Ignore titles' : media + data.sidecars === 1 ? 'Delete file' : 'Delete files',
      samples: data.items,
      action: async () => {
        await api('/api/videos/bulk-delete', post({ review_token: data.review_token }));
        if (state.currentVideo && ids.includes(Number(state.currentVideo.id))) closePlayer();
        state.selected.clear();
        toast(`${count} title${count === 1 ? '' : 's'} queued for removal`);
        showView('jobs');
        await refresh();
      },
    });
  } catch (error) {
    if (request.signal.aborted) return;
    closeConfirm();
    toast(error.message, true);
  }
}

function reviewSourceDeletion(sourceId) {
  const pluginSources = Object.values(state.pluginSources).flat();
  const source = [...state.sources, ...pluginSources].find((item) => Number(item.id) === Number(sourceId));
  if (!source) return;
  const plugin = collectionPlugins.find((item) => item.plugin_id === source.plugin_id); const label = plugin ? 'collection source' : 'source';
  const catalogued = Number(source.video_count || 0); const available = Number(source.available_count || 0);
  showConfirm({
    title: `Delete “${source.title}”?`,
    message: `This stops watching the ${label} and removes it from Dwnshelf. Its ${catalogued.toLocaleString()} catalogued video${catalogued === 1 ? '' : 's'}, including ${available.toLocaleString()} downloaded file${available === 1 ? '' : 's'}, will stay in your library. Queued refreshes and downloads from this ${label} will be cancelled.`,
    acceptLabel: `Delete ${label}`,
    action: async () => {
      await api(`/api/sources/${source.id}`, { method: 'DELETE' });
      const key = plugin?.view_id || 'sources'; const pager = state.pagination[key];
      pager.total = Math.max(0, pager.total - 1); pager.page = Math.min(pager.page, pageCount(key));
      toast('Source deleted'); await refresh({ force: true });
    },
  });
}

async function reviewCreatorDeletion(creatorId) {
  const preview = await api(`/api/creators/${creatorId}/delete-preview`); const creator = preview.creator;
  const available = Number(preview.available_count || 0); const catalogued = Number(preview.video_count || 0); const sources = Number(preview.source_count || 0); const accounts = Number(creator.account_count || 0);
  const fileSummary = available ? `${available.toLocaleString()} downloaded video file${available === 1 ? '' : 's'}${preview.total_bytes ? ` (${formatBytes(preview.total_bytes)})` : ''}` : 'no downloaded video files';
  const sourceSummary = sources ? ` ${sources.toLocaleString()} directly watched source${sources === 1 ? '' : 's'} will also be removed.` : '';
  const identitySummary = ` Future videos from ${accounts || 1} linked channel identit${(accounts || 1) === 1 ? 'y' : 'ies'} will stay ignored when encountered in other playlists.`;
  showConfirm({
    title: `Delete “${creator.name}” and its videos?`,
    message: `This permanently deletes ${fileSummary} and marks all ${catalogued.toLocaleString()} active catalog entr${catalogued === 1 ? 'y' : 'ies'} ignored.${sourceSummary}${identitySummary} Re-adding this channel URL directly allows new videos again.`,
    acceptLabel: 'Delete channel and videos',
    samples: preview.samples,
    action: async () => {
      await api(`/api/creators/${creatorId}/delete`, { method: 'POST', body: JSON.stringify({ expected_video_count: preview.video_count, expected_available_count: preview.available_count, expected_source_count: preview.source_count, review_token: preview.review_token }) });
      toast(`${creator.name} queued for deletion`); showView('jobs'); await refresh();
    },
  });
}

const sidebar = document.querySelector('.sidebar'); const sidebarScrim = document.querySelector('#sidebar-scrim'); const menuButton = document.querySelector('#menu-button');
const narrowNavigation = window.matchMedia('(max-width: 780px)');
function closeSidebar() {
  const wasOpen = sidebar.classList.contains('open');
  sidebar.classList.remove('open'); sidebar.inert = narrowNavigation.matches;
  document.querySelector('main').inert = false; sidebarScrim.hidden = true; document.body.classList.remove('sidebar-open');
  menuButton.setAttribute('aria-expanded', 'false'); menuButton.setAttribute('aria-label', 'Open navigation');
  if (wasOpen && narrowNavigation.matches) menuButton.focus();
}
sidebar.inert = narrowNavigation.matches;
narrowNavigation.addEventListener('change', closeSidebar);
function toggleSidebar() {
  if (sidebar.classList.contains('open')) { closeSidebar(); return; }
  sidebar.classList.add('open'); sidebar.inert = false; sidebarScrim.hidden = false;
  document.body.classList.add('sidebar-open'); menuButton.setAttribute('aria-expanded', 'true'); menuButton.setAttribute('aria-label', 'Close navigation');
  sidebar.querySelector('[aria-current="page"], .nav-item').focus(); document.querySelector('main').inert = true;
}
document.querySelectorAll('.nav-item[data-view], [data-go]').forEach((element) => element.addEventListener('click', () => {
  const view = element.dataset.view || element.dataset.go;
  if (view === 'library' && (state.sourceId || state.collectionId)) return browseVideos();
  showView(view);
  refresh({ force: true });
}));
document.querySelector('#menu-button').addEventListener('click', toggleSidebar);
sidebarScrim.addEventListener('click', closeSidebar);
document.querySelector('#refresh-button').addEventListener('click', () => refresh({ notify: true, force: true }));
async function checkAllSources() {
  try {
    const result = await api('/api/sources/sync', { method: 'POST' });
    toast(result.source_count ? `Checking ${result.source_count} source${result.source_count === 1 ? '' : 's'} for new videos` : 'No active sources to check');
    await refresh();
  } catch (error) { toast(error.message, true); }
}
byId('check-all-sources-button').addEventListener('click', checkAllSources);
byId('source-sync-all').addEventListener('click', checkAllSources);
byId('download-activity-summary').addEventListener('click', event => {
  const button = event.target.closest('[data-transfer-filter]');
  if (!button) return;
  const select = byId('transfer-status');
  select.value = select.value === button.dataset.transferFilter ? '' : button.dataset.transferFilter;
  resetPage('transfers');
  syncViewUrl('push');
  refresh();
});
for (const [prefix, page] of [['favorites', 'favorites'], ['transfer', 'transfers']]) {
  let timer;
  const update = (delay) => {
    resetPage(page);
    syncViewUrl();
    clearTimeout(timer);
    timer = setTimeout(refresh, delay);
  };
  byId(prefix + '-search').addEventListener('input', () => update(200));
  byId(prefix + '-status')?.addEventListener('change', () => update(0));
}
let sourceSearchTimer;
function filterSources(delay = 0) {
  clearTimeout(sourceSearchTimer);
  resetPage('sources');
  syncViewUrl();
  sourceSearchTimer = setTimeout(() => { if (currentView() === 'sources') refresh(); }, delay);
}
byId('source-search').addEventListener('input', () => filterSources(180));
byId('source-filter').addEventListener('change', () => filterSources());
byId('clear-source-filters').addEventListener('click', () => {
  byId('source-search').value = '';
  byId('source-filter').value = '';
  filterSources();
  byId('source-search').focus();
});
document.querySelector('#retry-inaccessible-button').addEventListener('click', async () => {
  if (!state.pagination.notifications.total) return;
  try {
    const result = await api('/api/sources/retry-errors', { method: 'POST' });
    toast(`Retrying ${result.source_count} inaccessible channel${result.source_count === 1 ? '' : 's'}`);
    await refresh();
  } catch (error) { toast(error.message, true); }
});

const modal = document.querySelector('#add-modal'); let addModalReturnFocus = null;
const openModal = () => { addModalReturnFocus = document.activeElement; modal.hidden = false; setTimeout(() => document.querySelector('#modal-source-url').focus(), 20); };
function closeAddModal() { if (modal.hidden) return; modal.hidden = true; addModalReturnFocus?.focus?.(); addModalReturnFocus = null; }
byId('top-add-button').addEventListener('click', () => currentView() === 'music' ? openMusicImport() : openModal());
byId('empty-add-button')?.addEventListener('click', openModal);
document.querySelector('#modal-close').addEventListener('click', closeAddModal); modal.addEventListener('click', (event) => { if (event.target === modal) closeAddModal(); });
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    if (!confirmModal.hidden) closeConfirm();
    else if (!byId('catalog-modal').hidden) closeCatalogForm();
    else if (!byId('collection-modal').hidden) closeCollectionEditor();
    else if (!byId('title-modal').hidden) closeTitleEditor();
    else if (!byId('search-modal').hidden) closeSearch();
    else if (!playerModal.hidden && !isMiniPlayer()) closePlayer();
    else if (detailSession) dismissDetails();
    else { closeSidebar(); closeAddModal(); closeCreatorMerge(); }
    return;
  }
  if (event.key !== 'Tab') return;
  const backdrop = [...document.querySelectorAll('.modal-backdrop:not([hidden])')].at(-1) || (sidebar.classList.contains('open') ? sidebar : null);
  if (!backdrop) return;
  const focusable = [...backdrop.querySelectorAll('video[controls], summary, a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')]
    .filter((element) => !element.hidden && element.getClientRects().length > 0);
  if (!focusable.length) { event.preventDefault(); return; }
  const first = focusable[0]; const last = focusable.at(-1);
  // Some browser/OS preferences skip buttons during native Tab navigation.
  if (backdrop !== playerModal) {
    event.preventDefault();
    const index = focusable.indexOf(document.activeElement);
    const next = index < 0 ? 0 : (index + (event.shiftKey ? -1 : 1) + focusable.length) % focusable.length;
    focusable[next].focus();
    return;
  }
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!backdrop.contains(document.activeElement) || (!event.shiftKey && document.activeElement === last)) { event.preventDefault(); first.focus(); }
});

const creatorMergeModal = document.querySelector('#creator-merge-modal'); let creatorMergeReturnFocus = null;
function updateCreatorMergeSummary() {
  const source = state.creators.find((creator) => Number(creator.id) === Number(state.mergeSourceId));
  const target = state.creators.find((creator) => String(creator.id) === document.querySelector('#creator-merge-target').value);
  document.querySelector('#creator-merge-summary').textContent = source && target ? `${source.name} will be removed from the creator list and remain linked as an identity of ${target.name}.` : 'Choose which creator name, artwork, and primary platform to keep.';
}
function openCreatorMerge(sourceId) {
  const source = state.creators.find((creator) => Number(creator.id) === Number(sourceId));
  if (!source) return; creatorMergeReturnFocus = document.activeElement;
  state.mergeSourceId = Number(source.id); const accounts = Number(source.account_count || 0);
  const videos = Number(source.video_count || 0);
  document.querySelector('#creator-merge-source').innerHTML = `<span class="creator-avatar">${source.thumbnail_url ? `<img src="${escapeHtml(source.thumbnail_url)}" alt="" referrerpolicy="no-referrer" />` : escapeHtml(creatorInitials(source.name))}</span><span><small>Merge this creator</small><strong>${escapeHtml(source.name)}</strong><em>${videos.toLocaleString()} video${videos === 1 ? '' : 's'} · ${accounts} linked account${accounts === 1 ? '' : 's'}</em></span>`;
  const candidates = state.creators.filter((creator) => Number(creator.id) !== Number(source.id)); const select = document.querySelector('#creator-merge-target');
  select.innerHTML = `<option value="">Choose a creator…</option>${candidates.map((creator) => `<option value="${creator.id}">${escapeHtml(creator.name)} — ${escapeHtml(creatorPlatforms(creator).join(' + '))}</option>`).join('')}`;
  document.querySelector('#creator-merge-submit').disabled = candidates.length === 0;
  creatorMergeModal.hidden = false; updateCreatorMergeSummary(); setTimeout(() => select.focus(), 20);
}
function closeCreatorMerge() { if (creatorMergeModal.hidden) return; creatorMergeModal.hidden = true; state.mergeSourceId = null; creatorMergeReturnFocus?.focus?.(); creatorMergeReturnFocus = null; }
document.querySelector('#creator-merge-close').addEventListener('click', closeCreatorMerge);
creatorMergeModal.addEventListener('click', (event) => { if (event.target === creatorMergeModal) closeCreatorMerge(); });
document.querySelector('#creator-merge-target').addEventListener('change', updateCreatorMergeSummary);
document.querySelector('#creator-merge-form').addEventListener('submit', async (event) => {
  event.preventDefault(); const sourceId = state.mergeSourceId; const targetId = Number(document.querySelector('#creator-merge-target').value);
  if (!sourceId || !targetId) return;
  try {
    const result = await api(`/api/creators/${sourceId}/merge`, { method: 'POST', body: JSON.stringify({ target_creator_id: targetId }) });
    closeCreatorMerge(); toast(`Merged creator into ${result.creator.name}`); await refresh({ force: true });
  } catch (error) { toast(error.message, true); }
});

async function scanLibrary() { try { await api('/api/library/scan', { method: 'POST' }); toast('Library scan queued'); showView('jobs'); await refresh(); } catch (error) { toast(error.message, true); } }
const generateMissingThumbnails = () => queueRepair([], 'none', 'missing', 'Missing thumbnails queued for generation').catch((error) => toast(error.message, true));
document.querySelector('#generate-thumbnails-button').addEventListener('click', generateMissingThumbnails);
document.querySelector('#repair-library-button').addEventListener('click', () => queueRepair([], 'missing', 'missing', 'Missing media details queued for repair').catch((error) => toast(error.message, true)));
byId('library-tools-button').addEventListener('click', () => {
  const panel = byId('library-tools');
  panel.hidden = !panel.hidden;
  byId('library-tools-button').setAttribute('aria-expanded', String(!panel.hidden));
  if (!panel.hidden) loadLibraryReport();
});

document.querySelector('[role="tablist"]').addEventListener('keydown', (event) => {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const tabs = [...event.currentTarget.querySelectorAll('[role="tab"]')];
  const index = tabs.indexOf(document.activeElement); if (index < 0) return;
  event.preventDefault();
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  tabs[next].focus(); setLibraryMode(tabs[next].dataset.libraryMode);
});

let searchTimer; document.querySelectorAll('[data-library-mode]').forEach((button) => button.addEventListener('click', () => setLibraryMode(button.dataset.libraryMode)));
document.querySelectorAll('[data-video-layout]').forEach((button) => button.addEventListener('click', () => setVideoLayout(button.dataset.videoLayout)));
document.querySelector('#library-search').addEventListener('input', (event) => { state.librarySearch[state.libraryMode] = event.target.value; resetPage(state.libraryMode === 'all' ? 'library' : state.libraryMode); syncViewUrl('replace'); clearTimeout(searchTimer); if (['all', 'albums', 'series'].includes(state.libraryMode)) searchTimer = setTimeout(refresh, 250); else renderLibraryMode(); });
document.querySelector('#new-videos-search').addEventListener('input', (event) => { state.newVideosSearch = event.target.value; resetPage('newVideos'); syncViewUrl('replace'); clearTimeout(searchTimer); searchTimer = setTimeout(refresh, 250); });
['#library-status', '#library-creator', '#library-watch', '#library-duration', '#library-format', '#library-curation', '#library-sort'].forEach((selector) => document.querySelector(selector).addEventListener('change', () => {
  if (selector === '#library-creator') state.creatorId = Number(byId('library-creator').value) || null;
  resetPage('library'); syncViewUrl(); refresh();
}));
['#new-videos-status', '#new-videos-creator', '#new-videos-duration', '#new-videos-sort'].forEach((selector) => document.querySelector(selector).addEventListener('change', () => { resetPage('newVideos'); syncViewUrl(); refresh(); }));
document.querySelector('#library-include-not-downloaded').addEventListener('click', () => { state.includeNotDownloaded = !state.includeNotDownloaded; resetPage('library'); renderLibraryMode(); refresh(); });
document.addEventListener('pointerover', (event) => {
  const owner = previewOwner(event.target);
  if (!owner || owner.container.contains(event.relatedTarget)) return;
  queueHoverPreview(owner.thumb);
});
document.addEventListener('pointerout', (event) => {
  const owner = previewOwner(event.target);
  if (!owner || owner.container.contains(event.relatedTarget)) return;
  stopHoverPreview(owner.thumb);
});
document.addEventListener('pointermove', (event) => {
  const owner = previewOwner(event.target);
  if (!owner || previewSession?.thumb !== owner.thumb || previewSession.elements.inline) return;
  positionFloatingPreview(previewSession.elements.surface, owner.thumb);
});
document.addEventListener('focusin', (event) => {
  const thumb = event.target.closest?.('.media-thumb[data-preview-video]'); if (!thumb) return;
  queueHoverPreview(thumb);
});
document.addEventListener('focusout', (event) => {
  const thumb = event.target.closest?.('.media-thumb[data-preview-video]'); if (thumb) stopHoverPreview(thumb);
});
window.addEventListener('scroll', () => stopHoverPreview(), { passive: true });

document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-page-action]'); if (!button) return;
  const container = button.closest('[data-pagination]'); const key = container?.dataset.pagination; const pager = state.pagination[key]; if (!pager) return;
  const pages = pageCount(key); const action = button.dataset.pageAction;
  if (action === 'first') pager.page = 1;
  if (action === 'previous') pager.page = Math.max(1, pager.page - 1);
  if (action === 'next') pager.page = Math.min(pages, pager.page + 1);
  if (action === 'last') pager.page = pages;
  updatePagination(key);
});

function applyPaginationInput(input, blur = false) {
  const container = input.closest('[data-pagination]'); const key = container?.dataset.pagination; const pager = state.pagination[key]; if (!pager) return;
  if (input.matches('[data-page-number]')) pager.page = Math.min(pageCount(key), Math.max(1, Math.trunc(Number(input.value) || 1)));
  if (input.matches('[data-page-size]')) {
    pager.size = Math.min(500, Math.max(1, Math.trunc(Number(input.value) || paginationDefaults[key]))); pager.page = 1;
    try { localStorage.setItem(`dwnshelf.pageSize.${key}`, String(pager.size)); } catch (_) { /* storage unavailable */ }
  }
  if (blur) input.blur(); updatePagination(key);
}

let paginationInputTimer;
document.addEventListener('input', (event) => {
  const input = event.target.closest('[data-page-number], [data-page-size]'); if (!input) return;
  clearTimeout(paginationInputTimer); paginationInputTimer = setTimeout(() => applyPaginationInput(input), 350);
});
document.addEventListener('change', (event) => {
  const input = event.target.closest('[data-page-number], [data-page-size]'); if (!input) return;
  clearTimeout(paginationInputTimer); applyPaginationInput(input, true);
});

document.querySelector('#cleanup-preview-button').addEventListener('click', async () => {
  const threshold = Number(document.querySelector('#cleanup-threshold').value);
  if (!Number.isFinite(threshold) || threshold <= 0 || threshold > 3600) { toast('Choose a threshold between 1 and 3600 seconds', true); return; }
  try {
    const preview = await api(`/api/library/cleanup-preview?max_duration_seconds=${encodeURIComponent(threshold)}`);
    if (!preview.count) { toast(`No titles are shorter than ${threshold} seconds`); return; }
    showConfirm({ title: `Delete ${preview.count.toLocaleString()} short title${preview.count === 1 ? '' : 's'}?`, message: `This will permanently delete video and audio files shorter than ${threshold} seconds plus their adjacent sidecars, freeing about ${formatBytes(preview.total_bytes)}. Catalog entries remain ignored to prevent re-downloads.`, acceptLabel: `Delete ${preview.count.toLocaleString()} file${preview.count === 1 ? '' : 's'}`, samples: preview.samples, action: async () => { await api('/api/library/cleanup-short', { method: 'POST', body: JSON.stringify({ max_duration_seconds: threshold, expected_count: preview.count, review_token: preview.review_token }) }); toast('Short media cleanup queued'); showView('jobs'); await refresh(); } });
  } catch (error) { toast(error.message, true); }
});

document.addEventListener('click', async (event) => {
  const download = event.target.closest('.download-action'); const sync = event.target.closest('.sync-action'); const auto = event.target.closest('.auto-action');
  const sourceDelete = event.target.closest('[data-source-delete]');
  const pause = event.target.closest('[data-source-pause]');
  const watch = event.target.closest('.watch-action, .open-video'); const thumbnail = event.target.closest('.thumbnail-action'); const duration = event.target.closest('.duration-action'); const remove = event.target.closest('.delete-action');
  const favorite = event.target.closest('.favorite-action'); const creatorBrowse = event.target.closest('[data-creator-browse]'); const creatorMerge = event.target.closest('[data-creator-merge]'); const creatorDelete = event.target.closest('[data-creator-delete]'); const tagBrowse = event.target.closest('[data-tag-browse]');
  try {
    if (favorite) await toggleFavorite(favorite.dataset.video, favorite);
    else if (download) {
      download.disabled = true;
      try {
        if (download.closest('#new-videos-grid')) await queueInbox([Number(download.dataset.video)]);
        else {
          await api(`/api/videos/${download.dataset.video}/download`, { method: 'POST' });
          toast('Download queued');
          await refresh();
        }
      } finally { download.disabled = false; }
    }
    else if (sync) { await api(`/api/sources/${sync.dataset.source}/sync`, { method: 'POST' }); toast('Source refresh queued'); await refresh(); }
    else if (auto || pause) {
      const button = auto || pause;
      const active = button.getAttribute('aria-pressed') !== 'true';
      button.disabled = true;
      try {
        await api(`/api/sources/${button.dataset.source}`, {
          method: 'PATCH', body: JSON.stringify(auto ? { auto_download: active } : { enabled: !active }),
        });
        toast(auto ? `Automatic downloads ${active ? 'enabled' : 'disabled'}` :
          active ? 'Scheduled checks paused. Queued work will finish.' : 'Scheduled checks resumed');
        await refresh();
        const selector = auto ? '.auto-action' : '[data-source-pause]';
        document.querySelector(`${selector}[data-source="${button.dataset.source}"]`)?.focus({ preventScroll: true });
      } finally { button.disabled = false; }
    }
    else if (sourceDelete) reviewSourceDeletion(sourceDelete.dataset.sourceDelete);
    else if (watch) {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); playFromCard(watch);
    }
    else if (thumbnail) { await api(`/api/videos/${thumbnail.dataset.video}/thumbnail`, { method: 'POST' }); toast('Thumbnail regeneration queued'); showView('jobs'); await refresh(); }
    else if (duration) { await api(`/api/videos/${duration.dataset.video}/metadata`, { method: 'POST' }); toast('Video length refresh queued'); showView('jobs'); await refresh(); }
    else if (remove) await reviewMediaDeletion([Number(remove.dataset.video)]);
    else if (creatorMerge) openCreatorMerge(creatorMerge.dataset.creatorMerge);
    else if (creatorDelete) await reviewCreatorDeletion(creatorDelete.dataset.creatorDelete);
    else if (creatorBrowse && creatorBrowse.dataset.creatorBrowse) {
      if (!playerModal.hidden && !isMiniPlayer()) closePlayer();
      if (detailSession) closeDetails();
      closeSearch();
      browseVideos({ creator: creatorBrowse.dataset.creatorBrowse });
    }
    else if (tagBrowse) { closeDetails(); closeSearch(); browseVideos({ tag: tagBrowse.dataset.tagBrowse }); }
  } catch (error) { toast(error.message, true); }
});

document.addEventListener('load', (event) => { const image = event.target.closest?.('.media-thumb img'); if (!image || image.dataset.previewFrame === 'true') return; image.parentElement.classList.toggle('portrait-media', hasPortraitDimensions(image.naturalWidth, image.naturalHeight)); }, true);
document.addEventListener('error', (event) => {
  if (event.target.matches?.('.channel-art img, .series-image img, .album-art img, .album-backdrop img, .track-play img')) { event.target.remove(); return; }
  const image = event.target.closest?.('.media-thumb img, .spot-image, .collage img, .search-result img, #next-video img, [data-cover]');
  if (!image || image.dataset.previewFrame === 'true') return;
  if (image.dataset.fallback && !image.dataset.usedFallback) {
    image.dataset.usedFallback = 'true';
    image.src = image.dataset.fallback;
    return;
  }
  if (image.matches('.spot-image')) { image.hidden = true; return; }
  const parent = image.parentElement;
  if (!parent) return;
  parent.classList.remove('portrait-media');
  const placeholder = document.createElement('span');
  placeholder.className = 'missing-cover';
  placeholder.innerHTML = icons.film;
  const id = parent.dataset.video || image.src.match(/videos\/(\d+)/)?.[1];
  placeholder.style.setProperty('--hue', String((Number(id || 1) * 47 + 170) % 360));
  image.replaceWith(placeholder);
}, true);


player.addEventListener('loadedmetadata', syncPlayerAspect);
document.querySelector('#player-close').addEventListener('click', closePlayer); playerModal.addEventListener('click', (event) => { if (event.target === playerModal && !isMiniPlayer()) closePlayer(); });
document.querySelector('#player-thumbnail-button').addEventListener('click', async () => { if (!state.currentVideo) return; try { await api(`/api/videos/${state.currentVideo.id}/thumbnail`, { method: 'POST' }); toast('Thumbnail regeneration queued'); } catch (error) { toast(error.message, true); } });
document.querySelector('#player-duration-button').addEventListener('click', async () => { if (!state.currentVideo) return; try { await api(`/api/videos/${state.currentVideo.id}/metadata`, { method: 'POST' }); toast('Video length refresh queued'); } catch (error) { toast(error.message, true); } });
byId('player-delete-button').addEventListener('click', () => {
  if (state.currentVideo) reviewMediaDeletion([Number(state.currentVideo.id)]);
});

document.querySelector('#confirm-close').addEventListener('click', closeConfirm); document.querySelector('#confirm-cancel').addEventListener('click', closeConfirm); confirmModal.addEventListener('click', (event) => { if (event.target === confirmModal) closeConfirm(); });
document.querySelector('#confirm-accept').addEventListener('click', async () => { if (!confirmAction) return; const action = confirmAction; const button = document.querySelector('#confirm-accept'); button.disabled = true; try { await action(); closeConfirm(); } catch (error) { toast(error.message, true); } finally { button.disabled = false; } });

document.querySelector('#settings-form').addEventListener('input', () => { state.settingsDirty = true; state.settingsRevision += 1; });
document.querySelector('#settings-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('[type="submit"]'); if (button.disabled) return;
  const submittedRevision = state.settingsRevision; button.disabled = true;
  try {
    state.settings = await api('/api/settings', { method: 'PUT', body: JSON.stringify({ download_format: document.querySelector('#download-format').value, write_subtitles: document.querySelector('#write-subtitles').checked, sync_interval_hours: Number(document.querySelector('#sync-interval').value) }) });
    state.settingsDirty = state.settingsRevision !== submittedRevision;
    changed('settings', state.settings);
    if (!state.settingsDirty) renderSettings();
    toast(state.settingsDirty ? 'Saved. Your newer edits still need saving.' : 'Preferences saved');
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; }
});
document.querySelector('#theme-select').addEventListener('change', (event) => { window.dwnshelfTheme?.set?.(event.target.value); toast('Theme updated'); });
document.querySelector('#trim-cache-button').addEventListener('click', async () => { const button = document.querySelector('#trim-cache-button'); button.disabled = true; try { state.cache = await api('/api/cache/trim', { method: 'POST' }); renderCacheStatus(); toast('Derived caches trimmed'); } catch (error) { toast(error.message, true); } finally { button.disabled = false; } });
document.querySelector('#preview-import-button').addEventListener('click', async () => { const yamlText = document.querySelector('#import-yaml').value; try { const result = await api('/api/import/ytdl-sub/preview', { method: 'POST', body: JSON.stringify({ yaml_text: yamlText }) }); state.importText = yamlText; state.previewCount = result.count; const target = document.querySelector('#import-preview'); target.hidden = false; target.innerHTML = `<header>${result.count} source${result.count === 1 ? '' : 's'} found</header>${result.candidates.map((item) => `<div class="candidate"><div><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.url)}</span></div><em>${escapeHtml(item.kind)}</em></div>`).join('') || '<div class="candidate"><span>No source URLs found.</span></div>'}`; document.querySelector('#run-import-button').disabled = result.count === 0; } catch (error) { toast(error.message, true); } });
document.querySelector('#run-import-button').addEventListener('click', async () => { if (document.querySelector('#import-yaml').value !== state.importText) { toast('Preview the updated YAML before importing', true); return; } try { await api('/api/import/ytdl-sub', { method: 'POST', body: JSON.stringify({ yaml_text: state.importText, auto_download: document.querySelector('#import-auto-download').checked }) }); toast(`${state.previewCount} sources queued for import`); showView('jobs'); await refresh(); } catch (error) { toast(error.message, true); } });

setupLibrary();
setupCatalog();
setupWatch();
setupMediaOptions();
devicePlayback.setup();
setupGroups();
setupSeries();
setupSources();
setupInbox();
music.setup();
tvMode.setup();
const initialRoute = readRoute(); restorePaginationFromRoute(initialRoute);
showView(initialRoute.name, { updateUrl: false });
window.addEventListener('popstate', () => {
  if (!isMiniPlayer()) closePlayer();
  closeDetails(false); closeCatalogForm(); closeSearch(); closeTitleEditor(); closeCollectionEditor(); closeConfirm();
  const route = readRoute(); restorePaginationFromRoute(route); document.querySelector('#library-search').value = state.librarySearch[state.libraryMode]; document.querySelector('#new-videos-search').value = state.newVideosSearch;
  showView(route.name, { updateUrl: false }); renderLibraryMode(); openDetailRoute(route); refresh();
});
document.querySelector('#library-search').value = state.librarySearch[state.libraryMode]; document.querySelector('#new-videos-search').value = state.newVideosSearch; renderLibraryMode(); openDetailRoute(initialRoute); openLinkedVideo(); refresh();
setInterval(() => { if (document.visibilityState === 'visible') refresh({ background: true }); }, 15_000);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') refresh({ background: true }); });
