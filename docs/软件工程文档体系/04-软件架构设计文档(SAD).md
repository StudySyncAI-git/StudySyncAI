# 软件架构设计文档（SAD）

| 项 | 内容 |
|---|---|
| 所属阶段 | 架构设计 |
| 回答的问题 | **系统由哪些模块组成，如何协作** |
| 项目 | StudySync-AI |
| 版本 / 状态 | v0.1 · 骨架（待填充） |
| 日期 | 2026-11-07 |

> **权威来源**：总体架构的完整设计在 [../02-系统架构设计.md](../02-系统架构设计.md)（架构图、CanonicalTask、状态机、同步引擎、API、安全设计）。本文件为文档体系编号槽位，内容应与其保持同步或直接合并。

## 1. 架构总览

```text
学习通(网页端只读接口) ──► Provider 采集层 ──► CanonicalTask 规范化
        ──► AI 解析(分类/提取) ──► 规则校验(时间/置信度)
        ──► 同步引擎(去重/变更/幂等/对账) ──► Microsoft Graph → To Do
                     │
              SQLite / PostgreSQL
```

## 2. 模块划分

| 模块 | 位置 | 职责 |
|---|---|---|
| API 层 | [backend/app/api](../../backend/app/api/routes.py) | REST 接口，OpenAPI 文档 |
| 核心 | backend/app/core | 配置、日志、安全 |
| 数据模型 | backend/app/models | SQLAlchemy 模型 |
| Provider 抽象 | backend/app/providers | 学习通接入，预留 Moodle/Canvas |
| 规范化 | backend/app/schemas | CanonicalTask 统一格式 |
| 同步引擎 | backend/app/sync | 去重 / 变更检测 / 幂等 / 对账 / Graph 客户端 |

## 3. 关键机制

- **CanonicalTask**：所有来源任务先规范化为统一格式再进入流水线。
- **状态机**：任务从采集到同步的状态迁移（待同步 / 已同步 / 失败 / 人工确认…）。
- **三重兜底**：source_tasks 唯一键 + todo_tasks 源任务唯一映射 + sync_records 幂等键；每日对端对账。

## 4. 部署视图

<!-- 单机 Windows 常驻进程；未来是否拆分服务 -->

## 5. 安全设计

<!-- 只读红线、凭据存储、AI 分流中的低置信人工队列 -->
