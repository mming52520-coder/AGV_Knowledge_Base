---
id: "agv:system:graph-history-schema"
type: standard
status: active
review: verified
project: AGV
updated: 2026-07-14
tags: [AGV, Schema, 代码图谱, 版本]
---

# 图谱快照与差异 Schema

## 快照最小字段

```yaml
id: "agv:graph-snapshot:<snapshot_id>"
type: graph_snapshot
snapshot_id:
graph_version:
status: active
review: generated
vault_baseline_commit:
graph_schema_version:
extractor_version:
scope_id:
source_snapshot:
entities_fingerprint:
relations_fingerprint:
created:
```

## 差异最小字段

```yaml
id: "agv:graph-change:<baseline>__<target>:<entity_uid>"
type: graph_change
baseline_snapshot:
target_snapshot:
entity_uid:
change_kind:
before_fingerprint:
after_fingerprint:
changed_fields: []
breaking: false
match_method:
match_confidence:
review: generated
```

## 规范化规则

- 相对路径统一使用 `/`，不把盘符和文件修改时间写入身份哈希。
- 实体、关系和字段按稳定键排序后再计算 SHA-256。
- 空数组与缺失字段按 Schema 固定规则规范化。
- 关系键为 `(from_entity_uid, predicate, to_entity_uid, qualifiers)`。
- 扫描范围变化单列为 `scope_change`，不能误报成代码删除。

## 数量守恒

```text
V1 实体数 = matched + removed
V2 实体数 = matched + added
matched = unchanged + semantic_changed
renamed ⊆ matched
```

## 关联

- [[_index]]
- [[../Decisions/ADR-002-代码图谱快照与增量差异]]

## 现行实现字段兼容说明

- 已生成的 V2 差异产物用 `logical_entity_uid` 表示逻辑实体身份。它与 [[../../Templates/代码图谱差异模板|差异模板]] 的 `entity_uid` 等价，不能与快照实例 ID 混用。读取时兼容两种拼写，若同一记录中两值冲突，保留原值并提交人工复核。
- `updated` 统一采用带双引号的 ISO 日期字符串 `"YYYY-MM-DD"`。模板写作 `updated: "{{date}}"`，实例化后例如 `updated: "2026-12-21"`，避免 YAML 加载器将其转换为日期对象。
- Stage 2 在提取和校验入口统一字段映射与日期类型。保留已冻结 V2 的原始字段、指纹和文件，不回写历史证据。
