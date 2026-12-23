---
type: index
status: active
updated: "2026-12-21"
tags: [AGV, 项目]
---

# AGV 项目

## 入口

- [[AGV系统总览]]
- [[车辆版本图谱]]
- [[AGV知识图谱.canvas|AGV 知识图谱 Canvas]]

```dataview
TABLE type AS 类型, status AS 状态, review AS 复核
FROM "01_Project_AGV"
WHERE file.name != "_index"
SORT file.name ASC
```

- [[../知识库首页|返回知识库首页]]

## 现行实车基线补充（`test@b86c5818`）

- [[车辆与代码演进时间线]] 汇总三号车实车代码的 S1–S9 演进、现行包名与历史分叉。`03_ROS/` 保留 V1 逻辑基线，旧 V2 已冻结。V3 候选快照（`code-v3-b86c5818`）已提取待审，[[../00_System/Graph_History/当前推荐快照|推荐指针仍为 V1]]。
- 修改前先查 [[../05_Control/控制权仲裁]] 的现行补充，再按 [[../08_Bug_Database/_index|排障卡]] 回到目标 ROS 仓核对源码与实车参数。
