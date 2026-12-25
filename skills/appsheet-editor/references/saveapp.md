# Saving an appdef through `POST /api/saveapp`

The editor UI is the right tool for interactive work. `saveapp` is the supported
bulk/automation path when you need to apply many coordinated changes, or when a
UI-only change would take dozens of clicks. Either way: capture before/after and
diff.

> **Confidence warning.** Two live sessions disagree about the request
> transport, and neither is confirmed end-to-end. The editor-exact form below
> was captured from the running bundle and a real `fetch` hook, but its response
> was never observed. Read "Transport: two observed forms" before trusting
> either, and settle it with the capture recipe at the end.

## Endpoint and headers

```
POST https://www.appsheet.com/api/saveapp
Content-Type: application/json
Content-Encoding: gzip
x-requested-with: XMLHttpRequest
```

## The envelope

The editor's save thunk builds the body from `getDynamicProperties()`, not from
`{appId, appJson, validate}` alone:

```js
const b = g.default.current(a).appTemplate;
const y = Object.assign({}, i, {
  appId: b.Id,
  appJson: JSON.stringify(b),
  validate: !!e
});
ajaxPost("/api/saveapp", y, { contentType: "json", contentEncoding: "gzip" })
```

`i` supplies these fields, and they are part of the envelope:

| Field | Observed value | Notes |
|---|---|---|
| `location` | `"0, 0"` | a **string**, not an array |
| `locale` | `"en-US"` | |
| `tzOffset` | `480` | minutes |
| `userSettings` | object of strings | `_EMAIL`, `_NAME`, `_LOCATION`, `IsAdmin`, `DevMode`, `Option 3`…`Option 9`, `_THISUSER` |
| `appId` | GUID | |
| `appJson` | `JSON.stringify(appTemplate)` | can be 4 MB+ |
| `validate` | `false` | the Save button sends false; `true` requests server checks |

A minimal `{appId, appJson, validate}` body was reported working in an earlier
session and reported failing with `400 Unable to deserialize app.` in a later
one. Treat the dynamic-properties envelope as the safe default, because it is
what the editor actually sends.

## Transport: two observed forms

`ajaxPost(..., {contentEncoding: "gzip"})` does **not** put raw gzip bytes on the
wire. It serializes them as a **comma-separated string of decimal byte values**:

```
"31,139,8,0,0,0,0,0,0,3,236,189,137,114,..."
```

`31,139,8` is `1f 8b 08` — the gzip magic. In one capture, 212,001 gzip bytes
became a 758,295-character body.

| Form | Body | Status |
|---|---|---|
| **A. Default — editor-exact** | `gzip(payload)` bytes joined with `,` as a string | Captured from the editor; response not yet observed |
| **B. Fallback — raw gzip** | gzip bytes as `ArrayBuffer` / `Uint8Array` | Reported `Success: true` in one session and `400` in another |

Default (editor-exact) form:

```js
const gz = new Uint8Array(await new Response(
  new Blob([payload]).stream().pipeThrough(new CompressionStream('gzip'))
).arrayBuffer());
const body = Array.prototype.join.call(gz, ',');   // the step that differs
await fetch('/api/saveapp', {
  method: 'POST', credentials: 'include',
  headers: { 'Content-Type': 'application/json',
             'Content-Encoding': 'gzip',
             'x-requested-with': 'XMLHttpRequest' },
  body
});
```

### Decision procedure

1. Replay the default (editor-exact) form first — it matches the editor byte
   for byte.
2. On `400 Unable to deserialize app.`, change **one** variable at a time:
   transport (A ↔ B), then envelope (minimal ↔ dynamic properties).
3. If both fail, stop guessing and capture a real save (recipe below). The
   request shape is version-sensitive and may differ by account.
4. Only after a `Success: true`, record which combination worked in the app repo
   (`appdef/INDEX.md`) and update this file. The next agent needs the
   account-specific answer.

Do not conclude "the template is bad" from a 400. A valid, gzipped,
correctly-shaped payload produced this error; the encoding was the difference.

## Response

```json
{
  "Success": true,
  "ErrorDescription": "App saved successfully",
  "AppErrors": { "Errors": [] },
  "CommitHash": "...",
  "BuildHash": "...",
  "App": "{...new template...}"
}
```

