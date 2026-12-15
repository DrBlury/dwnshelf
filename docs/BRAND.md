# Dwnshelf brand guide

## Brand idea

Dwnshelf is quiet infrastructure for a personal media library. The identity should feel dependable, private, and considered without competing with the media itself.

The mark combines a geometric **D** with a downward arrow. It communicates the product name and the act of bringing a chosen item into an owned library. Rounded corners soften the operational character without turning it into a consumer-entertainment brand.

## Voice

- Prefer direct verbs: **Add source**, **Scan library**, **Review files**, **Try again**.
- Describe the consequence before a destructive confirmation.
- Use calm, factual status language. Avoid urgency unless operator action is actually required.
- Do not describe or imply a particular media category in product chrome, screenshots, repository metadata, or social artwork.
- Keep implementation details out of the primary workflow; place them in diagnostics or documentation when they help an operator act.

## Logo assets

| Asset | Use |
| --- | --- |
| `dwnshelf/static/brand/logo-mark.svg` | App sidebar, login page, and square placements |
| `dwnshelf/static/brand/favicon.svg` | Browser icon |
| `dwnshelf/static/brand/logo-lockup-light.svg` | Light README or documentation backgrounds |
| `dwnshelf/static/brand/logo-lockup-dark.svg` | Dark README or documentation backgrounds |
| `docs/brand/banner/dwnshelf-banner.png` | Primary repository and documentation hero |
| `docs/brand/banner/dwnshelf-banner.svg` | Editable banner typography and vector overlay |
| `docs/brand/banner/dwnshelf-banner-art.png` | Original abstract archive artwork used by the banner source |

Keep clear space around the mark equal to at least one quarter of its width. Do not stretch it, recolor only part of it, add effects, or place it on a visually busy image. Use the mark at 24 px or larger in interfaces.

The repository banner pairs a generated abstract archive sculpture with a deterministic SVG identity layer. Keep the quiet left-hand hierarchy, exact tagline, midnight ground, and category-neutral archive metaphor when revising it. Render the committed PNG from the SVG source at 2400 × 800; do not add screenshots, provider marks, or source-specific imagery to the banner.

## Color and surfaces

| Token | Midnight | Daylight | Role |
| --- | --- | --- | --- |
| Accent | `#5B7CFA` | `#5B7CFA` | Active navigation, primary action, progress, focus |
| Background | `#0B0D12` | `#F4F6FA` | Page canvas |
| Panel | `#151922` | `#FFFFFF` | Primary surface |
| Text | `#F7F8FA` | `#171A21` | High-emphasis content |
| Muted | `#98A2B3` | `#667085` | Supporting labels and metadata |
| Success | `#4ADE80` | `#27865A` | Available and healthy state |
| Danger | `#FB7185` | `#B52843` | Destructive action and failure |

An operator accent is applied semantically rather than substituted for every color. Success and danger remain stable so brand customization does not change their meaning. The application computes suitable dark or light button text for the configured accent.

## Typography and layout

Dwnshelf uses `Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`. It deliberately avoids a font download so a private instance has no font CDN dependency.

- Page titles: 22 px, tight tracking, 700 weight.
- Section titles: 15–16 px, 650–700 weight.
- Body: 13–14 px with generous line height.
- Supporting metadata: never below 10 px in compact operational areas; prefer 11–12 px where space allows.
- Panels: 13–16 px corner radius, one-pixel semantic border, shadow only where hierarchy needs it.

## Hosting customization

Set the public identity through environment variables:

```dotenv
DWNSHELF_SITE_NAME=Northstar Library
DWNSHELF_SITE_TAGLINE=Keep the moments that matter.
DWNSHELF_SITE_DESCRIPTION=A private media archive for our community.
DWNSHELF_SITE_LOGO_URL=https://media.example.com/brand/mark.svg
DWNSHELF_SITE_ACCENT=#2F7D6D
DWNSHELF_SITE_THEME=system
```

The logo URL must be a root-relative path or HTTPS URL. A square SVG with simple filled geometry works best. The accent must be a six-digit hex color. The theme accepts `system`, `midnight`, or `daylight`.

If an operator replaces the Dwnshelf name, use their identity consistently on the login screen, in navigation, and in page metadata. Do not combine unrelated marks into a co-branded lockup inside the application; acknowledgements belong in documentation or an About page.

## Screenshot policy

Repository and public documentation screenshots must use `scripts/create-demo-catalog.py` or another clearly fictional fixture. They must not expose an operator's titles, creators, source URLs, storage paths, account details, or private integrations.

The committed demo artwork under `docs/demo-assets` is category-neutral and safe for project documentation. Review every new screenshot at full resolution before committing it and follow the [capture matrix and privacy checklist](SCREENSHOTS.md).
