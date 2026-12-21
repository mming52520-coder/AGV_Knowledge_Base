import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build_agent_index import index
from common import DIFF, INDEX, TARGET, check_writable, dump, fingerprint, load, sha, verify_machine
from diff_snapshots import compare, generate
from extract_snapshot import extract, graph
from ros_source import cpp_calls, fields, launch, python_calls, read_tree
from validate_kb import Vault, check_date, frontmatter, scan

DAY = "2026-12-21"
VAULT = Path(__file__).resolve().parents[3]


def fixture():
    texts = {
        "src/a/package.xml": "<package><name>a</name><build_depend>b</build_depend></package>",
        "src/b/package.xml": "<package><name>b</name><exec_depend>a</exec_depend></package>",
        "src/a/CMakeLists.txt": "add_executable(reader src/foo.cpp)",
        "src/a/src/foo.cpp": 'ros::init(argc, argv, "reader");\nnh.advertiseService("/reset", cb);',
        "src/a/src/other.py": 'import rospy\nrospy.init_node("other")\nrospy.Service("/reset", Reset, cb)',
        "src/a/msg/DriveCommand.msg": "float32 speed\nbool manual_control",
        "src/b/srv/Reset.srv": "bool reset\n---\nbool ok",
        "src/a/mode.launch": """<launch><arg name="use_reader" default="true"/>
          <node pkg="a" type="reader" if="$(arg use_reader)"/>
          <node pkg="a" type="other.py" unless="$(arg use_reader)"/>
          <include file="$(find b)/mode.launch"/></launch>""",
        "src/a/sample.yaml": "mqtt:\n  password" + ": synthetic\n",
    }
    files = {path: dict(path=path, sha256=sha(text.encode()), third_party=False, included=True, group="source")
             for path, text in texts.items()}
    return "1" * 40, "2" * 40, files, texts


