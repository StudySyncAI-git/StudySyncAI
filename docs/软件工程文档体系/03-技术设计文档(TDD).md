# 技术设计文档（TDD）

| 项 | 内容 |
|---|---|
| 所属阶段 | 技术设计 |
| 回答的问题 | **采用什么技术、如何实现** |
| 项目 | StudySync-AI |
| 版本 / 状态 | v0.1 · 骨架（待填充） |
| 日期 | 2026-11-07 |

## 1. 技术选型总览

| 领域 | 选型 | 理由 | 备选 |
|---|---|---|---|
| 后端框架 | Python · FastAPI | 异步、自带 OpenAPI 文档 | Flask |
| 定时调度 | APScheduler | 进程内轻量调度 | Celery |
| ORM / 迁移 | SQLAlchemy + Alembic | 迁移可版本化 | — |
| 数据库 | SQLite（WAL）→ PostgreSQL | 单机零运维起步 | — |
| 前端 | Next.js · React · TypeScript · Tailwind CSS | 现代化桌面管理界面 | — |
| 对外同步 | Microsoft Graph API（OAuth 2.0 设备码流） | To Do 官方通道 | — |
| AI | AIHubMix（OpenAI 兼容） | 分类与信息提取 | — |

## 2. 关键技术决策（ADR 索引）

<!-- 每条决策：背景 → 决定 → 后果。详见各 ADR 文件或本节展开 -->

1. **ADR-01 学习通数据获取**：无个人官方 API → 主路线扫码登录 + 网页端只读 GET；降级路线 Playwright；补充收件箱轮询。依据见 [01-技术可行性评估](../01-技术可行性评估.md)、[05-学习通接口清单](../05-学习通接口清单.md)。
2. **ADR-02 AI 职责边界**：AI 只做理解与分类；时间换算、年份推断、去重、同步状态 100% 确定性代码。
3. **ADR-03 数据库演进**：SQLite WAL 起步，预留 PostgreSQL 迁移路径。
4. **ADR-04 Microsoft 接入**：设备码流授权，应用注册见 [06-Azure应用注册指南](../06-Azure应用注册指南.md)。

## 3. 第三方依赖

<!-- 后端：见 backend/pyproject.toml；前端：见 package.json（待建） -->

## 4. 技术风险与对策

<!-- 与 [03-风险登记册](../03-风险登记册.md) 对齐：R1 接口改版、R2 风控为最高级 -->
