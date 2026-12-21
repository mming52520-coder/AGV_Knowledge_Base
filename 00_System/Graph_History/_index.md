---
id: "agv:index:graph-history"
type: "index"
status: "active"
review: "verified"
candidate_status: "candidate_pending_review"
candidate_review: "generated"
project: "AGV"
updated: "2026-12-21"
tags: ["AGV", "代码图谱", "快照", "差异"]
current_snapshot: "code-v1-e8a1b3d"
current_status: "active"
candidate_snapshot: "code-v3-b86c5818"
recommendation_status: "v1_active_v3_pending_review"
snapshot_status: "candidate_extracted_pending_review"
frozen_snapshot: "code-v2-aef23b8c-wt-03fcd3118087"
frozen_status: "superseded_diverged"
---

# 代码图谱版本与差异

## 当前指针

- 当前推荐：[[00_System/Graph_History/Snapshots/code-v1/V1基线说明|code-v1-e8a1b3d]]
- 已冻结的分叉历史候选（`superseded_diverged`） · [[00_System/Graph_History/Snapshots/code-v2-aef23b8c-wt-03fcd3118087/V2快照说明|code-v2-aef23b8c-wt-03fcd3118087]]
- 对比：[[00_System/Graph_History/Changes/code-v1-e8a1b3d__code-v2-aef23b8c-wt-03fcd3118087/_index|V1 → V2 差异总览]]
- 指针说明：[[00_System/Graph_History/当前推荐快照|当前推荐快照]]

V1 保持不可变；V2 使用独立快照实例页，不覆盖现有 `03_ROS` 页面。

## V3 候选审核 · test@b86c5818

推荐图谱保持 `code-v1-e8a1b3d`（active）。V2 已冻结为 `superseded_diverged`。V3 为 `candidate_pending_review`，未经批准不得升格。

- [[00_System/Graph_History/Snapshots/code-v3-b86c5818/V3快照说明|V3 候选快照]] · 27 包、65 个节点程序、52 条消息、31 个服务定义，含仿真与调试程序。
- [[00_System/Graph_History/Changes/code-v1-e8a1b3d__code-v3-b86c5818/_index|V1 → V3 差异总览]] · 20 个实体匹配，72 个未对齐（含 38 个范围变化）。旧页继续保留。
- [[00_System/Graph_History/Changes/code-v1-e8a1b3d__code-v3-b86c5818/风险与复核|风险与复核]] · 28 条静态风险，重点核对制动、传感器零值、服务归属、运行依赖与配置分发。
- 三号车查询先读 `00_System/active_code_graph_index.json`（candidate）。改代码前回查目标仓提交、源码和实际参数。

## 快照

```dataview
TABLE snapshot_id AS 快照, source_snapshot AS 源码哈希, status AS 状态
FROM "00_System/Graph_History/Snapshots"
WHERE type = "graph_snapshot"
SORT file.name ASC
```

## 差异

```dataview
TABLE baseline_snapshot AS 基线, target_snapshot AS 目标, change_kind AS 类型, review AS 复核
FROM "00_System/Graph_History/Changes"
WHERE type = "graph_change"
SORT file.name ASC
```

## 规范

- [[图谱快照与差异Schema]]
- [[../Decisions/ADR-002-代码图谱快照与增量差异]]

- [[../../研发图谱工作台|返回研发图谱工作台]]
