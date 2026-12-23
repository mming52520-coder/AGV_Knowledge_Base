"""Validate the whole vault independently of the default Agent search scope."""
import argparse
import posixpath
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import unquote

import yaml

from build_agent_index import CHAINS, build
from common import (BASE, COMMIT, DIFF, FROZEN, HISTORY, INDEX, PROTECTED, TARGET, TREE,
                    dump, fingerprint, frontmatter, git, iso, load, read_register, require,
                    rows, scale, sha, signature, uid, verify_baseline, verify_candidate)
from diff_snapshots import compare
from promote_snapshot import CLOSED, LEDGER, NAV, check_previous, pending_items, review_items
from sync_ros_dual_zone import PILOT, REGISTRY, plan, update_zone

PAGES = {"_index.md", "实体差异.md", "关系差异.md", "迁移与分解.md", "风险与复核.md"}
V2_ONLY = set("agv_bringup agv_safety agv_decision agv_perception agv_state_estimation agv_telemetry agv_legacy".split())
# Canonical bytes of protected directories at the agreed vault baseline.
SEALED = "35f76aa29850ff9a4f164e5869b56dc0d9043459c928aa21e8904688bde5d8c2"
STAGE2 = "refs/tags/kb-stage2-v3-candidate"
SECRETS = {
    "endpoint": r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])|(?:mqtts?|wss?|https?|rtsp)://[\w-]+"
                r"|\b(?i:[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|cn|net|org|io|cloud|local)\b)",
    "credential": r"""(?ix)(?:\b(?:username|password|passwd|broker_host|client_id|token|api_key|secret|private_key)|密码|账号)
                 ["']?\s*[:=]\s*["']?(?!\[REDACTED\])[\w@./+-]+|-----BEGIN[\w ]*PRIVATE[ ]KEY-----
                 |\b(?:gh[pousr]_|github_pat_|sk-)[\w-]{14,}|\bBearer\s+[\w.-]+""",
    "local_path": r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]|/(?:home|Users)/[^/\s]+/",
}


def scan(text):
    findings = []
    for i, line in enumerate(text.splitlines(), 1):
        for kind, pattern in SECRETS.items():
            if re.search(pattern, line):
                findings.append((i, kind))
    return findings


def tree_hash(root, paths, originals=None):
    originals = originals or {}
    return sha("".join(f"{sha(originals[p] if p in originals else p.read_bytes())} *{p.relative_to(root)}\n"
                       for p in sorted(paths)).encode())


def check_date(value):
    require(isinstance(value, str) and iso(value) == value, "invalid updated date")


def check_registry(path, diff, baseline, target):
    data = read_register(path)
    require(data["baseline_snapshot"] == BASE and
            data["source_path"] == f"{HISTORY}/Snapshots/{TARGET}/Machine/{DIFF}", "registry source drift")
    old = {uid(r): r for r in baseline}
    new = {uid(r): r for r in target}
    topics, packages = [], []
    for match in diff["matched"]:
        a, b = match["baseline_uid"], match["logical_entity_uid"]
        one, two = old[a]["semantic"], new[b]["semantic"]
        if match["match_method"] == "strong_key" and two.get("interface_kind") == "topic":
            topics.append(dict(v1_uid=a, v3_uid=b, match_method="strong_key", ros_name=two["ros_name"]))
        if old[a]["type"] == "ros_package" and not one.keys() & two.keys():
            packages.append(dict(package=two["name"], entity_uid=a))
    unaligned = [dict(v1_uid=k, path=old[k]["path"], v1_review=old[k]["review"],
                      disposition="retain_v1_page_do_not_delete")
                 for k in diff["removed"] if k not in diff["scope_change"]]
    migrations, owners = diff["migrations"], diff["manual_review"]
    verified = sum(r["v1_review"] == "verified" for r in unaligned)
    require((len(topics), len(packages), len(migrations), len(owners), len(unaligned), verified)
            == (5, 7, 13, 1, 34, 22) and owners[0]["reason"] == "ownership_change", "registry source counts")

    def reconcile(group, expected, manual=()):
        records = data[group]
        require(isinstance(records, list) and len(records) == len(expected), "registry count " + group)
        for item in expected:
            found = [r for r in records if item.items() <= r.items()]
            require(len(found) == 1 and set(manual) <= found[0].keys(), "registry mismatch " + group)
            if found[0].get("review_date") is not None:
                check_date(found[0]["review_date"])

    reconcile("topic_uid_mappings", topics)
    reconcile("matched_packages_scope_review", packages, ("status",))
    manual = ("vehicle_scope", "reviewer", "review_date", "decision_note")
    reconcile("migration_and_ownership_candidates", migrations + owners, ("review_status", *manual))
    reconcile("unaligned_v1_code_entities", unaligned, ("classification", *manual))
    return dict(topics=len(topics), packages=len(packages), migrations=len(migrations), ownership=len(owners),
                unaligned=len(unaligned), verified=verified)


