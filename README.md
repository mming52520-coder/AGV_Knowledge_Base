为解决AI-coding开发机器人项目过程中，由于LLM对于机器人硬件以及实际测试的真实信息缺失或记忆压缩损失具体硬件关键细节等原因导致幻觉高发以及胡言乱语的问题，利用obsidian作为LLM本地开展''工程化训练''的环节；结合不同agent的角色定位，本知识库可作为researcher所需资料，也可作为reviewer的第二大脑记录。
通过建立：
1.代码内字符以及消息类型等关联；2.代码不同架构之间关联3.本地的结构化的专业资料与书籍
帮助LLM锁定在测试阶段问题出现的范围以及根因。
# AGV Knowledge Base
机器人研发知识库，采用 **Windows Obsidian 主编辑 + Git 私有仓库同步 + Ubuntu Codex/ROS 工程协作** 的工作方式。

## 环境分工

- Windows：Obsidian 笔记、方案设计、测试归档与 `.obsidian` 配置维护。
- Ubuntu：Codex 读取方案、分析 ROS 工程、补充接口与测试结果。

## 快速入口

- [[知识库首页]]
- [[00_System/Git同步规范]]
- [[00_System/Plugin-Lock]]
- [[00_System/Ubuntu接入步骤]]

## 安全原则
- 大型数据包、视频、ROS bag、构建产物和日志不直接进入本仓库。
- 遇到 Git 冲突时停止自动操作，保留双方内容后人工审查。
