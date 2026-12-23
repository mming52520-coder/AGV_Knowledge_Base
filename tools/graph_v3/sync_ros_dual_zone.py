"""Preview or apply the three approved V3 candidate summaries in existing V1 notes."""
import argparse
import difflib
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import yaml

from build_agent_index import build
from common import (BASE, COMMIT, DIFF, HISTORY, TARGET, atomic_replace, check_digest, checked_bytes,
                    frontmatter, load, read_register, require, rows, sha, temporary_copy, uid, verify_candidate)

PILOT = ("03_ROS/Interfaces/chassis-cmd.md", "03_ROS/Nodes/steering_remote.md", "03_ROS/Interfaces/odom.md")
REGISTRY = "v1_to_v3_identity_registry.yaml"
TITLE = "## 现行代码事实（V3 候选自动同步区）"
START = "<!-- codex:auto:start -->"
END = "<!-- codex:auto:end -->"


def whitelist(value):
    if "," not in value and value not in PILOT and Path(value).is_file():
        value = Path(value).read_text("utf-8").strip()
    names = [s.strip() for s in value.replace("\n", ",").split(",")]
    require(len(set(names)) == len(names) and set(names) <= set(PILOT), "invalid pilot whitelist")
    return names


def update_zone(text, summary):
    """Use the original strings as slices. Never reserialize frontmatter or manual text."""
    _, _, body = frontmatter(text)
    offset = len(text) - len(body)
    markers = list(re.finditer(r"(?im)^.*(?:codex\s*[:_-]?\s*auto|<!--\s*codex|auto\s*:\s*(?:start|end)).*$", text))
    if markers:
        require([m.group() for m in markers] == [START, END] and markers[0].start() >= offset,
                "invalid, nested or duplicate codex:auto markers")
        start, end = markers
        return text[:start.end()] + "\n" + summary + "\n" + text[end.start():], "标记内"
    require(TITLE not in text, "missing codex:auto markers")
    headings = list(re.finditer(r"(?m)^## 关联[ \t]*$", body))
    pos = offset + headings[-1].start() if headings else len(text)
    prefix = text[:pos]
    spacer = "\n" * max(0, 2 - (len(prefix) - len(prefix.rstrip("\n"))))
    section = f"{TITLE}\n{START}\n{summary}\n{END}\n"
    return (prefix + spacer + section + ("\n" if headings else "") + text[pos:],
            "最后一个 ## 关联 前" if headings else "文末")


def display(values):
    return "、".join(f"`{v}`" for v in sorted(values)) or "无静态记录"


def summarize(meta, name, registry, diff, entities, nodes, packages=None):
    match, = [r for r in diff["matched"] if r["before"]["path"] == name]
    key = match["logical_entity_uid"]
    require(meta["id"] == match["baseline_uid"], "V1 identity drift " + name)
    fact = entities[key]["semantic"]
    require(meta["ros_name"] == fact["ros_name"], "ROS name drift " + name)
    method = match["match_method"]
    lines = [f"- 三号车静态候选 `{TARGET}` · `candidate_pending_review` · 来源 `test@{COMMIT[:8]}`，部署待核。",
             f"- 匹配方式 `{method}` · V3 UID `{key}`。"]
    if method == "strong_key":
        mapping, = [r for r in registry["topic_uid_mappings"] if r["v1_uid"] == meta["id"]]
        topic = fact["ros_name"]
        require(mapping["v3_uid"] == key and mapping["ros_name"] == topic and mapping["match_method"] == method,
                "topic registry drift " + name)
        pubs = [k for k, n in nodes.items() if topic in n["publishes"]]
        subs = [k for k, n in nodes.items() if topic in n["subscribes"]]
        old, new = meta["message_type"], fact["message_type"]
        change = f"`{old}` → `{new}`" if old != new else f"`{new}`（与 V1 相同）"
        lines.append(f"- 消息类型 {change}。")
        for label, peers in (("发布者", pubs), ("订阅者", subs)):
            if packages is None:
                lines.append(f"- {label} {display(peers)}。")
                continue
            real, simulation = [], []
            for peer in peers:
                role = packages[nodes[peer]["package"]]["role"]
                require(role in ("core_real", "compat", "sim_or_debug"), "unknown package role " + peer)
                (simulation if role == "sim_or_debug" else real).append(peer)
            lines += [f"- {label}（实车/通用） {display(real)}。", f"- {label}（仿真） {display(simulation)}。"]
        if topic == "/chassis/cmd":
            require(pubs == ["motion_arbiter"] and subs == ["execution_supervisor"], "chassis authority drift")
            lines.append("- 唯一发布权归 `motion_arbiter`，由 `execution_supervisor` 分发驱动、转向和制动命令。")
        elif topic == "/odom":
            same = "same_source:odometry_localization_node"
            require(same in fact["tags"] and pubs == ["odometry_localization"]
                    and "/fused_odom=" + same in nodes[pubs[0]]["tags"], "odometry source drift")
            lines.append("- 同源输出 · `/odom` 与 `/fused_odom` 共享融合状态，不能互作独立定位证据。")
    else:
        require(method == "exact_uid" and key == meta["id"] == "agv:ros:node:steering_remote", "node drift")
        owner, = [r for r in registry["migration_and_ownership_candidates"] if r.get("logical_entity_uid") == key]
        change, = diff["manual_review"]
        require(all(owner[k] == v for k, v in change.items()) and change["reason"] == "ownership_change"
                and change["after"] == ["agv:ros:package:" + fact["package"]], "ownership drift")
        old = change["before"][0].split(":")[-1]
        node = nodes[fact["executable"]]
        lines += [f"- 跨包迁移 · `{old}` → `{node['package']}`，车型与维护归属待签审。",
                  f"- 发布 {display(node['publishes'])}。",
                  f"- 订阅 {display(node['subscribes'])}。维护命令和手柄输入按维护配置启用。",
                  f"- 服务端 {display(node['provides_services'])}。"]
    lines.append(f"- [[{HISTORY}/Snapshots/{TARGET}/V3快照说明|V3 快照说明]] · "
                 f"[[{HISTORY}/Changes/{BASE}__{TARGET}/_index|V1 → V3 差异汇总]]")
    return "\n".join(lines)


