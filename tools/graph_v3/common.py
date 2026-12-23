"""Shared serialization and integrity rules for the graph CLIs."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import date
from pathlib import Path

import yaml

HISTORY = "00_System/Graph_History"
BASE = "code-v1-e8a1b3d"
FROZEN = "code-v2-aef23b8c-wt-03fcd3118087"
TARGET = "code-v3-b86c5818"
COMMIT = "b86c581815f850c3acc51bd339d61b6c41476543"
TREE = "b248b9c6c2652e33a08076ebe10e30cee4c1be95"
INDEX = "00_System/active_code_graph_index.json"
PREDICATES = ("publishes", "subscribes", "provides_services", "calls_services")
DIFF = "v1-to-v3-diff.json"
PROTECTED = (".obsidian", "03_ROS", "11_Engineering_Materials", HISTORY + "/Tools",
             HISTORY + "/Snapshots/code-v1", HISTORY + "/Snapshots/" + FROZEN,
             HISTORY + "/Changes/" + BASE + "__" + FROZEN)


def git(repo, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "--no-replace-objects",
                                    "-C", str(repo), *args])


def iso(value):
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("expected YYYY-MM-DD")
    return value


def cli(function, arguments, force=False):
    parser = argparse.ArgumentParser(description=function.__doc__)
    for key in arguments.split():
        kind = {"created": iso, "updated": iso, "snapshot-id": str, "ref": str}.get(key, Path)
        parser.add_argument("--" + key, type=kind, required=True)
    if force:
        parser.add_argument("--force", action="store_true", help="rebuild staging output only")
        parser.add_argument("--exclude-third-party-prefix", default="src/behaviortree_cpp_v3")
    try:
        print(dump(function(**vars(parser.parse_args()))))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


def dump(obj, pretty=False):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2 if pretty else None,
                      separators=None if pretty else (",", ":"), allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def temporary_copy(root):
    temp = Path(tempfile.gettempdir()).resolve()
    return (root != temp and root.is_relative_to(temp)
            and root != Path(__file__).resolve().parents[2] and not (root / ".git").is_file())


def checked_bytes(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            "unsafe or missing file " + str(path))
    return path.read_bytes()


def check_digest(path, expected):
    require(sha(checked_bytes(path)) == expected, "concurrent change " + str(path))


def atomic_replace(path, data, expected):
    """Recheck the destination after flushing the sibling temporary file."""
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        staged.chmod(path.stat().st_mode)
        check_digest(path, expected)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def fingerprint(obj):
    return sha(dump(obj).encode())


def jsonl(rows):
    return "".join(dump(row) + "\n" for row in rows)


def load(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def note(meta, body):
    return "---\n" + "".join(f"{k}: {dump(v)}\n" for k, v in meta.items()) + "---\n\n" + body.strip() + "\n"


def check_writable(path):
    parts = "/" + path.resolve().as_posix() + "/"
    if path.is_symlink() or any("/" + p + "/" in parts for p in PROTECTED):
        raise ValueError(f"protected output {path}")


def write(path, text):
    check_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def verify_baseline(root):
    manifest = load(root / "manifest.json")
    for name in ("entities", "relations", "source-sets"):
        path = root / (name + ".jsonl")
        if sha(path.read_bytes()) != manifest[name.replace("-", "_") + "_sha256"]:
            raise ValueError(f"V1 hash mismatch {path.name}")
    if manifest["snapshot_id"] != BASE or not manifest["immutable"]:
        raise ValueError("invalid baseline")
    return manifest


def verify_machine(machine):
    manifest = load(machine / "manifest.json")
    files = manifest["files"]
    for name in ("source-files", "entities", "relations", "risks", "extraction-warnings"):
        if name + ".jsonl" not in files:
            raise ValueError("missing " + name)
    for name, digest in files.items():
        if Path(name).name != name or sha((machine / name).read_bytes()) != digest:
            raise ValueError("candidate hash mismatch " + name)
    for name in ("entities", "relations"):
        if manifest[name + "_fingerprint"] != files[name + ".jsonl"]:
            raise ValueError("bad fingerprint " + name)
    return manifest


def scale(entities, relations, risks):
    types = [e["type"] for e in entities]
    kinds = [e["semantic"].get("interface_kind") for e in entities]
    return dict(packages=types.count("ros_package"), nodes=types.count("ros_node"),
                messages=kinds.count("msg"), services=kinds.count("srv"),
                topics=kinds.count("topic"), service_endpoints=kinds.count("service"),
                entities=len(entities), relations=len(relations), risks=len(risks))


def uid(entity):
    return entity.get("logical_entity_uid") or entity["entity_uid"]


def signature(edges):
    return fingerprint(sorted({dump([e["predicate"], e["to_logical_entity_uid"], e["qualifiers"]])
                               for e in edges}))


def ros_name(name):
    if name and re.fullmatch(r"/?[A-Za-z_][\w/]*", name, re.ASCII):
        return "/" + name.lstrip("/")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def frontmatter(text, *, reject_duplicates=False):
    if not text.startswith("---\n"):
        return {}, "", text
    end = re.search(r"(?m)^---[ \t]*$", text[4:])
    require(end, "unterminated frontmatter")
    raw = text[4:4 + end.start()]
    data = yaml.load(raw, Loader=RegisterLoader if reject_duplicates else yaml.SafeLoader) or {}
    require(isinstance(data, dict), "frontmatter must be a mapping")
    return data, raw, text[4 + end.end():]


class RegisterLoader(yaml.SafeLoader):
    """Never let a duplicate key silently replace a decision or identity."""

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        require(len(result) == len(node.value), "duplicate YAML key")
        return result


def read_register(path):
    text = path.read_bytes().decode("utf-8")
    data = yaml.load(text, Loader=RegisterLoader)
    require(isinstance(data, dict) and data.get("target_snapshot") == TARGET, "wrong register " + path.name)
    require(isinstance(data.get("updated"), str) and f'updated: "{iso(data["updated"])}"' in text,
            "invalid register date " + path.name)
    return data


def verify_candidate(machine):
    # Pin the approved Stage 2 manifest as well as checking each file it lists.
    require(sha((machine / "manifest.json").read_bytes()) ==
            "e6cb723036fd2cce5e3ed8f2b563169ff562863869377522ba85de7d4a21a1d5", "Stage 2 manifest drift")
    manifest = verify_machine(machine)
    require(manifest["snapshot_id"] == TARGET and manifest["snapshot_status"] == "candidate"
            and manifest["source_commit"] == COMMIT and manifest["source_tree"] == TREE
            and manifest["source_branch"] == "test" and manifest["source_repo"] == "agv-push-robot-ackerman-new"
            and DIFF in manifest["files"], "source drift")
    return manifest
