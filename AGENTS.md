# AGV Knowledge Base Rules

## Purpose

This repository is the engineering knowledge base for mobile robot R&D. Windows Obsidian is the primary authoring environment; Ubuntu Codex and ROS workspaces consume and update Markdown through Git.

## Before editing

1. Run `git status`.
2. If the worktree is clean, run `git pull --ff-only`.
3. If the worktree is dirty or branches have diverged, stop and report the state. Do not stash, reset, rebase, merge, or discard changes automatically.
4. Read the relevant existing notes before creating a new one.

## Content model

- Organize project work by stable role responsibility, not only by temporary functional modules.
- Keep management-platform front-end and back-end work separate from the Algorithm role.
- Preserve traceability between project/task/daily report/file/version, responsible person, status, experiment or issue number, attachment path, review or acceptance conclusion, and remarks.
- Use the lifecycle: task intake -> scheme/preparation -> development or debugging experiment -> test verification -> issue closure -> version release -> archive.
- Prefer explicit Obsidian internal links to duplicate explanations.

## File rules

- Use UTF-8 Markdown and LF line endings.
- Do not create names that differ only by letter case.
- Avoid Windows reserved names, trailing spaces or dots, and these characters: `< > : " / \\ | ? *`.
- Windows owns `.obsidian` configuration. Ubuntu agents should not edit `.obsidian` unless explicitly requested.
- Do not commit `.obsidian/plugins`, plugin `data.json`, workspace state, secrets, ROS bags, logs, or build outputs.
- Put large attachments under review before adding them to Git; use Git LFS only after explicit approval.

## Knowledge graph evolution

- Treat `00_System/Graph_History/Snapshots/*` as immutable version evidence. Generate a new snapshot and a separate `Changes/<baseline>__<target>` comparison; never overwrite an older snapshot.
- Keep `03_ROS` as the stable logical-entity layer. Version-instance pages under a snapshot are generated views and must not silently replace those logical pages.
- Preserve stable `entity_uid` values only when strong keys match. Record decomposition, replacement, removal and ownership changes explicitly; do not infer a rename from name similarity alone.
- Engineering-material matches must keep `match_probability` separate from `implementation_evidence`. Proposals, textbooks and different vehicle models are reference evidence, not proof that current code implements a feature.
- A snapshot from a dirty or untracked code worktree remains a review candidate even when its extraction is validated. Promote the current pointer only after the source state is reproducible and the diff has been reviewed.
- Run the graph generators and their validators before staging. Report unresolved links, extraction limitations, risk records and source-state drift.

## Git rules

- One logical change per commit.
- Use descriptive messages such as `docs: add dual-magnetic navigation test record`.
- Review `git diff --staged` and scan for secrets before committing.
- Never use force push, `git reset --hard`, or `git clean -fd`.
- Do not edit the same note concurrently on Windows and Ubuntu.
- After completing a coherent change, commit and push promptly.

## Multi-Agent Context Routing & Authority Tiers（权威分级与默认读序）

按任务先读 L1，再用 L2 核对实体和资料。L3 只提供待核线索。图谱版本与实车代码的读序见下文。

| 级别 | 首选入口 | 使用边界 |
|---|---|---|
| L1 人工策展与排障 | `01_Project_AGV/`、`02_Hardware/`、`04_Navigation/`、`05_Control/`、`08_Bug_Database/Runbooks/` | 先核对车辆、版本和适用条件。总览中保留的 V1 段落只描述历史基线 |
| L2 逻辑实体与资料证据 | `03_ROS/`、`11_Engineering_Materials/` | `03_ROS/` 仍是 V1 稳定逻辑层，保留跨车、硬件及人工复核备注。按 ADR-001 分开读取 `match_probability` 和 `implementation_evidence`，匹配概率不能证明代码已实现 |
| L3 并发暂存 | `08_Bug_Database/Inbox/` | 只收集未复核记录，进入正式结论前须经审核 |

`.rgignore` 默认屏蔽 `00_System/Graph_History/Tools/`、`00_System/Graph_History/Snapshots/*/Entities/`、`00_System/Graph_History/Snapshots/*/Machine/`、`00_System/Graph_History/Snapshots/*/*.jsonl`、`00_System/Graph_History/Changes/*/Entities/` 和 `11_Engineering_Materials/_data/`。非版本回溯任务严禁主动展开。先查 `current.json`、ADR 和差异或风险汇总。`.obsidian/` 由 Windows 独占维护。

Stage 1 禁止手改、移动或删除 `.obsidian/`、`00_System/Graph_History/` 下的 `Tools/`、`Snapshots/`、`Changes/` 以及 `03_ROS/` 和 `11_Engineering_Materials/` 中的文件。按 ADR-002 保留快照与差异证据，后续版本另建目录。

## Active Code Truth Rule（代码真相源红线）

本库用于架构导航、识别既有风险和定位排障入口。改代码前必须回到目标 ROS 仓核对提交、工作树、真实源码、接口和启动参数，最终以目标源码为准。实车部署和验收结论另需运行证据。

- 三号车现行代码锚点为 `agv-push-robot-ackerman-new` 的 `test@b86c5818`，完整提交 `b86c581815f850c3acc51bd339d61b6c41476543`，日期 2026-12-20。V3 已提取待复核，图谱仍采用 `code-v1-e8a1b3d`。
- `code-v2-aef23b8c-wt-03fcd3118087` 已冻结为分叉历史候选，禁止升格到 `03_ROS/`。严禁把其中的 `agv_bringup`、`agv_safety`、`agv_decision`、`agv_perception`、`agv_state_estimation`、`agv_telemetry`、`agv_legacy` 当作现行包名写入新代码。

查询最新三号车（`test@b86c5818`）包、节点、话题或服务的上下游时，优先读取 `00_System/active_code_graph_index.json`（candidate），改动代码前以真实源码为准。

## Standard Workflows for Coding & Troubleshooting（写码与排障标准链路）

1. 写码先查 `00_System/Graph_History/current.json` 的图谱指针与代码锚点，再读 `01_Project_AGV/车辆与代码演进时间线.md` 及 `05_Control/` 确认分层和控制权边界。查 `08_Bug_Database/Runbooks/` 的已知问题，回目标 ROS 仓追踪调用、配置及测试后再修改。
2. 排障先用 `08_Bug_Database/_index.md` 定位 `08_Bug_Database/Runbooks/` 的对应卡。对照 `02_Hardware/` 与 `11_Engineering_Materials/Matches/`，特别核查 M013 接线、M016 波特率、M027 型号与缩放。以源码和运行时状态定位异常，将新发现写入 `08_Bug_Database/Inbox/`。
3. 证据只记录仓内相对路径和脱敏片段。账号、密码、网络端点、令牌、私钥及本机路径的实际值统一写成 `[REDACTED]`。

## Concurrent Multi-Agent Write Policy（多 Agent 并发写隔离）

多 Agent 并行时禁止同时修改 L1/L2 已有正文。新排障结论、源码漂移告警和实验记录统一按 Append-only 方式使用 `Templates/Agent排障暂存模板.md`，每条在 `08_Bug_Database/Inbox/` 新建独立文件。

文件名使用 `YYYY-MM-DD_<agent>_<ascii-kebab-topic>.md`。主题用小写 ASCII 字母、数字和连字符。遇到同名文件时为主题追加区分后缀，禁止覆盖或改写他人的记录。审核人按 `08_Bug_Database/Inbox/_index.md` 的流程串行合入正式页面。

## Completion

Report changed notes, verification performed, unresolved links, conflicts, large files, and any action still required from the user.
