"""Build a candidate snapshot without reading or executing a ROS worktree."""
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

from common import (COMMIT, TREE, TARGET, DIFF, check_writable, cli, dump, fingerprint,
                    jsonl, load, note, ros_name, scale, sha, signature, write)
from ros_source import CODE, cpp_calls, fields, launch, package_info, python_calls, read_tree, targets

SENSITIVE = re.compile(r"(?:^|_)(?:broker_host|host|server|ip|client_id|username|"
                       r"user|password|passwd|token|secret|private_key|api_key|broker_port)$", re.I)


def config_fields(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z_]\w*", key):
                continue
            if SENSITIVE.search(key) or (key in ("port", "address") and "mqtt" in prefix):
                yield prefix + key
            elif isinstance(child, (dict, list)):
                yield from config_fields(child, prefix + key + ".")
    if isinstance(value, list):
        for child in value:
            yield from config_fields(child, prefix)


def role(pkg, third):
    if third:
        return "third_party"
    if pkg == "trajectory_recorder":
        return "compat"
    if "simulation" in pkg or "debug" in pkg:
        return "sim_or_debug"
    return "core_real"


def graph(files, texts, updated):
    entities, edges, warnings, risks = {}, {}, [], []
    owners, packages, builds, nodes, launches = {}, {}, {}, {}, []
    config = {}
    cloud_targets = {}
    missing, providers, guards = defaultdict(set), defaultdict(set), defaultdict(list)

    def entity(key, kind, path, **semantic):
        if key in entities:
            raise ValueError("duplicate identity " + key)
        entities[key] = dict(logical_entity_uid=key, type="ros_" + kind, path=path,
                             semantic=semantic, updated=updated, comparison_scope="code")
        return key

    def link(src, pred, dst, path, line=1, **qualifiers):
        key = (src, pred, dst, dump(qualifiers))
        edge = edges.setdefault(key, dict(from_logical_entity_uid=src, predicate=pred,
                                          to_logical_entity_uid=dst, qualifiers=qualifiers,
                                          evidence=[], updated=updated))
        edge["evidence"].append(dict(path=path, line=line))

    def risk(kind, path, summary, **details):
        risks.append(dict(kind=kind, path=path, summary=summary, updated=updated,
                          severity="high", review="generated", **details))

    for path, text in texts.items():
        if Path(path).name == "package.xml":
            pkg, deps = package_info(text)
            owners[Path(path).parent] = pkg
            packages[pkg] = entity("agv:ros:package:" + pkg, "package", path, name=pkg,
                                   role=role(pkg, files[path]["third_party"]), depends_on=deps)
    for pkg, key in packages.items():
        info = entities[key]
        for dep in info["semantic"]["depends_on"]:
            if dep in packages:
                link(key, "depends_on", packages[dep], info["path"])

    def owner(path):
        return next((owners[d] for d in Path(path).parents if d in owners), None)

    for path, text in texts.items():
        p, pkg = Path(path), owner(path)
        if p.name == "CMakeLists.txt":
            for src, exe in targets(text):
                builds[str(p.parent / src)] = exe
        elif p.suffix in (".yaml", ".yml"):
            try:
                data = yaml.safe_load(text)
            except yaml.YAMLError:
                warnings.append(dict(kind="yaml_parse", path=path))
                continue
            keys = sorted(set(config_fields(data)))
            if keys:
                risk("sensitive_config", path, "已跟踪连接配置，核查分发范围及凭据轮换。",
                     fields=keys, value="[REDACTED]")
            if isinstance(data, dict):
                config[path] = data
                for dev in data.get("devices", []) or []:
                    if isinstance(dev, dict) and dev.get("type") == "input_register":
                        if dev.get("channels", {}).get("front", {}).get("no_echo_raw") == 0:
                            risk("safety_default", path, "FC04 前探头零值也可能来自盲区或故障，不能据此判净空。",
                                 setting="front.no_echo_raw", default=0)
        elif pkg and p.suffix in (".msg", ".srv"):
            name = pkg + "/" + p.stem
            entity("agv:ros:" + p.suffix[1:] + ":" + name, "interface", path, package=pkg,
                   ros_name=name, interface_kind=p.suffix[1:], fields=fields(text))
        elif pkg and p.suffix == ".launch":
            refs, entries, defaults = launch(text)
            if p.name == "system_real.launch":
                for arg in ET.fromstring(text).iter("arg"):
                    if arg.get("name") == "cloud_target_topic" and ros_name(arg.get("value")):
                        cloud_targets[path] = arg.get("value")
            for dep in (refs & packages.keys()) - {pkg} - set(entities[packages[pkg]]["semantic"]["depends_on"]):
                missing[pkg, dep].add(path)
            for dest, exe, conditions, params in entries:
                launches.append((path, pkg, dest, exe, conditions, defaults, params))
            for setting, default, summary in (
                    ("electric_brake_backend", "mock", "模拟后端反馈不能证明机械制动动作。"),
                    ("emergency_only_brake", "true", "仅紧急制动默认开启，需复核实车覆盖。")):
                if defaults.get(setting) == default:
                    risk("safety_default", path, summary, setting=setting, default=default)

    for (pkg, dep), paths in sorted(missing.items()):
        risk("missing_runtime_dependency", min(paths), "Launch 直接引用缺少包级运行声明，按部署入口核对。",
             package=pkg, dependency=dep, launch_files=sorted(paths))

    endpoints = defaultdict(list)
    for path, text in texts.items():
        p, pkg = Path(path), owner(path)
        if not pkg or p.suffix not in CODE:
            continue
        py = p.suffix == ".py"
        init = re.search(r"""(?:rospy\.init_node\(\s*|ros::init\([^,]*,[^,]*,\s*)["'](\w+)""", text)
        if not init:
            continue
        exe = p.name if py else builds.get(path, p.stem)
        node = entity("agv:ros:node:" + exe.removesuffix(".py"), "node", path,
                      ros_name="/" + init[1], package=pkg, executable=exe, tags=[])
        nodes[pkg, exe] = node
        link(node, "package", packages[pkg], path)
        tags = entities[node]["semantic"]["tags"]
        if "/tools/" in path or "anonymous=True" in text:
            tags.append("debug_tool")
        if re.search(r'dc\.manual_control\s*=\s*out\.motion_allowed\s*&&\s*!out\.fault_latched\s*&&'
                     r'\s*last_cmd_\.source\s*==\s*"remote"', text):
            tags.append("manual_control:remote+motion_allowed+not_latched")
        calls = list(python_calls(text) if py else cpp_calls(text))
        for header in re.findall(r'#include\s+"([^"]+)"', text):
            source = str(p.parent / header)
            if source in texts:
                for pred, name, typ, line in cpp_calls(texts[source]):
                    if name and pred in ("publishes", "subscribes"):
                        endpoints["topic", name].append((node, pred, typ, source, line))
        if "MotionIntent" in text and "subs_.push_back(sub(topic" in text:
            for source, data in config.items():
                if source.endswith("/motion_intent_source_registry.yaml"):
                    deployed = {mode for q, d in config.items() if q.endswith("/real/deployment_modes.yaml")
                                for mode in d["enabled_modes"]}
                    tags.extend("enabled_mode:" + mode for mode in sorted(deployed))
                    for item in data["sources"].values():
                        if not deployed.intersection(item["allowed_modes"]):
                            continue
                        name = ros_name(item["topic"])
                        line = next(i for i, s in enumerate(texts[source].splitlines(), 1) if name in s)
                        endpoints["topic", name].append((node, "subscribes", "agv_interfaces/MotionIntent", source, line))
        for pred, name, typ, line in calls:
            if not name and typ == "agv_interfaces/RemoteMotionTarget" and "cloud_target_topic" in text:
                for source, target in cloud_targets.items():
                    at = next(i for i, s in enumerate(texts[source].splitlines(), 1) if target in s)
                    endpoints["topic", target].append((node, pred, typ, source, at))
                    endpoints["topic", target].append((node, pred, typ, path, line))
                if cloud_targets:
                    continue
            if not name:
                warnings.append(dict(kind="dynamic_endpoint", path=path, line=line, predicate=pred))
                continue
            kind = "service" if pred.endswith("services") else "topic"
            endpoints[kind, name].append((node, pred, typ, path, line))
            if pred == "provides_services":
                providers[name].add(node)

    for path, pkg, dest, exe, conditions, defaults, params in launches:
        node = nodes.get((dest, exe))
        if node:
            link(packages[pkg], "launches", node, path, launch=path, conditions=conditions)
            guards[node].append((path, conditions, defaults, params))
        elif dest in packages:
            warnings.append(dict(kind="unresolved_launch", path=path, package=dest, executable=exe))

    for name, servers in sorted(providers.items()):
        if len(servers) < 2:
            continue
        servers = sorted(servers)
        isolation = "unproven"
        details = {}
        if len(servers) == 2:
            a, b = servers
            if all(guards[s] for s in servers) and sum(
                    entities[s]["semantic"]["package"] == "agv_simulation" for s in servers) == 1:
                details = dict(entries=sorted({g[0] for s in servers for g in guards[s]}))
                isolation = "separate_real_sim_entries"
            for path, left, defaults, params in guards[a]:
                for other, right, _, overrides in guards[b]:
                    if path == other and name in params.values() and overrides.get("reset_reconnect_service") not in (None, name):
                        isolation = "launch_override"
                        details = dict(launch=path, remapped=sorted({g[3]["reset_reconnect_service"] for g in guards[b]
                                       if g[0] == path and "reset_reconnect_service" in g[3]}))
                    if path != other:
                        continue
                    for guard in left:
                        op, arg = guard.split()
                        if arg != "expression" and ("unless" if op == "if" else "if") + " " + arg in right:
                            isolation = "mutually_exclusive"
                            details = dict(launch=path, switch=arg, default=defaults.get(arg))
                            for s in servers:
                                entities[s]["semantic"]["tags"].append("mutually_exclusive:" + arg)
        risk("service_collision", entities[servers[0]]["path"], "同名服务需核对唯一提供者及启动隔离。",
             service=name, providers=servers, isolation=isolation, **details)

    for (kind, name), uses in sorted(endpoints.items()):
        key = "agv:ros:" + kind + ":" + name
        types = sorted({t for _, _, t, _, _ in uses if t and "/" in t})
        tags = []
        for node, pred, typ, path, line in uses:
            if name == "/execution/unpark" and pred == "provides_services" and re.search(
                    r'bool onUnparkSrv\([^{}]+\{[^{}]*response.success\s*=\s*true;'
                    r'\s*response.reason_code\s*=\s*"parking_lock_removed";[^{}]*return true;', texts[path]):
                tags.append("compat_noop:parking_lock_removed")
            if name in ("/odom", "/fused_odom") and pred == "publishes":
                other = "/odom" if name == "/fused_odom" else "/fused_odom"
                if (all(re.search(r"void " + method + r"\([^{}]*\)\s*\{\s*const auto& st = fusion_->getState\(\)",
                                  texts[path]) for method in ("publishOdom", "publishFused"))
                        and any(u[0] == node and u[1] == pred for u in endpoints.get(("topic", other), []))):
                    tags.append("same_source:" + Path(path).stem)
            link(node, pred, key, path, line)
        entity(key, "interface", uses[0][3], ros_name=name, interface_kind=kind,
               message_type="|".join(types), tags=sorted(set(tags)))
        if len(types) > 1:
            warnings.append(dict(kind="type_conflict", name=name, types=types))
        for node, pred, *_ in uses:
            if pred in ("publishes", "provides_services"):
                entities[node]["semantic"]["tags"].extend(name + "=" + tag for tag in tags)

    adjacency = defaultdict(list)
    for edge in edges.values():
        adjacency[edge["from_logical_entity_uid"]].append(edge)
    for key, row in entities.items():
        semantic = row["semantic"]
        if "tags" in semantic:
            semantic["tags"] = sorted(set(semantic["tags"]))
        row["semantic_fingerprint"] = fingerprint(semantic)
        row["relation_fingerprint"] = signature(adjacency[key])
        evidence = [ev for edge in adjacency[key] for ev in edge["evidence"]]
        evidence.append(dict(path=row["path"], line=1))
        row["evidence_fingerprint"] = fingerprint(sorted((ev["path"], ev["line"], files[ev["path"]]["sha256"])
                                                         for ev in evidence))
    for item in warnings:
        item["updated"] = updated
    return ([entities[k] for k in sorted(entities)], [edges[k] for k in sorted(edges)],
            sorted(risks, key=dump), sorted(warnings, key=dump))


