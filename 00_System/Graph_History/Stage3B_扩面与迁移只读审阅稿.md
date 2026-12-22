---
id: "agv:graph:stage3b-preview"
type: review
status: draft
review: generated
project: AGV
baseline_snapshot: "code-v1-e8a1b3d"
target_snapshot: "code-v3-b86c5818"
code_ref: "test@b86c5818"
updated: "2026-12-21"
tags: [AGV, 图谱, 迁移, 静态复核]
---

# Stage 3B 扩面与迁移只读审阅稿

**建议暂缓正式扩面与升格。** 三个话题可按强键预览。六处动态调用中，W01 少一条维护订阅，W05 少两个备选输入，W07 默认五条完整，W09–W11 少三条条件服务。注册、生产授权和机械动作是三种不同证据。

正式推荐见 [[当前推荐快照]]。台账仍有 50 项 open，其中 A01–A10、R01–R28 共 38 项阻塞。三项优先迁移待签审。本稿未改级、签字或写入实测结果。现场复核见 [[../../06_Test_Record/2026-12-21-V3升格前关键核验清单]]。

## 1　候选扩面预览

使用 `tools/graph_v3/sync_ros_dual_zone.py` 的 `--mode dry-run --read-only-preview --preview-extra-paths`，逐页对照 V1 正文与 V3 静态收录范围。以下保留文件名与全部增行，按零上下文 diff 展示，省去源页旧链接和空白上下文。三页均在文末追加，未纳入 `PILOT`。发布者包含实车、仿真和辅助程序，实际同时运行情况须按入口复核。

| 话题 | 类型判断 | 较 V1 页新增或明确的静态关系 |
|---|---|---|
| `/battery/h56br/status` | H56BRStatus 不变 | 保留 h56br_node 和 agv_mqtt_bridge，另见仿真发布 sim_h56br，以及充电泊位、能耗核算和安全监督三个订阅者。 |
| `/chassis/state` | ChassisState 不变 | 保留 chassis_bridge 和 drive_feedback_odom，另见仿真发布 ackermann_bridge，以及 light_state_bridge、safety_supervisor_node、sim_h56br 三个订阅者。 |
| `/gps/fix_json` | `std_msgs/String (JSON)` 规范成 `std_msgs/String`，载荷仍为 JSON | 保留 gps_nmea_to_fix_json，另见 sim_gps。原“MQTT/定位消费者”可具体定位到 agv_mqtt_bridge，不据此推断其他消费者已移除。 |

GPS 证据为 `src/agv_mqtt_bridge/scripts/gps_nmea_to_fix_json.py` 第 86、93、355 行，分别给出默认名、String 发布器和 JSON 序列化。相同类型名不足以证明字段或载荷完全兼容。

```diff
--- a/03_ROS/Interfaces/battery-h56br-status.md
+++ b/03_ROS/Interfaces/battery-h56br-status.md
@@ -43,0 +44,10 @@
+
+## 现行代码事实（V3 候选自动同步区）
+<!-- codex:auto:start -->
+- 三号车静态候选 `code-v3-b86c5818` · `candidate_pending_review` · 来源 `test@b86c5818`，部署待核。
+- 匹配方式 `strong_key` · V3 UID `agv:ros:topic:/battery/h56br/status`。
+- 消息类型 `h56br_driver/H56BRStatus`（与 V1 相同）。
+- 发布者 `h56br_node`、`sim_h56br`。
+- 订阅者 `agv_mqtt_bridge`、`charge_berth_coordinator`、`energy_accounting_node`、`safety_supervisor_node`。
+- [[00_System/Graph_History/Snapshots/code-v3-b86c5818/V3快照说明|V3 快照说明]] · [[00_System/Graph_History/Changes/code-v1-e8a1b3d__code-v3-b86c5818/_index|V1 → V3 差异汇总]]
+<!-- codex:auto:end -->
--- a/03_ROS/Interfaces/chassis-state.md
+++ b/03_ROS/Interfaces/chassis-state.md
@@ -43,0 +44,10 @@
+
+## 现行代码事实（V3 候选自动同步区）
+<!-- codex:auto:start -->
+- 三号车静态候选 `code-v3-b86c5818` · `candidate_pending_review` · 来源 `test@b86c5818`，部署待核。
+- 匹配方式 `strong_key` · V3 UID `agv:ros:topic:/chassis/state`。
+- 消息类型 `chassis_controller/ChassisState`（与 V1 相同）。
+- 发布者 `ackermann_bridge`、`chassis_bridge`。
+- 订阅者 `drive_feedback_odom`、`light_state_bridge`、`safety_supervisor_node`、`sim_h56br`。
+- [[00_System/Graph_History/Snapshots/code-v3-b86c5818/V3快照说明|V3 快照说明]] · [[00_System/Graph_History/Changes/code-v1-e8a1b3d__code-v3-b86c5818/_index|V1 → V3 差异汇总]]
+<!-- codex:auto:end -->
--- a/03_ROS/Interfaces/gps-fix-json.md
+++ b/03_ROS/Interfaces/gps-fix-json.md
@@ -41,0 +42,10 @@
+
+## 现行代码事实（V3 候选自动同步区）
+<!-- codex:auto:start -->
+- 三号车静态候选 `code-v3-b86c5818` · `candidate_pending_review` · 来源 `test@b86c5818`，部署待核。
+- 匹配方式 `strong_key` · V3 UID `agv:ros:topic:/gps/fix_json`。
+- 消息类型 `std_msgs/String (JSON)` → `std_msgs/String`。
+- 发布者 `gps_nmea_to_fix_json`、`sim_gps`。
+- 订阅者 `agv_mqtt_bridge`。
+- [[00_System/Graph_History/Snapshots/code-v3-b86c5818/V3快照说明|V3 快照说明]] · [[00_System/Graph_History/Changes/code-v1-e8a1b3d__code-v3-b86c5818/_index|V1 → V3 差异汇总]]
+<!-- codex:auto:end -->
```

