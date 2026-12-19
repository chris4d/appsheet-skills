"""Atomic appdef patch transactions for AppSheet.

The save channel is unreliable enough that a hand-driven sequence loses time on
every surprise: a head version that moved, a derived field that did not
recompile, a slice column list that got pruned. This harness makes one change a
transaction with a declared postcondition.

    begin   head.json  +  patch.py:apply  ->  patched.json + manifest.json
    request manifest.json                 ->  save body (freshness enforced)
    verify  manifest.json  after.json     ->  postcondition assertions

The HTTP call is deliberately left to the caller (browser or curl): the save
transport is still contested (see references/saveapp.md). Everything here is
file-level and testable offline.

Patch module contract:

    DECLARED = ["columns/Employees.Trashed/hidden", "views/All Employees (Admin)"]

    def apply(appdef: dict) -> dict:
        appdef["..."] = ...
        return appdef

`DECLARED` is optional but strongly recommended: if present, `begin` fails when
the patch changes anything else, and `verify` fails when the saved app differs
from it. Paths use the normalized model: `<section>/<name>[/<field>]`.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import appdef as core  # noqa: E402  (sibling module)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: str, value) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)


def version_tuple(v) -> tuple:
    parts = []
    for p in str(v or "0").split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def walk_delta(before, after, prefix: str, out: list[str]) -> None:
    """Collect leaf-level change paths between two normalized values."""
    if isinstance(before, dict) and isinstance(after, dict):
        for k in sorted(set(before) | set(after)):
            path = f"{prefix}/{k}" if prefix else str(k)
            if k not in before or k not in after:
                out.append(path)
            else:
                walk_delta(before[k], after[k], path, out)
    elif isinstance(before, list) and isinstance(after, list):
        if before != after:
            out.append(prefix)
    else:
        if before != after:
            out.append(prefix)


def changed_paths(before: dict, after: dict) -> list[str]:
    nb, na = core.normalized(before), core.normalized(after)
    out: list[str] = []
    for section in sorted(set(nb) | set(na)):
        walk_delta(nb.get(section), na.get(section), section, out)
    return sorted(set(out))


def load_patch(path_spec: str):
    """Load `<file.py>` or `<file.py>:<function>` (Windows drive letters safe)."""
    if os.path.isfile(path_spec):
        path, func = path_spec, "apply"
    else:
        candidate, sep, fn = path_spec.rpartition(":")
        if sep and os.path.isfile(candidate):
            path, func = candidate, fn
        else:
            path, func = path_spec, "apply"
    if not os.path.isfile(path):
        raise SystemExit(f"patch not found: {path}")
    spec = importlib.util.spec_from_file_location("appdef_patch", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load patch: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fn = getattr(mod, func, None)
    if not callable(fn):
        raise SystemExit(f"patch {path} has no callable {func}()")
    return fn, list(getattr(mod, "DECLARED", []) or [])


def structural_errors(d: dict) -> list[str]:
    errors, _ = core.collect_issues(d)
    return errors


def print_paths(label: str, paths: list[str]) -> None:
    print(f"{label}: {len(paths)}")
    for p in paths:
        print(f"  {p}")


# ---------------------------------------------------------------------------
# begin
# ---------------------------------------------------------------------------


def cmd_begin(args) -> int:
    head = core.load_appdef(args.head)
    head_version = head.get("Version")
    apply_fn, declared = load_patch(args.patch)

    patched = copy.deepcopy(head)
    result = apply_fn(patched)
    if result is not None:
        patched = result

    if patched.get("Version") != head_version:
        print(
            f"warning: patch changed Version {head_version!r} -> {patched.get('Version')!r}; "
            "the server normally assigns the version",
            file=sys.stderr,
        )

    errors = structural_errors(patched)
    if errors:
        print(f"ABORT: patched appdef has {len(errors)} structural error(s):", file=sys.stderr)
        for e in errors[:20]:
            print(f"  {e}", file=sys.stderr)
        return 2

    actual = changed_paths(head, patched)
    declared_set, actual_set = set(declared), set(actual)
    undeclared = sorted(actual_set - declared_set) if declared else []
    missing = sorted(declared_set - actual_set)

    os.makedirs(args.work, exist_ok=True)
    patched_path = os.path.join(args.work, "patched.json")
    write_json(patched_path, patched)

    manifest = {
        "created": time.time(),
        "head": {
            "path": os.path.abspath(args.head),
            "version": head_version,
            "mtime": os.path.getmtime(args.head),
            "sha256": sha256_file(args.head),
        },
        "patched": {
            "path": os.path.abspath(patched_path),
            "sha256": sha256_file(patched_path),
        },
        "declared": sorted(declared_set),
        "actual": actual,
        "undeclared": undeclared,
        "missing": missing,
    }
    manifest_path = os.path.join(args.work, "manifest.json")
    write_json(manifest_path, manifest)

    print(f"head:     {args.head} (version {head_version})")
    print(f"patched:  {patched_path}")
    print(f"manifest: {manifest_path}")
    print_paths("declared changes", manifest["declared"])
    print_paths("actual changes", actual)

    if missing:
        print_paths("DECLARED BUT NOT APPLIED", missing)
    if undeclared:
        print_paths("UNDECLARED CHANGES", undeclared)
        if not args.allow_undeclared:
            print("\nABORT: patch changed paths it did not declare. "
                  "Add them to DECLARED or pass --allow-undeclared.", file=sys.stderr)
            return 3

    if not actual:
        print("\nABORT: patch made no semantic change.", file=sys.stderr)
        return 4

    print("\nOK: patch applied to a fresh export; no structural errors.")
    return 0


# ---------------------------------------------------------------------------
# request
# ---------------------------------------------------------------------------


def cmd_request(args) -> int:
    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    age = time.time() - manifest["head"]["mtime"]
    if age > args.max_age:
        print(
            f"ABORT: head export is {age:.0f}s old (limit {args.max_age}s). "
            "Re-export and run begin again - the editor can commit on load.",
            file=sys.stderr,
        )
        return 5

    patched_path = manifest["patched"]["path"]
    if sha256_file(patched_path) != manifest["patched"]["sha256"]:
        print("ABORT: patched.json changed after begin; rerun begin.", file=sys.stderr)
        return 6

    with open(patched_path, "r", encoding="utf-8") as f:
        template = json.load(f)

    app_id = args.app_id or template.get("Id")
    if not app_id:
        print("ABORT: no app id (pass --app-id).", file=sys.stderr)
        return 7

    user_settings = {}
    if args.user_settings:
        with open(args.user_settings, "r", encoding="utf-8") as f:
            user_settings = json.load(f)

    envelope = {
        "location": args.location,
        "locale": args.locale,
        "tzOffset": args.tz_offset,
        "userSettings": user_settings,
        "appId": app_id,
        "appJson": json.dumps(template, separators=(",", ":")),
        "validate": bool(args.validate),
    }
    payload = json.dumps(envelope)
    write_json(args.out, envelope)

    print(f"head version: {manifest['head']['version']}")
    print(f"envelope:     {args.out} ({len(payload):,} chars)")
    print("headers:      Content-Type: application/json")
    print("              Content-Encoding: gzip")
    print("              x-requested-with: XMLHttpRequest")

    if args.gzip_comma:
        import gzip as _gzip
        gz = _gzip.compress(payload.encode("utf-8"))
        with open(args.gzip_comma, "w", encoding="ascii") as f:
            f.write(",".join(str(b) for b in gz))
        print(f"comma body:   {args.gzip_comma} ({len(gz):,} gzip bytes)")
    if args.gzip_raw:
        import gzip as _gzip
        with open(args.gzip_raw, "wb") as f:
            f.write(_gzip.compress(payload.encode("utf-8")))
        print(f"raw gzip:     {args.gzip_raw}")

    print("\nPOST https://www.appsheet.com/api/saveapp, then verify with the post-save export.")
    return 0


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------


def cmd_verify(args) -> int:
    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    head = core.load_appdef(manifest["head"]["path"])
    after = core.load_appdef(args.after)

    failures: list[str] = []

    head_v = manifest["head"]["version"]
    after_v = after.get("Version")
    if version_tuple(after_v) <= version_tuple(head_v):
        failures.append(f"version did not advance: {head_v} -> {after_v}")

    if after.get("IsRunnable") is False:
        failures.append("saved app is not runnable")
    if after.get("IsValid") is False:
        failures.append("saved app is marked invalid")

    errors = structural_errors(after)
    if errors:
        failures.append(f"post-save appdef has {len(errors)} structural error(s)")
        for e in errors[:10]:
            failures.append(f"  {e}")

    actual = changed_paths(head, after)
    declared = set(manifest.get("declared") or [])
    actual_set = set(actual)

    unexpected = sorted(actual_set - declared) if declared else []
    not_applied = sorted(declared - actual_set)

    print(f"version: {head_v} -> {after_v}")
    print(f"runnable: {after.get('IsRunnable')}  valid: {after.get('IsValid')}")
    print_paths("changed after save", actual)

    if not_applied:
        print_paths("DECLARED BUT NOT PRESENT AFTER SAVE", not_applied)
        failures.append(f"{len(not_applied)} declared change(s) missing after save")
    if unexpected:
        print_paths("UNDECLARED CHANGES AFTER SAVE", unexpected)
        if args.allow_extra:
            print("  (allowed by --allow-extra)")
        else:
            failures.append(f"{len(unexpected)} undeclared change(s) appeared after save")

    if failures:
        print("\nFAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print("\nOK: version advanced, app runnable, changed paths match the declaration.")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Atomic appdef patch transactions")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("begin", help="apply a patch to a fresh export and declare the delta")
    b.add_argument("--head", required=True, help="fresh appdef export")
    b.add_argument("--patch", required=True, help="patch.py[:function]")
    b.add_argument("--work", required=True, help="directory for patched.json + manifest.json")
    b.add_argument("--allow-undeclared", action="store_true")
    b.set_defaults(func=cmd_begin)

    r = sub.add_parser("request", help="build the save envelope, enforcing head freshness")
    r.add_argument("--manifest", required=True)
    r.add_argument("--out", required=True, help="envelope JSON to write")
    r.add_argument("--app-id")
    r.add_argument("--location", default="0, 0")
    r.add_argument("--locale", default="en-US")
    r.add_argument("--tz-offset", type=int, default=None)
    r.add_argument("--user-settings", help="JSON file with the editor's userSettings")
    r.add_argument("--validate", action="store_true", default=True)
    r.add_argument("--max-age", type=int, default=300, help="max head age in seconds")
    r.add_argument("--gzip-comma", help="write comma-joined gzip bytes")
    r.add_argument("--gzip-raw", help="write raw gzip bytes")
    r.set_defaults(func=cmd_request)

    v = sub.add_parser("verify", help="assert the post-save postcondition")
    v.add_argument("--manifest", required=True)
    v.add_argument("--after", required=True, help="post-save appdef export")
    v.add_argument("--allow-extra", action="store_true")
    v.set_defaults(func=cmd_verify)

    args = p.parse_args(argv)
    if args.cmd == "request" and args.tz_offset is None:
        # Match JS getTimezoneOffset(): minutes west of UTC, positive in the
        # Americas. time.timezone is seconds west, so divide, do not negate.
        dst = time.daylight and time.localtime().tm_isdst
        args.tz_offset = (time.altzone if dst else time.timezone) // 60
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