class Sources(unittest.TestCase):
    def test_git_objects_only(self):
        paths = ["src/a/package.xml", "src/a/test/b.cpp", "build/a.cpp", "src/behaviortree_cpp_v3/z.cpp",
                 "tracks/record.bag", "src/a/symlink.py"]
        tree = b"".join((("120000" if "symlink" in p else "100644") + f" blob {i}\t{p}\0").encode()
                        for i, p in enumerate(paths))
        with patch("ros_source.git", side_effect=[b"commit", b"tree", tree, b"<package/>"]) as git:
            _, _, files, texts = read_tree(Path("missing-worktree"), "tag", "src/behaviortree_cpp_v3")
        self.assertEqual(list(texts), paths[:1])
        self.assertEqual(len(files), len(paths))
        self.assertTrue(files[paths[1]]["test"])
        self.assertTrue(files[paths[3]]["third_party"])
        self.assertEqual(git.call_args.args[1:], ("cat-file", "blob", "0"))

    def test_parameter_reused_in_order(self):
        calls = list(cpp_calls('''nh.param<std::string>("a", topic, "/state");
          nh.advertise<a::State>(topic, 2);
          nh.param<std::string>("b", topic, "/range");
          nh.advertise<b::Range>(topic, 2); // nh.subscribe("/fake", 1, cb);
          nh.serviceClient<a::Run>("/run");'''))
        self.assertEqual([c[1] for c in calls], ["/state", "/range", "/run"])
        self.assertEqual(calls[-1][0], "calls_services")

    def test_python_names(self):
        calls = list(python_calls('''from a.msg import State
topic = rospy.get_param("~name", "/state")
rospy.Subscriber(topic, State, handler)
rospy.ServiceProxy("/query", Query)
'''))
        self.assertEqual(calls[0][:3], ("subscribes", "/state", "a/State"))
        self.assertEqual(calls[1][:2], ("calls_services", "/query"))

    def test_conditions_risks_and_secrets(self):
        _, _, files, texts = fixture()
        e, r, risks, w = graph(files, texts, DAY)
        self.assertEqual({a["kind"] for a in risks}, {"service_collision", "missing_runtime_dependency",
                                                      "sensitive_config"})
        self.assertNotIn("synthetic", dump([e, r, risks, w]))
        self.assertEqual(next(a["isolation"] for a in risks if "service" in a), "mutually_exclusive")
        texts["src/a/mode.launch"] = texts["src/a/mode.launch"].replace("unless=", "if=")
        self.assertEqual(next(a["isolation"] for a in graph(files, texts, DAY)[2] if "service" in a), "unproven")
        refs, *_ = launch('<launch><!-- <node pkg="bogus"/> --><node pkg="a"/></launch>')
        self.assertEqual(refs, {"a"})

    def test_idl_change_and_separator(self):
        a = fields("bool manual_control # comment")
        self.assertEqual(a, fields("\n  bool   manual_control"))
        self.assertNotEqual(fingerprint(a), fingerprint(fields("int8 manual_control")))
        self.assertNotEqual(fields("bool ok\n---"), fields("---\nbool ok"))

    def test_snapshot_safety(self):
        with tempfile.TemporaryDirectory() as temp, patch("extract_snapshot.read_tree", return_value=fixture()):
            root = Path(temp)
            args = (root / "ros", "tag", "trial", root / "out", DAY)
            first = extract(*args)
            self.assertEqual(first, extract(*args))
            dest = root / "out/Machine"
            self.assertEqual(verify_machine(dest), first)
            (dest / "entities.jsonl").write_text("changed\n", "utf-8")
            with self.assertRaises(ValueError):
                extract(*args)
            with self.assertRaises(ValueError):
                verify_machine(dest)
            self.assertEqual(extract(*args, force=True), first)
            with self.assertRaises(ValueError):
                extract(root / "ros", "tag", "trial", root / "ros/out", DAY)
            with self.assertRaises(ValueError):
                extract(root / "ros", "tag", TARGET, root / "other", DAY)
            with self.assertRaises(ValueError):
                check_writable(root / "03_ROS" / "new.md")

    def test_cli_outputs(self):
        with tempfile.TemporaryDirectory() as temp, patch("extract_snapshot.read_tree", return_value=fixture()):
            root = Path(temp)
            args = (root / "ros", "tag", "trial", root / "out", DAY)
            extract(*args)
            machine = root / "out/Machine"
            base = VAULT / "00_System/Graph_History/Snapshots/code-v1"
            generate(base, machine, root / "changes", DAY)
            self.assertEqual(len(list((root / "changes").glob("*.md"))), 5)
            self.assertIn(DIFF, verify_machine(machine)["files"])
            index(machine, root / "index.json")
            self.assertEqual(load(root / "index.json")["meta"]["snapshot_status"], "candidate")
            extract(*args)
            self.assertIn(DIFF, verify_machine(machine)["files"])


class Diff(unittest.TestCase):
    def setUp(self):
        self.row = dict(entity_uid="old", type="ros_interface", path="x", comparison_scope="code",
                        semantic=dict(ros_name="a/DriveCommand", interface_kind="msg", fields=["float32 speed"]),
                        evidence_fingerprint="old")

    def test_evidence_only(self):
        newer = dict(self.row, evidence_fingerprint="moved")
        item = compare([self.row], [newer], [], [])["matched"][0]
        self.assertFalse(item["semantic_changed"] or item["relations_changed"])
        self.assertTrue(item["evidence_changed"])

    def test_strong_identity_and_manual_control(self):
        newer = dict(self.row, logical_entity_uid="new")
        del newer["entity_uid"]
        newer["semantic"] = dict(self.row["semantic"], fields=["float32 speed", "bool manual_control"])
        item = compare([self.row], [newer], [], [])["matched"][0]
        self.assertEqual(item["match_method"], "strong_key")
        self.assertEqual(item["changed_fields"], ["fields"])
        newer["semantic"]["ros_name"] += "2"
        result = compare([self.row], [newer], [], [])
        self.assertEqual(result["removed"], ["old"])
        self.assertEqual(result["added"], ["new"])

    def test_identity_conflict(self):
        result = compare([dict(self.row, logical_entity_uid="x")], [self.row], [], [])
        self.assertEqual(result["manual_review"][0]["reason"], "identity_conflict")
        self.assertEqual(result["counts"]["matched"], 0)
        self.assertEqual(result["counts"]["removed"], result["counts"]["added"])

    def test_relation_not_semantic(self):
        edge = dict(from_entity_uid="old", to_entity_uid="old", predicate="parent")
        diff = compare([self.row], [self.row], [edge], [])
        self.assertEqual(diff, json.loads(dump(diff)))
        item = diff["matched"][0]
        self.assertTrue(item["relations_changed"])
        self.assertFalse(item["semantic_changed"])


