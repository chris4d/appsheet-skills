# AppSheet API (data plane)

The AppSheet API reads and writes **rows**. It does not change the app
definition.

| You want to change | Path |
|---|---|
| Rows (add / edit / delete / find data) | **This API** |
| Tables, columns, views, actions, security, automations | Editor or `POST /api/saveapp` (`appsheet-editor/references/saveapp.md`) |
| What the app *is* | Capture, `diff`, and `validate` the appdef (`appsheet-appdef`) |

Keeping these separate matters: a pure data change leaves the appdef identical,
so `appdef.py diff` will correctly report no differences. That is not a failed
change.

## 1. Enable it

**Settings → Integrations → `IN: from cloud services to your app` → enable.**

Enabling that toggle generates an **Application Access Key**. That key is the
entire authentication story — there is no OAuth flow and no per-user login for
this API.

- The key is a full data-access credential for the app. Put it in an environment
  variable or secret store. Never commit it, never paste it into an appdef, a
  notebook, or a chat transcript.
- Regenerating the key invalidates the old one. Rotate it like any other secret.
- It is **not** stored in the appdef, so capturing the app neither exposes it nor
  helps you recover it.
- `OUT: from your app to cloud services` is the opposite direction (outbound
  webhooks). Enabling it does not give you the API; the `IN:` toggle does.
- The key is not a user account. Per-user rules that depend on `USEREMAIL()` are
  not "you" when a script calls the API. Treat the key as an administrative
  credential and test what your filters actually return.

## 2. Endpoint

```
POST https://api.appsheet.com/api/v2/apps/{appId}/tables/{tableName}/action
Content-Type: application/json
ApplicationAccessKey: <key>
```

- `{appId}` — the app GUID.
- `{tableName}` — the AppSheet **table name** (`AppData.DataSets[].Name` in the
  appdef), not the worksheet or database table name. URL-encode spaces.
- `v2` is the current path; `v1` still appears in older material. Prefer `v2`.

## 3. Request body

```json
{
  "Action": "Find",
  "Properties": {
    "Locale": "en-US",
    "Timezone": "Pacific Standard Time",
    "Selector": "Filter(Projects, [Status] = \"Active\")"
  },
  "Rows": []
}
```

| Action | `Rows` | Notes |
|---|---|---|
| `Find` | `[]` | Use `Properties.Selector` to filter; omitting it returns everything the app exposes |
| `Add` | Row objects | Omit the key to let AppSheet generate it; the response returns the created rows |
| `Edit` | Row objects | Must include the key column |
| `Delete` | Row objects | Key column is enough |

Common `Properties` fields: `Locale`, `Timezone`, `Location`, `Selector`,
`UserSettings`, `UseLocalizedStrings`. `Selector` is an AppSheet row-filter
expression such as `Filter(TableName, condition)` — the same expression language
as the rest of the app, so the `appsheet-patterns` expression rules apply.

## 4. Examples

Find one row by key:

```bash
curl -sS -X POST \
  "https://api.appsheet.com/api/v2/apps/$APP_ID/tables/Projects/action" \
  -H "ApplicationAccessKey: $APP_KEY" \
  -H "Content-Type: application/json" \
  -d '{
        "Action": "Find",
        "Properties": { "Selector": "Filter(Projects, [ProjectID] = \"PRJ-001\")" },
        "Rows": []
      }'
```

Add rows:

```json
{
  "Action": "Add",
  "Properties": { "Locale": "en-US" },
  "Rows": [
    { "ProjectID": "PRJ-002", "ProjectName": "Example project", "Status": "Active" }
  ]
}
```

Edit — prefer read-modify-write. `Find` the row, change the intended columns,
send the full row back:

```json
{
  "Action": "Edit",
  "Properties": {},
  "Rows": [
    { "ProjectID": "PRJ-002", "ProjectName": "Renamed project", "Status": "Active" }
  ]
}
```

Sending only the key and the changed columns relies on partial-update semantics
that are easy to misremember. Read-modify-write is unambiguous and diffable.

Delete:

```json
{ "Action": "Delete", "Properties": {}, "Rows": [ { "ProjectID": "PRJ-002" } ] }
```

## 5. Response

The API returns an array of row objects — the rows found, or the rows affected
by `Add`/`Edit`/`Delete`. An `Add` response includes generated key values, so it
is how you learn the key AppSheet assigned.

Errors come back as a non-2xx status with a message body. Do not assume a `200`
means every row landed in a bulk request: reconcile the returned rows against
what you sent before moving on.

## 6. Gotchas

- **No signed-in user.** `USEREMAIL()` has no interactive value on an API call.
  A security filter or `Editable_If` built on it can make `Find` return nothing
  or writes fail. This is the first thing to check when "the row is definitely
  there" but the API cannot see it.
- **Saved app, not editor state.** The API uses the app's saved definition.
  Unsaved editor edits are invisible to it.
- **Column names, not display names.** Use `Name` from the appdef; `DisplayName`
  is for humans.
- **Keys.** Supply a semantic key (`PRJ-001`) when the table uses one. Do not
  invent or repoint `Row ID` — a Ref stores the value of the target's
  `IsKey` column (see `schema-conventions.md`).
- **Audit columns are not automatic.** Set `LastChangedBy` / `LastChangedDate`
  in the payload or they stay blank.
- **Virtual columns are computed.** Do not send them; they are not writable.
- **Types must match.** Dates, enums, and refs need the stored representation,
  not a friendly display string.
- **Retries are not free.** `Add` is not idempotent. A timeout may still have
  written the row — `Find` it before retrying, or you get duplicates.
- **Bulk needs chunking.** Send many rows per request, but chunk large loads and
  log which chunk did what, so a partial failure is recoverable.
- **Slices and security filters still apply.** A row can exist in the source and
  still be invisible through the API.

## 7. Where it fits

Good uses:

- seeding demo or test data, and resetting it between role tests;
- backfilling a new column across existing rows;
- correcting a bad bulk value that would take too many taps in the app;
- integration tests and external-system sync.

Wrong uses:

- schema changes (use the editor or `saveapp`);
- bypassing app validation or actions to "just fix the sheet" — write through the
  API so `Valid_If`, audit columns, and automations still run;
- loading a production table without a rollback plan.

## 8. Smoke test before trusting a script

1. `Find` one known row by key.
2. `Add` one row; confirm it is in the response, `Find` it back, then `Delete` it.
3. Run the same `Add` twice and see what duplicates — that is your retry risk.
4. Check the audit columns on a row the API wrote.
5. If the app filters by user, confirm what the key can actually see before
   designing around it.
