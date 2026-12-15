(() => {
  const allowedThemes = new Set(['system', 'midnight', 'daylight']);
  const fallback = {
    name: 'Dwnshelf', tagline: 'Your library, on your terms.',
    description: 'A private, self-hosted media catalog.',
    logo_url: '/static/brand/logo-mark.svg', accent: '#5B7CFA',
    default_theme: 'system', auth_enabled: false, auth_provider: null,
  };
  let configured = {};
  try { configured = JSON.parse(document.querySelector('#site-data')?.textContent || '{}'); } catch (_) { /* use safe defaults */ }
  const site = { ...fallback, ...configured };
  if (!/^#[0-9a-f]{6}$/i.test(site.accent)) site.accent = fallback.accent;
  if (!allowedThemes.has(site.default_theme)) site.default_theme = 'system';
  const media = matchMedia('(prefers-color-scheme: dark)');

  function storedChoice() {
    try {
      const value = localStorage.getItem('dwnshelf.theme');
      return allowedThemes.has(value) ? value : site.default_theme;
    } catch (_) { return site.default_theme; }
  }

  function luminance(rgb) {
    const [r, g, b] = rgb.map((value) => {
      const c = value / 255;
      return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
    });
    return .2126 * r + .7152 * g + .0722 * b;
  }

  function contrastTone(rgb, surface, toward) {
    const ref = luminance(surface) + .05;
    for (let step = 0; step <= 100; step++) {
      const tone = rgb.map((channel) => Math.round(channel + (toward - channel) * step / 100));
      const ratio = (luminance(tone) + .05) / ref;
      if (Math.max(ratio, 1 / ratio) >= 4.7) return `rgb(${tone.join(', ')})`;
    }
    return toward ? '#fff' : '#000';
  }

  function apply(choice = storedChoice()) {
    const resolved = choice === 'system' ? (media.matches ? 'midnight' : 'daylight') : choice;
    const hex = site.accent.slice(1);
    const rgb = [0, 2, 4].map((offset) => Number.parseInt(hex.slice(offset, offset + 2), 16));
    // Keep the configured accent intact. Text and filled controls need
    // separate contrast against tinted panels and against their labels.
    const dark = resolved === 'midnight';
    const darkInk = luminance(rgb) > .3;
    const ink = darkInk ? [16, 19, 26] : [255, 255, 255];
    const panel = dark ? [31, 37, 51] : [240, 243, 248];
    const tinted = panel.map((channel, i) => channel * .8 + rgb[i] * .2);
    const root = document.documentElement;
    if (root.dataset.theme && root.dataset.theme !== resolved) {
      // Text and its surface must switch together instead of fading at different rates.
      root.setAttribute('data-theme-changing', '');
      requestAnimationFrame(() => requestAnimationFrame(() => root.removeAttribute('data-theme-changing')));
    }
    root.dataset.theme = resolved;
    document.documentElement.dataset.themeChoice = choice;
    document.documentElement.style.setProperty('--accent', site.accent);
    document.documentElement.style.setProperty('--accent-rgb', rgb.join(', '));
    document.documentElement.style.setProperty('--accent-ink', darkInk ? '#10131A' : '#FFFFFF');
    document.documentElement.style.setProperty('--accent-strong', contrastTone(rgb, ink, darkInk ? 255 : 0));
    document.documentElement.style.setProperty('--action-ink', contrastTone(rgb, tinted, dark ? 255 : 0));
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', resolved === 'midnight' ? '#0B0D12' : '#F4F6FA');
    window.dispatchEvent(new CustomEvent('dwnshelf:theme', { detail: { choice, resolved } }));
  }

  function set(choice) {
    if (!allowedThemes.has(choice)) return;
    try { localStorage.setItem('dwnshelf.theme', choice); } catch (_) { /* storage unavailable */ }
    apply(choice);
  }

  function bindBrand() {
    document.querySelectorAll('[data-site-name]').forEach((element) => { element.textContent = site.name; });
    document.querySelectorAll('[data-site-tagline]').forEach((element) => { element.textContent = site.tagline; });
    document.querySelectorAll('[data-site-description]').forEach((element) => { element.textContent = site.description; });
    document.querySelectorAll('[data-auth-provider]').forEach((element) => { element.textContent = site.auth_provider || 'identity provider'; });
    document.querySelectorAll('[data-site-logo]').forEach((image) => { image.src = site.logo_url; image.alt = `${site.name} logo`; });
  }

  window.dwnshelfSite = site;
  window.dwnshelfTheme = { apply, set, choice: storedChoice };
  apply();
  media.addEventListener('change', () => { if (storedChoice() === 'system') apply('system'); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindBrand, { once: true });
  else bindBrand();
})();
