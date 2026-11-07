# 部署与运维文档（Deployment Guide）

| 项 | 内容 |
|---|---|
| 所属阶段 | 部署运维 |
| 回答的问题 | **如何安装、部署、监控和维护** |
| 项目 | StudySync-AI |
| 版本 / 状态 | v0.1 · 骨架（待填充） |
| 日期 | 2026-11-07 |

## 1. 环境要求

- Windows 10/11；Python 3.14；Node.js（前端，待建）
- 外部账号：学习通 App（扫码）、Microsoft 账户（To Do）、AIHubMix API Key

## 2. 安装步骤（后端）

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
alembic upgrade head          # 初始化 SQLite（backend/data/studysync.db）
Copy-Item .env.example .env   # 填入配置
```

## 3. 配置说明

- 配置模板：[backend/.env.example](../../backend/.env.example)；加载逻辑：[app/core/config.py](../../backend/app/core/config.py)
- <!-- 逐项说明：Graph 应用凭据、AIHubMix Key、采集间隔、提醒规则参数 -->

## 4. 启动与常驻

```powershell
uvicorn app.main:app --host 127.0.0.1
```

- <!-- 开机自启方案（任务计划程序 / 启动项 / 托盘），V1.0 交付 -->

## 5. 监控与日志

- 日志：[app/core/logging.py](../../backend/app/core/logging.py)；<!-- 日志位置、轮转、关键指标 -->

## 6. 备份与恢复

- 备份对象：`backend/data/studysync.db`、学习通会话状态、`.env`
- <!-- 频率与恢复步骤 -->

## 7. 故障排查手册

| 症状 | 可能原因 | 处理 |
|---|---|---|
| 学习通会话过期 | Cookie 失效 | 人工重新扫码（不自动绕过） |
| 疑似风控 | 请求频率过高 | 立即降频 / 暂停采集，见风险 R2 |
| To Do 同步失败 | Graph 限流 / 授权过期 | 退避重试；必要时重新设备码授权 |
