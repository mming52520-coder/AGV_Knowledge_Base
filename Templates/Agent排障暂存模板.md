---
id: "agv:inbox:{{title}}"
type: inbox_note
status: draft
review: unverified
project: AGV
agent: ""
code_ref: ""
updated: "{{date}}"
tags: [AGV, Inbox, 排障]
---

# {{title}}

## 触发任务

记录任务或问题编号、车辆、责任人和目标。填写 `agent` 和实测 `code_ref`（分支与提交），注明是否存在本地差异。

## 现象与复现

写明环境、启动入口、参数覆盖、前置条件、复现步骤、期望与实际结果。无法安全复现时，只记录已有观察和限制。

## 源码与日志证据

列出仓内相对路径、行号、时间窗、话题或服务、会话和样本序号。日志仅摘录必要片段，敏感值统一写 `[REDACTED]`。

## 根因判断

分别记录已验证事实、待证假设、反证和下一项验证。注明影响范围与未验证条件。

## 建议合入目标

注明目标排障卡或问题记录、关联版本与实验编号、建议验证人和验收条件。按 [[08_Bug_Database/Inbox/_index|暂存区审核流程]] 交接。
