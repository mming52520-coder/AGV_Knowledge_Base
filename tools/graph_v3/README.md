# ROS 图谱候选快照与验收

在知识库根目录使用 Python 3.10+、PyYAML、Git 和 ripgrep。Python 模块只依赖标准库和 PyYAML。用 `python3` 或已指向它的 `python`。工具只读上游提交，不执行 ROS 程序。Stage 3C 正式库冻结 V1 指针、导航、索引及全部 67 个 ROS 文件。写入演练仅用隔离副本。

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

需要本地标签 `kb-stage2-v3-candidate`。Stage 3A 基线为 `kb-stage3a-pilot`。在 `chore/kb-stage3b-prep` 上只读复跑。在库根用 Bash 执行以下预览。

```bash
export PYTHONDONTWRITEBYTECODE=1
T=tools/graph_v3
H=00_System/Graph_History
M="$H/Snapshots/code-v3-b86c5818/Machine"
P=03_ROS/Interfaces/chassis-cmd.md,03_ROS/Nodes/steering_remote.md,03_ROS/Interfaces/odom.md
sync_args=(--vault . --v3-machine "$M" --registry "$H/v1_to_v3_identity_registry.yaml" --whitelist "$P")
python3 "$T/sync_ros_dual_zone.py" "${sync_args[@]}" --mode dry-run
```

`--whitelist` 接受逗号分隔的库内相对路径，或指向每行一个路径的 UTF-8 文件。同步器和验收器共用 `PILOT` 三页清单，调用时只能缩小范围。默认 `dry-run` 输出位置和 unified diff。预检会拒绝越界、链接、损坏或多组标记。首次插入在最后一个完整的二级标题“关联”之前，只有“关联 Package”时追加到文末。此后仅更新标记内部。先核对三号车静态关系、旧页人工备注与插入位置，本阶段仅执行复验。

```bash
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tools/graph_v3/tests -v
python3 tools/graph_v3/validate_kb.py --vault . --v3-id code-v3-b86c5818
git diff --check
git status --short
```

- V3 要求每页复跑均为 `0 diff`。从标签原文独立执行首次插入后，整页必须与现状逐字节相同，包括原 YAML、标题位置、空行和人工区。仅在此检查通过后，用三页的原始字节参与旧 `SEALED` 校验，覆盖六个永久只读区和另外 64 页。V5 同时检查试点页和两份台账的编码及敏感内容。
- V6 仍要求 V1 推荐、V2 冻结、V3 待审，旧表述清单应为空。V7 用 V1 导出、V3 差异和两份 JSONL 逐条核对身份、原复核状态、候选、风险及提示。验收通过允许存在待审项。
- `v1_to_v3_identity_registry.yaml` 独立记录强键映射、职责范围、迁移和保留页。不要用候选改写旧 id。人工结论写入 `v3_review_ledger.yaml`，不要回填自动生成的差异页。A01–A10 是架构签审项，R 与 W 的编号对应风险和提示文件中的行序。`source_path` 与 `line` 指向具体证据。签审时保留来源字段，补充责任岗位、实施证据、`06_Test_Record/` 引用和签署信息，日期使用双引号包围的 YYYY-MM-DD。

## Stage 3B 只读扩面

在库根执行。`--preview-extra-paths` 接受空格或逗号分隔的库内路径，可单独使用，也可与 `--whitelist` 同用。候选必须在已校验的强键匹配与身份登记中。仅限 `dry-run`，正式库还须显式加 `--read-only-preview`。临时副本可省略该标志。两个参数均不能与 `apply` 同用。

```bash
export PYTHONDONTWRITEBYTECODE=1
T=tools/graph_v3
H=00_System/Graph_History
V=code-v3-b86c5818
python3 "$T/sync_ros_dual_zone.py" --vault . --mode dry-run --read-only-preview \
  --v3-machine "$H/Snapshots/$V/Machine" --registry "$H/v1_to_v3_identity_registry.yaml" \
  --preview-extra-paths 03_ROS/Interfaces/{battery-h56br-status,chassis-state,gps-fix-json}.md
```

