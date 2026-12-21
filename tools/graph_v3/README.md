# ROS 图谱候选快照与验收

在知识库根目录使用 Python 3.10+、PyYAML、Git 和 ripgrep。Python 模块只依赖标准库和 PyYAML。用 `python3` 或已指向它的 `python`。工具只读上游提交，不执行 ROS 程序。只有显式升格或回退会写入推荐指针。

## 复现三号车候选

先把 `ROS_REPO` 设为本地 `agv-push-robot-ackerman-new` 仓库路径。以下示例以 Bash 执行，日期固定为本次生成日期。用新暂存目录复核，避免改写已有审核记录。

```bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
T=tools/graph_v3
H=00_System/Graph_History
V=code-v3-b86c5818
B=code-v1-e8a1b3d
C=b86c581815f850c3acc51bd339d61b6c41476543
D=2026-12-21
STAGE=$(mktemp -d)
S="$STAGE/Snapshots/$V"
A="$STAGE/Changes/${B}__$V"
I="$STAGE/active_code_graph_index.json"
python3 "$T/extract_snapshot.py" --repo "$ROS_REPO" --ref "$C" \
  --snapshot-id "$V" --output-dir "$S" --created "$D" \
  --exclude-third-party-prefix src/behaviortree_cpp_v3
python3 "$T/diff_snapshots.py" --baseline-v1 "$H/Snapshots/code-v1" \
  --target-machine "$S/Machine" --output-dir "$A" --updated "$D"
python3 "$T/build_agent_index.py" --snapshot-machine "$S/Machine" --output "$I"
diff -r "$H/Snapshots/$V" "$S"
diff -r "$H/Changes/${B}__$V" "$A"
cmp 00_System/active_code_graph_index.json "$I"
```

- 提取器解析 `--ref` 的提交或标签，按树中 blob ID 读取内容。指定本次 V3 身份时同时校验完整提交和树哈希。包数含第三方包元数据。文件清单中 `group` 互斥，`test` 和 `third_party` 可重叠。排除项只登记路径、对象 ID 和分类。默认第三方前缀如上。
- 同一输入、日期和工具版本应生成同样的字节。重复提取认可清单内已校验的差异文件。不同内容拒绝覆盖。只有另建的暂存输出（路径不含 `Snapshots`）可显式指定 `--force` 重建，之后重跑差异和索引。不要向存档目录写入修订版。
- 差异工具先核验 V1 自身清单。按 UID、强键顺序一对一匹配，冲突转人工复核。未对齐数含范围变化。语义只比较共有字段，关系比较规范化端点、谓词与限定条件，行号与文件哈希归入证据。旧版缺少 IDL 字段，不能用本次对比推断字段引入时间。差异 JSON 写入候选 Machine 并登记哈希，五篇汇总写入独立 Changes 目录。
- 索引只读已校验的候选 Machine。节点键为可执行名去掉 Python 后缀，`ros_name` 为初始化名。接口字段按声明顺序，省略常量，服务用 `---` 分隔请求与响应。三条链按发起程序、话题或服务、接收程序列出。超声两支在实车入口互斥。仿真与工具也在静态清单中。索引必须小于 100,000 字节。
- 按默认参数、可静态解析的 C++ 调用、Python AST 和启动配置提取。动态表达式、运行时覆盖和同一程序多实例请结合 `extraction-warnings.jsonl` 回查源码。所有风险都需人工审核，不能据此确认部署或机械安全。

## 回归与全库验收

```bash
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tools/graph_v3/tests -v
python3 tools/graph_v3/validate_kb.py --vault . --v3-id code-v3-b86c5818
python3 tools/graph_v3/validate_kb.py --vault . --json
```

`--vault` 指向知识库 Git 工作树，`--v3-id` 默认使用本次候选。V1–V8 检查元数据、链接与 Canvas 端点、只读区哈希、实际检索范围、编码与敏感内容、指针、规模与差异、关键语义。任何失败返回非零值。V2 按同目录、库根、唯一文件名解析链接，冻结 Canvas 的重复边 ID 单独计数。V3 的保护摘要按初始工作树中七个只读区的相对路径排序，逐行计算文件 SHA-256、空格、星号、相对路径和 LF，最后对清单再取 SHA-256。V5 检查相对 HEAD 的变化、未跟踪文件及现行工具与产物，诊断只列位置与类型。

