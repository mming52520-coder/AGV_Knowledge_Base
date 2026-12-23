"""Review a V1 → V3 decision or rehearse a reversible switch on a temporary copy."""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import yaml

from common import (BASE, COMMIT, DIFF, HISTORY, INDEX, TARGET, TREE, atomic_replace, checked_bytes,
                    dump, frontmatter, iso, load, read_register, require, rows, sha, temporary_copy,
                    verify_candidate)
from diff_snapshots import risk_line
from sync_ros_dual_zone import REGISTRY

LEDGER = "v3_review_ledger.yaml"
HIGH_ENDPOINTS = {"W01", "W05", "W09", "W10"}
CANDIDATE_PATH = f"{HISTORY}/Snapshots/{TARGET}"
CLOSED = {"closed", "approved", "accepted", "resolved", "signed_off", "verified"}
RECORD_TYPES = ("test", "issue", "decision", "review_record")
RECORD_STATES = ("passed", "closed", "verified", "completed")
LEDGER_ANCHOR = re.compile(r"\b[ARW][0-9]{2}\b", re.ASCII)
TOOL_VERSION = "promote_snapshot/3C"
NAV = (HISTORY + "/当前推荐快照.md", HISTORY + "/_index.md", "研发图谱工作台.md")
POINTER = HISTORY + "/current.json"
BUNDLE = (*NAV, INDEX, POINTER)
MANIFEST = HISTORY + "/bundle_rollback_manifest.json"


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def concrete(value):
    return filled(value) and value.strip().casefold() not in {
        "-", "?", "...", "null", "none", "todo", "tbd", "n/a", "placeholder", "[redacted]", "待定", "待填", "待补"}


def valid_date(value):
    try:
        return filled(value) and iso(value) == value
    except ValueError:
        return False


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def signed(entry, vault, as_of=None):
    status, day = entry.get("review_status"), entry.get("signoff_date")
    if not concrete(entry.get("signoff_by")) or not valid_date(day):
        return False
    if status == "accepted_risk":
        expiry = entry.get("expiry_date")
        today = utc_day() if as_of is None else as_of
        return (concrete(entry.get("risk_acceptance_reason")) and concrete(entry.get("scope_limit"))
                and valid_date(today) and valid_date(expiry) and expiry >= max(day, today))
    ref = entry.get("verification_record_ref")
    key = entry.get("ledger_id")
    if status not in CLOSED or not concrete(ref) or not concrete(key):
        return False
    path = Path(ref)
    if (path.is_absolute() or ".." in path.parts or not concrete(path.stem)
            or path.suffix.lower() not in (".md", ".markdown")):
        return False
    record = vault / path
    if not record.is_relative_to(vault) or record.resolve() != record or not record.is_file():
        return False
    try:
        meta, _, body = frontmatter(record.read_text("utf-8-sig"), reject_duplicates=True)
    except (ValueError, yaml.YAMLError):
        return False
    # An ID list alone is not a finding. ASCII boundaries allow adjacent Chinese text.
    body = re.sub(r"<!--.*?(?:-->|\Z)", " ", body, flags=re.S).strip()
    return (meta.get("type") in RECORD_TYPES and meta.get("status") in RECORD_STATES
            and key in LEDGER_ANCHOR.findall(body)
            and any(c.isalnum() for c in LEDGER_ANCHOR.sub("", body)))


def pending_items(items, vault, as_of=None):
    today = utc_day() if as_of is None else as_of
    return [key for key, r in sorted(items.items())
            if r["severity"] in ("high", "blocking") and not signed(r, vault, today)]


def pending_registry(history, machine):
    registry = read_register(history / REGISTRY)
    require(registry["baseline_snapshot"] == BASE, "registry baseline drift")
    diff = load(machine / DIFF)
    pending = []
    for uid in ("agv:ros:node:steering_remote", "agv:ros:package:trajectory_recorder", "agv:ros:node:odometer"):
        source, = [r for r in diff["manual_review"] + diff["migrations"]
                   if r.get("logical_entity_uid", r.get("before")) == uid]
        matches = [r for r in registry["migration_and_ownership_candidates"] if source.items() <= r.items()]
        require(len(matches) == 1, "missing or ambiguous migration " + uid)
        entry = matches[0]
        if not (entry["review_status"] in CLOSED and valid_date(entry["review_date"])
                and all(concrete(entry[k]) for k in ("reviewer", "decision_note", "vehicle_scope"))):
            pending.append(uid.split(":")[-1])
    return pending


