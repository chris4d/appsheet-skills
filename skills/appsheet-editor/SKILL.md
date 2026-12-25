---
name: appsheet-editor
description: Use when driving the Google AppSheet editor UI (legacy or improved) with browser automation, or when applying coordinated bulk edits through the verified POST /api/saveapp path. Covers editor mode detection, deep links, navigation paths, the DOM structure of the Data/Columns, UX/Views, Behavior/Actions, and Security panes, expression-field handling, save/preview/deploy, the gzipped save API, and a strict DOM-first screenshot budget. Load this before clicking through AppSheet so you do not rediscover the interface each session.
---

# AppSheet editor automation

The AppSheet editor is a Material-UI single-page app. CSS classes are generated
and unstable; **accessible names, headings, and panel structure are stable**.
Automate by role/name and scoped DOM queries, not by coordinates or CSS classes.

## 0. Non-negotiables

1. **Read the appdef first.** Load the `appsheet-appdef` skill and run
   `summary`/`export-md`. Know the table, column, view, and action names before
   you click. This alone eliminates most trial and error.
2. **Screenshots are for visual verification only.** The provider caps context at
   30 images. Budget **0–2 screenshots per task**, taken *after* the change to
   verify color/icon/layout. Never use a screenshot to locate an element.
3. **Prefer `tools.browser.evaluate` + `tools.browser.find` over full
   snapshots.** A scoped query returns a few hundred bytes; a full accessibility
   snapshot can return tens of thousands of tokens.
4. **One logical change, then Save, then appdef-diff.** Do not batch a dozen
   edits and hope.
5. **Verify every write.** After setting a field, read it back. A click that
   "looks right" is not evidence.

## 1. Detect and choose the editor mode

Open the app in the editor and inspect the top-right header button:

| Button text | Mode | Notes |
|---|---|---|
| `Switch to the improved editor` | Legacy editor | Most of the detailed map below was verified here |
| `Switch to the legacy editor` | Improved editor | Equally automatable with the anchors in §4 and `references/dom-recipes.md` |

Use whichever mode the app is already in. Legacy has the most documented detail;
the improved editor has stable `aria-label`/`title` anchors (see the recipes).
Do not mix selectors from both in one task. Switching modes does not change the
app; it reloads the editor.

- **Legacy top nav:** `Home`, `Info`, `Data`, `UX`, `Behavior`, `Automation`,
  `Chat apps`, `Security`, `Intelligence`, `Manage`.
- **Legacy Data tabs:** `Tables`, `Columns`, `Slices`, `User Settings`, `Options`.
- **Improved top nav:** `Data`, `App`, `Actions`, `Automation`, `Chat apps`,
  `Intelligence`, `Security`, `Settings`, `Manage`, `Learn`.
- **Improved Security left nav:** `Require sign-in`, `Security Filters`,
  `Domain Authentication`, `Options`.

## 2. Get to the app

The deep link is:

```
https://www.appsheet.com/template/AppDef?appId=<appId>&appName=<appName>
```

- Path segment is **`AppDef`** (capital A and D). Lowercase `/template/appdef`
  returned `/Home/NotFound` in a live session.
- `appId` is the app GUID.
- `appName` is the appdef **`Name`** field — the internal short name such as
  `SMSTESTCRM-548964283-26-02-10`. It is **not** `ShortName` (the display name,
  e.g. `SMS CRM`). Mixing those two up produces a 404 that looks like a bad GUID.

A trailing `#Data.Columns.<Table>_Schema` opens a specific pane.

Fallback that always works: open `/home/apps` and click the `[role="row"]` whose
text starts with the app's display name. If a session is already on the editor,
reuse it.

## 3. Legacy editor map

### Data → Columns (most common)

1. Click the `Data` nav button, then the `Columns` tab.
2. Each table is an accordion: `heading "<Table>" [level=3]` with an
   `Expand`/`Collapse` button. The header summarizes `N columns:` and shows the
   key/label columns.
3. Inside an expanded table:
   - `button "Add Virtual Column"` — safe; adds a computed column only
   - `button "Regenerate Structure"` — **user step, not an agent step**. See
     "Schema regeneration is a user step" below.
   - `button "View Table"`
   - a grid with headers: `Name`, `Type`, `Key?`, `Label?`, `Formula`, `Show?`,
     `Editable?`, `Require?`, `Initial Value`, `Display Name`, `Description`,
     `Search?`, `Scan?`, `NFC?`, `PII?`.
