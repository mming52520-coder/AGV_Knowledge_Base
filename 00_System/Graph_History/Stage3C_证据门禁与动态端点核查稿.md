---
id: "agv:graph:stage3c-evidence-review"
type: review
status: draft
review: generated
project: AGV
baseline_snapshot: "code-v1-e8a1b3d"
target_snapshot: "code-v3-b86c5818"
code_ref: "test@b86c5818"
updated: "2026-12-22"
tags: [AGV, 图谱, 签审, 静态复核]
---

# Stage 3C 证据门禁与动态端点核查稿

**保持 [[当前推荐快照|V1 推荐]]，V3 继续待审。** 本阶段按裁定仅将 W01、W05、W09、W10 从 warning 调为 high。台账 50 项仍开放，A01–A10、R01–R28 和这 4 项合计 42 项阻塞。W07、W11 及本稿核查的六项仍为 warning。三项身份裁定、整体审批及决议编号仍缺。本稿不构成签署或实车验收记录。

上轮对照见 [[Stage3B_扩面与迁移只读审阅稿]]。本轮以 `v3_review_ledger.yaml` 为人工台账，按 [[Snapshots/code-v3-b86c5818/V3快照说明|V3 快照]] 中 `Machine/extraction-warnings.jsonl` 的行序定位 W 编号。核查范围是三号车 `test@b86c581815f850c3acc51bd339d61b6c41476543` 已跟踪对象。下文 `src/` 路径相对该提交，行号从 1 起算。对照 `Machine/relations.jsonl` 的源节点、谓词、目标、证据行和 `00_System/active_code_graph_index.json` 的同向关系。其他节点存在同名话题不能补足本节点的缺边。

## 1　证据与发布边界

- 正常闭环须有签署人、签署日及库内 Markdown。记录类型限 `test`、`issue`、`decision`、`review_record`，状态限 `passed`、`closed`、`verified`、`completed`。正文逐项写明独立编号。共享报告可列多项，不能只在 YAML 或注释中放编号。附件从记录中链接。报告是否证明同车、同版本及该项结论还需人工审阅。
- `accepted_risk` 另核理由、适用范围和到期日。到期日包含签署日与核查日两条下限，默认以 UTC 当天核查。历史重放可给 `--as-of`。[[../../06_Test_Record/2026-12-21-V3升格前关键核验清单|升格前核验清单]] 仍是计划，不能代替实测。
- 单指针模式仅供临时副本回归。五文件演练的清单保存原文、前后摘要与工具版本，回退不重算文案。有文件偏离两种已知状态时保留清单、停止覆盖。正式发布入口仍关闭，需全部阻塞项真实闭环并另立决议。

## 2　分组预览与试点对照

用 `sync_ros_dual_zone.py --mode dry-run --read-only-preview --group-by-role` 预览。沿节点所属包读取 Machine 的角色，`core_real`、`compat` 归入实车/通用，`sim_or_debug` 归入仿真。分组只说明静态来源，通用节点也可在仿真运行。空组表示无静态记录。

| 话题与候选页 | 发布者（实车/通用） | 发布者（仿真） | 订阅者（实车/通用） | 订阅者（仿真） |
|---|---|---|---|---|
| [[../../03_ROS/Interfaces/battery-h56br-status|/battery/h56br/status]] | `h56br_node` | `sim_h56br` | `agv_mqtt_bridge`、`charge_berth_coordinator`、`energy_accounting_node`、`safety_supervisor_node` | 无静态记录 |
| [[../../03_ROS/Interfaces/chassis-state|/chassis/state]] | `chassis_bridge` | `ackermann_bridge` | `drive_feedback_odom`、`light_state_bridge`、`safety_supervisor_node` | `sim_h56br` |
| [[../../03_ROS/Interfaces/gps-fix-json|/gps/fix_json]] | `gps_nmea_to_fix_json` | `sim_gps` | `agv_mqtt_bridge` | 无静态记录 |

相较 Stage 3B 混排，每页从两行拆成四行，节点集合、消息类型判断和文末插入位置不变。三页均未加入白名单。GPS 的静态类型为 `std_msgs/String`，载荷仍按 JSON 复核。

| 已有试点 | 默认预览 | 显式分组预览 |
|---|---|---|
| [[../../03_ROS/Interfaces/chassis-cmd|chassis-cmd.md]] | 0 diff | 发布、订阅改为实车/通用标题，新增两个空仿真组。唯一发布者仍为 motion_arbiter |
| [[../../03_ROS/Nodes/steering_remote|steering_remote.md]] | 0 diff | 0 diff，节点页维持原有话题和服务清单 |
| [[../../03_ROS/Interfaces/odom|odom.md]] | 0 diff | 两行拆为四行，仿真两组为空，保留同源提示 |