## 2　优先身份核对

以 [[Changes/code-v1-e8a1b3d__code-v3-b86c5818/迁移与分解]] 与 `v1_to_v3_identity_registry.yaml` 为基线。建议架构与车辆责任人按车型记录结论、证据、适用范围、复核人和日期。三项均不据名称推断重命名。

| 条目 | 提交内可查证据 | 建议裁定前补核 |
|---|---|---|
| steering_remote · 归属变化 | 同 UID，旧属 trajectory_recorder。`src/agv_steering_controller/CMakeLists.txt` 25–30 构建该目标，`src/agv_steering_controller/launch/steering_remote.launch` 4–16 绑定转向命令与反馈。 | 保留逻辑节点，按车核实启动来源、维护输入开关、驱动责任及测试归属，区分维护与生产。 |
| trajectory_recorder · 拆包 | `src/trajectory_recorder_core/package.xml` 3–9 为抽出库。agv_odometry、agv_execution、agv_mission、agv_navigation 各自 `src/包名/CMakeLists.txt` 第 27、27、35、29 行提供定位、仲裁、任务、跟踪目标。原包 `src/trajectory_recorder/launch/decision_chain.launch` 53、67 仍组装决策链。 | 按五个承接包分别核职责、入口和维护人，保留原包与旧页。结合 A09、R09–R24 复核部署依赖。 |
| odometer · 替换候选 | `src/agv_odometry/CMakeLists.txt` 27–30 和 `src/agv_odometry/src/odometry_localization_node.cpp` 24–25、142–160、234–254。odometry_localization 的 `/odom` 与 `/fused_odom` 共享融合状态，后者可取陀螺仪角速度。 | 按替换记录，保留旧 UID 和跨车备注。核输入时效、坐标系、角速度和停发行为，另取独立测量基准。 |

## 3　六处动态端点复核

只读取 `b86c581815f850c3acc51bd339d61b6c41476543` 的已跟踪对象。以下行号对应 ROS 仓相对路径。以 `Snapshots/code-v3-b86c5818/Machine/relations.jsonl` 的源节点、谓词、目标和证据行对照索引。判断范围是默认值与已跟踪入口，未展开现场参数、重映射或实时 ROS 图。建议等级仅供签审人评估。

### W01　运动意图订阅 · 建议升 high

`src/agv_execution/src/motion_arbiter_node.cpp` 134–158 将 `t` 交给 MotionIntent 订阅器。162–211、378–381 解析已知源，topic 非空就注册，212–232 未加载任何源时回退到三个内置名。生产授权另经 97–127、235–287 的模式和映射检查。

- `src/bringup/launch/real/system_real.launch` 133–154 加载 `src/trajectory_recorder/config/common/motion_intent_source_registry.yaml` 10–51。订阅名为 `/agv/intent/auto`、`/agv/intent/remote`、`/agv/intent/maintenance`。
- `src/trajectory_recorder/config/real/deployment_modes.yaml` 第 7 行只启用 AUTO_WORK、REMOTE。抽取器按启用模式过滤，只记录注册表第 12、22 行，漏记第 37 行维护订阅。该源为占位，存在订阅不能推断存在发布者或有运动权。
- 建议将注册关系与模式授权分开表示，重点核对部署覆盖和未授权来源的拒绝证据。仲裁入口的可见范围偏差影响授权复核。

### W05　急停与复位输入 · 建议升 high

