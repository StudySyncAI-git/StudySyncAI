# 详细设计文档（LLD）

| 项 | 内容 |
|---|---|
| 所属阶段 | 详细设计 |
| 回答的问题 | **类、函数、算法及内部逻辑怎么设计** |
| 项目 | StudySync-AI |
| 版本 / 状态 | v0.1 · 骨架（待填充） |
| 日期 | 2026-11-07 |

> 以 [04-软件架构设计文档(SAD)](04-软件架构设计文档(SAD).md) 为前提，对模块内部逐一细化。代码位于 [backend/app](../../backend/app)。

## 1. Provider 采集层

- [providers/base.py](../../backend/app/providers/base.py)：Provider 抽象基类——登录、课程列表、作业/考试/通知采集的接口契约；[providers/mock.py](../../backend/app/providers/mock.py) 为测试用假实现。
- <!-- 学习通 Provider：扫码登录流程、会话保持与过期刷新（V0.0 已实测） -->

## 2. 同步引擎

- [sync/engine.py](../../backend/app/sync/engine.py)：
  - **去重**：source_tasks 唯一键判定新任务/重复发布
  - **变更检测**：老师改时间 → 更新原待办；撤回 → 按用户策略处理
  - **幂等**：sync_records 幂等键，重试不重复建待办
  - **对账**：每日与 To Do 对端核对
- [sync/graph_client.py](../../backend/app/sync/graph_client.py)：Graph API 封装、限流与重试。

## 3. 关键算法

### 3.1 截止时间解析与年份推断
<!-- 规则代码负责：时区、年份推断、绝对时间输出；AI 建议必须过校验，低置信 → 人工队列 -->

### 3.2 提醒规则
- 作业/测验：截止前 24 小时提醒（可调）
- 考试：开考前 3 天 + 前 1 天两次提醒（可调）
- 截止时间同时写入 To Do「截止日期」与「提醒我」

### 3.3 AI 分类置信度分流
<!-- 分类：作业/考试/测验/重要通知/普通公告；普通公告不进待办 -->

## 4. 状态机定义

<!-- 状态 × 事件 → 迁移表；与 SAD 第 3 节保持一致 -->

## 5. 错误处理与日志

<!-- 统一异常分类、重试策略、[core/logging.py](../../backend/app/core/logging.py) 约定 -->
