# Meeting Intelligence — design system

A premium, calm enterprise interface: navy navigation, white working surfaces,
indigo for the single primary action, and colour reserved for status. Light theme
is the product default. All new modules must reuse these tokens and primitives.

## Principles

1. **One action per region.** Indigo (`accent`) marks the primary action only;
   navy is structure, not emphasis.
2. **Status is semantic.** Green = completed, amber = attention, red = failed,
   indigo = in progress. Never use these colours decoratively.
3. **Information density with air.** Tables and cards share the same 4 px spacing
   grid, 1 px borders and restrained shadows; no heavy chrome.
4. **Every control works.** No placeholder buttons, fake search fields or dead
   menu items. If a control has no behaviour yet, it does not ship.
5. **States are first-class.** Every async view defines loading, empty, error and
   success states before it is considered done.

## Tokens

Defined in `src/app/globals.css` and exposed to Tailwind through `@theme inline`.
Use the token class (`bg-surface`, `text-muted`, `border-line`), never a raw hex.

| Token | Value | Use |
| --- | --- | --- |
| `canvas` | `#F8FAFC` | App background |
| `surface` | `#FFFFFF` | Cards, tables, topbar |
| `surface-muted` | `#F1F5F9` | Hover, table header, quiet fills |
| `surface-sunken` | `#EEF2F7` | Progress tracks |
| `navy` | `#172554` | Sidebar, inverse identity |
| `navy-raised` | `#1E2F63` | Sidebar hover |
| `ink` | `#0F172A` | Primary text |
| `muted` | `#475569` | Secondary text |
| `faint` | `#64748B` | Tertiary text, metadata |
| `line` | `#E2E8F0` | Borders and dividers |
| `accent` | `#4F46E5` | Primary action, links, active nav |
| `accent-hover` | `#4338CA` | Hover state |
| `accent-soft` | `#EEF2FF` | Selected/quiet accent fill |
| `ok` / `ok-soft` | `#16A34A` / `#F0FDF4` | Completed, positive |
| `warn` / `warn-soft` | `#D97706` / `#FFFBEB` | Attention, blockers |
| `bad` / `bad-soft` | `#DC2626` / `#FEF2F2` | Failed, destructive |
| `info` / `info-soft` | `#1D4ED8` / `#EFF6FF` | Informational badges |

Background page: `bg-canvas`; card: `rounded-xl border border-line bg-surface
shadow-card`.

## Typography

System UI stack (`font-sans`), monospace (`font-mono`) for IDs, timestamps and
segment references.

| Role | Classes |
| --- | --- |
| Page title | `text-2xl font-semibold tracking-tight sm:text-[28px]` |
| Section/page eyebrow | `text-xs font-semibold tracking-widest uppercase text-accent` |
| Card title | `text-sm font-semibold tracking-tight` |
| Body | `text-sm leading-relaxed` |
| Metadata | `text-xs text-muted` / `text-[11px] text-faint` |
| Metric | `text-2xl font-semibold tabular-nums` |

## Layout

- Desktop sidebar: 264 px expanded, 76 px collapsed; preference persisted in
  `localStorage` (`samci.sidebar.collapsed`). Below `lg`, navigation becomes an
  overlay drawer with Escape-to-close and focus restored to the trigger.
- Topbar: 64 px, sticky, translucent surface; page context on the left, one
  upload action on the right.
- Content: `max-w-[1440px]`, gauges `px-4 sm:px-6 lg:px-8`, vertical rhythm
  `space-y-6`.
- Skip link targets `#main-content`.

## Components

Shared primitives live in `src/components/ui/` (plus `layout/AppShell.tsx`); meeting-specific components live in `src/components/meetings/`.

| Component | Notes |
| --- | --- |
| `Button`, `ButtonLink` | Variants `primary`, `secondary`, `navy`, `ghost`, `danger`; sizes `sm`, `md`; `loading` sets `aria-busy`. |
| `Badge`, `StatusBadge` | Tones map to meeting statuses; `StatusBadge` is the only status renderer. |
| `Card`, `CardHeader`, `CardBody` | Section container with header divider. |
| `PageHeader` | Eyebrow, title, description, actions. |
| `Table`, `TableHead`, `TableBody`, `TableRow`, `Th`, `Td` | Horizontally scrollable, `sr-only` caption, column `scope`. |
| `Pagination` | Range summary + previous/next; hides at zero results. |
| `Field`, `Input`, `Select`, `Textarea` | Explicit `label htmlFor`; hint/error wiring. |
| `ConfirmDialog` | Native modal for destructive confirmation; focus containment and Escape come from the browser. |
| `ProcessingTimeline` | The eight pipeline phases, driven only by API `status` and `stage`. |
| `Alert` | Success/error/info/warning; live region semantics. |
| `EmptyState`, `ErrorState` | Centered empty state; error card with retry. |
| `Skeleton`, `TableSkeleton`, `StatsSkeleton` | `animate-pulse`, `aria-hidden`. |
| `StatCard` | KPI tile with icon tone. |
| `ProgressBar` | `role="progressbar"` with value text. |
| `BarChart` | Token-coloured bars; accessible text summary as `role="img"`. |
| `Avatar` | Initials; `tone="inverse"` on navy. |
| `AudioPlayer` | Custom controls over one `<audio>` element; play/pause, seek, time/duration, speed, volume/mute and progress. Exposes `seekTo` for transcript clicks. |
| `TranscriptPanel` | Searchable, speaker-filtered segments with timestamps, intent/sentiment, active/overlap highlighting, click-to-seek and auto-scroll inside its own scroll container. |

Icons: `lucide-react`, 16–20 px, `aria-hidden` when decorative, labelled parent
buttons for icon-only controls.

## State patterns

- **Loading:** skeletons that mirror the final layout; container `aria-busy`.
- **Empty:** `EmptyState` with one clear next action (usually Upload).
- **Error:** `ErrorState` with the API message, a hint for network failures and a
  retry that re-runs the same request.
- **Success:** `Alert tone="success"` (queued upload, saved settings) plus a next
  step (open meeting, continue).
- **Processing:** status badge + progress bar + `ProcessingTimeline`; pages poll
  the status endpoint until the job is completed or failed, and never advance a
  phase on a timer.
- **Upload errors:** keep the selected file so retry resubmits the same recording;
  rejected formats and oversized files are caught before the request.
- **Destructive actions:** always use `ConfirmDialog` and keep the dialog open
  with an inline error if the API refuses (for example a 409 while processing).

## Accessibility checklist

- Visible `:focus-visible` ring (`outline-accent`) on every interactive element.
- `aria-current="page"` for the active nav item; `aria-expanded` for toggles.
- Icon-only buttons always have `aria-label`.
- Form controls always have a `<label>`; errors use `aria-invalid` and adjacent text.
- Async announcements use `role="status"`/`role="alert"` and `aria-live`.
- Mobile drawer is `inert` while closed; Escape closes it.
- Tables use `<caption class="sr-only">` and `scope="col"`.
- Status is never communicated by colour alone (text label or icon accompanies it).

## Adding a module

1. Reuse tokens and the primitives above; do not introduce new colours or raw hex.
2. Put data access behind `src/lib/api/endpoints.ts`; extend `src/types/api.ts`
   from the FastAPI schema instead of hand-inventing shapes.
3. Build the loading, empty, error and success states first.
4. Keep handlers thin: fetch, validate locally, render; derived data stays in
   `useMemo`.
5. Run `npm run typecheck` and `npm run build` before handing off.