def plan(vault, machine, registry_path, names, preview_extra_paths=(), group_by_role=False):
    root = vault.resolve()
    paths = [*names, *preview_extra_paths]
    require(paths and set(names) <= set(PILOT) and len(paths) == len(set(paths)), "invalid pilot whitelist")
    manifest = verify_candidate(machine)
    diff = load(machine / DIFF)
    candidates = {m["before"]["path"] for m in diff["matched"] if m["match_method"] == "strong_key"}
    require(all(p in candidates and p not in PILOT and re.fullmatch(r"03_ROS/Interfaces/[^/]+\.md", p)
                for p in preview_extra_paths), "invalid preview paths")
    registry = read_register(registry_path)
    require(registry["baseline_snapshot"] == diff["baseline_snapshot"] == BASE and
            diff["target_snapshot"] == TARGET, "snapshot pair drift")
    entities = rows(machine / "entities.jsonl")
    index = build(manifest, entities, rows(machine / "relations.jsonl"), [])
    packages = index["packages"] if group_by_role else None
    by_uid = {uid(e): e for e in entities}
    changes = []
    for name in paths:
        path = root / name
        raw = checked_bytes(path)
        text = raw.decode("utf-8")
        require(not text.startswith("\ufeff") and "\r" not in text and not re.search(r"(?m)[ \t]+$", text),
                "invalid encoding or whitespace " + name)
        try:
            meta, _, _ = frontmatter(text)
            summary = summarize(meta, name, registry, diff, by_uid, index["nodes"], packages)
            updated, position = update_zone(text, summary)
        except (KeyError, ValueError, TypeError) as err:
            raise ValueError(f"{name} {err}") from err
        changes.append((name, text, updated, position, summary, sha(raw)))
    return changes


def apply_batch(root, changes):
    for name, *_, digest in changes:
        require(name in PILOT, "invalid pilot whitelist")
        check_digest(root / name, digest)
    written = []
    try:
        for name, before, after, _, _, digest in changes:
            if before == after:
                continue
            data = after.encode("utf-8")
            backup = (name, before.encode("utf-8"), digest, sha(data))
            atomic_replace(root / name, data, digest)
            written.append(backup)
    except Exception:
        for name, original, digest, installed in reversed(written):
            try:
                atomic_replace(root / name, original, installed)
                check_digest(root / name, digest)
            except (OSError, ValueError) as err:
                print("rollback failed", name, err, file=sys.stderr)
            else:
                print("restored", name, file=sys.stderr)
        raise


def sync(vault, machine, registry, names, mode="dry-run", preview_extra_paths=(), read_only_preview=False,
         group_by_role=False):
    root = vault.resolve()
    require(mode in ("dry-run", "apply"), "invalid mode")
    require(mode == "dry-run" or not (preview_extra_paths or read_only_preview or group_by_role),
            "preview requires dry-run")
    require(not preview_extra_paths or read_only_preview or temporary_copy(root),
            "use a temporary copy or --read-only-preview")
    changes = plan(root, machine, registry, names, preview_extra_paths, group_by_role)
    if mode == "apply":
        apply_batch(root, changes)
    for name, before, after, position, _, _ in changes:
        print(name, position, "0 diff" if before == after else mode)
        if mode == "dry-run" and before != after:
            sys.stdout.writelines(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                                       "a/" + name, "b/" + name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("vault", "v3-machine", "registry"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--whitelist")
    parser.add_argument("--preview-extra-paths", nargs="+", help="additional strong-key topics, dry-run only")
    parser.add_argument("--read-only-preview", action="store_true", help="allow previews on the source vault")
    parser.add_argument("--group-by-role", action="store_true",
                        help="split topic peers by real/common and simulation package roles, dry-run only")
    parser.add_argument("--mode", choices=("dry-run", "apply"), default="dry-run")
    args = parser.parse_args()
    try:
        extra = [p.strip() for arg in args.preview_extra_paths or [] for p in arg.split(",")]
        names = whitelist(args.whitelist) if args.whitelist is not None else []
        sync(args.vault, args.v3_machine, args.registry, names, args.mode, extra, args.read_only_preview,
             args.group_by_role)
    except (ValueError, OSError, KeyError, TypeError, yaml.YAMLError) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
