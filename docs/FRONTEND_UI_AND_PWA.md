# Frontend UI and Progressive Web App

Status: Implemented
Last updated: 2 January 2027

## 1. Overview

The frontend is being developed with a mobile-first approach while
retaining a responsive desktop experience.

The application uses Flask and Jinja templates, with vanilla
JavaScript and CSS. No frontend framework is required.

The shared layout is defined in:

- `templates/base.html`
- `static/css/base.css`
- `static/js/theme.js`

The dashboard and other application sections continue to use their
existing page-specific JavaScript and backend APIs.

## 2. Responsive navigation and shared layout

### Desktop

The shared header provides:

- Portfolio Tracker branding.
- Primary navigation for Dashboard, Management, Securities and
  Transactions.
- Active-page navigation styling.
- Theme switcher.
- Portfolio status information.

The desktop header uses a compact layout with a consistent visual
style across light and dark themes.

### Mobile

The mobile layout provides:

- A compact horizontal header.
- Branding on the left.
- Theme switcher and portfolio status on the right.
- Fixed bottom navigation for the primary application sections.
- Compact navigation icons and labels.
- Safe-area spacing for devices with display cut-outs and system
  navigation areas.

The bottom navigation is designed to keep the main application
sections accessible without consuming the vertical space required
by the page content.

Navigation icons are inline SVG elements in the shared template.

## 3. Theme support

The application supports light and dark themes.

Implementation:

- Theme tokens are defined in `static/css/base.css`.
- `static/js/theme.js` manages theme switching.
- The selected theme is stored in browser local storage under
  `portfolio-theme`.
- On first visit, the browser's system colour preference is used.
- A previously selected user preference takes precedence over the
  system preference.
- The theme is applied early in page loading to reduce visible
  theme switching.

The dark theme includes compatibility mappings for the existing
application CSS variables, so older page-specific styles can use
the shared theme palette.

Theme support covers the shared layout, tables, forms, navigation,
cards and relevant page-specific components.

## 4. Accessibility and mobile usability

The shared layout includes:

- A skip-to-content link.
- Keyboard-visible focus indicators.
- Accessible labels for the theme switcher.
- Reduced-motion handling.
- Touch-friendly navigation controls.

Tables retain their data structure and can scroll horizontally
on narrow screens rather than forcing the entire page to overflow.

## 5. Progressive Web App support

The application includes the basic components required for an
installable Progressive Web App.

### Files

| File | Purpose |
|---|---|
| `static/manifest.webmanifest` | Application name, display mode, theme and icons |
| `static/icons/icon-192.svg` | Standard PWA icon |
| `static/icons/icon-512.svg` | Large PWA icon |
| `static/service-worker.js` | Service worker and cache handling |
| `static/offline.html` | Offline navigation fallback |
| `static/js/pwa.js` | Service worker registration and update handling |

### Service worker registration

The service worker is stored under `static/`, but is exposed through
the root-level Flask route:

`GET /service-worker.js`

This route sets:

- `Service-Worker-Allowed: /`
- `Cache-Control: no-cache, no-store, must-revalidate`

The root scope allows the service worker to control application
navigation across the site.

### Caching strategy

The service worker uses a versioned static-asset cache.

Current cache name:

`portfolio-static-v2`

The cache includes the offline page, PWA icons and manifest.

The caching strategy is deliberately conservative:

- Navigation requests use the network first.
- The offline page is used when navigation cannot reach the network.
- Static assets use the network-first strategy with cached fallback.
- API responses are not cached.
- Application HTML pages are not stored as general offline content.

This avoids presenting stale portfolio values or transaction data
as though they were current.

### Installation and updates

The manifest and icons support installation through compatible
browsers, including Android Chrome.

The PWA script registers the service worker and handles available
service-worker updates through the application's update prompt.

The current deployment approach uses a manually maintained cache
version. When changing cached static resources, increment the
service-worker cache version as appropriate.

After deployment, a browser hard refresh may be needed to retrieve
updated assets. A service-worker update may also need to complete
before the newest cached resources are used.

## 6. Dashboard initialization

The dashboard JavaScript includes an initialization guard to prevent
the dashboard initialization sequence from being started more than
once in the same page context.

This protects against duplicate initial dashboard requests caused
by repeated initialization.

The guard does not change the dashboard API refresh sequence.

## 7. FX header indicator removal

The USD/INR indicator was removed from the shared header to keep the
header compact, particularly on mobile devices.

The following backend and data functionality remains:

- Intraday FX storage and refresh.
- Current valuation's intraday-versus-daily FX selection.
- `GET /api/fx/current`.
- `static/js/fx-header.js`, retained for possible future reuse.

Removing the header display does not disable intraday FX valuation
or alter historical FX calculations.

## 8. Deployment notes

When deploying shared template or application-route changes,
restart the Flask/Gunicorn service as required.

For CSS and JavaScript changes:

1. Deploy the updated static files.
2. Hard-refresh the browser when necessary.
3. Check both light and dark themes.
4. Check desktop and mobile layouts.
5. Verify that the service worker has updated when cached assets
   have changed.

When changing service-worker cached resources, update the cache
version in `static/service-worker.js`.

## 9. Scope boundaries

The frontend redesign and PWA work do not change:

- Portfolio transactions.
- Holdings or cost-basis calculations.
- XIRR calculations.
- Historical market-price data.
- Historical FX calculations.
- Database schema or migrations, except for separately documented
  backend features.

The PWA does not currently provide a full offline portfolio-data
experience. API responses are intentionally not cached.
