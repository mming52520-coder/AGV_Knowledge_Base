---
id: "agv:inbox:index"
type: index
status: active
review: verified
project: AGV
updated: "2026-12-21"
tags: [AGV, Inbox, 排障]
---

# 排障暂存区

这里是 L3 线索区。并发排障发现、源码漂移告警和实验记录先在此留证。未经审核的记录不能作为修改代码、解除安全限制或确认实车验收的依据。

## 并发写入

1. **Append-only，逐条新建。** 多 Agent 并行期间不改 L1/L2 已有正文，不共写同一笔记，不编辑他人记录或本索引。
2. 使用 [[../../Templates/Agent排障暂存模板]]。文件名为 `YYYY-MM-DD_<agent>_<ascii-kebab-topic>.md`，例如 `2026-12-21_codex_front-echo-zero.md`。替换占位符，主题仅用小写 ASCII 字母、数字与连字符。同名时追加主题后缀，不覆盖原文。
3. 填写唯一 `id`、`agent`、`code_ref`、任务编号与复现条件，保留 `type: inbox_note`、`status: draft`、`review: unverified`。路径相对所属仓库，敏感值一律 `[REDACTED]`。补证或更正另建笔记，链接前一条。
4. 新记录只写建议合入目标。先读 [[../Runbooks/合规脱敏与配置边界检查卡]]，不要复制未经处理的设备日志或地址。

## 从线索到正式记录

- 由一位审核人串行核对车辆、代码版本、实际入口、复现证据与反例。涉及安全的结论须明确实测范围和未验证项。
- 可复用的诊断步骤合入 [[../_index|Runbooks 排障卡]]。独立缺陷按 [[../../Templates/问题记录模板]] 建立正式问题，保留负责人、关联版本、修复与验证结论。
- 审核通过并完成合入后，由正式 `runbook` 或 `issue` 页面双链回指原始 Inbox 记录，注明合入结论。未通过或缺证时不建立这种确认反链，保留待整理状态。原始记录保持不变。

## 待整理

下表筛选尚无正式排障卡或问题记录回指的未复核笔记。反链仅表示已纳入正式跟踪，缺陷关闭仍以问题页的验证结论为准。

```dataview
TABLE agent AS 记录者, code_ref AS 代码版本, updated AS 更新日期, review AS 复核
FROM "08_Bug_Database/Inbox"
WHERE type = "inbox_note" AND review = "unverified"
  AND length(filter(file.inlinks, (src) => src.type = "runbook" OR src.type = "issue")) = 0
SORT updated ASC, file.name ASC
```

[[../_index|返回问题库]] · [[../../知识库首页|返回知识库首页]]