class Vault:
    def __init__(self, root, target, expect_current=BASE):
        require(expect_current in (BASE, TARGET), "invalid expected current snapshot")
        self.expect_current = expect_current
        self.root = root.resolve()
        self.target = target
        self.history = self.root / HISTORY
        self.base = self.history / "Snapshots/code-v1"
        self.snapshot = self.history / "Snapshots" / target
        self.machine = self.snapshot / "Machine"
        self.changes = self.history / "Changes" / (BASE + "__" + target)
        self.files = {p.relative_to(self.root).as_posix(): p for p in self.root.rglob("*")
                      if ".git" not in p.relative_to(self.root).parts and p.is_file()}
        self.md = {}
        self.bad_encoding = []
        for name, path in self.files.items():
            if path.suffix == ".md":
                try:
                    self.md[name] = path.read_text("utf-8-sig")
                except UnicodeDecodeError:
                    self.bad_encoding.append(name)
        self.current = self.history / "current.json"

    def V1(self):
        errors, count, dates = [(name, "utf-8") for name in self.bad_encoding], 0, 0
        for name, text in self.md.items():
            try:
                data, raw, _ = frontmatter(text)
                count += int(text.startswith("---\n"))
                if name in NAV or self.files[name].parent in (self.snapshot, self.changes):
                    check_date(data.get("updated"))
                    require(f'updated: "{data["updated"]}"' in raw, "quote updated")
                    dates += 1
            except (ValueError, yaml.YAMLError) as error:
                errors.append((name, type(error).__name__))
        require(not errors, dump(errors))
        for path in (self.current, self.machine / "manifest.json", self.machine / DIFF):
            check_date(load(path)["updated"])
        check_date(load(self.root / INDEX)["meta"]["updated"])
        for path in self.machine.glob("*.jsonl"):
            for row in rows(path):
                check_date(row["updated"])
        return dict(markdown=len(self.md), frontmatter=count, templates=sum(
                    name.startswith("Templates/") for name in self.md), dated_pages=dates, errors=0)

    def V2(self):
        lookup = defaultdict(set)
        stats = Counter()
        errors = []
        for name, path in self.files.items():
            for key in (name, path.name):
                lookup[key].add(name)
                if path.suffix in (".md", ".canvas"):
                    lookup[key[:-len(path.suffix)]].add(name)

        def resolve(origin, target, kind):
            stats[kind] += 1
            target = unquote(target.split("|")[0].split("#")[0].strip().strip("<>")).replace("\\", "/")
            if not target:
                return
            local = posixpath.normpath(posixpath.join(posixpath.dirname(origin), target))
            def exact(key):
                return {p for p in lookup[key] if p in (key, key + ".md", key + ".canvas")}
            if kind == "relative" or target.startswith(("./", "../")):
                matches = exact(local)
            elif kind == "canvas_files":
                matches = exact(target)
            else:
                matches = exact(local) or exact(target.lstrip("/")) or lookup[target]
            if len(matches) != 1:
                errors.append((origin, kind, "broken" if not matches else "ambiguous", target))

        def inspect(origin, text, kind):
            for target in re.findall(r"\[\[([^\]\n]+)\]\]", text):
                resolve(origin, target, kind)
            for target in re.findall(r"\]\(([^)\n]+)\)", text):
                if not re.match(r"(?:[a-zA-Z][\w+.-]*:|#)", target):
                    resolve(origin, target, "relative")
        for name, text in self.md.items():
            _, raw, body = frontmatter(text)
            inspect(name, raw, "yaml_wiki")
            inspect(name, body, "wiki")
        for name, path in self.files.items():
            if path.suffix != ".canvas":
                continue
            canvas = load(path)
            stats["canvas"] += 1
            ids = {node["id"] for node in canvas["nodes"]}
            require(len(ids) == len(canvas["nodes"]), f"duplicate canvas node {name}")
            stats["nodes"] += len(ids)
            for node in canvas["nodes"]:
                if node["type"] == "file":
                    resolve(name, node["file"], "canvas_files")
                if "text" in node:
                    inspect(name, node["text"], "canvas_wiki")
            seen = set()
            for edge in canvas["edges"]:
                stats["canvas_edges"] += 1
                if edge["id"] in seen:
                    stats["duplicate_edge_ids"] += 1
                if not {edge["fromNode"], edge["toNode"]} <= ids:
                    errors.append((name, "canvas_edge", edge["id"]))
                seen.add(edge["id"])
        require(not errors, dump(errors[:15]))
        return dict(stats, broken=0, ambiguous=0)

    def V3(self):
        bundle = self.history / "Tools"
        entries = (bundle / "MANIFEST.sha256").read_text("utf-8").splitlines()
        for entry in entries:
            expected, name = entry.split(" *")
            require(sha((bundle / name).read_bytes()) == expected, "tool " + name)
        tree = bundle / "BUNDLE_TREE_SHA256.txt"
        digest = tree_hash(bundle, [p for p in bundle.rglob("*") if p.is_file() and p != tree])
        require(digest == tree.read_text("utf-8").strip(), "bundle tree")
        v1 = verify_baseline(self.base)
        # Include dangling links and directory links that the Markdown inventory omits.
        protected = [p for d in PROTECTED for p in (self.root / d).rglob("*") if p.is_symlink() or not p.is_dir()]
        originals = {}
        # Exercise the CLI dry-run planner on disk, then independently replay first insertion on the tag.
        for name, before, after, _, summary, _ in plan(self.root, self.machine, self.history / REGISTRY, PILOT):
            require(before == after, "pilot dry-run diff " + name)
            original = git(self.root, "show", STAGE2 + ":" + name)
            expected, _ = update_zone(original.decode("utf-8"), summary)
            require(before.encode("utf-8") == expected.encode("utf-8"), "pilot outside bytes or position " + name)
            originals[self.root / name] = original
        require(all(p.is_file() and p.resolve() == p for p in protected)
                and tree_hash(self.root, protected, originals) == SEALED, "protected assets changed")
        ros = sum(p.is_relative_to(self.root / "03_ROS") for p in protected)
        return dict(protected=len(protected), tools=len(entries), bundle_tree=digest, v1_entities=v1["entity_count"],
                    permanent_files=len(protected)-ros, locked_ros=ros-len(originals), pilot=len(originals),
                    outside_changes=0, dry_run_diffs=0, sealed=SEALED)

    def V4(self):
        result = subprocess.check_output(["rg", "--files", "--hidden", "--no-config", "--no-ignore-vcs", "-0"],
                                         cwd=self.root)
        visible = set(result.decode().strip("\0").split("\0"))
        rules = ["tools/", HISTORY + "/Tools/", HISTORY + "/Snapshots/*/Entities/",
                 HISTORY + "/Changes/*/Entities/", HISTORY + "/Snapshots/*/Machine/",
                 HISTORY + "/Snapshots/*/*.jsonl", "11_Engineering_Materials/_data/"]
        active = (self.root / ".rgignore").read_text("utf-8").splitlines()
        from fnmatch import fnmatchcase
        blocked = set()
        for rule in rules:
            require(rule in active, "missing rule " + rule)
            matches = {n for n in self.files if fnmatchcase(n, rule + ("*" if rule.endswith("/") else ""))}
            require(matches and not visible.intersection(matches), "visible noise " + rule)
            blocked.update(matches)
        required = {INDEX, HISTORY + "/current.json", HISTORY + "/" + REGISTRY, HISTORY + "/" + LEDGER, *NAV}
        required.update(n for n in self.md if n.startswith(("00_System/Decisions/ADR-", HISTORY + "/Changes/"))
                        and "/Entities/" not in n)
        require(required <= visible, "hidden navigation " + dump(sorted(required-visible)))
        return dict(excluded=len(blocked), visible_navigation=len(required))

    def V5(self):
        changed = {s for cmd in (("diff", "--name-only", "--diff-filter=ACMRT", "-z", "HEAD"),
                                 ("ls-files", "--others", "--exclude-standard", "-z"))
                   for s in git(self.root, *cmd).decode().split("\0") if s}
        changed.update(n for n, p in self.files.items() if p.is_relative_to(self.snapshot)
                       or p.is_relative_to(self.changes) or n.startswith("tools/graph_v3/")
                       or n in (INDEX, *NAV, "AGENTS.md", "CLAUDE.md", ".rgignore", HISTORY + "/current.json"))
        changed.update((*PILOT, HISTORY + "/" + REGISTRY, HISTORY + "/" + LEDGER))
        errors = []
        checked = 0
        for name in sorted(changed):
            if "__pycache__" in Path(name).parts or (name not in PILOT and
                                                     any(name.startswith(d + "/") for d in PROTECTED)):
                continue
            checked += 1
            raw = self.files[name].read_bytes()
            text = raw.decode("utf-8")
            if text.startswith("\ufeff") or "\r" in text or re.search(r"(?m)[ \t]+$", text):
                errors.append((name, "encoding/whitespace"))
            errors.extend((name, n, reason) for n, reason in scan(text))
        require(not errors, dump(errors[:20]))
        return dict(files=checked, encoding_errors=0, sensitive=0)

    def V6(self):
        current = load(self.current)
        anchor = current["active_code_anchor"]
        active = self.expect_current == TARGET
        common = dict(current_snapshot=self.expect_current, current_status="active",
                      recommendation_status="v3_active" if active else "v1_active_v3_pending_review")
        snap = self.snapshot.relative_to(self.root).as_posix()
        changes = self.changes.relative_to(self.root).as_posix()
        expected = dict(snapshot_path=snap if active else HISTORY + "/Snapshots/code-v1",
                        comparison_path=changes, agent_index_path=INDEX)
        if active:
            require(self.target == TARGET and not any(k.startswith("candidate") for k in current),
                    "stale candidate pointer")
            check_previous(current["previous_pointer"])
            require(current["frozen_candidates"] == current["previous_pointer"]["frozen_candidates"], "V2 drift")
        else:
            common.update(candidate_snapshot=self.target, candidate_status="candidate_pending_review",
                          candidate_review="generated")
            expected.update(candidate_snapshot_path=snap, candidate=dict(snapshot_id=self.target,
                            snapshot_path=snap, comparison_path=changes, status=common["candidate_status"],
                            review="generated", agent_index_path=INDEX))
        expected.update(common)
        require(all(current.get(k) == v for k, v in expected.items()), "current pointer drift")
        frozen = next(f for f in current["frozen_candidates"] if f["snapshot_id"] == FROZEN)
        require(frozen["status"] == "superseded_diverged" and
                frozen["snapshot_path"] == HISTORY + "/Snapshots/" + FROZEN and
                frozen["comparison_path"] == HISTORY + "/Changes/" + BASE + "__" + FROZEN, "V2 drift")
        require(anchor["commit"] == COMMIT and anchor["tree"] == TREE and anchor["branch"] == "test"
                and anchor["snapshot_status"] == ("active" if active else "candidate_extracted_pending_review"),
                "anchor drift")
        meta = load(self.root / INDEX)["meta"]
        require(meta["snapshot_id"] == self.target and meta["snapshot_status"] == ("active" if active else "candidate"),
                "index status drift")
        common.update(frozen_snapshot=FROZEN, frozen_status=frozen["status"],
                      snapshot_status=anchor["snapshot_status"], updated=current["updated"])
        for name in NAV:
            data, _, body = frontmatter(self.md[name])
            require(all(data.get(k) == v for k, v in common.items()), "metadata drift " + name)
            for key in (BASE, FROZEN, snap + "/V3快照说明", changes + "/_index", changes + "/风险与复核",
                        "superseded_diverged", f"`{TARGET}`（active）" if active else "candidate_pending_review"):
                require(key in body, "missing status/link " + name + " " + key)
            if active:
                require(not any(k.startswith("candidate") for k in data) and not re.search(
                    r"candidate_pending_review|仍为 V1|以 V1 为准|仍为 `current_snapshot`|当前推荐：.*code-v1|V3 候选审核|（candidate）",
                    body), "stale recommendation " + name)
            require(not re.search(r"pending_stage2_extraction|待提取|待复核候选.*code-v2|V2[^\n]*待升格", body),
                    "stale prose " + name)
        references = sorted(n for n, text in self.md.items() if n not in NAV and
                            re.search(r"pending_stage2_extraction|待提取 V3|V3 待 Stage 2 提取", text))
        return dict(current=self.expect_current, frozen=FROZEN, pending=None if active else self.target, pages=len(NAV),
                    prior_stage_references=references)

    def V7(self):
        manifest = verify_candidate(self.machine)
        require(manifest["snapshot_id"] == self.target, "snapshot ID drift")
        require({p.name for p in self.changes.iterdir()} == PAGES and
                {p.name for p in self.snapshot.iterdir()} == {"Machine", "V3快照说明.md"} and
                {p.name for p in self.machine.iterdir()} == set(manifest["files"]) | {"manifest.json"}
                and DIFF in manifest["files"], "unexpected snapshot layout")
        files, entities, edges, risks, warnings = (rows(self.machine / (n + ".jsonl")) for n in
                  ("source-files", "entities", "relations", "risks", "extraction-warnings"))
        require(len(files) == len({f["path"] for f in files}) == manifest["tracked"] ==
                manifest["included"] + manifest["excluded"] and sum(f["included"] for f in files) == manifest["included"]
                and Counter(f["group"] for f in files) == manifest["groups"] and len(warnings) == manifest["warnings"],
                "source accounting")
        stats = scale(entities, edges, risks)
        require(stats == manifest["scale_summary"] and (stats["packages"], stats["messages"], stats["services"])
                == (27, 52, 31), "scale mismatch")
        names = set()
        known = {uid(e) for e in entities}
        adjacency = defaultdict(list)
        for edge in edges:
            require({edge["from_logical_entity_uid"], edge["to_logical_entity_uid"]} <= known, "dangling edge")
            adjacency[edge["from_logical_entity_uid"]].append(edge)
        for e in entities:
            s = e["semantic"]
            require("entity_uid" not in e and fingerprint(s) == e["semantic_fingerprint"] and
                    signature(adjacency[uid(e)]) == e["relation_fingerprint"], "entity fingerprint " + uid(e))
            if e["type"] == "ros_package":
                names.add(s["name"])
        require(not any(f["included"] and (f["test"] or f["third_party"] and f["group"] != "third_party_metadata")
                        for f in files), "third party or test scope drift")
        require(len(names) == 27 and not V2_ONLY.intersection(names), "V2 package leakage")
        require(any(e["semantic"].get("ros_name") == "agv_interfaces/DriveCommand" and
                    "bool manual_control" in e["semantic"]["fields"] for e in entities), "DriveCommand")
        diff = load(self.machine / DIFF)
        old = rows(self.base / "entities.jsonl")
        expected = compare(old, entities, rows(self.base / "relations.jsonl"), edges)
        require(all(diff[k] == v for k, v in expected.items()) and diff["baseline_snapshot"] == BASE
                and diff["target_snapshot"] == self.target and diff["target_hash"] == manifest["entities_fingerprint"]
                and diff["baseline_hash"] == load(self.base / "manifest.json")["snapshot_fingerprint"], "diff drift")
        index = self.root / INDEX
        expected_index = build(manifest, entities, edges, risks)
        if self.expect_current == TARGET:
            expected_index["meta"]["snapshot_status"] = "active"
        require(index.stat().st_size < 100000 and load(index) == expected_index, "index drift")
        registry = check_registry(self.history / REGISTRY, diff, old, entities)
        items = review_items(self.history, self.machine)
        pending = pending_items(items, self.root)
        invalid = [k for k in pending if items[k]["review_status"] in CLOSED | {"accepted_risk"}]
        require(not invalid, "incomplete signoff evidence " + dump(invalid))
        ledger = Counter(k[0] for k in items)
        return dict(**stats, tracked=len(files), warnings=len(warnings), index_bytes=index.stat().st_size,
                    v2_packages=0, diff=diff["counts"], registry=registry, ledger=dict(
                        architecture=ledger["A"], risks=ledger["R"], warnings=ledger["W"],
                        open=sum(r["review_status"].startswith("open") for r in items.values()),
                        pending_gate=len(pending), pending_w=[k for k in pending if k.startswith("W")]))

    def V8(self):
        index = load(self.root / INDEX)
        for chain, expected in CHAINS.items():
            require(index["key_chains"][chain] == [list(e) for e in expected], "missing chain " + chain)
        nodes = index["nodes"]
        require([n for n, s in nodes.items() if "/chassis/cmd" in s["publishes"]] == ["motion_arbiter"],
                "chassis authority")
        require({"enabled_mode:AUTO_WORK", "enabled_mode:REMOTE"} == set(nodes["motion_arbiter"]["tags"])
                and "manual_control:remote+motion_allowed+not_latched" in nodes["execution_supervisor"]["tags"],
                "authority or manual gate")
        require("/execution/unpark=compat_noop:parking_lock_removed" in nodes["execution_supervisor"]["tags"],
                "unpark")
        for topic in ("/odom", "/fused_odom"):
            require(topic + "=same_source:odometry_localization_node" in nodes["odometry_localization"]["tags"],
                    "odometry")
        risks = rows(self.machine / "risks.jsonl")
        defaults = {(Path(r["path"]).name, r["setting"], r["default"]) for r in risks if r["kind"] == "safety_default"}
        require({("system_real.launch", "electric_brake_backend", "mock"),
                 ("system_real.launch", "emergency_only_brake", "true"),
                 ("mixed_ultrasonic.yaml", "front.no_echo_raw", 0)} <= defaults, "safety defaults")
        conflicts = {r["service"]: r for r in risks if r["kind"] == "service_collision"}
        ultra = conflicts["/ultrasonic/reset_reconnect"]
        require(set(ultra["providers"]) == {"agv:ros:node:mixed_ultrasonic_node", "agv:ros:node:dyp_ultrasonic_node"}
                and ultra["isolation"] == "mutually_exclusive" and ultra["switch"] == "replace_right_ultrasonic"
                and ultra["default"] == "true" and ultra["launch"].endswith("/perception_stack.launch"),
                "ultrasonic isolation")
        chassis = conflicts["/chassis/set_propulsion_quiescence"]
        require(chassis["isolation"] == "separate_real_sim_entries" and
                set(chassis["providers"]) == {"agv:ros:node:ackermann_bridge", "agv:ros:node:chassis_bridge"},
                "real/sim isolation")
        require(any(r["kind"] == "sensitive_config" and r["value"] == "[REDACTED]" and
                    "mqtt.password" in r["fields"] for r in risks), "tracked config")
        expected = {"agv_simulation": "agv_navigation bringup trajectory_recorder",
                    "bringup": "agv_execution agv_imu_driver agv_navigation agv_odometry agv_steering_controller "
                               "feed_push_scheduler light_manager new_encoder_driver",
                    "remote_ctrl": "agv_steering_controller trajectory_recorder",
                    "trajectory_recorder": "agv_execution agv_mission agv_navigation"}
        gaps = [(r["package"], r["dependency"]) for r in risks if r["kind"] == "missing_runtime_dependency"]
        require(len(gaps) == 16 and set(gaps) == {(k, d) for k, v in expected.items() for d in v.split()}, "runtime gaps")
        return dict(chains={k: len(v) for k, v in CHAINS.items()}, safety_defaults=len(defaults),
                    service_collisions=len(conflicts), missing_dependencies=len(gaps), affected_packages=len(expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--v3-id", default=TARGET)
    parser.add_argument("--expect-current", choices=(BASE, TARGET), default=BASE)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    vault = Vault(args.vault, args.v3_id, args.expect_current)
    result = {}
    for n in range(1, 9):
        key = f"V{n}"
        try:
            result[key] = dict(ok=True, **getattr(vault, key)())
        except (ValueError, KeyError, OSError, TypeError, StopIteration, subprocess.CalledProcessError, yaml.YAMLError) as err:
            result[key] = dict(ok=False, error=str(err) if isinstance(err, (ValueError, OSError)) else type(err).__name__)
        if not args.json:
            print(key, "PASS" if result[key]["ok"] else "FAIL", dump(result[key]))
    if args.json:
        print(dump(result))
    return int(not all(v["ok"] for v in result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
