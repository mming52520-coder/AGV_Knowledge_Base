import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import BASE, DIFF, HISTORY, PROTECTED, TARGET, git, load, read_register, rows, sha
from promote_snapshot import LEDGER, decide, review_items
from sync_ros_dual_zone import END, PILOT, REGISTRY, START, TITLE, sync, update_zone, whitelist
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
        with patch.object(Path, "write_bytes") as write:
            self.run_sync("apply")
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
        for item in data["architecture_topics"] + data["machine_risks"]:
            item.update(review_status="closed", signoff_by="reviewer", signoff_date="2026-12-21")
        return data

    def test_preflight_and_promote_denied(self):
        preview = decide(self.root)
        self.assertFalse(preview["eligible"])
        self.assertEqual(preview["missing"], ["--approved-by", "--decision-id"])
        self.assertEqual(len(preview["pending"]), 38)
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
        decide(self.root, "promote", **self.approval)
        current = load(self.pointer)
        self.assertEqual(current["current_snapshot"], TARGET)
        self.assertEqual(current["decision_id"], "trial-01")
        self.assertEqual(current["previous_pointer"]["current_snapshot"], BASE)
        self.assertNotIn("candidate_snapshot", current)
        with self.assertRaises(ValueError):
            decide(self.root, "promote", **self.approval)
        self.ledger.unlink()
        decide(self.root, "rollback")
        self.assertEqual(self.initial, self.pointer.read_bytes())
        self.assertEqual(before, {p.name: sha(p.read_bytes()) for p in self.machine.iterdir()})
