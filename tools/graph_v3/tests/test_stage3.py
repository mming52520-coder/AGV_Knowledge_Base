import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import BASE, DIFF, HISTORY, INDEX, PROTECTED, TARGET, git, load, read_register, rows, sha
from promote_snapshot import BUNDLE, LEDGER, MANIFEST, NAV, decide, read_bundle, review_items, signed
from sync_ros_dual_zone import END, PILOT, REGISTRY, START, TITLE, plan, sync, update_zone, whitelist
from validate_kb import STAGE2, Vault, check_registry

ROOT = Path(__file__).resolve().parents[3]
H = ROOT / HISTORY
MACHINE = H / "Snapshots" / TARGET / "Machine"


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.history = self.root / HISTORY
        self.history.mkdir(parents=True)
        self.ledger = self.history / LEDGER
        self.registry = self.history / REGISTRY
        for path in (self.ledger, self.registry):
            shutil.copyfile(H / path.name, path)

    def save(self, path, data):
        text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
        path.write_text(text.replace("'2026-12-21'", '"2026-12-21"'), "utf-8")


class DualZone(Sandbox):
    def setUp(self):
        super().setUp()
        self.originals = {}
        for name in PILOT:
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            raw = git(ROOT, "show", STAGE2 + ":" + name)
            self.originals[path] = raw
            path.write_bytes(raw)

    def run_sync(self, mode="dry-run"):
        with redirect_stdout(io.StringIO()) as output:
            sync(self.root, MACHINE, self.registry, PILOT, mode)
        return output.getvalue()

    def test_dry_run_first_insertion_and_exact_idempotence(self):
        preview = self.run_sync()
        self.assertEqual(preview.count("--- a/03_ROS/"), 3)
        self.assertEqual(preview.count("文末"), 2)
        self.assertIn("最后一个 ## 关联 前", preview)
        self.assertEqual(self.originals, {p: p.read_bytes() for p in self.originals})
        self.run_sync("apply")
        for path, raw in self.originals.items():
            actual = path.read_bytes()
            self.assertEqual(actual.count(START.encode()), 1)
            self.assertEqual(actual.count(END.encode()), 1)
            prefix, zone = actual.split(TITLE.encode())
            zone, suffix = zone.split((END + "\n").encode())
            self.assertIn(TARGET.encode(), zone)
            self.assertIn(b"candidate_pending_review", zone)
            if path.name == "steering_remote.md":
                self.assertTrue(suffix.startswith("\n## 关联\n".encode()))
                self.assertEqual(prefix + suffix[1:], raw)
                self.assertIn(b"agv_steering_controller", zone)
                self.assertIn(b"/steering/homing", zone)
            else:
                self.assertEqual(prefix, raw + b"\n")
                self.assertEqual(suffix, b"")
                self.assertIn(b"strong_key", zone)
                self.assertIn(b"motion_arbiter" if "chassis" in path.name else b"/fused_odom", zone)
        self.assertEqual(self.run_sync().count("0 diff"), 3)
        with patch("common.os.replace") as write:
            self.run_sync("apply")
            write.assert_not_called()

    def test_concurrent_last_edit_blocks_whole_plan(self):
        last = self.root / PILOT[-1]
        def edited(*args):
            changes = plan(*args)
            last.write_bytes(b"concurrent edit\n")
            return changes
        with patch("sync_ros_dual_zone.plan", side_effect=edited), self.assertRaisesRegex(ValueError, "concurrent"):
            self.run_sync("apply")
        for path, raw in self.originals.items():
            self.assertEqual(path.read_bytes(), b"concurrent edit\n" if path == last else raw)

    def test_fsync_and_sibling_replace_or_cleanup(self):
        files = set(self.root.rglob("*"))
        for op in ("fsync", "replace"):
            with self.subTest(op=op), patch("common.os." + op, side_effect=OSError("disk")), self.assertRaises(OSError):
                self.run_sync("apply")
            self.assertEqual(files, set(self.root.rglob("*")))
            self.assertEqual(self.originals, {p: p.read_bytes() for p in self.originals})
        real_replace = os.replace
        with patch("common.os.fsync", wraps=os.fsync) as flush:
            def replace(tmp, path):
                self.assertEqual(tmp.parent, path.parent)
                self.assertEqual(flush.call_count, commit.call_count)
                self.assertIn(END.encode(), tmp.read_bytes())
                self.assertEqual(self.originals[path], path.read_bytes())
                real_replace(tmp, path)
            with patch("common.os.replace", side_effect=replace) as commit:
                self.run_sync("apply")
                self.assertEqual(commit.call_count, 3)
        self.assertEqual(files, set(self.root.rglob("*")))

    def test_recheck_after_fsync(self):
        first = self.root / PILOT[0]
        files = set(self.root.rglob("*"))
        with patch("common.os.fsync", side_effect=lambda fd: first.write_bytes(b"new edit\n")), \
                self.assertRaisesRegex(ValueError, "concurrent"):
            self.run_sync("apply")
        self.assertEqual(first.read_bytes(), b"new edit\n")
        self.assertEqual(files, set(self.root.rglob("*")))

    def test_failed_second_replace_restores_first_and_cleans_temps(self):
        paths = list(self.originals)
        files = set(self.root.rglob("*"))
        replace = os.replace
        calls = []

        def fail_second(tmp, path):
            calls.append(path)
            if path == paths[1]:
                self.assertNotEqual(paths[0].read_bytes(), self.originals[paths[0]])
                raise PermissionError("second page locked")
            replace(tmp, path)

        with patch("common.os.replace", side_effect=fail_second), redirect_stderr(io.StringIO()) as report:
            with self.assertRaisesRegex(PermissionError, "second page"):
                self.run_sync("apply")
        self.assertEqual(calls, [paths[0], paths[1], paths[0]])
        self.assertIn("restored " + PILOT[0], report.getvalue())
        self.assertEqual({p: p.read_bytes() for p in paths}, self.originals)
        self.assertEqual(set(self.root.rglob("*")), files)

    def test_rollback_keeps_external_edit_and_continues(self):
        first, second, last = self.originals
        files = set(self.root.rglob("*"))
        replace = os.replace

        def fail_last(tmp, path):
            if path == last:
                second.write_bytes(b"external edit\n")
                raise PermissionError("third page locked")
            replace(tmp, path)

        with patch("common.os.replace", side_effect=fail_last), redirect_stderr(io.StringIO()) as report:
            with self.assertRaisesRegex(PermissionError, "third page"):
                self.run_sync("apply")
        self.assertLess(report.getvalue().index("rollback failed " + PILOT[1]),
                        report.getvalue().index("restored " + PILOT[0]))
        self.assertEqual(first.read_bytes(), self.originals[first])
        self.assertEqual(second.read_bytes(), b"external edit\n")
        self.assertEqual(last.read_bytes(), self.originals[last])
        self.assertEqual(set(self.root.rglob("*")), files)

    def test_role_preview_and_unchanged_default_pilot(self):
        extra = ["03_ROS/Interfaces/" + name + ".md" for name in
                 ("battery-h56br-status", "chassis-state", "gps-fix-json")]
        default = plan(ROOT, MACHINE, self.registry, PILOT)
        self.assertTrue(all(before == after for _, before, after, *_ in default))
        grouped = plan(ROOT, MACHINE, self.registry, PILOT, extra, group_by_role=True)
        self.assertEqual([before == after for _, before, after, *_ in grouped[:3]], [False, True, False])
        for change, real, sim, sub in zip(grouped[3:], ("h56br_node", "chassis_bridge", "gps_nmea_to_fix_json"),
                                           ("sim_h56br", "ackermann_bridge", "sim_gps"),
                                           ("无静态记录", "`sim_h56br`", "无静态记录")):
            summary = change[4]
            self.assertIn(f"发布者（实车/通用） `{real}`。", summary)
            self.assertIn(f"发布者（仿真） `{sim}`。", summary)
            self.assertIn(f"订阅者（仿真） {sub}。", summary)
            real_subs, = [line for line in summary.splitlines() if "订阅者（实车/通用）" in line]
            self.assertNotIn("sim_h56br", real_subs)
        with self.assertRaisesRegex(ValueError, "dry-run"):
            sync(self.root, MACHINE, self.registry, PILOT, mode="apply", group_by_role=True)

    def test_preview_never_widens_pilot(self):
        extra = ["03_ROS/Interfaces/" + name + ".md" for name in
                 ("battery-h56br-status", "chassis-state", "gps-fix-json")]
        with patch("sync_ros_dual_zone.atomic_replace") as write:
            for mode, flag in (("dry-run", False), ("apply", True), ("apply", False)):
                with self.subTest(mode=mode, flag=flag), self.assertRaises(ValueError):
                    sync(ROOT, MACHINE, self.registry, PILOT, mode, extra, flag)
            with redirect_stdout(io.StringIO()) as output:
                sync(ROOT, MACHINE, self.registry, [], "dry-run", extra, True)
            self.assertEqual(output.getvalue().count("--- a/03_ROS/"), 3)
            self.assertIn("sim_gps", output.getvalue())
            with self.assertRaises(ValueError):
                sync(self.root, MACHINE, self.registry, [], "dry-run", ["../outside.md"])
            write.assert_not_called()

    def test_last_heading_and_only_marker_interior_replaced(self):
        before = '---\nid: "unchanged"\n---\n\n## 关联\n旧\n\n## 关联\n人工\n'
        first, _ = update_zone(before, "v1")
        self.assertTrue(first.startswith(before[:before.rindex("## 关联")]))
        self.assertTrue(first.endswith("\n\n## 关联\n人工\n"))
        second, _ = update_zone(first, "v2")
        self.assertEqual(second, first.replace("v1", "v2"))
        self.assertTrue(update_zone("无末尾换行", "x")[0].startswith("无末尾换行\n\n" + TITLE))

    def test_corrupt_duplicate_nested_or_frontmatter_markers(self):
        pair = START + "\nold\n" + END
        for bad in (START, END, END + "\n" + START, pair + "\n" + pair, START + "\n" + pair + "\n" + END,
                    START[:-1], START.replace("start", "strat"), "x " + pair, TITLE,
                    "---\n# " + START + "\n# " + END + "\n---\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                update_zone(bad, "new")

    def test_bad_last_file_aborts_entire_apply(self):
        last = self.root / PILOT[-1]
        last.write_bytes(self.originals[last] + START.encode())
        with self.assertRaisesRegex(ValueError, "markers"):
            self.run_sync("apply")
        for path, raw in self.originals.items():
            self.assertEqual(path.read_bytes(), raw + (START.encode() if path == last else b""))

    def test_whitelist_and_link_escape(self):
        listing = self.root / "pilot.txt"
        listing.write_text("\n".join(PILOT) + "\n", "utf-8")
        self.assertEqual(whitelist(str(listing)), list(PILOT))
        self.assertEqual(whitelist(",".join(PILOT)), list(PILOT))
        for bad in ("", "../outside.md", "03_ROS/../other.md", "03_ROS/_index.md", "03_ROS/new.md",
                    str(self.root / PILOT[0]), PILOT[0] + "," + PILOT[0], PILOT[1] + ",.obsidian/app.json"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                whitelist(bad)
        listing.write_text("03_ROS/Packages/bringup.md", "utf-8")
        with self.assertRaises(ValueError):
            whitelist(str(listing))
        file = self.root / PILOT[0]
        file.unlink()
        file.symlink_to(listing)
        with self.assertRaisesRegex(ValueError, "unsafe"):
            self.run_sync("apply")
        self.assertEqual(listing.read_text("utf-8"), "03_ROS/Packages/bringup.md")

    def test_seal_detects_manual_zone_and_nonpilot_drift(self):
        for name in PROTECTED:
            shutil.copytree(ROOT / name, self.root / name, dirs_exist_ok=True)
        for path, raw in self.originals.items():
            path.write_bytes(raw)
        shutil.copytree(MACHINE, self.root / MACHINE.relative_to(ROOT))
        self.run_sync("apply")
        vault = Vault(self.root, TARGET)
        pilot = self.root / PILOT[0]
        original = pilot.read_bytes()
        with patch("validate_kb.git", side_effect=lambda _, *args: git(ROOT, *args)):
            self.assertEqual(vault.V3()["locked_ros"], 64)
            for changed in (original.replace(b"verified", b"generated"), b"\n" + original,
                            original.replace(b"candidate_pending_review", b"active")):
                pilot.write_bytes(changed)
                with self.assertRaises(ValueError):
                    vault.V3()
            pilot.write_bytes(original)
            dangling = self.root / "03_ROS/dangling.md"
            dangling.symlink_to("missing.md")
            with self.assertRaisesRegex(ValueError, "protected assets"):
                vault.V3()
            dangling.unlink()
            other = self.root / "03_ROS/_index.md"
            other.write_bytes(other.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "protected assets"):
                vault.V3()


class Registers(Sandbox):
    def test_endpoint_levels_and_gate(self):
        ledger = Vault(ROOT, TARGET).V7()["ledger"]
        self.assertEqual((ledger["open"], ledger["pending_gate"]), (50, 42))
        self.assertEqual(ledger["pending_w"], ["W01", "W05", "W09", "W10"])
        data = read_register(self.ledger)
        for item in data["dynamic_endpoints"]:
            self.assertEqual(item["severity"], "high" if item["ledger_id"] in ledger["pending_w"] else "warning")
        data["dynamic_endpoints"][0]["severity"] = "warning"
        self.save(self.ledger, data)
        with self.assertRaisesRegex(ValueError, "downgrade W01"):
            review_items(self.history, MACHINE)

    def test_registry_reconciles_content_and_counts(self):
        args = (self.registry, load(MACHINE / DIFF), rows(H / "Snapshots/code-v1/entities.jsonl"),
                rows(MACHINE / "entities.jsonl"))
        self.assertEqual(check_registry(*args), dict(topics=5, packages=7, migrations=13, ownership=1,
                                                     unaligned=34, verified=22))
        for group, field in (("topic_uid_mappings", "v3_uid"), ("matched_packages_scope_review", "package"),
                             ("migration_and_ownership_candidates", "after"), ("unaligned_v1_code_entities", "v1_review")):
            data = read_register(H / REGISTRY)
            data[group][-1][field] = "changed"
            self.save(self.registry, data)
            with self.subTest(group=group), self.assertRaisesRegex(ValueError, "registry mismatch"):
                check_registry(*args)
        data["unaligned_v1_code_entities"].pop()
        self.save(self.registry, data)
        with self.assertRaisesRegex(ValueError, "registry count"):
            check_registry(*args)

    def test_ledger_reconciles_each_source(self):
        self.assertEqual(len(review_items(self.history, MACHINE)), 50)
        for group, field in (("architecture_topics", "ledger_id"), ("machine_risks", "summary"),
                             ("machine_risks", "severity"), ("dynamic_endpoints", "line")):
            data = read_register(H / LEDGER)
            data[group][0][field] = "changed"
            self.save(self.ledger, data)
            with self.subTest(group=group, field=field), self.assertRaises(ValueError):
                review_items(self.history, MACHINE)
        with self.ledger.open("a", encoding="utf-8") as f:
            f.write("machine_risks: []\n")
        with self.assertRaisesRegex(ValueError, "duplicate YAML key"):
            review_items(self.history, MACHINE)


class Promotion(Sandbox):
    def setUp(self):
        super().setUp()
        self.pointer = self.history / "current.json"
        self.initial = (H / "current.json").read_bytes()
        self.pointer.write_bytes(self.initial)
        self.machine = self.root / MACHINE.relative_to(ROOT)
        shutil.copytree(MACHINE, self.machine)
        self.approval = dict(approved_by="reviewer", decision_id="trial-01")

    def signed_copy(self):
        data = read_register(self.ledger)
        record = self.root / "06_Test_Record/trial.md"
        record.parent.mkdir(exist_ok=True)
        blockers = [r for group in ("architecture_topics", "machine_risks", "dynamic_endpoints")
                    for r in data[group] if r["severity"] in ("blocking", "high")]
        record.write_text("---\ntype: test\nstatus: passed\n---\nSynthetic test fixture\n" +
                          "".join(r["ledger_id"] + " passed\n" for r in blockers), "utf-8")
        for item in blockers:
            item.update(review_status="closed", signoff_by="reviewer", signoff_date="2026-12-21",
                        verification_record_ref=record.relative_to(self.root).as_posix())
        return data

    def test_verified_requires_real_vault_evidence(self):
        data = self.signed_copy()
        item = data["architecture_topics"][0]
        item["review_status"] = "verified"
        ref = item["verification_record_ref"]
        self.save(self.ledger, data)
        self.assertTrue(decide(self.root, **self.approval)["eligible"])
        (self.root / "link.md").symlink_to(ROOT / "README.md")
        (self.root / "TBD.md").write_text("test", "utf-8")
        (self.root / "plan.md").write_text("---\nstatus: planned\n---\n", "utf-8")
        for bad in (None, "", " ", "TBD.md", "missing.md", "../trial.md", "link.md", "plan.md",
                    "06_Test_Record", str(self.root / ref)):
            self.assertFalse(signed(dict(item, verification_record_ref=bad), self.root), bad)
        item["verification_record_ref"] = ""
        self.save(self.ledger, data)
        with self.assertRaisesRegex(ValueError, "A01"):
            decide(self.root, "promote", **self.approval)
        self.assertEqual(self.pointer.read_bytes(), self.initial)

    def test_evidence_requires_final_record_and_body_anchor(self):
        item = self.signed_copy()["machine_risks"][0]
        record = self.root / item["verification_record_ref"]
        header = "---\ntype: test\nstatus: passed\n---\n"
        for text in ("", "R01 passed", header, header + "  \n", header + "unrelated note",
                     header + "A01, W01 verified", header + "XR01 R010 R01_extra", header + "# R01、A01",
                     header + "<!-- R01 -->", "---\ntype: test\nstatus: passed\nid: R01\n---\nother",
                     "---\nstatus: passed\n---\nR01 passed", "---\ntype: test\n---\nR01 passed",
                     "---\ntype: test\nstatus: draft\nstatus: passed\n---\nR01 passed",
                     "---\ntype: [\n---\nR01 passed", "---\ntype: note\nstatus: passed\n---\nR01 passed"):
            with self.subTest(text=text):
                record.write_text(text, "utf-8")
                self.assertFalse(signed(item, self.root))
        for state in ("draft", "planned", "open", "in_progress", "failed", "", "null"):
            record.write_text(header.replace("passed", state) + "R01 checked", "utf-8")
            self.assertFalse(signed(dict(item, review_status="accepted"), self.root), state)
        for raw in (b"", b"R01"):
            (self.root / "attachment.pdf").write_bytes(raw)
            self.assertFalse(signed(dict(item, verification_record_ref="attachment.pdf"), self.root))

    def test_shared_final_report_only_covers_named_items(self):
        item = self.signed_copy()["machine_risks"][0]
        record = self.root / item["verification_record_ref"]
        for kind, state in (("test", "passed"), ("issue", "closed"), ("decision", "verified"),
                            ("review_record", "completed")):
            record.write_text(f"---\ntype: {kind}\nstatus: {state}\n---\n核对R01通过，A01、W01 通过。\n", "utf-8")
            for status in ("verified", "closed", "resolved", "approved", "signed_off", "accepted"):
                for key in ("A01", "R01", "W01", "R02"):
                    with self.subTest(kind=kind, status=status, key=key):
                        self.assertEqual(signed(dict(item, review_status=status, ledger_id=key), self.root),
                                         key != "R02")

    def test_risk_as_of_cli_utc_and_inclusive_bounds(self):
        data = self.signed_copy()
        item = data["machine_risks"][0]
        item.update(review_status="accepted_risk", verification_record_ref=None,
                    risk_acceptance_reason="synthetic exception", scope_limit="fixture", expiry_date="2026-12-22")
        self.save(self.ledger, data)
        self.assertTrue(signed(item, self.root, "2026-12-22"))
        self.assertFalse(signed(item, self.root, "2026-12-23"))
        self.assertFalse(signed(item, self.root, "2026-02-30"))
        self.assertFalse(signed(dict(item, signoff_date="2026-12-23"), self.root, "2026-12-20"))
        for key in ("signoff_by", "signoff_date", "scope_limit", "risk_acceptance_reason"):
            self.assertFalse(signed(dict(item, **{key: "TBD"}), self.root, "2026-12-22"))
        with patch("promote_snapshot.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 23, tzinfo=timezone.utc)
            self.assertFalse(signed(item, self.root))
            clock.now.assert_called_once_with(timezone.utc)
        args = [sys.executable, str(ROOT / "tools/graph_v3/promote_snapshot.py"), "--vault", str(self.root),
                "--mode", "dry-run", "--as-of"]
        for day, pending in (("2026-12-22", []), ("2026-12-23", ["R01"])):
            result = json.loads(subprocess.check_output([*args, day]))
            self.assertEqual((result["as_of"], result["pending"]), (day, pending))
        invalid = subprocess.run([*args, "20261222"], capture_output=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn(b"--as-of", invalid.stderr)

    def test_risk_acceptance_requires_scoped_current_exception(self):
        data = self.signed_copy()
        item = data["machine_risks"][0]
        item.update(review_status="accepted_risk", verification_record_ref=None,
                    risk_acceptance_reason="synthetic exception", scope_limit="fixture", expiry_date="9999-12-31")
        self.save(self.ledger, data)
        self.assertTrue(decide(self.root, **self.approval)["eligible"])
        for key in ("risk_acceptance_reason", "scope_limit", "expiry_date", "signoff_date", "signoff_by"):
            with self.subTest(key=key):
                self.assertFalse(signed(dict(item, **{key: None}), self.root))
        for expiry in ("2026-02-30", "2000-01-01", "later"):
            self.assertFalse(signed(dict(item, expiry_date=expiry), self.root))
        del item["risk_acceptance_reason"]
        self.save(self.ledger, data)
        with self.assertRaisesRegex(ValueError, "R01"):
            decide(self.root, "promote", **self.approval)

    def test_optional_registry_gate(self):
        self.save(self.ledger, self.signed_copy())
        preview = decide(self.root, **self.approval)
        self.assertEqual(preview["registry_pending"], ["steering_remote", "trajectory_recorder", "odometer"])
        self.assertTrue(preview["eligible"])
        with self.assertRaisesRegex(ValueError, "steering_remote"):
            decide(self.root, "promote", require_registry_reviewed=True, **self.approval)
        registry = read_register(self.registry)
        for entry in registry["migration_and_ownership_candidates"]:
            if entry.get("kind") in ("replacement", "decomposition") or entry.get("reason") == "ownership_change":
                entry.update(review_status="verified", reviewer="test", review_date="2026-12-21",
                             decision_note="fixture only", vehicle_scope="test")
        self.save(self.registry, registry)
        self.assertTrue(decide(self.root, require_registry_reviewed=True, **self.approval)["eligible"])

    def test_preflight_and_promote_denied(self):
        preview = decide(self.root)
        self.assertFalse(preview["eligible"])
        self.assertEqual(preview["missing"], ["--approved-by", "--decision-id"])
        expected = [f"A{i:02}" for i in range(1, 11)] + [f"R{i:02}" for i in range(1, 29)]
        self.assertEqual(preview["pending"], expected + ["W01", "W05", "W09", "W10"])
        with self.assertRaisesRegex(ValueError, "A01.*A10.*R01.*R28"):
            decide(self.root, "promote", **self.approval)
        with self.assertRaisesRegex(ValueError, "no promoted"):
            decide(self.root, "rollback")
        self.assertEqual(self.initial, self.pointer.read_bytes())

    def test_missing_approval_pending_or_unsigned(self):
        data = self.signed_copy()
        self.save(self.ledger, data)
        for flag in self.approval:
            with self.assertRaisesRegex(ValueError, flag.replace("_", "-")):
                decide(self.root, "promote", **{**self.approval, flag: " "})
        for field, value in (("signoff_by", None), ("signoff_date", None), ("review_status", "open_pending_review"),
                             ("review_status", "in_progress")):
            data = self.signed_copy()
            data["machine_risks"][0][field] = value
            self.save(self.ledger, data)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "R01"):
                decide(self.root, "promote", **self.approval)
        data["machine_risks"].pop(0)
        self.save(self.ledger, data)
        with self.assertRaisesRegex(ValueError, "ledger ID mismatch"):
            decide(self.root, "promote", **self.approval)
        self.assertEqual(self.initial, self.pointer.read_bytes())

    def test_approved_then_rollback_restores_every_pointer_field(self):
        self.save(self.ledger, self.signed_copy())
        before = {p.name: sha(p.read_bytes()) for p in self.machine.iterdir()}
        self.assertTrue(decide(self.root, **self.approval)["eligible"])
        self.assertEqual(self.initial, self.pointer.read_bytes())
        with patch("promote_snapshot.temporary_copy", return_value=False), self.assertRaisesRegex(
                ValueError, "legacy_test_only"):
            decide(self.root, "promote", **self.approval)
        self.assertEqual(self.initial, self.pointer.read_bytes())
        self.assertTrue(decide(self.root, "promote", **self.approval)["legacy_test_only"])
        current = load(self.pointer)
        self.assertEqual(current["current_snapshot"], TARGET)
        self.assertEqual(current["decision_id"], "trial-01")
        self.assertEqual(current["previous_pointer"]["current_snapshot"], BASE)
        self.assertNotIn("candidate_snapshot", current)
        with self.assertRaises(ValueError):
            decide(self.root, "promote", **self.approval)
        self.ledger.unlink()
        self.assertTrue(decide(self.root, "rollback")["legacy_test_only"])
        self.assertEqual(self.initial, self.pointer.read_bytes())
        self.assertEqual(before, {p.name: sha(p.read_bytes()) for p in self.machine.iterdir()})


class Bundle(Sandbox):
    def setUp(self):
        super().setUp()
        for name in BUNDLE:
            shutil.copyfile(ROOT / name, self.root / name)
        self.before = read_bundle(self.root)
        self.manifest = self.root / MANIFEST

    def test_bundle_isolation(self):
        preview = decide(ROOT, "bundle-dry-run", target_vault=self.root)
        self.assertFalse(preview["eligible"])
        self.assertEqual(set(preview["files"]), set(BUNDLE))
        for target in (None, ROOT, ROOT / "03_ROS"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                decide(ROOT, "bundle-apply", target_vault=target)
        self.assertFalse(self.manifest.exists())
        self.assertEqual(self.before, read_bundle(self.root))

    def test_manifest_survives_planner_change_and_partial_rollback(self):
        decide(ROOT, "bundle-apply", target_vault=self.root)
        saved, after = load(self.manifest), read_bundle(self.root)
        for name in BUNDLE:
            self.assertTrue(saved[name]["tool_version"])
            self.assertEqual(saved[name]["text"].encode(), self.before[name])
            self.assertEqual(saved[name]["sha256"], sha(self.before[name]))
            self.assertEqual(saved[name]["after_sha256"], sha(after[name]))
        (self.root / INDEX).write_bytes(self.before[INDEX])
        with patch("promote_snapshot.bundle_plan", side_effect=AssertionError("wording changed")) as planner:
            decide(ROOT, "bundle-rollback", target_vault=self.root)
            planner.assert_not_called()
        self.assertEqual(read_bundle(self.root), self.before)
        self.assertFalse(self.manifest.exists())

    def test_corrupt_manifest_rejected_before_any_write(self):
        decide(ROOT, "bundle-apply", target_vault=self.root)
        after = read_bundle(self.root)
        for field in ("text", "sha256", "after_sha256"):
            saved = load(self.manifest)
            backup = self.manifest.read_bytes()
            saved[NAV[0]][field] = "0" * 64
            self.manifest.write_text(json.dumps(saved), "utf-8")
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "rollback drift"):
                decide(ROOT, "bundle-rollback", target_vault=self.root)
            self.assertEqual(read_bundle(self.root), after)
            self.manifest.write_bytes(backup)

    def test_bundle_v6_and_byte_exact_rollback(self):
        decide(ROOT, "bundle-apply", target_vault=self.root)
        self.assertEqual(set(load(self.manifest)), set(BUNDLE))
        after = read_bundle(self.root)
        self.assertTrue(all(after[n] != self.before[n] for n in BUNDLE))
        self.assertEqual(after[INDEX], self.before[INDEX].replace(b'"snapshot_status":"candidate"',
                                                               b'"snapshot_status":"active"'))
        self.assertEqual(Vault(self.root, TARGET, TARGET).V6()["current"], TARGET)
        with self.assertRaises(ValueError):
            Vault(self.root, TARGET).V6()
        for name in [INDEX, *NAV]:
            (self.root / name).write_bytes(self.before[name])
            with self.subTest(name=name), self.assertRaises(ValueError):
                Vault(self.root, TARGET, TARGET).V6()
            (self.root / name).write_bytes(after[name])
        decide(ROOT, "bundle-rollback", target_vault=self.root)
        self.assertFalse(self.manifest.exists())
        self.assertEqual(self.before, read_bundle(self.root))
        self.assertEqual(Vault(self.root, TARGET).V6()["current"], BASE)

    def test_failed_manifest_does_not_pollute_copy_or_replace_existing_backup(self):
        with patch("common.os.fsync", side_effect=OSError("disk")), self.assertRaises(OSError):
            decide(ROOT, "bundle-apply", target_vault=self.root)
        self.assertFalse(self.manifest.exists())
        self.manifest.write_bytes(b"earlier backup\n")
        with self.assertRaises(FileExistsError):
            decide(ROOT, "bundle-apply", target_vault=self.root)
        self.assertEqual(self.manifest.read_bytes(), b"earlier backup\n")
        self.assertEqual(self.before, read_bundle(self.root))

    def test_switch_failure_restores_partial_set(self):
        replace = os.replace
        def fail_index(tmp, path):
            if path == self.root / INDEX:
                raise OSError("index unavailable")
            replace(tmp, path)
        with patch("common.os.replace", side_effect=fail_index), self.assertRaisesRegex(OSError, "index"):
            decide(ROOT, "bundle-apply", target_vault=self.root)
        self.assertEqual(self.before, read_bundle(self.root))
        self.assertFalse(self.manifest.exists())

    def test_rollback_rejects_external_change_before_restoring(self):
        decide(ROOT, "bundle-apply", target_vault=self.root)
        (self.root / NAV[0]).write_bytes(b"external change\n")
        edited = read_bundle(self.root)
        with self.assertRaisesRegex(ValueError, "rollback drift"):
            decide(ROOT, "bundle-rollback", target_vault=self.root)
        self.assertEqual(edited, read_bundle(self.root))
        self.assertTrue(self.manifest.is_file())