4. Click the row's `edit` button (`cell "edit <n> <ColumnName>"`) to open the
   **Column Definition** dialog.

Column Definition dialog structure:

```
dialog "Column Definition"
  heading "<Table> : <Column>"      Type: <type>
  button "Done"
  heading "Column name"             (read-only textbox)
  heading "Show?"                   checkbox + science (expression) button
  heading "Type"                    combobox
  heading "Type Details"            collapsible
  heading "Data Validity"           collapsible
  heading "Auto Compute"            collapsible
  heading "Update Behavior"         collapsible
  heading "Display"                 collapsible (Label, Display name, Description)
  heading "Other Properties"        collapsible
```

Use the `science` button next to a boolean/value field to switch it to an
expression. The expression textbox displays a leading `=` as a **glyph**, not as
part of the value: paste the expression **without** the `=`.

### Schema regeneration is a user step

**Never press `Regenerate Structure` / `Regenerate schema`.** It is not a "fix
the column" button; it is a lossy resync of the whole table against its source:

- it flattens some virtual columns (observed twice: `CreatedInApp`,
  `MaterialNumber`);
- it can silently drop deleted columns from slice and view column lists;
- it reorders the schema.

The agent's job is to **detect and hand off**, not to execute:

1. Compare `DataSchemas[].Attributes` with the source's actual columns (sheet
   headers, database `INFORMATION_SCHEMA`, or the editor's column grid).
2. If they differ, stop and tell the user: which columns are new, renamed, or
   missing, and that regeneration may flatten virtual columns and prune slice
   column lists.
3. Ask the user to run `Regenerate schema` themselves and save.
4. After they do, re-export and `diff`. Restore any flattened attribute objects
   wholesale from the pre-regeneration export — do not patch type fields one at
   a time. Check `slices/*/columns` and `views/*/columns` for pruned entries.

Adding a **virtual** column (`Add Virtual Column`) is safe and is the agent's
job; changing the physical source structure is not.

### Data → Tables (table settings)

Select the table, then `Table settings` (or the `More` menu → `Table settings`).
The dialog contains:

- `heading "Table name"`
- `heading "Are updates allowed?"` with `Updates` / `Adds` / `Deletes` /
  `Read-Only` buttons plus a `science` button for an expression
- collapsible `Storage`, `Security`, `Localization`, `Documentation`
- `button "Done"`

Use the `science` button to enter the role-based `ALL_CHANGES` / `READ_ONLY`
expression. Do not toggle the three buttons and assume it equals an expression.

### Data → Slices

Create with `New Slice` (or, in the improved editor, the table's
`Add Slice to filter data`). Fields: slice name, source table, row filter
condition (expression), columns, update mode. After saving, confirm the filter
with `appdef.py slices` — the editor and appdef sometimes disagree on where the
filter is stored.

### UX → Views

Each view is an accordion:

```
heading "<View name>"
  Data: <table or slice>
  Type: <table|card|gallery|detail|form|deck|dashboard|map|chart|calendar>
```

Expanded view editor:

- `heading "View name"` — unique name textbox
- `heading "For this data"` — table/slice picker + `Edit this table`
- `heading "View type"` — icon buttons labelled `table`, `card`, `gallery`,
  `detail`, `form`, `deck`, `dashboard`, `map`, `chart`, `calendar`, `onboarding`
- `heading "Position"` — radios `first`, `next`, `middle`, `later`, `last`,
  `menu`, `ref`
- `View Options` — `Sort by`, `Group by`, `Columns`, image size, etc.
- `Display` — icon, display name, show-if
- `Behavior` — row-selected event, actions
- `Documentation`

The `Position` radio labels are the literal UI values (`next`, `middle`, ...),
not the human labels. `menu` = main menu; `ref` = reference view.

### Behavior → Actions

Left tree is grouped by table: `treeitem "<Table> (N)"`, with child
`treeitem "<Action>"`. Buttons: `Add Action`, `More`, `toggle search`.

Action editor:

