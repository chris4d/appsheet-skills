---
name: appsheet-appdef
description: Use when you need to inspect, audit, diff, or verify a Google AppSheet app without clicking through the editor. Covers obtaining the app definition JSON, the capture/retention policy, the appdef object model (tables, columns, slices, views, menus, actions, security, automations), and a dependency-free CLI that answers structural questions, validates refs/menus/slices, diffs two versions, and produces a compact Markdown spec. Load this before any AppSheet editor automation so you work from ground truth instead of screenshots.
---

# AppSheet app definition (appdef)

The app definition JSON is the cheapest, most reliable view of an AppSheet app.
A 1–2 MB appdef compresses to a 20–30 KB Markdown spec, which fits in context far
better than editor screenshots or accessibility snapshots.

**Rule:** read the appdef before touching the editor, and re-read it after saving.
Use the editor only for mutations and visual checks.

## 1. Capture policy

Appdefs are large; the before/after *pair* is cheap, but unbounded retention is
not. One repo accumulated 18 copies / 30.6 MB raw (1.3 MB gzipped) in two days
under a “store every capture” rule.

| Artifact | Size |
|---|---|
| One appdef, pretty-printed | 1.35–2.24 MB |
| One appdef, compact | ~1.3 MB |
| One appdef, compact + gzipped | ~46–80 KB |
| `export-md` spec | ~23 KB |
| Semantic diff for one change | ~2 KB |

Policy:

- Keep **one rolling baseline** at `appdef/current.json`, compact (not
  pretty-printed). This is what tools read by default.
- Capture a `before` only for the duration of a change. Diff it, then delete it.
  The next change's `before` is the previous `after`.
- Keep **after-only** snapshots for deployed versions, gzipped:
  `appdef/<version>.json.gz`, pruned to the last 10.
- Regenerate `docs/app-spec.md` every change; it is the cheap, reviewable
  artifact.
- Maintain `appdef/INDEX.md`: version, date, file, commit/deploy note. Agents
  otherwise guess which JSON is current — this cost real time in one session.
- Never keep pretty-printed duplicates, and never keep both `-current` and
  `-backup` copies of the same version.

Steady state: `current.json` (~1.3 MB) + 10 × 80 KB gz + 23 KB spec ≈ **2 MB**,
not 30 MB.

`appdef/INDEX.md`:

```markdown
| Version | Date | File | Note |
|---|---|---|---|
| 1.000217 | 2026-11-06 | 20261106-1102-v1.000217.json.gz | Added sample checkout history |
| 1.000216 | 2026-11-05 | 20261105-1630-v1.000216.json.gz | CRM vendor sync |
```

`current.json` is the working copy; the index is the history.

Use the helper:

```powershell
# compact snapshot + rolling current.json + summary + diff + validate
powershell -File scripts\snapshot.ps1 -Appdef <current.json> -Dir appdef -Label before
# deployed snapshot, gzipped, keep last 10
powershell -File scripts\snapshot.ps1 -Appdef <current.json> -Dir appdef -Label v1.000217 -Compress -Prune 10
```

`python appdef.py compact <in> <out>` writes a compact copy directly.

### Get a fresh appdef

Preferred, in order:

1. **Existing baseline** — use `appdef/current.json` (or
   `app-definition-backup.json`), but check `LastModified` and `Version` first.
2. **API template (read-only)** — `GET /api/template/{appId}` in an
   authenticated editor session returns `{Template, CommitHash, ...}`. Use it
   for inspection, diffing, and tooling. It is **not** the object `saveapp`
   accepts reliably; for writes use the editor's
   `window.currentApp().appTemplate`. See
   `appsheet-editor/references/saveapp.md`.
3. **AppSheet Toolbox extension** — command palette → “save app template” /
   “download app template as JSON”. This format includes `_index`, `_path`,
   `_isSystemGenerated`, and `_isMinor` annotations.
4. **In-app browser download** — the reliable route when the editor is open in a
   `tools.browser.*` harness. See the capture recipe below.

### Capture recipe (in-app browser)

One page script, then a few tool calls. This works even when the file never
appears in any folder you can browse.

**Three facts that save an hour**

- **The file never lands in `%USERPROFILE%\Downloads`**, OneDrive, Desktop, or
  TEMP. Downloads from the in-app browser register in the tab's **file
  registry**. `tools.browser.files.get` is the only way out; it returns a
  **server-local** path (5 MiB cap).