分组仅限预览。批量写入的异常恢复只在隔离测试中验证。回退逐页核对本批写入的摘要，遇到外部改动保留现场并报告，不能保证断电或进程终止时跨页一致。

## 3　优先组源码复核

### W02　桥接器订阅入口，建议保留 warning

`src/agv_mqtt_bridge/scripts/agv_mqtt_bridge.py` 3661–3673、398–406 在启动时先建 ROS 订阅。2003–2010 由 `_param_topic` 读取 `~topics/<键>`，`_subscribe` 遇空值跳过，否则用队列长度 10 注册。2009 是公共入口，不单独增加一条边。2012–2076 共 **27/27** 条默认订阅有对应证据，其中 19 条见 W03。其余八条如下。

| 行号 | 固定名或私有键 | 默认订阅 |
|---|---|---|
| 2013 | 固定 | `/rosout_agg` |
| 2041、2046 | odom、fused_odom | `/odom`、`/fused_odom` |
| 2051、2056 | battery_status、gps_fix_json | `/battery/h56br/status`、`/gps/fix_json` |
| 2062 | ultrasonic_distances | `/agv/perception/ultrasonic_state` |
| 2067、2072 | schedule_ack、schedule_status | `/agv/feed_push_schedule/ack`、`/agv/feed_push_schedule/status` |

`src/bringup/launch/real/system_real_test.launch` 18–19、41–43 将 `mqtt_config` 传入 `src/agv_mqtt_bridge/launch/agv_mqtt_bridge.launch` 3–8 的节点私有配置。默认 `src/agv_mqtt_bridge/config/agv_mqtt_bridge.yaml` 139–159 与上述及 W03 的参数默认值相符。`prefer_fused_odom` 影响取数选择（脚本 379、3575），不取消任一订阅。基础 `system_real.launch` 250 引入 GPS，不能仅据此认定桥接器在运行。

### W03　协议事实循环，建议保留 warning

同一脚本 2014–2035 的元组逐行解包，回调绑定各自的事实键。**19/19** 条已按元组行号收录，均包含在 W02 内。2034 的动态调用不重复计数。

- 2015–2020 固定为 `/safety/state`、`/safety/dio_power_state`、`/auto_work/state`、`/agv/mission/context`、`/motion_authority/state`、`/execution/drive_feedback`。
- 2021–2028 固定为 `/agv/perception/imu_state`、`/agv/perception/mag_state`、`/agv/perception/encoder_state`、`/agv/energy/task_accounting`、`/agv/energy/readiness`、`/agv/route/progress`、`/agv/energy/prediction`、`/agv/intent/auto`。
- 2029–2031 的 `~topics/task_segment_state`、`~topics/execution_state`、`~topics/navigation_source` 默认依次为 `/agv/task/segment_state`、`/execution/state`、`/agv/navigation/source`。2032–2033 固定为 `/charge_berth/state`、`/agv/facts/charging_state`。

脚本 253–254、2238–2252 的 `~protocol/manual_enabled` 源码默认 false，随附 YAML 第 28 行为 true。此开关影响安全与权限事实触发的手动会话检查，循环注册本身不受它控制。签审时核实桥接器实际配置及观察者身份。

### W04 与 W06　导航活动计时输入，各建议保留 warning

两个节点均调用 `NavigationClockInputs::subscribe`。直接证据在 `src/agv_navigation/src/navigation_clock_inputs.h` 25–66，两节点各 **3/3** 条默认订阅已收录。三条注册均不依赖可选回调，未发生服务调用。

| 头文件行 | 话题与消息 | 参数或条件 |
|---|---|---|
| 28 | `/safety/state` · SafetyState | `~safety_state_topic` 可覆盖。有效性、急停与复位状态影响计时判断 |
| 35 | `/agv/intent/auto` · MotionIntent | `~auto_intent_topic` 可覆盖。停令分类与有效性参与计时 |
| 48 | `/execution/state` · ExecutionState | 固定绝对名。检查会话、重放、时间戳与接收间隔，`future_stamp_tolerance_sec` 控制未来时间容差 |