- `heading "Action name"` — unique per table
- `heading "For a record of this table"` — table combobox
- `heading "Do this"` — action type combobox. Values include:
  `Data: set the values of some columns in this row`,
  `Data: add a new row to another table using values from this row`,
  `Data: delete this row`, `Data: execute an action on a set of rows`,
  `App: go to another view within this app`,
  `App: open a form to add a new row to this table`,
  `App: export this view to a CSV file`, `App: import a CSV file`,
  `External: go to a website`, `External: open a file`,
  `External: start an email`, `External: start a phone call`,
  `External: start a text message`, `Grouped: execute a sequence of actions`.
- `heading "Position"` — `Primary`, `Prominent`, `Inline`, `Hide`
- `Display` — icon, display name
- `Behavior` — only-if condition, confirmation, bulk applicability
- `Documentation`

For `SET_COLUMN_VALUE`, the `Behavior` section holds the assignment table. Add
one row per column. For `NAVIGATE_APP`, the target is a `LINKTOFORM(...)` /
`LINKTOVIEW(...)` expression.

### Security → Security Filters

Legacy: `Security` nav → `Security Filters` tree item. The list shows each
table with `Access:` and `Filter:` summaries. Expand a table to edit
`heading "Security filter (APPSHEET CORE)"` — a textbox with a `science` button.

Other Security tree items: `Require sign-in`, `Domain Authentication`, `Options`.

> A security filter is not a view filter, and `Show_If` is not security. If a
> table's filter references the same table (notably `Users`), the app can become
> non-runnable. After saving, confirm `Template.IsRunnable` and `Template.Status`
> from `GET /api/template`; a **pre-save** `Runnable` flag is not proof.

### Preview, Save, Deploy

- **Preview** is the right-hand panel, often an iframe. It shows `Preview app as`
  with a `User Email` textbox and `Apply` button — use this to test role-based
  behavior without a second browser profile.
- **Save** is the top-bar `Save` button (`Ctrl+S`). The adjacent `Open save menu`
  may offer `Save & Verify Data`; use it when schema/data changes are involved.
- **Deploy** is `Manage deployment` in the top bar. Deploy only after
  `appdef.py validate` is clean and the preview passes.

## 4. Improved editor map

- **Data** → left tree of tables, plus `Options` → `User settings`. Table detail
  header: `View data source`, `Table settings`, `Regenerate schema`,
  `Add virtual column`, `More`. The column grid is the same shape as legacy.
- **App** → views. Prefer the legacy `UX → Views` map when possible; the improved
  App pane moves views into `Primary navigation` / `Menu navigation` /
  `Other views` groups.
- **Actions** → left tree grouped by table; `Add Action`; same action editor
  headings as legacy.
- **Security** → `Security Filters` → per-table `Access:` / `Filter:` summaries,
  expand to edit.
- **Settings** → app properties, documentation, etc. **Integrations** lives here:
  `IN: from cloud services to your app` is the toggle that enables the data API
  and generates the **Application Access Key**. `OUT:` is the outbound webhook
  direction and is a different switch. If the nav differs (legacy), the pane is
  still called `Integrations` — locate it by name rather than guessing a path.

The improved editor's left nav uses `treeitem` roles and `heading [level=3]`
labels. Use `tools.browser.find` for the table name and then scope the snapshot to the
adjacent detail pane.

Stable anchors (verified):

- nav buttons: `aria-label` = `Data`, `App`, `Actions`, `Automation`, `Security`,
  `Settings`, `Manage`, `Learn`
- table toolbar: `title` = `Add virtual column`, `Regenerate schema`,
  `Table settings`, `More`
- save: button text `SAVE` or `aria-label="Save"`, plus
  `aria-label="Open save menu"`
- column rows: `button[title="edit"]` inside the grid row

## 5. DOM-first recipes

See `references/dom-recipes.md` for copy-paste JavaScript. The core loop:

```js
// 1. Locate a visible element by exact accessible text, return a tiny summary.
(() => {
  const els = [...document.querySelectorAll('button,[role="button"],a,div')]
    .filter(e => e.offsetParent && e.textContent.trim() === 'Save');
  return els.map(e => ({tag: e.tagName, text: e.textContent.trim()}));
})()
```

