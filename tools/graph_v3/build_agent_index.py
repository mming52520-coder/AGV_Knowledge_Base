"""Compact, deterministic adjacency view. No runtime or promotion authority."""
from collections import defaultdict

from common import PREDICATES, cli, dump, rows, uid, verify_machine, write
from diff_snapshots import risk_line

CHAINS = {
    "control": [
        ("control_mode_manager", "/motion_arbiter/request_mode", "motion_arbiter"),
        ("path_follow_controller", "/agv/intent/auto", "motion_arbiter"),
        ("agv_mqtt_bridge", "/remote_motion_target", "remote_controller"),
        ("remote_controller", "/agv/intent/remote", "motion_arbiter"),
        ("motion_arbiter", "/chassis/cmd", "execution_supervisor"),
        ("execution_supervisor", "/execution/drive_cmd", "chassis_bridge"),
        ("execution_supervisor", "/execution/steering_cmd", "steering_remote"),
        ("execution_supervisor", "/execution/brake_cmd", "electric_brake_node"),
    ],
    "mission_berth": [
        ("auto_work_mission_manager", "/auto_work/state", "mission_fsm"),
        ("mission_fsm", "/agv/mission/navigation_goal", "staged_navigation_manager"),
        ("staged_navigation_manager", "/agv/decision/mission_phase", "trajectory_task_manager"),
        ("trajectory_task_manager", "/agv/task/segment_state", "path_follow_controller"),
        ("auto_work_mission_manager", "/auto_work/state", "charge_berth_coordinator"),
        ("charge_berth_coordinator", "/charge_berth/state", "auto_work_mission_manager"),
    ],
    "perception_localization": [
        ("mixed_ultrasonic_node", "/agv/perception/ultrasonic_state", "motion_arbiter"),
        ("dyp_ultrasonic_node", "/agv/perception/ultrasonic_state", "motion_arbiter"),
        ("imu_driver", "/agv/perception/imu_state", "odometry_localization"),
        ("drive_feedback_odom", "/drive_feedback_state", "odometry_localization"),
        ("odometry_localization", "/odom", "execution_supervisor"),
        ("odometry_localization", "/fused_odom", "agv_mqtt_bridge"),
    ],
}


def connected(nodes, a, topic, b):
    return any(topic in nodes.get(a, {}).get(send, []) and topic in nodes.get(b, {}).get(receive, [])
               for send, receive in (("publishes", "subscribes"), ("calls_services", "provides_services")))


def build(manifest, entities, edges, risks):
    packages, nodes, interfaces, endpoints = {}, {}, {}, {}
    for e in entities:
        s = e["semantic"]
        if e["type"] == "ros_package":
            packages[s["name"]] = dict(role=s["role"], nodes=[], depends_on=s["depends_on"])
        elif e["type"] == "ros_node":
            key = uid(e).split(":")[-1]
            nodes[key] = dict(package=s["package"], source=e["path"], ros_name=s["ros_name"],
                              tags=s["tags"], **{p: [] for p in PREDICATES})
        elif s["interface_kind"] in ("msg", "srv"):
            # Field names in wire order. Preserve the request/response delimiter.
            names = [f.split()[-1] for f in s["fields"] if "=" not in f]
            interfaces[s["ros_name"]] = dict(kind=s["interface_kind"], fields=names)
        else:
            endpoints[uid(e)] = s
    for name, node in nodes.items():
        packages[node["package"]]["nodes"].append(name)
    peers = defaultdict(lambda: defaultdict(set))
    for edge in edges:
        pred = edge["predicate"]
        if pred not in PREDICATES:
            continue
        key = edge["from_logical_entity_uid"].split(":")[-1]
        s = endpoints[edge["to_logical_entity_uid"]]
        nodes[key][pred].append(s["ros_name"])
        peers[s["message_type"]][pred].add(key)
    for typ, info in interfaces.items():
        info.update({pred: sorted(names) for pred, names in peers[typ].items()})
    chains = {kind: [list(edge) for edge in path if connected(nodes, *edge)] for kind, path in CHAINS.items()}
    meta = {k: manifest[k] for k in ("schema_version", "snapshot_id", "snapshot_status", "source_repo",
                                     "source_branch", "source_commit", "source_tree", "scale_summary")}
    meta.update(generated_at=manifest["created"], updated=manifest["updated"],
                scope="静态候选，节点键为可执行名（去 .py），含仿真与调试。实车改动前回查源码与启动覆盖。",
                edge_order=["source", "topic_or_service", "target"])
    active = [dict(kind=r["kind"], subject=risk_line(r), path=r["path"], summary=r["summary"]) for r in risks]
    return dict(meta=meta, packages=packages, nodes=nodes, interfaces=interfaces, key_chains=chains, active_risks=active)


def index(snapshot_machine, output):
    """Write a single candidate index of fewer than 100,000 bytes."""
    data = build(verify_machine(snapshot_machine), *(rows(snapshot_machine / (name + ".jsonl"))
                 for name in ("entities", "relations", "risks")))
    content = dump(data) + "\n"
    size = len(content.encode())
    if size >= 100000:
        raise ValueError(f"index too large ({size})")
    write(output, content)
    return dict(bytes=size, chains={k: len(v) for k, v in data["key_chains"].items()})


if __name__ == "__main__":
    cli(index, "snapshot-machine output")