- **W04**　`src/agv_navigation/src/staged_navigation_erpm_odom_observer_node.cpp` 76、281–289 只接共享计时输入，不安装两个扩展回调。负责非权威观察，默认发布 `/debug/navigation_fsm/odom_backup`。`src/trajectory_recorder/launch/decision_chain.launch` 34、95–118 加载基础、速度及分段配置，显式传入备份阶段和里程话题，未显式转传 `intent_topic`。
- **W06**　`src/agv_navigation/src/staged_navigation_manager_node.cpp` 105、357–362、593–599、951–969 另装 `onAutoIntent` 和 `onExecution`，分别处理倒车意图与制动滑行判断，默认发布 `/agv/decision/mission_phase`。同一 launch 的 20–23、33、50、67–79、178–180 将 `intent_topic` 同时传给管理器的 `auto_intent_topic` 和跟踪控制器的 `intent_topic`。控制器发布见 `src/agv_navigation/src/path_follow_controller_node.cpp` 66、717。

**W06 条件边待核。** `src/bringup/launch/real/system_real.launch` 105–108 与 `src/bringup/launch/sim/system_sim.launch` 19、209–219 都传 `shadow=false`，仿真还受默认开启的 `enable_decision_chain` 控制。独立决策链默认 `shadow=true`，注释设计为 `/debug/controller_candidate_intent`。第 50 行把 `$(arg shadow)` 放在 eval 的引号内，不能仅据注释确认展开结果。显式覆盖 `intent_topic` 也会改变管理器输入。V3 未列管理器对该调试名的条件订阅，需取解析后的两端参数和运行图。若生产意图误接影子通道，建议升级复审。

## 4　次优组源码复核

### W08　运行图审计，建议保留 warning

`src/trajectory_recorder/scripts/runtime_rosgraph_audit.py` 32–34、53–64、374–421、492–556。审计脚本匿名启动，按 Master 返回的发布者集合挑选 `FRESH_TOPICS`。缺发布者会记录问题并跳过订阅，525 行注册，结束时注销。超时参数默认 15 秒、下限 0.5 秒，样本时效上限取超时与 1 秒的较小值，最终再检最新帧。主题表固定。

- 五条健康状态为 `/execution/drive/health`、`/execution/steering/health`、`/execution/brake/health`、`/execution/lift/vertical/health`、`/execution/lift/health`。
- 另五条为 `/execution/lift/vertical/feedback`、`/execution/brake_feedback`、`/execution/state`、`/safety/state`、`/motion_authority/state`。

V3 的 `runtime_rosgraph_audit` 订阅列表为空，**缺 10 条条件观察边**。它是按需审计工具。后续图谱应标明临时观察关系。另核 67–76、220–242、385–386、452 的 `~motion_arbiter_node` 与 `~observer_nodes`。若 W03、W04、W06 消费同一自动意图且未被识别为获准观察者，审计可能报告额外订阅者。须逐个核实完整节点名与职责，不能据静态列表直接豁免。

### W12　Gazebo 试验架，建议保留 warning

`src/agv_simulation/tools/run_wall_pid_gazebo.py` 29–36、57–74、128–162、345–352、385–391。入口检查 `/use_sim_time` 和 `/wall_rig_controller`，构造时先取得试验架互斥锁，再按固定名字创建三个 `std_msgs/Float64` 发布器。名称不取私有参数。有效意图、活动状态和执行器模型影响输出值，退出清零。

- `/rear_left_wheel_controller/command`、`/rear_right_wheel_controller/command` 控制后轮速度，`/front_steering_controller/command` 控制前轮转角。见 `src/agv_simulation/config/agv_control.yaml` 5–15 与 `src/agv_simulation/launch/wall_pid_validation.launch` 24–32、46、63–65。
- V3 只记该脚本发布 `/wall_rig/authority`、`/wall_rig/segment`，**缺 3 条关节发布边**。相邻的 `/gazebo/set_model_state`、`/gazebo/spawn_sdf_model`、`/gazebo/get_world_properties` 三条服务调用均已收录。
- `src/agv_simulation/tools/replay_wall_bag_gazebo.py` 23、114–116、176–180 复用同一 Rig。建议分别标注试验和回放入口，复核与其他同名关节发布者的运行隔离。实车与仿真边界见 [[../../08_Bug_Database/Runbooks/启动入口联调与仿真隔离排查卡]]。

以上仅覆盖静态可追踪的声明及调用。没有执行 ROS、加载现场覆盖或采集实车数据。复验命令见 [[../../tools/graph_v3/README|工具说明]]。
