"""Compare a verified V1 export to a candidate. Never infer a rename from a score."""
from collections import Counter, defaultdict
from pathlib import Path
from fnmatch import fnmatchcase

from common import (BASE, DIFF, check_writable, cli, dump, fingerprint, note, rows, sha,
                    uid, verify_baseline, verify_machine, write)


def identities(records, side, review):
    table = {}
    conflicts = set()
    for row in records:
        key = uid(row)
        if key in table:
            raise ValueError("duplicate UID " + key)
        table[key] = row
        if row.get("entity_uid", key) != key:
            conflicts.add(key)
            review.append(dict(reason="identity_conflict", side=side, logical_entity_uid=key,
                               legacy_value=row["entity_uid"], path=row["path"]))
    return table, conflicts


def strong(row):
    s, kind = row["semantic"], row["type"]
    if kind == "ros_package":
        return kind, s.get("name") or Path(row["path"]).stem
    if kind == "ros_node" and s.get("ros_name"):
        return kind, s["ros_name"], s.get("executable")
    if kind == "ros_interface" and s.get("ros_name"):
        return kind, s["interface_kind"], s["ros_name"]


def edge_set(edges, translate):
    def end(row, prefix):
        key = row.get(prefix + "_logical_entity_uid") or row[prefix + "_entity_uid"]
        return translate.get(key, key)
    return {(end(row, "from"), row["predicate"], end(row, "to"), dump(row.get("qualifiers", {})))
            for row in edges}


def migrations(old, new):
    """Review hypotheses from the vehicle timeline and observable endpoints, never aliases."""
    results = []
    for key, row in old.items():
        sem = row["semantic"]
        if not sem.get("interface_kind", "").endswith("_group"):
            continue
        names = sem["ros_name"].split(" + ")
        targets = []
        for candidate, other in new.items():
            s = other["semantic"]
            if s.get("interface_kind", "") + "_group" != sem["interface_kind"]:
                continue
            if any(fnmatchcase(s["ros_name"], "/" + n.lstrip("/")) for n in names):
                targets.append(candidate)
        results.append(dict(kind="decomposition" if targets else "scope_change", before=key,
                            after=sorted(targets), evidence=row["path"], review="pending"))
    for kind, before, after, evidence in (
        ("decomposition", "package:trajectory_recorder",
         ["package:" + name for name in ("trajectory_recorder_core", "agv_odometry", "agv_execution",
                                         "agv_mission", "agv_navigation")],
         "01_Project_AGV/车辆与代码演进时间线.md · e947acab"),
        ("replacement", "node:odometer", ["node:odometry_localization"], "/odom"),
        ("replacement", "node:trajectory_tracker", ["node:path_follow_controller", "node:motion_arbiter"],
         "/agv/intent/auto → /chassis/cmd"),
        ("replacement", "package:ultrasonic_controlled_motor", ["package:dyp_ultrasonic_driver"],
         "/agv/perception/ultrasonic_state"),
        ("replacement", "package:encoder", ["package:new_encoder_driver"], "/agv/perception/encoder_state"),
    ):
        if "agv:ros:" + before in old and all("agv:ros:" + key in new for key in after):
            results.append(dict(kind=kind, before="agv:ros:" + before, after=["agv:ros:" + k for k in after],
                                evidence=evidence, review="pending"))
    return results