- `App` is a JSON **string**; the new `Version` is `JSON.parse(App).Version`.
- `AppErrors` is an **object with an `Errors` array** on the live editor
  (`e.AppErrors?.Errors`), not a bare array. Some captures show `[]`. Unwrap
  both shapes before iterating.
- The editor reloads when `window.BUILD_HASH === response.BuildHash`; its
  `.catch` path calls `reloadPage()`, which is why a save fired from the editor
  SPA is unreliable to observe.

`appdef.py validate --server-errors` accepts either shape.

## Verify without reloading the editor

```
GET /api/template/{appId}
```

Returns `{Template, CommitHash, ...}`. Compare `Template.Version` and
`Template.LastModified` with the pre-save values. This is cheaper and safer than
reloading the editor.

### Verification ladder

Four different questions. Do not let one answer stand in for another:

| Question | Source | Proves |
|---|---|---|
| Did the request run? | saveapp response `Success`, `AppErrors` | the call was accepted and validated |
| Did it commit? | `GET /api/template` → `Template.Version` | a new version exists |
| Is it runnable? | `Template.IsRunnable`, `Template.Status` | the server compiled it |
| Does it work? | preview as each affected role | a user can actually use it |

`Success: true` on the save answers only the first. A `Success` field on the
template fetch, if present, is also a request result — the runnability signal is
`IsRunnable` / `Status`. The **pre-save** appdef's `Runnable` flag is not
evidence for any of the four.

The editor reloads itself when `window.BUILD_HASH !== response.BuildHash`. If you
are scripting inside the editor page, expect a reload after a successful save.

## Known instability

Four mechanisms make a hand-driven save unpredictable. Only the last is
unavoidable.

### 1. The head version moves without a save

The editor commits on load when its copy is dirty. A failed save leaves it dirty,
so the next reload can advance the head (`1.000379 → 1.000381 → 1.000383`) with
no save involved. A body built from a base captured minutes earlier is stale and
returns `409`.

Mitigation: read the head immediately before building the body, and treat `409`
as a normal retry — re-export, re-apply the patch, save again. Do not treat it as
an exception.

### 2. Derived fields are recomputed selectively

Handing over a raw `ActionSettings` string rebuilds `ActionDefinition` and
`ConditionEvaluatable` for some action types but not others. In one session the
`SET_COLUMN_VALUE` conditions recompiled and the `ADD_RECORD_TO` condition did
not. Nulling a derived field and hoping is a guess, not a contract.

Mitigation: author the object **once in the editor UI**, then only edit scalar
fields on it. Do not hand-write an `ActionSettings` string and expect the
derived object to be rebuilt.

### 3. Regeneration is lossy and it prunes

`Regenerate schema` flattens some virtual columns (`CreatedInApp`,
`MaterialNumber`) and can silently remove deleted columns from a slice's column
list (`Outstanding_Orders`). It is a transformation, not a no-op.

Mitigation: do not run it. Schema regeneration is a **user step** (see
`appsheet-editor` §3): the agent detects that the source drifted, hands off, and
diffs afterward. When you must repair its output, restore **whole attribute
objects** from the pre-state rather than patching type fields one by one, and
diff slice/view `columns` as well as columns. The harness below compares
normalized paths, which include `slices/<name>/columns` and
`views/<name>/columns`.

### 4. Unknown fields are dropped silently

A dataset `DisplayName` set outside the editor did not survive the save — no
error, no warning. The appdef is a **projection** of the editor's model, not the
model itself. If a field is not something the editor round-trips, setting it in
JSON will not persist.

Mitigation: none in the API. Do it in the UI.

## Atomic save transaction

`appsheet-appdef/scripts/save_appdef.py` turns a change into three steps with a
declared postcondition, so a stale base or an unexpected mutation fails **before**
the save instead of after a two-minute cycle.

### Patch module

```python
# patch_add_admin_view.py
import json

DECLARED = [
    "columns/Employees.Trashed/hidden",
    "columns/Employees.Trashed/show_if",
    "views/Projects_Form/columns",
]

def apply(appdef):
    ...  # mutate and return the appdef
    return appdef
```