def review_items(history, machine):
    """Reconcile by ID and source facts, independent of manual ordering and decisions."""
    doc = read_register(history / LEDGER)
    require(doc["source_commit"] == COMMIT, "ledger commit drift")
    risks = rows(machine / "risks.jsonl")
    warnings = rows(machine / "extraction-warnings.jsonl")
    require(len(risks) == 28 and len(warnings) == 12, "machine review counts")
    items = {}
    for group, prefix, count in (("architecture_topics", "A", 10), ("machine_risks", "R", 28),
                                 ("dynamic_endpoints", "W", 12)):
        records = doc[group]
        expected = {f"{prefix}{n:02}" for n in range(1, count + 1)}
        require(isinstance(records, list) and len(records) == count and
                {r["ledger_id"] for r in records} == expected, "ledger ID mismatch " + group)
        for r in records:
            key = r["ledger_id"]
            require(all(filled(r[field]) for field in ("source_path", "summary", "owner_role", "review_status",
                                                       "implementation_evidence")) and
                    {"signoff_by", "signoff_date", "verification_record_ref"} <= r.keys()
                    and type(r["line"]) is int and r["line"] > 0, "missing ledger fields " + key)
            if r["signoff_date"] is not None:
                require(filled(r["signoff_date"]) and iso(r["signoff_date"]), "invalid signoff date " + key)
            if prefix == "A":
                require(r["category"] == "architecture" and r["severity"] == "blocking", "architecture drift " + key)
            else:
                source = (risks if prefix == "R" else warnings)[int(key[1:]) - 1]
                require(r["category"] == source["kind"] and r["source_path"] == source["path"],
                        "source drift " + key)
                if prefix == "R":
                    require(r["severity"] == source["severity"] == "high"
                            and r["summary"] == risk_line(source) + " · " + source["summary"]
                            and all(r.get(k) == source.get(k) for k in
                                    ("entries", "launch", "launch_files", "default", "remapped", "switch")),
                            "risk drift " + key)
                else:
                    if key in HIGH_ENDPOINTS:
                        require(r["severity"] in ("high", "blocking"), "endpoint downgrade " + key)
                    require(r["severity"] in ("warning", "high", "blocking")
                            and r["predicate"] == source["predicate"] and r["line"] == source["line"],
                            "warning drift " + key)
            items[key] = r
    require(len({r["summary"] for r in doc["architecture_topics"]}) == 10, "duplicate architecture topic")
    return items


def check_previous(pointer):
    require(pointer.get("current_snapshot") == BASE and pointer.get("current_status") == "active",
            "expected active V1 pointer")
    anchor = pointer["active_code_anchor"]
    candidate = pointer["candidate"]
    require(pointer["snapshot_path"] == HISTORY + "/Snapshots/code-v1"
            and pointer["candidate_snapshot"] == candidate["snapshot_id"] == TARGET
            and pointer["candidate_snapshot_path"] == candidate["snapshot_path"] == CANDIDATE_PATH
            and pointer["candidate_status"] == candidate["status"] == "candidate_pending_review"
            and anchor["commit"] == COMMIT and anchor["tree"] == TREE and anchor["worktree_clean_for_code"] is True,
            "unexpected previous pointer or source")


def promoted_pointer(current):
    promoted = {k: v for k, v in current.items() if k != "candidate" and not k.startswith("candidate_")}
    promoted.update(current_snapshot=TARGET, snapshot_path=CANDIDATE_PATH, recommendation_status="v3_active",
                    active_code_anchor=dict(current["active_code_anchor"], snapshot_status="active"),
                    previous_pointer=current)
    return promoted


