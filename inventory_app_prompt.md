# Inventory Counting Web Application — Master Build Prompt

## OBJECTIVE
Build a responsive web-based inventory counting application that replaces
the Excel sheet "Stock Form" while preserving its exact output format.
Users no longer enter data directly into Excel — they use a web interface,
and the system exports an Excel file matching the current Stock Form
layout exactly, so accounting staff can continue their existing workflow
unchanged.

## STACK
- **Backend:** Python (FastAPI)
- **Database & Auth:** Supabase (PostgreSQL + Supabase Auth + Row-Level Security)
- **Frontend:** HTML/CSS/JS (no heavy framework required) — clean, modern,
  mobile-first design
- **Excel Export/Import:** openpyxl, loading the original Stock Form
  template to preserve exact styling (fonts, borders, column widths,
  number formats)
- **Offline support:** Service Worker (PWA) + IndexedDB for draft caching

---

## AUTHENTICATION & ACCESS CONTROL

- Use Supabase Auth (username/email + password).
- Each user has a profile row with: `branch_id`, `role` (admin/normal),
  and `can_add_items` (boolean permission flag).
- **Row-Level Security (RLS)** on `inventory_count`: normal users can only
  read/write rows matching their own `branch_id`. Admins bypass this via
  a role check in the policy. Do NOT rely on frontend logic alone for
  this restriction.
- `can_add_items` is a separate permission from `role` — it's assigned
  per-user by an admin, not tied to admin/normal status. This lets you
  grant "add new item" access to specific trusted users only (e.g. branch
  heads) without making them full admins.

## BRANCH LOGIC

- On login, auto-load the user's assigned `branch_id`.
- Branch selector appears as a dropdown:
  - Normal users: locked to their branch.
  - Admins: editable, can switch between branches.

---

## INVENTORY ENTRY SCREEN

Clean, modern interface optimized for speed. Fields:
1. Branch (auto-filled / dropdown per role rules above)
2. Search Item
3. Quantity (labeled "Last Quantity" to match the Excel column)
4. Note
5. Expiration Date
6. Save

### Item Search
- Search by Item Code or Item Name.
- Autocomplete, results appear instantly while typing (debounce ~300ms).
- Use a Postgres trigram index (`pg_trgm`, GIN index) on `items.code` and
  `items.item_name` via Supabase for fast fuzzy matching (<100ms target).
- Selecting an item auto-loads (read-only): Code, Item Name, Category,
  Unit, Description, Ratio.
- **If no match is found**, show a "+ Add New Item" option (see below).

### Add New Item (restricted)
- Visible only to users with `can_add_items = true`.
- Opens a small form: Code, Item Name, Category, Unit, Description, Ratio.
- On submit, inserts into the shared `items` table — instantly searchable
  by all branches (items list is shared across all branches, not
  per-branch).
- Log `created_by` (user_id) and `created_at` for audit purposes.

### Quantity Entry
- Large numeric input, `inputmode="numeric"` for mobile keyboards.
- Fast keyboard navigation (Enter moves to next field / saves).

### Note Entry
- Free text field.

### Expiration Date UX
- No native date picker. Provide:
  - Custom calendar widget
  - Quick-select buttons: No Expiry / +1 Month / +3 Months / +6 Months / +1 Year
  - Each quick button just computes today's date + offset and fills the field.