`src/safety_supervisor/src/reset_button_node.cpp` 20–39、60–105 在急停或复位至少一项启用时按 `/safety_inputs/input_backend` 选路。`hk_dio` 取 `/hk_dio/topic`，默认 `/hk_dio/input_status`。`di_array` 取 `/di_array/topic`，默认 `/button_input/di_status`。两者均为 UInt8MultiArray，按通道基数与极性解读。V3 缺这两条互斥的条件订阅，只收录 topic 分支的 `/safety/hw_estop` 与 `/safety/reset_button`。

`src/safety_supervisor/config/safety_inputs.yaml` 1–25 默认 none 且两项关闭。`src/safety_supervisor/launch/safety_supervisor.launch` 6–14、25–42 只在 enable_safety_inputs 或 enable_reset_button 为真且 enable_safety_dio_power 不为真时拉起该节点。`src/bringup/launch/real/system_real.launch` 45、87–95 默认采用独立 DIO 和 `/safety/dio_power_state`。建议核对备用入口的 X1/X2、通道基数和极性，不能从这两条缺边推断实车急停缺失。

### W07　转向恢复观察 · 建议保留 warning

`src/safety_supervisor/src/safety_supervisor_node.cpp` 360–366 是模板定义，实际订阅在 361 行。261–274 仅当 require_steering_reset、require_execution_reset、require_brake_reset 同为真时创建五个观察订阅。源码 95–97 默认均为假，`src/safety_supervisor/config/safety_supervisor_pde_production.yaml` 16–18 均为真，56 行给出可覆盖的 execution_state_topic。

第 269–273 行依次为 `/execution/steering/health`、`/steering/motor_position`、`/execution/drive_feedback`、`/execution/brake_feedback`、`/execution/state`。V3 五条均已收录，未漏默认边。仍需核对条件和覆盖，实际恢复还受 2496–2499、2582–2595 的自检、急停、锁存及资格约束。

### W09–W11　升降维护服务

`src/me3_lift_controller/src/lift_execution_supervisor_node.cpp` 30–35、53–60 只在私有参数 `enable_maintenance_services=true` 时注册。默认 false。`src/bringup/launch/real/system_real.launch` 47、227–228 的 enable_lift 控制整栈，`src/me3_lift_controller/launch/lift_execution_stack.launch` 8–15 仅固定前缀 `/lift/vertical/maintenance`，未打开维护开关。V3 该节点的服务端列表为空，缺以下三条条件边，默认关闭时无常驻服务缺口。

| 编号与行号 | 默认前缀拼接的 std_srvs/Trigger 服务 | 回调、影响与建议 |
|---|---|---|
| W09 · 54 | `/lift/vertical/maintenance/down` | 135–137 转 EXTEND，涉及伸出动作，建议升 high，核准维护授权和物理方向。 |
| W10 · 56 | `/lift/vertical/maintenance/up` | 138–140 转 RETRACT，涉及收回动作，建议升 high，核准授权、反馈和停稳证据。 |
| W11 · 58 | `/lift/vertical/maintenance/stop` | 141–143 转 STOP，121–126 的非停止准入检查不适用。建议保留 warning，核对维护停止覆盖时限及独立停稳回读。 |

108–161 要求非停止请求具有新鲜有效的 MAINTENANCE 授权、已武装、非切换、安全就绪、同会话反馈和停稳证据。127–130 维护覆盖期为 0.5 秒。172–210 定时发布仍检查安全与反馈，STOP 设置 inhibit。服务受理不证明机械动作完成。

## 4　隔离副本演练

1. `bundle-dry-run` 列出 `00_System/Graph_History/current.json`、[[当前推荐快照]]、[[_index|版本索引]]、[[../../研发图谱工作台]] 与 `00_System/active_code_graph_index.json`。原始内容与前后 SHA-256 由副本内 `bundle_rollback_manifest.json` 保存。
2. 在独立临时 Git 副本执行 `bundle-apply`。导航三页、索引及最后写入的指针一致，`--expect-current code-v3-b86c5818` 验收 V1–V8 均通过。索引仅 `meta.snapshot_status` 从 candidate 变成 active。去掉该字段后按排序键、紧凑 UTF-8 JSON 计算的 SHA-256 前后均为 `7cf3562917d5d52ee1a4de38c0783a14c63998cc540b7ee73ecffcad82037a02`。
3. `bundle-rollback` 恢复五个原文件，逐字节相同，清单已移除。默认 V6 恢复 `code-v1-e8a1b3d`，V2 冻结，V3 待审。副本文件清单与演练前一致，已清理。

演练只验证切换与回退。正式审批参数仍缺，三项身份待核。现场参数、实车 ROS 图、机械制动与独立停稳记录均待补。命令见 `tools/graph_v3/README.md`。