def navigation(name, raw):
    """Apply only the reviewed Stage 3A wording. Unknown variants need a new preview."""
    text = raw.decode("utf-8")
    meta, _, body = frontmatter(text)
    require(meta["current_snapshot"] == BASE and meta["candidate_snapshot"] == TARGET
            and meta["candidate_status"] == "candidate_pending_review", "navigation drift " + name)
    header = text[:-len(body)]
    header = re.sub(r"(?m)^candidate_(snapshot|status|review): .*\n", "", header)
    header = header.replace(BASE, TARGET).replace("v1_active_v3_pending_review", "v3_active")
    header = header.replace("candidate_extracted_pending_review", "active")
    edits = [
        ("V3 候选审核", "V3 推荐演练"),
        (f"推荐图谱保持 `{BASE}`（active）。V2 已冻结为 `superseded_diverged`。V3 为 `candidate_pending_review`，未经批准不得升格。",
         f"隔离副本推荐 `{TARGET}`（active）。V2 已冻结为 `superseded_diverged`。仅演练，正式库仍使用 `{BASE}`，签审未变。"),
        ("V3 候选快照", "V3 快照"), ("（candidate）", "（active，仅演练）"),
    ]
    if name == NAV[0]:
        edits += [("查图谱以 V1 为准", "副本查图谱以 V3 为准"), ("V1 · 现行逻辑基线", "V1 · 原逻辑基线"),
                  ("仍为 `current_snapshot`", "保留为回退基线")]
    elif name == NAV[1]:
        edits.append(("当前推荐：", f"副本推荐：[[{CANDIDATE_PATH}/V3快照说明|{TARGET}]]\n- 原基线："))
    else:
        edits.append(("仍为 V1。", "在副本中指向 V3。"))
    for old, new in edits:
        require(body.count(old) == 1, "unexpected navigation wording " + name)
        body = body.replace(old, new)
    return (header + body).encode()


def bundle_plan(original):
    current = json.loads(original[POINTER])
    check_previous(current)
    promoted = promoted_pointer(current)
    promoted.update(rehearsal=True, review="generated")
    result = {name: navigation(name, original[name]) for name in NAV}
    index = original[INDEX]
    meta = json.loads(index)["meta"]
    key = b'"snapshot_status":"candidate"'
    require(meta["snapshot_id"] == TARGET and meta["snapshot_status"] == "candidate" and index.count(key) == 1,
            "expected Stage 2 candidate index")
    result[INDEX] = index.replace(key, b'"snapshot_status":"active"')
    result[POINTER] = (dump(promoted, True) + "\n").encode()
    return result


def bundle_root(source, target):
    require(target is not None, "bundle write requires --target-vault")
    root = target.resolve()
    require(temporary_copy(root) and not root.is_relative_to(source) and not source.is_relative_to(root)
            and not target.is_symlink(), "expected a separate temporary vault")
    return root


def read_bundle(root):
    return {name: checked_bytes(root / name) for name in BUNDLE}


def restore_bundle(root):
    manifest = root / MANIFEST
    saved = json.loads(checked_bytes(manifest))
    require(set(saved) == set(BUNDLE), "wrong rollback set")
    original = {name: saved[name]["text"].encode() for name in BUNDLE}
    actual = read_bundle(root)
    for name in BUNDLE:
        after = saved[name]["after_sha256"]
        require(sha(original[name]) == saved[name]["sha256"] and re.fullmatch("[0-9a-f]{64}", after)
                and (actual[name] == original[name] or sha(actual[name]) == after), "rollback drift " + name)
    for name in reversed(BUNDLE):
        if actual[name] != original[name]:
            atomic_replace(root / name, original[name], saved[name]["after_sha256"])
    require(read_bundle(root) == original, "rollback byte mismatch")
    manifest.unlink()
    return dict(mode="bundle-rollback", current_snapshot=BASE, restored=len(BUNDLE), byte_identical=True)