### Save Behavior
On Save, insert into `inventory_count`:
- branch_id, item_code, last_quantity, note, expiration_date,
  ratio_snapshot (copy of the item's ratio *at time of entry* — see note below),
  user_id, created_at (server timestamp, not client clock)
- Immediately cache the entry in IndexedDB for offline resilience;
  sync to Supabase automatically when connection returns.

---

## ⚠️ IMPORTANT — "System Quantity" IS A COMPUTED FIELD, NOT STORED DATA

Verified directly from the existing Stock Form Excel file: the
`System Quantity` column is **not** an independent value pulled from
another system. It is a spreadsheet formula:

```
System Quantity = Last Quantity × Ratio
```

This was confirmed across every row of the real file (e.g. Ratio=5,
Last Quantity=0.4 → System Quantity=2).

**Design implication:**
- Do NOT store `system_quantity` in the database.
- Compute it on the fly wherever needed:
  - Live in the UI (optional, nice-to-have: show the computed value as
    the user types the quantity).
  - At Excel export time.
- Store `ratio_snapshot` in `inventory_count` (a copy of the ratio at
  entry time) so historical exports stay accurate even if an item's
  ratio is edited later in the master `items` table.
- **Note:** this behavior was inferred from the existing file, not
  confirmed by an accountant. Before finalizing, have someone who uses
  the Stock Form monthly confirm this is the intended meaning — the
  formula is trivial to keep, change, or remove later since it lives in
  one place (the export/compute logic), but it's worth a quick sanity
  check given it's financial data.

---

## DATABASE SCHEMA (Supabase / Postgres)

```sql
-- Shared across all branches
items (
  code            text PRIMARY KEY,
  item_name       text NOT NULL,
  category        text,
  unit            text,
  description     text,
  ratio           numeric NOT NULL,
  created_by      uuid REFERENCES auth.users,
  created_at      timestamptz DEFAULT now()
)

profiles (
  id              uuid PRIMARY KEY REFERENCES auth.users,
  username        text UNIQUE NOT NULL,
  branch_id       text REFERENCES branches(branch_code),
  role            text CHECK (role IN ('admin','normal')) DEFAULT 'normal',
  can_add_items   boolean DEFAULT false
)

branches (
  branch_code     text PRIMARY KEY,
  branch_name     text NOT NULL
)

inventory_count (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  branch_id       text REFERENCES branches(branch_code),
  item_code       text REFERENCES items(code),
  last_quantity   numeric,
  note            text,
  expiration_date date,
  ratio_snapshot  numeric,
  user_id         uuid REFERENCES auth.users,
  created_at      timestamptz DEFAULT now()
)
```

**RLS policy sketch for `inventory_count`:**
```sql
-- Normal users: only their branch
CREATE POLICY branch_isolation ON inventory_count
  FOR ALL
  USING (
    branch_id = (SELECT branch_id FROM profiles WHERE id = auth.uid())
    OR (SELECT role FROM profiles WHERE id = auth.uid()) = 'admin'
  );
```

---

## EXCEL IMPORT (initial master data load / periodic sync)

- Import Code, Item Name, Category, Unit, Description, Ratio from the
  original Excel workbook's "Stock Form" sheet into the `items` table
  via a Python script (openpyxl), upserting on `code`.
- Ignore Last Quantity, Note, Expiration Date, System Quantity columns
  during import — these are per-count-session data, not master data.

## EXCEL EXPORT (accounting deliverable)

- "Export to Excel" button on the branch inventory screen.
- On click, frontend sends a request to a FastAPI endpoint (e.g.
  `POST /export`) with: `branch_id`, date/session reference, `head_name`,
  `nurse_name` (entered in a small modal just before export — these are
  not per-item data, they're header info for that specific export run).
- Backend:
  1. Verifies the requesting user's role/branch access server-side
     (in addition to RLS — belt and suspenders for a financial document).
  2. Fetches matching rows from Supabase (`inventory_count` joined with `items`).
  3. Loads the original Stock Form Excel template via openpyxl
     (preserves fonts, borders, column widths, number formats exactly).
  4. Fills header rows 1–5: Date, Branch Name, Branch Code, Head Name, Nurse Name.
  5. Fills columns from row 7 onward: Code, Item Name, Category, Unit,
     Description, Last Quantity, Note, Expiration Date, Ratio,
     **System Quantity (computed: Last Quantity × Ratio)**.
  6. Returns the generated `.xlsx` as a downloadable file.
- Frontend triggers the browser download once the file is returned.

**Known reference file details** (confirmed from the actual Stock Form):
- Header block: rows 1–5 (Date, Branch Name, Branch Code, Head Name, Nurse Name).
- Column header row: row 6.
- Item data starts row 7.
- Column widths (approx): A=13, B=44.5, C=26.4, D=10, E=17, F=18.8,
  G=10.7, H=20.8, I=11, J=14.5 — match these when generating from a
  blank workbook, or better, just load the existing template file
  directly and overwrite values in place to guarantee an exact match.

---

## UI/UX
- Modern, minimal-click, mobile-first — optimized for fast warehouse/branch
  counting sessions.
- Debounced search hitting Supabase (via FastAPI or directly with
  RLS-protected client queries — backend preferred, per earlier decision,
  since export logic already lives there).

---

## PAGE STRUCTURE — separate pages, not a single-page app

Each screen is its own standalone page (own HTML file / own route),
not a JS-driven SPA that swaps views in place. This keeps the app
simpler to reason about, easier to deep-link/bookmark, and lighter on
the phone (no large JS bundle loaded upfront for screens the user may
never open in that session).

Pages:
1. **`/login`** — username + password form.
2. **`/inventory`** — the main counting screen (branch selector, item
   search, quantity, note, expiration date, save). This is where staff
   spend most of their time.
3. **`/add-item`** — the "add new item" form, reachable from `/inventory`
   but its own page. Only rendered/accessible for users with
   `can_add_items = true` (enforced server-side, not just hidden in the UI).
4. **`/export`** — small standalone page: pick branch (if admin), enter
   Head Name / Nurse Name, hit "Generate Excel" → triggers the download.
5. **`/admin`** *(admin only)* — manage users, permissions
   (`can_add_items`, branch assignment, role).

Shared elements (header with branch name, nav, logout) are still
componentized in shared includes/partials so they're not duplicated
code — "separate pages" means separate routes/files and independent
page loads, not that every page reinvents its layout from scratch.

Each page keeps its own minimal JS (only what that page needs), and the
service worker (for offline/PWA support) still caches all pages as part
of the app shell, so offline navigation between them still works.

---

## DESIGN SYSTEM (colors, type, mobile sizing)

Grounded in the subject: this is a laser/aesthetic clinic's internal stock
tool, used quickly and repeatedly by branch staff on their phones — not a
marketing page. The direction is clinical-calm with one warm accent,
not generic SaaS blue-on-white.

### Color tokens
| Token | Hex | Use |
|---|---|---|
| `--color-bg` | `#FAF9F6` | App background |
| `--color-surface` | `#FFFFFF` | Cards, inputs, modals |
| `--color-ink` | `#1C2321` | Primary text |
| `--color-ink-muted` | `#6B7370` | Labels, secondary text |
| `--color-border` | `#E3E0DA` | Dividers, input borders |
| `--color-primary` | `#0F6B62` | Deep teal — primary actions, active states, branch chip |
| `--color-primary-soft` | `#E4F0EC` | Primary's tint — selected row, focus ring background |
| `--color-accent` | `#E8825F` | Warm coral — Save button, signature accent only (used sparingly) |
| `--color-warning` | `#D98E2B` | Near-expiry flags |
| `--color-danger` | `#C4483A` | Expired items, delete/destructive actions |
| `--color-success` | `#3C8C6E` | Save confirmation toast |

Signature element: the **expiration quick-select chips** (No Expiry / +1M /
+3M / +6M / +1Y) double as the page's one distinctive visual moment —
pill-shaped, `--color-primary-soft` background, switching to solid
`--color-primary` with a small checkmark when selected. No other element
competes for attention; everything else stays quiet and functional.

### Typography
- **Display/UI face (Latin):** Manrope — used for headings, buttons, nav.
  Not a default system font; keeps a slight technical character without
  being cold.
- **Arabic support:** IBM Plex Sans Arabic, paired alongside Manrope for
  Latin text (item names and branch names appear in Arabic in the real
  data — e.g. "المقطم" — so Arabic rendering is a requirement, not an
  afterthought).
- **Numeric/data face:** use `font-variant-numeric: tabular-nums` on
  quantity, ratio, and date columns (via Manrope or a monospace fallback
  like JetBrains Mono for the numeric input specifically) — keeps counted
  quantities aligned and easy to scan.
- **Base size:** 16px minimum on all text inputs — smaller sizes trigger
  automatic zoom on iOS Safari when a field is focused, which breaks the
  fast counting flow this app is built for.
- **Type scale:** 12 / 14 / 16 / 20 / 28px (caption / label / body / section
  header / page title). Keep it small — this is a data-entry tool, not
  an editorial page.

### Mobile sizing — built for every phone, not just one reference device
Design in fluid units, not fixed pixels tied to one screen:

- **Breakpoints:**
  - `≤360px` (small Android, e.g. older budget phones)
  - `361–428px` (iPhone SE through iPhone Pro Max / large Android)
  - `429–767px` (large phones / small tablets, landscape phones)
  - `≥768px` (tablets, branch front-desk devices)
- **Touch targets:** minimum 44×44px (iOS HIG) / 48×48px (Material) for
  every tappable element — expiry chips, save button, autocomplete rows.
  Never rely on a target smaller than this even if the visual element
  looks smaller; pad the tap area invisibly if needed.
- **Quantity input:** 56px height minimum, full-width on screens
  `≤428px`, large enough to be reliably hit and read one-handed while
  standing in a stock room.
- **Layout:** single-column, stacked fields on all phone widths — no
  side-by-side fields below 768px, since that's where mis-taps happen
  during fast counting.
- **Safe areas:** respect `env(safe-area-inset-*)` for notches and home
  indicators (iPhone) so the Save button is never obscured or too close
  to the edge.
- **Fluid type:** use `clamp()` for section headers (e.g.
  `clamp(18px, 4vw, 22px)`) so text scales smoothly between the smallest
  and largest phone widths instead of jumping at breakpoints.
- **RTL:** the whole app must support `dir="rtl"` switching (item names
  and branch names are Arabic) — test layout mirroring, not just text
  direction, especially for the expiry chips row and numeric input
  alignment (numbers stay LTR inside RTL context).

## ADDITIONAL REQUIREMENTS
- PWA manifest + service worker for offline app-shell caching.
- Draft entries persist in IndexedDB and auto-sync to Supabase on reconnect.
- Search response target: <100ms (requires the pg_trgm GIN index above).
- Exported Excel file must be visually identical to the current
  accounting-ready Stock Form (verified against the real file, not assumed).
