"""Shared serialization and integrity rules for the graph CLIs."""
import argparse
import hashlib
import json
import re
import subprocess
from datetime import date
from pathlib import Path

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
