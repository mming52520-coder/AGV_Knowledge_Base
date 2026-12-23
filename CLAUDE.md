# AGV 知识库协作入口

本仓库所有规则与路由契约完全遵循 [[AGENTS|AGENTS.md]]。开始任务前执行以下五条红线。

1. **先读 `AGENTS.md`**，核对 Git 状态、同步要求、L1/L2/L3 读序与任务边界。
2. **遵守 `.rgignore`**。非版本回溯任务不得主动展开工具、历史实体、机读快照和原始资料区。优先读取 `00_System/Graph_History/current.json`、ADR 与汇总。
3. **核实代码版本**。三号车实车基线为 `agv-push-robot-ackerman-new` 的 `test@b86c5818`。修改前回目标仓读源码。图谱仍为 V1，旧 V2 已冻结，禁止升格或沿用其分叉包名，V3 已提取待复核。
4. **严禁手改只读区**。保护 `.obsidian/`、`00_System/Graph_History/` 下的 `Tools/`、`Snapshots/`、`Changes/` 以及 `03_ROS/`、`11_Engineering_Materials/`。
5. **并发排障只追加**。禁止并行修改 L1/L2 正文。使用 [[Templates/Agent排障暂存模板]] 在 `08_Bug_Database/Inbox/` 新建独立文件，脱敏后按 [[08_Bug_Database/Inbox/_index|审核流程]] 合入。

查询最新三号车（`test@b86c5818`）包、节点、话题或服务的上下游时，优先读取 `00_System/active_code_graph_index.json`（candidate），改动代码前以真实源码为准。