def extract(repo, ref, snapshot_id, output_dir, created, exclude_third_party_prefix="src/behaviortree_cpp_v3",
            force=False):
    """Resolve a Git ref and extract a deterministic, review-only graph."""
    check_writable(output_dir)
    if output_dir.resolve().is_relative_to(repo.resolve()) or repo.resolve().is_relative_to(output_dir.resolve()):
        raise ValueError("output inside ROS source")
    commit, tree, files, texts = read_tree(repo, ref, exclude_third_party_prefix)
    if snapshot_id == TARGET and (commit, tree) != (COMMIT, TREE):
        raise ValueError("incorrect source anchor")
    for entry in files.values():
        entry["updated"] = created
    entities, relations, risks, warnings = graph(files, texts, created)
    records = {"source-files": files.values(), "entities": entities, "relations": relations,
               "risks": risks, "extraction-warnings": warnings}
    contents = {key + ".jsonl": jsonl(rows) for key, rows in records.items()}
    hashes = {name: sha(data.encode()) for name, data in contents.items()}
    stats = scale(entities, relations, risks)
    included = sum(x["included"] for x in files.values())
    manifest = dict(schema_version=3, snapshot_id=snapshot_id, snapshot_status="candidate",
                    source_repo=repo.resolve().name, source_commit=commit, source_tree=tree,
                    source_branch="test" if commit == COMMIT else ref, created=created, updated=created,
                    scale_summary=stats, tracked=len(files), included=included, excluded=len(files)-included,
                    groups=Counter(f["group"] for f in files.values()), warnings=len(warnings),
                    test_files=sum(bool(f.get("test")) for f in files.values()),
                    third_party_files=sum(f["third_party"] for f in files.values()),
                    entities_fingerprint=hashes["entities.jsonl"], relations_fingerprint=hashes["relations.jsonl"],
                    files=hashes)
    machine = output_dir / "Machine"
    description = output_dir / "V3快照说明.md"
    body = note(dict(id="agv:graph-snapshot:" + snapshot_id, type="graph_snapshot", status="candidate",
                     review="generated", project="AGV", graph_version="v3", graph_schema_version=3,
                     extractor_version="graph_v3", scope_id="tracked-ros", source_snapshot=commit,
                     **{k: manifest[k] for k in ("snapshot_id", "created", "updated", "entities_fingerprint",
                                                "relations_fingerprint")}),
                f"""# V3 候选快照 · {snapshot_id}

仅供审核。当前推荐保持 V1，未改动逻辑实体页。

- Git 提交 {commit}，树 {tree}。跟踪 {len(files)} 项，纳入 {included} 项，其余按原因登记。
- {stats['packages']} 包（含第三方元数据），{stats['nodes']} 节点，{stats['messages']} 消息，{stats['services']} 服务定义。
- {len(entities)} 实体，{len(relations)} 关系，{len(risks)} 条风险，{len(warnings)} 条静态抽取提示。
- 先读 Machine/manifest.json、risks.jsonl 与 extraction-warnings.jsonl。字段保留声明顺序及请求响应分界。
- 节点按可执行程序统计。条件启动、默认参数及注册表描述静态可能性，动态拼接、命名空间和运行时重映射仍需实测。
""")
    expected = {machine / k: v for k, v in contents.items()}
    expected[description] = body
    meta = machine / "manifest.json"
    existing = {p for p in output_dir.rglob("*") if p.is_file() or p.is_symlink()}
    if machine.is_symlink():
        raise ValueError("linked Machine directory")
    if existing:
        extra = existing - set(expected) - {meta, machine / DIFF}
        if extra or any(p.is_symlink() for p in output_dir.rglob("*")):
            raise ValueError("unknown files or symlinks in snapshot")
        try:
            old = load(meta) if meta.exists() else {}
        except ValueError:
            old = {}
        previous = old.get("files", {}).pop(DIFF, None)
        same = old == manifest and all(p.exists() and p.read_bytes() == v.encode() for p, v in expected.items())
        if same and previous == (sha((machine / DIFF).read_bytes()) if (machine / DIFF).exists() else None):
            return manifest
        if not force or "Snapshots" in output_dir.parts:
            raise ValueError("different output exists, use --force only in staging")
        (machine / DIFF).unlink(missing_ok=True)
    for path, content in expected.items():
        write(path, content)
    write(meta, dump(manifest, True) + "\n")
    return manifest


if __name__ == "__main__":
    cli(extract, "repo ref snapshot-id output-dir created", force=True)