def compare(baseline, target, before_edges, after_edges):
    review = []
    old, bad_old = identities(baseline, "baseline", review)
    new, bad_new = identities(target, "target", review)
    pairs = {}
    for key in sorted(old.keys() & new.keys() - bad_old - bad_new):
        if old[key]["type"] != new[key]["type"] or strong(old[key]) != strong(new[key]):
            review.append(dict(reason="strong_key_conflict", logical_entity_uid=key))
            bad_old.add(key)
            bad_new.add(key)
        else:
            pairs[key] = key
    left, right = defaultdict(list), defaultdict(list)
    for table, group, excluded in ((old, left, bad_old | set(pairs)), (new, right, bad_new | set(pairs.values()))):
        for key, row in table.items():
            if key not in excluded and strong(row):
                group[strong(row)].append(key)
    for identity in sorted(left.keys() & right.keys()):
        if len(left[identity]) == len(right[identity]) == 1:
            pairs[left[identity][0]] = right[identity][0]
        else:
            review.append(dict(reason="ambiguous", before=left[identity], after=right[identity]))
    removed, added = sorted(old.keys() - pairs.keys()), sorted(new.keys() - set(pairs.values()))
    counts = dict(baseline=len(old), target=len(new), matched=len(pairs), removed=len(removed), added=len(added))
    if len(pairs) + len(removed) != len(old) or len(pairs) + len(added) != len(new):
        raise ValueError("entity conservation failed")
    before, after = edge_set(before_edges, pairs), edge_set(after_edges, {})
    matched = []
    for a, b in sorted(pairs.items()):
        one, two = old[a], new[b]
        # V1 has no IDL field arrays or launch metadata. Compare only shared semantic fields.
        keys = sorted(one["semantic"].keys() & two["semantic"].keys())
        def shared(row):
            result = {k: row["semantic"][k] for k in keys}
            if "message_type" in result:
                # V1 annotates payload format after the ROS type.
                result["message_type"] = result["message_type"].removesuffix(" (JSON)")
            return result
        old_fields, new_fields = shared(one), shared(two)
        changed = [k for k in keys if old_fields[k] != new_fields[k]]

        def facts(row, edges):
            return dict(semantic_fingerprint=fingerprint(shared(row)),
                        relation_fingerprint=fingerprint(sorted(e[1:] for e in edges if e[0] == b)),
                        evidence_fingerprint=row["evidence_fingerprint"], path=row["path"])
        x, y = facts(one, before), facts(two, after)
        x["changed_values"] = {k: old_fields[k] for k in changed}
        y["changed_values"] = {k: new_fields[k] for k in changed}
        old_owner = {e[2] for e in before if e[:2] == (b, "package")}
        new_owner = {e[2] for e in after if e[:2] == (b, "package")}
        if old_owner != new_owner:
            review.append(dict(reason="ownership_change", logical_entity_uid=b,
                               before=sorted(old_owner), after=sorted(new_owner)))
        matched.append(dict(logical_entity_uid=b, baseline_uid=a,
                            match_method="exact_uid" if a == b else "strong_key",
                            changed_fields=changed, semantic_changed=bool(changed),
                            relations_changed=x["relation_fingerprint"] != y["relation_fingerprint"],
                            evidence_changed=x["evidence_fingerprint"] != y["evidence_fingerprint"],
                            before=x, after=y))
    scope = [k for k in removed if old[k].get("comparison_scope") != "code"
             or old[k]["semantic"].get("interface_kind", "").endswith("_group")]
    counts.update(semantic_changed=sum(r["semantic_changed"] for r in matched),
                  relations_changed=sum(r["relations_changed"] for r in matched),
                  scope_change=len(scope), edges_added=len(after-before), edges_removed=len(before-after),
                  edges_retained=len(before & after))
    counts["unchanged"] = counts["matched"] - counts["semantic_changed"]
    return dict(counts=counts, matched=matched, removed=removed, added=added, scope_change=scope,
                migrations=migrations(old, new), manual_review=review,
                added_scope={key: "idl_or_endpoint" for key in added if new[key]["type"] == "ros_interface"},
                edges_added=[list(e) for e in sorted(after-before)],
                edges_removed=[list(e) for e in sorted(before-after)])


def risk_line(row):
    if "dependency" in row:
        return row["package"] + " → " + row["dependency"]
    if "service" in row:
        return (row["service"] + " · " + " / ".join(k.split(":")[-1] for k in row["providers"])
                + " · " + row["isolation"] + " " + row.get("switch", "") + " " + " ".join(row.get("remapped", []))).strip()
    if "setting" in row:
        return row["setting"] + "=" + str(row["default"])
    return "、".join(row["fields"]) + " [REDACTED]"