Paths are the normalized model: `<section>/<name>[/<field>]`, with
`slices/<name>/columns` and `views/<name>/columns` for list changes.

### Steps

```powershell
# 1. Export the head, then immediately apply the patch to that fresh export.
python save_appdef.py begin `
  --head appdef/head.json `
  --patch patches\add_admin_view.py `
  --work .appdef-tx
# fails (exit 3) if the patch changed paths it did not declare
# fails (exit 2) if the patched app has structural errors
# fails (exit 4) if the patch changed nothing

# 2. Build the envelope. Refuses a head older than --max-age (default 300s).
python save_appdef.py request `
  --manifest .appdef-tx\manifest.json `
  --out .appdef-tx\envelope.json `
  --gzip-comma .appdef-tx\body.txt `
  --gzip-raw .appdef-tx\body.gz

# 3. POST it (browser or curl), then export the saved app and verify.
python save_appdef.py verify `
  --manifest .appdef-tx\manifest.json `
  --after appdef\after.json
# asserts: version advanced, runnable, and changed paths == DECLARED
```

### The retry loop

```
export head
begin
loop:
  request
  POST
  if 409:
      export head again        # the editor moved it
      begin again              # re-apply the patch to the new base
      continue
  break
export after
verify
```

`begin` never applies a patch to a file prepared earlier — it takes the export you
just produced and records its hash, mtime, and version. `request` re-checks the
mtime and the patched-file hash. `verify` re-diffs head → after, so a derived
field that recompiled differently, or a slice column that got pruned, shows up as
an undeclared path rather than a silent surprise.

## Save timing, retries, and version collisions

`saveapp` is slow: a 1–1.5 MB app commonly takes **60–230 seconds**. Plan for it.

- Fire the request **once** and poll `GET /api/template/{appId}` for the version
  change. Do not retry on a client timeout: the server may still be compiling,
  and a client abort does not cancel the save.
- A timeout is **unknown**, not failure. Check whether `Version` advanced before
  doing anything else.
- Retrying while the first request is in flight creates **duplicate versions**
  (for example 1.000226 and 1.000227) and then a `409`.
- `409` means the server already created the target version:
  `"You are trying to save version X, but someone has already created version X."`
  That version may be **yours** — a timed-out or in-flight attempt can have
  landed. Compare the live `Version` to your base before doing anything:
  - advanced to the target → the save happened; verify it instead of saving again;
  - unchanged → re-export the head, re-apply the patch, and save once.
  Do not blindly resend.
- Run the save from a **neutral same-origin tab** (for example
  `https://www.appsheet.com/Home/Apps`), not from the editor SPA. The editor
  reloads when `BuildHash` changes, and that reload aborts an in-flight
  `fetch`/promise in the editor page.
- Do not fire saves from two tabs or two agents against the same app.

## Which template to edit

Two objects are available. They are **not interchangeable**:

| Source | Approx size | Use |
|---|---|---|
| `window.currentApp().appTemplate` | ~1.3–1.4 MB | **Save from this.** It is the editor's in-memory template and carries the annotations the deserializer expects. |
| `GET /api/template/{appId}` → `Template` | ~1.1 MB | **Read-only.** Best for inspection, diffing, and tooling because it is reproducible. Do not feed it to `saveapp`. |

The API template can fail with `400 Unable to deserialize app.` even when the
gzip body is valid — including when the template is unmodified. The editor copy
is the reliable write source. Read with `/api/template`; write with
`window.currentApp().appTemplate`.

Two cautions:

- The editor copy reflects the editor's **working state**, including unsaved
  edits. Confirm there are no pending changes (or intend to save them) before
  using it as the baseline.
- If you cannot reach the editor page, use the editor UI to save rather than
  posting the API template.

Do not splice objects from one into the other; the annotation differences
produce surprising diffs and can break the save.

## Browser-console / `page.evaluate` recipe

Run in an authenticated same-origin tab. The editor copy is only available in
the editor tab, so read it there (or copy it out); then issue the save from a
neutral same-origin tab. If you save from the editor SPA, the post-save reload
can abort the request before you read the response.

