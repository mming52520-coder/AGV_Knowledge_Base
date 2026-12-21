# ROS 图谱候选快照与验收

在知识库根目录使用 Python 3.10+、PyYAML、Git 和 ripgrep。Python 模块只依赖标准库和 PyYAML。用 `python3` 或已指向它的 `python`。命令不操作上游工作树、不执行 ROS 程序，也不更新推荐指针。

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
