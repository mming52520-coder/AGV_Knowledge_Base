"""Review a V1 → V3 pointer decision. Only explicit promote/rollback can replace current.json."""
import argparse
import sys
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import yaml

from common import (BASE, COMMIT, HISTORY, TARGET, TREE, dump, iso, load, read_register,
                    require, rows, verify_candidate)
from diff_snapshots import risk_line

LEDGER = "v3_review_ledger.yaml"
CANDIDATE_PATH = f"{HISTORY}/Snapshots/{TARGET}"
CLOSED = {"closed", "approved", "accepted", "resolved", "signed_off", "verified"}


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def signed(entry):
    return (entry["review_status"] in CLOSED and filled(entry["signoff_by"])
            and filled(entry["signoff_date"]) and iso(entry["signoff_date"]) == entry["signoff_date"])


def pending_items(items):
    return [key for key, r in sorted(items.items()) if r["severity"] in ("high", "blocking") and not signed(r)]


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


def replace_pointer(path, value):
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(tmp.name)
    try:
        with tmp:
            tmp.write((dump(value, True) + "\n").encode("utf-8"))
        staged.chmod(path.stat().st_mode)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def decide(vault, mode="dry-run", approved_by="", decision_id=""):
    history = vault.resolve() / HISTORY
    path = history / "current.json"
    require(path.resolve() == path and path.is_file(), "invalid pointer path")
    current = load(path)
    if mode == "rollback":
        require(current["current_snapshot"] == TARGET and current["snapshot_path"] == CANDIDATE_PATH
                and "previous_pointer" in current, "no promoted pointer to roll back")
        previous = current["previous_pointer"]
        check_previous(previous)
        replace_pointer(path, previous)
        return dict(mode=mode, current_snapshot=BASE)

    require(mode in ("dry-run", "promote"), "invalid mode")
    check_previous(current)
    machine = history / "Snapshots" / TARGET / "Machine"
    verify_candidate(machine)
    items = review_items(history, machine)
    missing = [flag for flag, value in (("--approved-by", approved_by), ("--decision-id", decision_id))
               if not filled(value)]
    pending = pending_items(items)
    result = dict(mode=mode, current_snapshot=BASE, target=TARGET, missing=missing, pending=pending,
                  eligible=not (missing or pending))
    if mode == "dry-run":
        return result
    require(result["eligible"], "promotion denied " + dump(result))
    promoted = {k: v for k, v in current.items() if k != "candidate" and not k.startswith("candidate_")}
    promoted.update(current_snapshot=TARGET, snapshot_path=CANDIDATE_PATH, recommendation_status="v3_active",
                    active_code_anchor=dict(current["active_code_anchor"], snapshot_status="active"),
                    previous_pointer=current, approved_by=approved_by.strip(), decision_id=decision_id.strip(),
                    updated=date.today().isoformat())
    replace_pointer(path, promoted)
    return dict(mode=mode, current_snapshot=TARGET)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--mode", choices=("dry-run", "promote", "rollback"), default="dry-run")
    parser.add_argument("--approved-by", default="")
    parser.add_argument("--decision-id", default="")
    args = parser.parse_args()
    try:
        print(dump(decide(**vars(args))))
    except (ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