```js
async () => {
  const appId = '<appId>';

  // 1. Read a clean baseline for the diff (read-only).
  const before = await fetch(`/api/template/${appId}`, { credentials: 'include' })
    .then(r => r.json());
  const baseline = before.Template;

  // 2. Work on the editor copy — this is what saveapp accepts.
  const template = structuredClone(window.currentApp().appTemplate);

  // 3. Modify only the intended components. Example: rename a view.
  const view = template.Presentation.Controls.find(v => v.Name === 'Old View Name');
  if (!view) throw new Error('view not found');
  view.Name = 'New View Name';
  // ... any other coordinated edits ...

  // 4. Save. Match the editor: dynamic properties + comma-joined gzip bytes.
  const payload = JSON.stringify({
    location: '0, 0',
    locale: 'en-US',
    tzOffset: new Date().getTimezoneOffset(),
    userSettings: {},
    appId,
    appJson: JSON.stringify(template),
    validate: true
  });
  const gz = new Uint8Array(await new Response(
    new Blob([payload]).stream().pipeThrough(new CompressionStream('gzip'))
  ).arrayBuffer());
  const body = Array.prototype.join.call(gz, ',');

  const res = await fetch('/api/saveapp', {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'Content-Encoding': 'gzip',
      'x-requested-with': 'XMLHttpRequest'
    },
    body
  });
  const result = await res.json();

  // 5. Report the outcome; do not assume success.
  return {
    http: res.status,
    success: result.Success,
    description: result.ErrorDescription,
    appErrors: result.AppErrors,
    commitHash: result.CommitHash,
    buildHash: result.BuildHash
  };
}
```

If `userSettings: {}` is rejected, capture a real save and replay its
`userSettings` verbatim — it carries `_EMAIL`, `_NAME`, and the app's option
values.

The `pipeThrough` form above is safe. If you build the gzip stream manually, start
reading its `readable` **before or concurrently with** writing: awaiting a large
`writer.write()` before anything reads `readable` deadlocks on ~1 MB payloads.

If `CompressionStream` is unavailable, gzip in Node/PowerShell and send the bytes
through the same authenticated session. Do not send uncompressed JSON. Apply the
same transport (comma-joined decimal bytes) unless you have confirmed that raw
gzip works on your account.

Node:

```js
const zlib = require("zlib");
const gz = zlib.gzipSync(JSON.stringify(payload));
const body = Array.prototype.join.call(new Uint8Array(gz), ",");
```

PowerShell/.NET: gzip the UTF-8 JSON bytes, then join the bytes with `,` into a
string. In all cases, reuse the editor session's cookie header; do not
re-authenticate with a different account.

## Capture the real save request

When the contract is in doubt, observe it instead of guessing. Hook `fetch` (not
`XMLHttpRequest` — an XHR hook captures nothing), stash the body, then trigger
the editor's own save:

```js
// 1. Install the hook.
const orig = window.fetch;
window.fetch = async function (url, opts) {
  if (String(url).includes('/api/saveapp') && opts?.body) {
    localStorage.setItem('__saveBody', String(opts.body).slice(0, 2000));
    localStorage.setItem('__saveHeaders', JSON.stringify(opts.headers || {}));
  }
  return orig.apply(this, arguments);
};

// 2. Call the editor's global save, then read localStorage['__saveBody'].
//    The body starts "31,139,8,..." if the transport is comma-joined bytes.
await window.saveChanges(false);
```

Store only a prefix: the full body is hundreds of kilobytes. This is also how to
recover `userSettings` and `tzOffset` without decompiling the bundle.

## Safe workflow

1. **Capture before** — `snapshot.ps1` or `GET /api/template` (read-only).
2. **Clone the editor copy** — `structuredClone(window.currentApp().appTemplate)`.
   Never mutate the object you captured as the baseline.
3. **Apply the planned delta** — table/column/view/action/slice names and
   expressions. Keep a written list.
4. **Local structural check** — write the modified template to a temp file and run
   `appdef.py validate`. This catches missing refs, duplicate names, bad menu
   entries, and slice filter typos before the server sees them.