- **`tools.browser.network.get` cannot do this.** It is inspection-only:
  `maxBodyChars` caps at 20,000, and the appdef is 2.3 MB.
- **`data:` URLs are blocked above ~2 MB.** Always `URL.createObjectURL(blob)`,
  and gzip first: 2.3 MB JSON becomes ~110 KB.

**Use the API template, not the editor copy.** `GET /api/template/{appId}` →
`.Template` is 2.3 MB and is what you want to version. The editor copy
(`window.currentApp().appTemplate`) is 4.4 MB with annotations; it is for writes
and diffs, and validating it inflates counts (see §5).

**Step 1 — get a tab.** Use a neutral, same-origin tab, not the editor: the
editor reloads when `BuildHash` changes. `tools.browser.tabs.list()` returns the
`tabID`.

**Step 2 — run this in the page** (`tools.browser.evaluate`):

```js
async () => {
  const appId = '<appId>';
  const name = 'appdef-<date>-v<version>.json.gz';
  const j = await (await fetch(`/api/template/${appId}`, { credentials: 'include' })).json();
  const s = JSON.stringify(j.Template);
  const gz = new Uint8Array(await new Response(new Blob([s]).stream()
               .pipeThrough(new CompressionStream('gzip'))).arrayBuffer());
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([gz], { type: 'application/gzip' }));
  a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  return { name, jsonBytes: s.length, gzipBytes: gz.length };
}
```

**Step 3 — pull the file off the tab** (harness calls, not page code):

```js
await tools.browser.wait({ tabID, delayMs: 2500 });
const f = (await tools.browser.files.list({ tabID })).files
            .find(x => x.name === 'appdef-<date>-v<version>.json.gz' && x.state === 'completed');
const path = (await tools.browser.files.get({ tabID, fileID: f.id })).files[0].path;
return path;   // server-local; copy or read it from here
```

Wait for `state === 'completed'`. `pending` means wait again; `failed` means the
blob or download was rejected. Then decompress:

```powershell
python -c "import gzip,sys; open(sys.argv[2],'wb').write(gzip.open(sys.argv[1],'rb').read())" appdef-<date>-v<version>.json.gz appdef\current.json
python appdef.py summary appdef\current.json
```

**Diagnostic guard.** If a 1 KB blob test seems to fail, call
`tools.browser.files.list` *before* concluding that downloads are disabled.
Absence from the OS Downloads folder proves nothing — that is the expected
behaviour, not a blocked download.

**Other harnesses (fallback).** A Playwright MCP server (`playwright.*`) or raw
CDP can also read a response body, but neither is guaranteed to be loaded.
`tools.playwright.browser_network_request` takes `index` + `part` and can write a
file when that server is present; raw CDP uses `response.text()`. Prefer the
files route above — it is the one that works in the in-app browser.

The editor's **Settings → App documentation** link produces human-readable HTML,
not the JSON appdef. Do not confuse the two.

If you cannot obtain a fresh appdef, say so and fall back to editor inspection —
do not pretend a stale file is current. For the editor-copy variant (4.4 MB, for
writes), see `appsheet-editor/references/dom-recipes.md` §18.

## 2. Use the CLI

`scripts/appdef.py` is stdlib-only Python 3. Run it from anywhere:

```powershell
python <skill-dir>\scripts\appdef.py summary appdef/current.json
```

### Command map

| Question | Command |
|---|---|
| What is in this app? | `summary <appdef>` |
| List tables, keys, labels, update rules | `tables <appdef>` |
| Show every column in a table | `table <appdef> Materials` |
| Show one column in full (type, ref, all expressions) | `column <appdef> Materials DisplayName` |
| List views, types, data sources, positions | `views <appdef>` |
| Primary/menu views only (skip ref/system views) | `views <appdef> --primary` |
| Show one view's sort, group, columns, show-if | `view <appdef> "Pending Approvals"` |
| List navigation menu entries | `menus <appdef>` |
| List actions with conditions | `actions <appdef>` / `actions <appdef> --table Materials` |
| Show one action's assignments | `action <appdef> Approve --table ProjectMaterials` |
| List slices and row filters | `slices <appdef>` |
| Auth, roles, update rules, security filters | `security <appdef>` |
| Dump every expression | `exprs <appdef>` / `exprs <appdef> --table Users` |
| Find a name or expression | `search <appdef> "ApprovalStatus"` |
| Structural checks before deploy | `validate <appdef>` |
| Fold in server `AppErrors` from a save response | `validate <appdef> --server-errors save-response.json` |
| Normalize `AppErrors` from a save response | `apperrors save-response.json` |
| Show only new/resolved server errors | `apperrors save-response.json --baseline known-good.json` |
| Report only new errors vs a known-good app | `validate <appdef> --baseline appdef/current.json` |
| What changed after an edit? | `diff <before> <after>` |
| Compact spec for the repo / context | `export-md <appdef> docs/app-spec.md` |
| Compact copy (no whitespace) | `compact <in> <out>` |