class Validation(unittest.TestCase):
    def test_unreadable_and_invalid_template(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Templates").mkdir()
            (root / "bad.md").write_bytes(b"\xff")
            (root / "Templates/broken.md").write_bytes(b"---\nitems: [\n---\n")
            with self.assertRaisesRegex(ValueError, "bad.md|broken.md") as failure:
                Vault(root, TARGET).V1()
            self.assertIn("bad.md", str(failure.exception))
            self.assertIn("broken.md", str(failure.exception))

    def test_pointer_and_semantic_regressions(self):
        vault = Vault(VAULT, TARGET)
        pointer = load(vault.current)
        pointer["frozen_candidates"][0]["status"] = "candidate_pending_review"
        with patch("validate_kb.load", return_value=pointer):
            with self.assertRaisesRegex(ValueError, "V2 drift"):
                vault.V6()
        data = load(VAULT / INDEX)
        data["nodes"]["execution_supervisor"]["tags"].remove("/execution/unpark=compat_noop:parking_lock_removed")
        with patch("validate_kb.load", return_value=data):
            with self.assertRaisesRegex(ValueError, "unpark"):
                vault.V8()

    def test_missing_dependency_regression(self):
        vault = Vault(VAULT, TARGET)
        risks = [json.loads(s) for s in (vault.machine / "risks.jsonl").read_text("utf-8").splitlines()]
        risks.remove(next(r for r in risks if r["kind"] == "missing_runtime_dependency"))
        with patch("validate_kb.rows", return_value=risks):
            with self.assertRaisesRegex(ValueError, "runtime gaps"):
                vault.V8()

    def test_yaml_date(self):
        data, *_ = frontmatter('---\nupdated: "2026-12-21"\n---\n')
        check_date(data["updated"])
        with self.assertRaises(ValueError):
            check_date(frontmatter("---\nupdated: 2026-12-21\n---\n")[0]["updated"])

    def test_sensitive_patterns(self):
        self.assertFalse(scan("password: [REDACTED]"))
        for test in ("password" + "=synthetic", "Z" + ":/sample", ".".join(["192", "0", "2", "1"]),
                     "example" + ".org", "-----BEGIN " + "PRIVATE KEY-----"):
            self.assertTrue(scan(test))

    def test_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in ("a/n.md", "b/n.md", "a/f.canvas", "a/v.md"):
                file = root / path
                file.parent.mkdir(exist_ok=True)
                file.write_text('{"nodes":[],"edges":[]}' if path.endswith(".canvas") else "", "utf-8")
            (root / "a/v.md").write_text("[[n]] [[f]] [ref](../b/n.md)", "utf-8")
            self.assertEqual(Vault(root, TARGET).V2()["relative"], 1)
            (root / "v.md").write_text('---\ntarget: "[[n]]"\n---\n[[missing]]', "utf-8")
            with self.assertRaisesRegex(ValueError, "ambiguous.*broken"):
                Vault(root, TARGET).V2()

    def test_canvas_endpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.canvas"
            path.write_text(json.dumps(dict(nodes=[], edges=[dict(id="x", fromNode="a", toNode="b")])), "utf-8")
            with self.assertRaisesRegex(ValueError, "canvas_edge"):
                Vault(path.parent, TARGET).V2()