```js
// 2. Click it.
(() => {
  const el = [...document.querySelectorAll('button,[role="button"]')]
    .find(e => e.offsetParent && e.textContent.trim() === 'Save');
  if (!el) return 'not found';
  el.click();
  return 'clicked';
})()
```

```js
// 3. Read a dialog's headings and current values (scoped, small).
(() => {
  const dlg = document.querySelector('[role="dialog"]');
  if (!dlg) return 'no dialog';
  return [...dlg.querySelectorAll('h3,h5,h6')].map(h => h.textContent.trim());
})()
```

Use a shallow snapshot, or scope it to a `ref`, when you need structure rather
than the whole page:

```
tools.browser.snapshot({ tabID, depth: 4, interactive: true })
```

### Tooling equivalents

Tool names vary by harness. The capability matters, not the name:

| Capability | In-app browser | Playwright MCP | Generic |
|---|---|---|---|
| Evaluate JS in the page | `tools.browser.evaluate` | `playwright.browser_evaluate` | `page.evaluate(...)` |
| Find by text | `tools.browser.find` | `playwright.browser_find` | `page.getByText(...)` |
| Scoped snapshot | `tools.browser.snapshot` | `playwright.browser_snapshot({target, depth})` | `page.accessibility.snapshot({root})` |
| Network log (inspect) | `tools.browser.network.list` | `playwright.browser_network_requests` | CDP `Network.responseReceived` |
| Read a response body | `tools.browser.network.get` (≤20k chars) | `playwright.browser_network_request({index, part})` | `response.text()` |
| Move a downloaded file out | `tools.browser.files.list` → `files.get` | — | read the download directory |
| Attach to an existing Chrome | — | — | `chromium.connectOverCDP("http://[::1]:9222")` |
| Read the app template | `tools.browser.evaluate` | same | `page.evaluate(() => fetch("/api/template/<id>", {credentials:"include"}).then(r => r.json()))` |
| Enumerate loaded bundles | — | — | `performance.getEntriesByType("resource")` |

The in-app browser's network tool is **inspection-only** (`maxBodyChars` ≤
20,000). It cannot move a 2.3 MB appdef; use the download + files route in
`appsheet-appdef` §1. If your harness has no network tool at all, attach over CDP
or fetch the template from the authenticated page. Do not fall back to
screenshots.

## 6. Context budget

| Method | Typical cost | Use for |
|---|---|---|
| `tools.browser.evaluate` returning 5–20 elements | < 300 tokens | Locating, reading state, clicking |
| `tools.browser.find` by text | 200–800 tokens | "Where is this control?" |
| `tools.browser.snapshot` with `depth: 3–4` | 1–5k tokens | Understanding a dialog/panel |
| Full-page accessibility snapshot | 20–200k tokens | **Avoid** |
| Screenshot | ~1–2k tokens, plus one of 30 images | Visual verification only |

## 7. Screenshot budget

| Situation | Allowed |
|---|---|
| Finding a field or button | **No** — use DOM |
| Confirming a dialog opened | **No** — read its heading |
| Confirming an expression saved | **No** — read the textbox / appdef |
| Verifying theme, icon, color, layout, mobile fit | **Yes** — 1 screenshot, saved to a file |
| Reporting a visual regression to the user | **Yes** — 1 before/after max |

When you do screenshot, target the element or the preview pane, not the full
page, and save it to the workspace rather than returning it inline when the tool
allows.

## 8. Failure modes and fixes

| Symptom | Likely cause | Fix |
|---|---|---|
| `Save` disabled | No pending change, or invalid expression | Re-read the field; check for a red error under the expression |
| Expression rejected | Leading `=` pasted into the UI, unbalanced quotes/parens | Paste without `=`; count quotes/parens |
| Wrong table's column opened | Table accordion collapsed/expanded state changed | Re-read the dialog heading `<Table> : <Column>` |
| Ref/selector stale | Snapshot regenerated | Re-locate by name; never reuse old refs |
| Preview shows old data | Preview not reloaded after Save | Save, then reload the preview iframe |
| App not runnable after security edit | Self-referencing security filter (often `Users`) | Remove the filter, Save, confirm `Template.IsRunnable` / `Status` from `GET /api/template` |
| App not runnable after deleting a column | A `Valid_If`/`Show_If`/action/slice still names the deleted column | Search the appdef for the name, fix the reference, save again |
| Save hangs or the client times out | Normal: a save takes 60–230 s | Do not retry; poll `GET /api/template` for the version |
| `409` "someone has already created version X" | Duplicate or in-flight save — possibly your own | Check the live `Version`; if it advanced, verify. Otherwise re-export, re-apply, save once |
| View missing | Position `ref` or `Show_If` false | Check `appdef.py view <name>` |
| Action not visible | `Position: Hide`, false only-if, or wrong table | Check `appdef.py action ...` |