def switch_bundle(root, original, planned):
    require(read_bundle(root) == original, "target differs from source bundle")
    manifest = root / MANIFEST
    saved = {n: dict(text=original[n].decode(), sha256=sha(original[n]), after_sha256=sha(planned[n]),
                     tool_version=TOOL_VERSION)
             for n in BUNDLE}
    stream = manifest.open("xb")
    try:
        with stream:
            stream.write((dump(saved, True) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        manifest.unlink(missing_ok=True)
        raise
    try:
        for name in BUNDLE:  # Publish the pointer last.
            atomic_replace(root / name, planned[name], sha(original[name]))
        require(read_bundle(root) == planned, "switch byte mismatch")
    except Exception:
        restore_bundle(root)
        raise


def decide(vault, mode="dry-run", approved_by="", decision_id="", require_registry_reviewed=False,
           target_vault=None, as_of=None):
    root = vault.resolve()
    if mode == "bundle-rollback":
        return restore_bundle(bundle_root(root, target_vault))
    require(target_vault is None or mode in ("bundle-apply", "bundle-dry-run"), "unexpected --target-vault")
    history = root / HISTORY
    path = root / POINTER
    raw = checked_bytes(path)
    current = json.loads(raw)
    if mode == "rollback":
        require(current["current_snapshot"] == TARGET and current["snapshot_path"] == CANDIDATE_PATH
                and "previous_pointer" in current and not current.get("rehearsal"), "no promoted pointer to roll back")
        previous = current["previous_pointer"]
        check_previous(previous)
        require(temporary_copy(root), "pointer rollback requires a temporary copy")
        atomic_replace(path, (dump(previous, True) + "\n").encode(), sha(raw))
        return dict(mode=mode, current_snapshot=BASE, legacy_test_only=True)

    require(mode in ("dry-run", "promote", "bundle-dry-run", "bundle-apply"), "invalid mode")
    check_previous(current)
    machine = history / "Snapshots" / TARGET / "Machine"
    verify_candidate(machine)
    items = review_items(history, machine)
    missing = [flag for flag, value in (("--approved-by", approved_by), ("--decision-id", decision_id))
               if not concrete(value)]
    today = utc_day() if as_of is None else iso(as_of)
    pending = pending_items(items, root, today)
    migrations = pending_registry(history, machine)
    result = dict(mode=mode, current_snapshot=BASE, target=TARGET, as_of=today, missing=missing, pending=pending,
                  registry_pending=migrations, eligible=not (missing or pending or require_registry_reviewed and migrations))
    if mode == "dry-run":
        return result
    if mode.startswith("bundle-"):
        original = read_bundle(root)
        require(original[POINTER] == raw, "pointer changed during preflight")
        planned = bundle_plan(original)
        result.update(files=BUNDLE, rollback_manifest=MANIFEST, rehearsal=True)
        if mode == "bundle-apply":
            require(not require_registry_reviewed or not migrations, "registry pending " + dump(migrations))
            switch_bundle(bundle_root(root, target_vault), original, planned)
            result["copy_current_snapshot"] = TARGET
        elif target_vault is not None:
            require(read_bundle(bundle_root(root, target_vault)) == original, "target differs from source bundle")
        return result

    result["legacy_test_only"] = True
    require(temporary_copy(root), "legacy_test_only: pointer promotion requires a temporary copy")
    require(result["eligible"], "promotion denied " + dump(result))
    promoted = promoted_pointer(current)
    promoted.update(approved_by=approved_by.strip(), decision_id=decision_id.strip(), updated=utc_day())
    atomic_replace(path, (dump(promoted, True) + "\n").encode(), sha(raw))
    return dict(mode=mode, current_snapshot=TARGET, legacy_test_only=True, as_of=today)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Formal five-file release is disabled pending real closure of all blockers and a separate decision."))
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--mode", choices=("dry-run", "promote", "rollback", "bundle-dry-run",
                                           "bundle-apply", "bundle-rollback"), default="dry-run",
                        help="promote/rollback are legacy_test_only single-pointer tests on temporary copies")
    parser.add_argument("--as-of", type=iso, metavar="YYYY-MM-DD", help="risk expiry check date (default UTC today)")
    parser.add_argument("--target-vault", type=Path, help="separate temporary vault for bundle rehearsal")
    parser.add_argument("--require-registry-reviewed", action="store_true")
    parser.add_argument("--approved-by", default="")
    parser.add_argument("--decision-id", default="")
    args = parser.parse_args()
    try:
        print(dump(decide(**vars(args))))
    except (ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