5. **Save** with `validate: true`.
6. **Inspect `Success` and `AppErrors`.** Classify by `Severity`: `0` is fatal
   (the saved version is not runnable), `1` is a warning, `2` (including
   `INFO_*`) is informational. The `ERROR_`/`INFO_` prefix is a hint, not the
   rule. If `Success` is false, stop. You can fold the response into the
   structural report:
   `python appdef.py validate appdef/after.json --server-errors save-response.json`.
   To see only what changed since a known-good save:
   `python appdef.py apperrors save-response.json --baseline known-good.json`
   (matches on code + message, so a drifting count is not a false alarm).
7. **Verify** with `GET /api/template` — compare `Template.Version` and
   `Template.LastModified`, and read `Template.IsRunnable` / `Template.Status`.
   A `Success` field in the response is the request result, not the runnability
   signal. If the saved version is not runnable, read `AppErrors`, fix the
   cause, and save a corrected version immediately. The **pre-save** appdef's
   `Runnable` flag proves nothing; the post-save `Template` is the server's view.
8. **Diff** — `appdef.py diff appdef/current.json appdef/after.json`. Only the
   intended delta.
9. **Preview** as each affected role, then deploy.
10. **Record** the version in `appdef/INDEX.md` and keep the gzipped after
    snapshot.

## Failure modes

| Symptom | Cause | Fix |
|---|---|---|
| `400 Unable to deserialize app.` | Wrong **transport** (raw gzip vs comma-joined bytes), missing envelope properties, or the wrong template shape | Replay the editor-exact form A; add `location`/`locale`/`tzOffset`/`userSettings`; save `window.currentApp().appTemplate` |
| `400 ArgumentException` | `appJson` sent as an object | `JSON.stringify(template)` |
| `409` "someone has already created version X" | A duplicate or earlier save already produced that version — possibly your own | Check the live `Version` first: if it advanced to the target, verify instead of resaving. Otherwise re-export, re-apply, save once |
| Save hangs / client times out | Normal: the server can take 60–230 s | Do not retry; poll `GET /api/template` for the version |
| Save returns `Success: true` but `Template.IsRunnable` is false | A dangling expression (often a deleted column still named in `Valid_If`) | Read `AppErrors`; fix the reference; save again |
| `Success: false` with `AppErrors` | Server validation failed | Read `AppErrors`; fix; re-save |
| Save succeeds but version unchanged | Wrong app id or a no-op template | Check `appId` and the diff |
| Editor reloads immediately | `BUILD_HASH` changed | Expected; run saves from a neutral tab |
| Save appears to work but preview is stale | Preview not reloaded | Reload the preview after Save |

## Server-side normalisation

AppSheet rewrites parts of the template on save. Expect:

- `_Per User Settings`: columns may be reordered and stock `Option 1..9` columns
  restored (`WARNING_USERSETTINGS_CORRUPTED`). Do not fight it; diff after the
  save and accept the server's ordering.
- Derived caches (`FilterEvaluatable`, `ConditionEvaluatable`,
  `InternalQualifier.*`, `ColumnStats`) are rebuilt. Editing them is usually
  unnecessary; setting them to `null` is not required and can be rejected.
- Auto-created views (for example a `Settings` form when user settings exist)
  may appear. Include them in the diff.

If a save produces a warning you did not expect, re-read the appdef before
changing anything else.

## Guardrails

- Do not use `saveapp` to bypass review on a production app. It is a bulk edit
  tool, not a license to skip the diff and role tests.
- Do not save a template from a different app or a different environment.
- Do not log the full request body; it contains the entire app definition.
- Do not mutate `window.currentApp().appTemplate` in place and then save it; keep
  a clean baseline for the diff.
- **Do not claim `saveapp` works until you have seen `Success: true` and the
  version advanced.** The transport is the least stable part of this contract.
- Do not treat `Success: true` as "no warnings". Inspect `AppErrors` (unwrap
  `.Errors` when it is an object).
- Do not retry a timed-out save until you have checked whether the live version
  advanced.
- Do not run `saveapp` from the editor SPA; use a neutral same-origin tab.
- Do not delete a column until every expression that names it has been checked
  (see `appsheet-patterns/references/schema-conventions.md`).
- Do not claim deployability from a local `validate` alone. See
  `appsheet-appdef` §5.