Add `--json` to most commands when you need to post-process.

### Typical loop

```powershell
# 1. Baseline (writes a timestamped before, updates current.json)
powershell -File scripts\snapshot.ps1 -Appdef appdef/current.json -Dir appdef -Label before
python appdef.py export-md appdef/current.json docs/app-spec.md

# 2. ...make edits in the editor, Save...

# 3. Capture the after. The helper automatically diffs against the previous
#    snapshot and validates it.
powershell -File scripts\snapshot.ps1 -Appdef appdef/after.json -Dir appdef -Label after
# then delete the before; keep the after (gzipped if deployed)
```

Or use the helper, which copies the appdef to a timestamped file, summarizes it,
diffs it against the previous snapshot, and validates it:

```powershell
powershell -File scripts\snapshot.ps1 -Appdef <current.json> -Dir appdef -Label before
```

`diff` is semantic: it reports table/column/view/action/slice/security changes,
not JSON key reordering or annotation noise. If `diff` shows anything you did not
intend, stop and fix it before deploying.

## 3. Object model (where things live)

| Concept | JSON path | Notes |
|---|---|---|
| Tables | `AppData.DataSets[]` | one entry per table, including `_Per User Settings` |
| Columns | `AppData.DataSchemas[].Attributes[]` | matched to a table by `DataSet.SchemaName` |
| Slices | `AppData.TableSlices[]` | row filter is `FilterCondition` (leading `=`), sometimes `FilterExpression.Expression` |
| Actions | `AppData.DataActions[]` | `Table`, `ActionType`, `Condition`, `ActionSettings`/`ActionDefinition` |
| Views | `Presentation.Controls[]` | not under `AppData`; `Action` is the view type, `TableOrFolderName` is the data source |
| Navigation | `Presentation.MenuEntries[]` | one entry per view; `ViewName` must exist and be unique |
| Format rules | `Presentation.FormatRules[]` | often empty |
| Bots / automations | `Behavior.AppBots`, `AppProcesses`, `AppEvents`, `AppWorkflowRules`, `WorkflowRules`, `Tasks` | may be absent in older exports; `diff` covers all of them |
| Auth / roles | `Behavior`, top-level `UserRoles` | `AuthRequired`, `AllowAllSignedInUsers`, `DomainAuthRequired` |

### Gotchas that cause bad analysis

- **Expressions in appdef start with `=`** (`=IF(...)`, `=LOOKUP(...)`). The
  editor's expression box shows them **without** the leading `=`. Strip it when
  pasting into the UI; add it when writing appdef-shaped examples.
- **`TypeAuxData` is a JSON string**, not an object. Parse it to get `Show_If`,
  `Editable_If`, `Required_If`, `Valid_If`, `EnumValues`,
  `ReferencedTableName`, and numeric/type options.
- **`ActionSettings` and view `Settings` are also JSON strings.** Prefer
  `ActionDefinition` / `ViewDefinition` when present; otherwise parse.
- **Slices do not use `RowFilterCondition` in current exports.** Use
  `FilterCondition` or `FilterExpression.Expression`.
- **Views are not in `AppData`.** Searching only `AppData` will miss every view.
- **`_index`, `_path`, `_isSystemGenerated`, `_isMinor` are annotations**, not
  app semantics. Ignore them in diffs and when writing your own tooling.
- **Auto-generated ref views** inflate the view count. Use `views --primary` for
  the views a human actually built.
- **A view's data source may be a slice, not a table.** Resolve through
  `TableSlices` before checking column membership.