`apply` 仍仅接受三页 PILOT 或其子集。先核整批计划的 SHA-256，再逐页写同目录临时文件、flush、fsync，关闭后保留原权限，复核目标指纹并用 `os.replace` 替换。异常清理临时文件，零差异不写。Stage 3C 在内存保留原文与写入前后摘要。某页替换失败时按逆序恢复已写页，向标准错误逐页报告 `restored` 或 `rollback failed`，保留原始异常。外部编辑导致摘要不符时拒绝覆盖该页，继续尝试其他页。进程被强制终止时内存备份会丢失。禁止 Windows 和 Ubuntu 同时编辑。

## Stage 3C 验收

基线为 `kb-stage3b-prep`。`--group-by-role` 默认关闭，仅限 `dry-run`。从已校验的 Machine 取所属包角色，按 `core_real`、`compat` 与 `sim_or_debug` 拆分话题两端。启用后会改变两个试点话题的标题，节点页不变。三页默认必须全部 `0 diff`。预览与核查依据见 [[../../00_System/Graph_History/Stage3C_证据门禁与动态端点核查稿]]。

```bash
export PYTHONDONTWRITEBYTECODE=1
T=tools/graph_v3
H=00_System/Graph_History
V=code-v3-b86c5818
P=03_ROS/Interfaces/chassis-cmd.md,03_ROS/Nodes/steering_remote.md,03_ROS/Interfaces/odom.md
preview=(python3 "$T/sync_ros_dual_zone.py" --vault . --mode dry-run \
  --v3-machine "$H/Snapshots/$V/Machine" --registry "$H/v1_to_v3_identity_registry.yaml")
"${preview[@]}" --whitelist "$P"
"${preview[@]}" --group-by-role --read-only-preview \
  --preview-extra-paths 03_ROS/Interfaces/{battery-h56br-status,chassis-state,gps-fix-json}.md
python3 -m unittest discover -s tools/graph_v3/tests -v
python3 "$T/validate_kb.py" --vault . --v3-id "$V"
python3 "$T/promote_snapshot.py" --vault . --mode dry-run --require-registry-reviewed
python3 "$T/promote_snapshot.py" --vault . --mode dry-run --require-registry-reviewed --as-of 2026-12-22
git diff --check
git status --short
```

本轮预期 V1–V8 通过，V7 显示 `open=50`、`pending_gate=42`，`pending_w` 依次为 W01、W05、W09、W10。计数按签审证据实时计算。继续执行下文五文件副本演练，核对切换、回退后两次验收及全副本清单。

## 签审预检

```bash
python3 tools/graph_v3/promote_snapshot.py --vault . --mode dry-run
python3 tools/graph_v3/promote_snapshot.py --vault . --mode dry-run --require-registry-reviewed
```

- 预检结果包含 `as_of`、`missing`、`pending`、`registry_pending` 和 `eligible`。预检成功仅表示工具完成检查，升格资格看 `eligible`。A01–A10 为 blocking，R01–R28 与 W01、W05、W09、W10 为 high，其余 W 保持 warning。若将四项降回 warning，台账校验会失败。
- `closed`、`approved`、`resolved`、`signed_off`、`verified` 及兼容的 `accepted` 均要求非占位 `signoff_by`、合法 `signoff_date` 和 `verification_record_ref`。后者使用相对库根的 Markdown 文件名（`.md` 或 `.markdown`），拒绝越界、目录、符号链接、占位符和直接附件。原始附件从记录中链接，优先在 `06_Test_Record/` 记录车辆、版本、数据和结论。
- 证据 frontmatter 的 `type` 限 `test`、`issue`、`decision`、`review_record`，`status` 限 `passed`、`closed`、`verified`、`completed`。空值、缺项、重复键、草稿、计划单及失败记录均不通过。正文应有实质内容和逐项独立的 `ledger_id`。例如同一报告正文分别写明 `R01` 与 `W01` 的结果可以共用。仅列编号、仅在 YAML 或 HTML 注释列号、以 `R010` 代替 `R01` 均无效。V7 对声称闭环但缺证的阻塞项报错。此检查只绑定文档与编号，逐项结论仍由责任人核实。
- `accepted_risk` 允许 `verification_record_ref: null`，要求非占位的签署人、签署日、`risk_acceptance_reason`、`scope_limit` 和 `expiry_date`。日期均用双引号包围的 YYYY-MM-DD。到期日须大于等于签署日和核查日两者中的较晚日期，当日有效。`--as-of YYYY-MM-DD` 可重放指定核查日，默认使用 UTC 当天。V7 始终按 UTC 当天验收。
- 默认单列 steering_remote 归属、trajectory_recorder 拆包、odometer 替换。加 `--require-registry-reviewed` 后，缺项会阻断资格和副本切换。每项须对应原始差异，填写明确闭环的 `review_status`、`reviewer`、`review_date`、`vehicle_scope` 和 `decision_note`。保留机读 `review`。
- 整体审批还需要 `--approved-by` 和 `--decision-id`。工具无法认证人员、审批权限或实测真伪。正式决议须由责任人另核权限、复核分工、适用范围、附件、同版本全量验收及决议归档。不得用演练结果代签。旧 `promote` 与 `rollback` 仅供临时副本单指针回归，输出 `legacy_test_only=true`，不同步其他入口。正式五文件发布入口尚未开放，须全部阻塞项真实闭环并另立决议。

