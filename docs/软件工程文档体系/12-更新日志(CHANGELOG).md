# 更新日志（CHANGELOG）

| 项 | 内容 |
|---|---|
| 所属阶段 | 项目维护 |
| 回答的问题 | **每次版本更新了什么** |
| 项目 | StudySync-AI |
| 格式 | [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) · [语义化版本](https://semver.org/lang/zh-CN/) |

> 每次版本发布在此追加一节：**新增 / 变更 / 修复 / 移除**， newest 在上。

## [Unreleased]

### 计划中
- V0.1 基础同步骨架：Graph OAuth（设备码流）+ To Do CRUD + 数据库

## [0.0.0-spike] - 2026-11-07

### 新增
- 扫码登录全流程跑通（含会话过期自动刷新）
- 学习通接口实测：课程 20 门 / 考试 / 通知 40 条
- 作业截止时间经通知渠道拿到带年份的精确值
- 后端骨架：FastAPI + SQLAlchemy + Alembic + Provider 抽象 + 同步引擎雏形

### 结论
- **V0.0 Spike 通过，GO**：零风控触发；产出 [05-学习通接口清单](../05-学习通接口清单.md)