复核通过前，`current_snapshot` 保持 `code-v1-e8a1b3d`，V2 冻结，V3 为 candidate。

## Stage 3A 双区试点

需要本地标签 `kb-stage2-v3-candidate`。先核对分支 `chore/kb-stage3-pilot` 及干净工作树。在库根用 Bash 执行以下预览。

```bash
export PYTHONDONTWRITEBYTECODE=1
T=tools/graph_v3
H=00_System/Graph_History
M="$H/Snapshots/code-v3-b86c5818/Machine"
P=03_ROS/Interfaces/chassis-cmd.md,03_ROS/Nodes/steering_remote.md,03_ROS/Interfaces/odom.md
sync_args=(--vault . --v3-machine "$M" --registry "$H/v1_to_v3_identity_registry.yaml" --whitelist "$P")
python3 "$T/sync_ros_dual_zone.py" "${sync_args[@]}" --mode dry-run
```

`--whitelist` 接受逗号分隔的库内相对路径，或指向每行一个路径的 UTF-8 文件。同步器和验收器共用 `PILOT` 三页清单，调用时只能缩小范围。默认 `dry-run` 输出位置和 unified diff。预检会拒绝越界、链接、损坏或多组标记。首次插入在最后一个完整的二级标题“关联”之前，只有“关联 Package”时追加到文末。此后仅更新标记内部。先核对三号车静态关系、旧页人工备注与插入位置，再执行写入和复验。

```bash
python3 "$T/sync_ros_dual_zone.py" "${sync_args[@]}" --mode apply
python3 "$T/sync_ros_dual_zone.py" "${sync_args[@]}" --mode dry-run
python3 -m unittest discover -s tools/graph_v3/tests -v
python3 "$T/validate_kb.py" --vault . --v3-id code-v3-b86c5818
git diff --check
git status --short
```

- V3 要求每页复跑均为 `0 diff`。从标签原文独立执行首次插入后，整页必须与现状逐字节相同，包括原 YAML、标题位置、空行和人工区。仅在此检查通过后，用三页的原始字节参与旧 `SEALED` 校验，覆盖六个永久只读区和另外 64 页。V5 同时检查试点页和两份台账的编码及敏感内容。
- V6 仍要求 V1 推荐、V2 冻结、V3 待审，旧表述清单应为空。V7 用 V1 导出、V3 差异和两份 JSONL 逐条核对身份、原复核状态、候选、风险及提示。验收通过允许存在待审项。
- `v1_to_v3_identity_registry.yaml` 独立记录强键映射、职责范围、迁移和保留页。不要用候选改写旧 id。人工结论写入 `v3_review_ledger.yaml`，不要回填自动生成的差异页。A01–A10 是架构签审项，R 与 W 的编号对应风险和提示文件中的行序。`source_path` 与 `line` 指向具体证据。签审时保留来源字段，补充责任岗位、实施证据、`06_Test_Record/` 引用和签署信息，日期使用双引号包围的 YYYY-MM-DD。

## 推荐指针预演

```bash
python3 tools/graph_v3/promote_snapshot.py --vault . --mode dry-run
```

默认只读。输出 `missing`（审批参数）、`pending`（未闭环编号）和 `eligible`。架构项列为 `blocking`，28 条机器风险保留 `high`，12 条动态端点初始为 `warning`。高危和阻塞项必须有非空 `signoff_by`、有效 `signoff_date` 及明确的闭环状态（`closed`、`approved`、`accepted`、`resolved`、`signed_off` 或 `verified`）。状态和署名只记录人工裁定，不能替代实车证据。

Stage 3A 禁止在正式库升格。测试在临时副本验证拒绝、通过及回退。后续获批后，`--mode promote` 还须传入 `--approved-by` 和 `--decision-id`，工具在 `current.json` 留存 `previous_pointer` 并原子替换指针。`--mode rollback` 仅从本次升格状态恢复原指针，不依赖台账仍可读。脚手架不修改历史证据、导航或索引。正式切换前需另行同步导航、索引与 V6 验收口径。
