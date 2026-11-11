# Saving an appdef through `POST /api/saveapp`

The editor UI is the right tool for interactive work. `saveapp` is the supported
bulk/automation path when you need to apply many coordinated changes, or when a
UI-only change would take dozens of clicks. Either way: capture before/after and
diff.

This contract was verified on a live account. Treat it as version-sensitive; if
the endpoint shape changes, fall back to the editor and update this file.

## Contract

```
POST https://www.appsheet.com/api/saveapp
Content-Type: application/json
Content-Encoding: gzip
x-requested-with: XMLHttpRequest
```

Body (before gzip):

```json
{
  "appId": "<app guid>",
  "appJson": "<JSON.stringify(template)>",
  "validate": true
}
```

Critical details:

- The request body bytes must be **gzip-compressed**. Sending plain JSON returns
  `400 Unable to deserialize app.`
- `appJson` must be a **string**, not an object. Passing an object returns
  `400 ArgumentException`.
- `validate: true` asks the server to run its checks and return `AppErrors`.
- The response is JSON with `Success`, `App` (a JSON string), `AppErrors`,
  `CommitHash`, `BuildHash`, and `ErrorDescription`.

Success looks like:

```json
{
  "Success": true,
  "ErrorDescription": "App saved successfully",
  "AppErrors": [],
  "CommitHash": "...",
  "BuildHash": "...",
  "App": "{...new template...}"
}
```

The new `Version` and `LastModified` are inside the `App` string.

## Verify without reloading the editor

```
GET /api/template/{appId}
```

Returns `{Template, CommitHash, ...}`. Compare `Version` and `LastModified` with
the pre-save values. This is cheaper and safer than reloading the editor.

The editor reloads itself when `window.BUILD_HASH !== response.BuildHash`. If you
are scripting inside the editor page, expect a reload after a successful save.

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
  Re-read the live version, rebase the edited template onto it (or set its
  `Version` to the current value so the server targets the next one), then save
  again. Do not blindly resend.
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

  // 4. Save. Body must be gzip-compressed.
  const payload = JSON.stringify({
    appId,
    appJson: JSON.stringify(template),
    validate: true
  });
  const gz = new Blob([payload]).stream().pipeThrough(new CompressionStream('gzip'));
  const body = await new Response(gz).arrayBuffer();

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

The `pipeThrough` form above is safe. If you build the gzip stream manually, start
reading its `readable` **before or concurrently with** writing: awaiting a large
`writer.write()` before anything reads `readable` deadlocks on ~1 MB payloads.

If `CompressionStream` is unavailable, gzip in Node/PowerShell and send the bytes
through the same authenticated session. Do not send uncompressed JSON.

Node:

```js
const zlib = require("zlib");
const body = zlib.gzipSync(JSON.stringify({ appId, appJson: JSON.stringify(template), validate: true }));
```

PowerShell/.NET: use `System.IO.Compression.GZipStream` over the UTF-8 JSON bytes.
In both cases, reuse the editor session's cookie header; do not re-authenticate
with a different account.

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
7. **Verify** with `GET /api/template` — compare `Version` and `LastModified`,
   and confirm `Success: true`. If it returns `Success: false` with
   `version X is not runnable`, the save compiled to a broken version: read
   `AppErrors`, fix the cause, and save a corrected version immediately. The
   local appdef's `Runnable` flag does not prove the server compiled it.
8. **Diff** — `appdef.py diff appdef/current.json appdef/after.json`. Only the
   intended delta.
9. **Preview** as each affected role, then deploy.
10. **Record** the version in `appdef/INDEX.md` and keep the gzipped after
    snapshot.

## Failure modes

| Symptom | Cause | Fix |
|---|---|---|
| `400 Unable to deserialize app.` | Body not gzipped **or** wrong template shape (API template instead of the editor copy) | Gzip the bytes; save `window.currentApp().appTemplate` |
| `400 ArgumentException` | `appJson` sent as an object | `JSON.stringify(template)` |
| `409` "someone has already created version X" | A duplicate or earlier save already produced that version | Re-read the live version; rebase or bump `Version`; save once |
| Save hangs / client times out | Normal: the server can take 60–230 s | Do not retry; poll `GET /api/template` for the version |
| `Success: true` but `GET /api/template` says "version X is not runnable" | A dangling expression (often a deleted column still named in `Valid_If`) | Read `AppErrors`; fix the reference; save again |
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
- Do not treat `Success: true` as “no warnings”. Inspect `AppErrors`.
- Do not retry a timed-out save until you have checked whether the live version
  advanced.
- Do not run `saveapp` from the editor SPA; use a neutral same-origin tab.
- Do not delete a column until every expression that names it has been checked
  (see `appsheet-patterns/references/schema-conventions.md`).
- Do not claim deployability from a local `validate` alone. See
  `appsheet-appdef` §5.