- **A Ref stores the target's `ReferencedKeyColumn`, not necessarily `Row ID`.**
  AppSheet-database tables carry an auto `Row ID`, but semantic keys coexist and
  are usually the actual join value. See `appsheet-patterns` schema conventions.
- **Navigation is `Presentation.MenuEntries[]`, separate from views.** A menu
  entry whose `ViewName` is missing or duplicated is a real error; `diff` now
  covers it.
- **Table security is split** between `UpdateModeExpression` (who can add/edit/
  delete) and `DataFilter` (which rows are visible). Neither is a substitute for
  the other.
- **Deleting a column is not a one-line edit.** The name can still appear in
  `TypeAuxData.Valid_If`/`Show_If`/`Editable_If`/`Required_If`, action
  conditions, slice filters and `Columns`, and view
  `ColumnOrder`/`GroupBy`/`SortBy`. A dangling `Valid_If` produces a saved but
  **non-runnable** version. For `google_tables`, drop the provider column first.
  See `appsheet-patterns/references/schema-conventions.md`.

## 4. What to report

When summarizing an app for a human, lead with:

1. app name, version, last modified, runnable/valid;
2. table/column/view/action/slice counts;
3. the table list with keys and labels;
4. the primary views and their data sources;
5. security model: auth mode, roles, per-table update rule and row filter;
6. anything `validate` flags.

Do not dump the whole appdef or the whole Markdown spec unless asked. Use
`search`, `view`, `column`, and `action` to pull only the relevant slice.

## 5. Local vs server validation

`appdef.py validate` is **structural**: keys, refs, slices, views, menu entries,
actions, duplicate names. It does not replace the AppSheet compiler.

Server errors such as `INFO_SIGNIN_ALLOWLIST` and `INFO_IMAGE_NOTPRESENT` only
come from:

- the `AppErrors` object in a `POST /api/saveapp` response (live shape is
  `{ "Errors": [...] }`, not a bare array), or
- `localStorage[appId + "_errors"]` in the editor.

Fold them into the local report:

```powershell
python appdef.py validate appdef/current.json --server-errors save-response.json
```

Classify by `Severity`: `0` is fatal (the saved version is not runnable), `1` is
a warning, `2` (including `INFO_*`) is informational. Do not infer fatality from
the `ERROR_`/`INFO_` prefix — `ERROR_TABLE_SCHEMA_DOES_NOT_MATCH_PROVIDER` is a
severity-1 warning, while a severity-0 `ERROR_INVALID_CONSTRAINT` blocks
runnability.

After a save, fetch `GET /api/template/{appId}` and read `Template.IsRunnable`
and `Template.Status`. The `Runnable` flag in the **pre-save** appdef proves
nothing - the post-save `Template` is the server's view. A `Success` field on the
response, if present, is the request result, not the runnability signal.

### Validate the API template, not the editor copy

The two copies are not interchangeable for validation. Same app, same version:

| Source | JSON | validate |
|---|---|---|
| `GET /api/template` → `Template` | 2.3 MB | 53 errors / 1 warning |
| `window.currentApp().appTemplate` | 4.4 MB | 75 errors / 27 warnings |

The delta is annotation-driven (`_index`, `_path`, `_isSystemGenerated`,
`_isMinor`). Editor copies are fine to **diff** against each other — that was
clean and showed only the intended change — but their absolute error and warning
counts are misleading. Validate the API template.

### Report new errors, not absolute ones

On an app with genuine pre-existing problems, a clean `validate` may never be
achievable. Compare against a known-good baseline instead of chasing every
historical error:

```powershell
python appdef.py validate appdef/after.json --baseline appdef/current.json
```

Only errors that are new relative to the baseline are reported; the rest are
counted as suppressed. Warnings are not filtered.

If you only ran the local validator, say **“structurally clean, not
server-verified”** — do not claim the app is deployable.

## 6. Files

- `scripts/appdef.py` - the CLI (stdlib only).
- `scripts/save_appdef.py` - atomic patch transaction: apply a named patch to a
  fresh export, declare the delta, build a fresh save envelope, and assert the
  postcondition (version advanced, runnable, changed paths == declared).
- `scripts/snapshot.ps1` - compact snapshot, rolling baseline, diff, validate,
  gzip, prune.
- `references/appdef-schema.md` — field-by-field reference and examples for
  writing new queries or a custom exporter.