## 五文件切换与回退演练

`bundle-dry-run` 只列计划和未决项。`bundle-apply` 与 `bundle-rollback` 要求 `--target-vault` 是系统临时目录下独立副本，不能指向源库、其子目录或链接工作树。用源库脚本执行，避免复制源库的 `.git` 指针。演练允许保留未关闭台账，指针标明 `rehearsal`，无审批人或决议写入。正式库始终用默认 `--expect-current code-v1-e8a1b3d`。

下例在库根用 Bash 启动。临时本地克隆保留 Stage 2 标签，复制本阶段未提交的修改及新增文件，以便 V3 与 V5 按真实内容验收。退出自动清理。

```bash
export PYTHONDONTWRITEBYTECODE=1
python3 - <<'PY'
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

def run(*args):
    subprocess.run(["python3", "tools/graph_v3/" + args[0], *args[1:]], check=True)

def inventory(root):
    return {p.relative_to(root): hashlib.sha256(p.read_bytes()).digest()
            for p in root.rglob("*") if ".git" not in p.relative_to(root).parts and p.is_file()}

with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "vault"
    subprocess.run(["git", "clone", "-q", "--local", "--no-hardlinks", ".", copy], check=True)
    subprocess.run(["bash", "-eo", "pipefail", "-c",
                    'git ls-files -z --modified --others --exclude-standard | '
                    'tar --null -T - -cf - | tar -xf - -C "$COPY"'],
                   env=dict(os.environ, COPY=str(copy)), check=True)
    args = ["promote_snapshot.py", "--vault", ".", "--target-vault", str(copy), "--mode"]
    original = inventory(copy)
    run(*args, "bundle-dry-run")
    run(*args, "bundle-apply")
    run("validate_kb.py", "--vault", str(copy), "--expect-current", "code-v3-b86c5818")
    run(*args, "bundle-rollback")
    assert inventory(copy) == original
    run("validate_kb.py", "--vault", str(copy))
PY
```

切换前核对源库与副本的五份字节。副本 `00_System/Graph_History/bundle_rollback_manifest.json` 独占保存原始 UTF-8 文本和前后摘要。依次更新 `当前推荐快照.md`、图谱历史 `_index.md`、`研发图谱工作台.md`、`00_System/active_code_graph_index.json`，最后替换 `current.json`。索引仅变 `meta.snapshot_status`，V6 核对五个入口，V7 仍以候选 Machine 重建比对图数据。V2 冻结项保留。

清单每项保存 `text`、`sha256`、`after_sha256` 和 `tool_version`。多文件写入中途报错会尝试恢复。若进程中断，可用同一副本重跑 `bundle-rollback`。回退先核五个固定路径和原文摘要，只接受原文字节或与演练后摘要匹配的内容，再逆序逐文件原子恢复。工具版本用于追溯，回退不重新生成文案。意外改动会阻止覆盖，保留清单供核对。全部逐字节复原后才移除清单。