## 9. Bulk and scripted saves

Prefer the editor for interactive work. For coordinated bulk changes, the
supported automation path is:

```
POST https://www.appsheet.com/api/saveapp
```

The body is the editor-exact envelope — `appId`, `appJson`, `validate`, plus
`location`, `locale`, `tzOffset`, and `userSettings` — with the gzip bytes sent
as comma-joined decimals. `references/saveapp.md` has the canonical form; do not
invent a smaller envelope from memory.
`template` must be the **editor copy**
(`window.currentApp().appTemplate`), not the `GET /api/template` payload - the
latter can fail with `400 Unable to deserialize app.` even when gzipped. Read
with `/api/template`; write with the editor copy.

The transport is the fragile part. The editor serializes gzip bytes as a
comma-separated string of decimal values (`"31,139,8,..."`), not a raw
`ArrayBuffer`, and adds `location`, `locale`, `tzOffset`, and `userSettings` to
the envelope. One session reports raw gzip working and another reports it
failing; `references/saveapp.md` documents both forms and a decision procedure.

It returns `Success`, `AppErrors`, `CommitHash`, `BuildHash`, and the new app in
`App`. `AppErrors` may be `{ Errors: [...] }`, not a bare array. Do not claim a
save works until you have seen `Success: true` and the version advanced.

Operational rules:

- A save takes **60–230 s**. Fire it once and poll `GET /api/template` for the
  version. A client timeout is not a failure; do not retry until you have
  checked whether the version advanced.
- A duplicate save produces a `409 "someone has already created version X"`.
  Re-read the live version, rebase (or bump `Version`), then save once.
- Run the save from a neutral same-origin tab, not the editor SPA: the editor
  reloads on `BuildHash` change and aborts the in-flight request.

Do not confuse this with editing a JSON file on disk — that does nothing until it
is sent through `saveapp` (or applied in the editor). The full contract, gzip
requirement, failure modes, verification via `GET /api/template/{appId}`, and a
safe workflow are in `references/saveapp.md`.

Guardrails:

- Capture `before`, apply only the planned delta, save, verify the version,
  `diff`, preview, then deploy.
- Use `validate: true` and inspect `AppErrors`. `Severity 0` is fatal
  (non-runnable); `1` is a warning; `2` (including `INFO_*`) is informational.
  The `ERROR_`/`INFO_` prefix is a hint, not the rule. `Success: true` is not
  “no warnings”.
- After saving, read `Template.IsRunnable` and `Template.Status` from
  `GET /api/template`. A **pre-save** appdef's `Runnable` flag does not prove the
  server compiled the saved version; the post-save `Template` is the server's
  view.
- `saveapp` creates a version but does not populate the editor's undo stack.
  Rollback is the previous version in `Manage → Versions`, not Ctrl+Z.
- Do not bypass the diff/role-test loop just because a script can write fast.

## 10. Do not

- Do not scrape `document.body.innerText` or take a full-page screenshot to
  "see what's there". Both are context bombs.
- Do not use pixel coordinates or CSS class names.
- Do not edit an appdef JSON file and assume it is live. The save path is the
  editor or `POST /api/saveapp`; a file on disk is only a baseline.
- Do not click `Regenerate Structure` / `Regenerate schema`. It is a user step.
  It flattens virtual columns, prunes slice/view column lists, and reorders the
  schema. Detect the drift, hand off, then diff and restore whole attribute
  objects afterward. See "Schema regeneration is a user step" in §3.
- Do not leave the app in a half-saved state. Save, diff, then continue.

## 11. References

- `references/dom-recipes.md` — copy-paste DOM queries for both editor modes.
- `references/saveapp.md` — `POST /api/saveapp` contract and safe bulk-edit
  workflow.