def reports(diff, risks, out):
    c = diff["counts"]
    pages = {}
    pages["_index"] = f"""# V1 → V3 审核总览

当前推荐仍为 {BASE}。目标 {diff['target_snapshot']} 为候选，审核后另行决定升格。

- [[实体差异]] · {c['baseline']} = {c['matched']} 匹配 + {c['removed']} 未对齐，{c['target']} = {c['matched']} 匹配 + {c['added']} 新增。
- [[关系差异]] · 保留 {c['edges_retained']}，新增 {c['edges_added']}，未重现 {c['edges_removed']}。
- [[迁移与分解]] · {len(diff['migrations'])} 条待判定，{len(diff['manual_review'])} 条身份或归属复核。
- [[风险与复核]] · {len(risks)} 条风险。详见目标 Machine/{DIFF}，未扫描分叉差异。
"""
    lines = ["# 实体差异", "", f"同键语义变化 {c['semantic_changed']}，关系变化 {c['relations_changed']}。"
             "仅比较两侧共有语义字段，证据路径与行号独立计算。V1 无 IDL 字段，不能推断字段初次引入时间。",
             "", "| 对齐实体 | 方法 | 语义变化 | 关系变化 |", "|---|---|---|---|"]
    for item in diff["matched"]:
        details = "、".join(f"{k} 由 {item['before']['changed_values'][k]} 改为 {item['after']['changed_values'][k]}"
                           for k in item["changed_fields"]).replace("|", "、")
        lines.append(f"| {item['logical_entity_uid']} | {item['match_method']} | "
                     f"{details or '无'} | {'是' if item['relations_changed'] else '否'} |")
    lines += ["", "## 待核对的旧代码实体", "", "未对齐不代表停用或删除。范围变化另见[[迁移与分解]]。", ""]
    lines += ["- " + k for k in diff["removed"] if k not in diff["scope_change"]]
    lines += ["", "## 新收录", ""]
    groups = defaultdict(list)
    for key in diff["added"]:
        groups[key.split(":")[2]].append(key.split(":")[-1])
    for kind, names in sorted(groups.items()):
        lines.append(f"- {kind}（{len(names)}） " + ("、".join(names) if kind in ("package", "node") else "逐项见机读差异"))
    pages["实体差异"] = "\n".join(lines)
    lines = ["# 关系差异", "", "关系按源、谓词、目标和限定条件去重。V1 的人工归属与分组边不自动转换为运行关系。",
             "", "| 谓词 | 新收录 | 未重现 |", "|---|---:|---:|"]
    plus, minus = (Counter(e[1] for e in diff[k]) for k in ("edges_added", "edges_removed"))
    lines += [f"| {p} | {plus[p]} | {minus[p]} |" for p in sorted(plus.keys() | minus.keys())]
    lines += ["", "## 关键关系复核", "", "以下为目标新增记录或旧记录未重现，需分别核对控制源、执行方和定位来源。", ""]
    for label, key in (("新增", "edges_added"), ("未重现", "edges_removed")):
        lines += [f"- {label} · {a} {p} {b}" for a, p, b, _ in diff[key]
                  if b.split(":")[-1] in ("/chassis/cmd", "/odom", "/fused_odom", "/execution/drive_cmd",
                                          "/execution/brake_cmd", "/execution/steering_cmd", "/charge_berth/state")]
    pages["关系差异"] = "\n".join(lines)
    lines = ["# 迁移与分解", "", "以下仅为人工复核候选。保留原 UID，未自动合并或推定重命名。", ""]
    for m in diff["migrations"]:
        lines.append(f"- {m['kind']} · {m['before']} → {', '.join(m['after']) or '未直接对齐'}（{m['evidence']}）")
    lines += ["", f"## 范围变化（{len(diff['scope_change'])}）", "",
              "非代码实体及旧接口组计入未对齐侧以守恒，保留 V1 上下文。新收录的 IDL 和细粒度端点不等于新开发。", ""]
    lines.extend("- " + k for k in diff["scope_change"])
    lines += ["", "## 身份与归属复核", ""]
    for item in diff["manual_review"]:
        if item["reason"] == "ownership_change":
            lines.append(f"- [ ] {item['logical_entity_uid']} 的所属包从 {', '.join(item['before'])} "
                         f"变为 {', '.join(item['after'])}，复核启动与维护责任。")
        else:
            lines.append("- [ ] " + dump(item))
    pages["迁移与分解"] = "\n".join(lines)
    lines = ["# 风险与复核", "", "逐项核对实际参数、唯一服务归属及部署依赖。静态证据不足以放行实车。"
             "互斥条件仅对相应入口生效，仿真与实车分入口不保证同一 ROS 图内隔离。", ""]
    sections = {"safety_default": "安全默认值", "service_collision": "跨实现同名服务",
                "sensitive_config": "已跟踪的敏感配置", "missing_runtime_dependency": "直接运行依赖缺口"}
    for kind, title in sections.items():
        lines += ["## " + title, ""]
        for item in risks:
            if item["kind"] == kind:
                details = risk_line(item)
                if kind == "service_collision":
                    label = {"mutually_exclusive": "同一入口互斥", "launch_override": "启动参数改写读头服务名",
                             "separate_real_sim_entries": "实车与仿真分入口", "unproven": "隔离待证"}
                    details = details.replace(item["isolation"], label[item["isolation"]])
                    if "default" in item:
                        details += "=" + str(item["default"])
                sources = item.get("entries") or [item.get("launch", item["path"])]
                lines.append(f"- [ ] {details} · {item['summary']} {'、'.join(sources)}")
        lines.append("")
    pages["风险与复核"] = "\n".join(lines)
    for name, body in pages.items():
        meta = dict(id=f"agv:graph-change:{BASE}__{diff['target_snapshot']}:{name}",
                    type="graph_change", baseline_snapshot=BASE, target_snapshot=diff["target_snapshot"],
                    change_kind="summary" if name == "_index" else name, status="candidate_pending_review",
                    review="generated", project="AGV", updated=diff["updated"])
        write(out / (name + ".md"), note(meta, body))


def generate(baseline_v1, target_machine, output_dir, updated):
    """Generate the V1 comparison and link its hash into the candidate manifest."""
    check_writable(output_dir)
    check_writable(target_machine)
    baseline = verify_baseline(baseline_v1)
    manifest = verify_machine(target_machine)
    diff = compare(rows(baseline_v1 / "entities.jsonl"), rows(target_machine / "entities.jsonl"),
                   rows(baseline_v1 / "relations.jsonl"), rows(target_machine / "relations.jsonl"))
    diff.update(baseline_snapshot=baseline["snapshot_id"], target_snapshot=manifest["snapshot_id"],
                updated=updated, review="generated", baseline_hash=baseline["snapshot_fingerprint"],
                target_hash=manifest["entities_fingerprint"])
    content = dump(diff) + "\n"
    reports(diff, rows(target_machine / "risks.jsonl"), output_dir)
    write(target_machine / DIFF, content)
    manifest["files"][DIFF] = sha(content.encode())
    write(target_machine / "manifest.json", dump(manifest, True) + "\n")
    return diff["counts"]


if __name__ == "__main__":
    cli(generate, "baseline-v1 target-machine output-dir updated")
