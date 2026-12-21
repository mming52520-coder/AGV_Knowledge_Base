---
id: "agv:system:overview"
type: system
status: active
review: verified
project: AGV
updated: "2026-12-21"
source_scope: 人工架构说明与三号车当前工作区
tags: [AGV, 系统架构, ROS]
---

# AGV 系统总览

本项目是面向推料作业的移动机器人系统。现有代码按“外部通信 → 任务编排 → 导航与安全 → 底盘执行 → 设备驱动 → 物理硬件”六层组织。

```mermaid
flowchart TD
    A["启动与外部通信层"] --> B["任务与应用编排层"]
    B --> C["导航决策与安全层"]
    C --> D["底盘与执行抽象层"]
    D --> E["传感器与设备驱动层"]
    E --> F["物理硬件层"]
    E --> C
    B --> A
```

## 六层架构

- [[Layers/启动与外部通信层]]
- [[Layers/任务与应用编排层]]
- [[Layers/导航决策与安全层]]
- [[Layers/底盘与执行抽象层]]
- [[Layers/传感器与设备驱动层]]
- [[Layers/物理硬件层]]

## 主控制链路

后端、手柄或轨迹任务产生作业意图，经任务编排和导航安全决策后，通过旧接口 `/motor_speed`、`/motor_command`、`/motor_brake` 或新接口 `/chassis/cmd` 进入底盘与执行层。

## 主状态链路

底盘、编码器、IMU、磁传感器、超声和电池表产生状态，经设备驱动发布为 ROS Topic，供任务层、导航层和 MQTT 桥接使用。

## 当前版本

- [[车辆版本图谱]]
- 当前知识图谱主源：三号车二代代码。
- 一号车、二号车保留为变体和兼容性证据。

## 跨域入口

- [[../02_Hardware/硬件系统总览]]
- [[../04_Navigation/导航系统总览]]
- [[../05_Control/控制架构总览]]
- [[../00_System/代码来源与扫描范围]]

## 现行实车基线补充（`test@b86c5818`）

以上接口描述保留 V1 历史。三号车现行实车链由 `bringup` 组装。`AUTO_WORK` 的 `path_follow_controller` 和 `REMOTE` 的 `remote_controller` 分别输出 `MotionIntent`。`motion_arbiter` 仲裁后向 `/chassis/cmd` 发布 `ChassisCommand`，`execution_supervisor` 再拆成驱动、转向和制动三路命令。`safety_supervisor` 独立处理安全状态与急停。不要沿用旧 `/motor_*` 作为实车控制入口。

### 选择实车入口

文件均在 ROS 仓 `src/bringup/launch/real/`，表内为参数覆盖前的默认行为。

| Launch | 充电 | 入口分工 |
|---|---|---|
| `system_real.launch` | 开 | 实车基础栈，默认 `loop_two_pair`，含 GPS 采集，不自动拉起完整 MQTT 桥与调度器 |
| `system_real_loop.launch` | 关 | 复用基础栈，传入环线作业参数，可覆盖充电开关 |
| `system_real_single.launch` | 关 | 兼容名称，调用 loop，无独立单车控制链 |
| `system_real_test.launch` | 固定开 | 调用 loop，另起 MQTT 桥和调度器。先核查是否由系统服务重复拉起 |

### 启动一次作业后看什么

1. `/auto_work/start` 由 `auto_work_mission_manager` 串行协调模式授权和任务启动。`mission_fsm` 消费自动作业状态并通过 `/agv/mission/navigation_goal` 下达目标。
2. `staged_navigation_manager` 发布 `/agv/navigation/event` 给任务状态机，并经 `/agv/decision/mission_phase` 向 `trajectory_task_manager` 提供阶段。跟踪控制器消费 `/agv/task/segment_state`。
3. 回充时 `charge_berth_coordinator` 综合停车、接触、位移和电池证据维护 `/charge_berth/state`。执行停稳与泊位占用分别核验。

证据见 `src/trajectory_recorder/launch/decision_chain.launch` 第 53–180 行和 `src/agv_mission/src/`。版本对照见 [[车辆与代码演进时间线]]，联调前读 [[../08_Bug_Database/Runbooks/启动入口联调与仿真隔离排查卡]]。
