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

## [1.5.9] - 2026-12-13

### 性能
- **`/tasks` 排序与分页下推 SQL**：此前把全部行取回内存 sort + 切片；改为 `julianday(json_extract(raw_json,'$.due_at'))` 排序 + `LIMIT/OFFSET`，页内 TodoTask / Course 改批量取（消除 N+1）
- **`/courses`、`/kb/courses` 计数改一次 GROUP BY**（此前每门课一条 SQL）
- **`/dashboard` Top-12 下推 SQL**（此前取全部 synced 行排序），课程名批量取
- **进度看板实时请求加 90s TTL 缓存**：`/progress/courses` 不再每次打开都打 2 个学习通请求；`?force=true` 回源，采集结束（手动/定时）自动失效，请求失败不写缓存
- 前端轮询降频：首页空闲 2s→5s / 运行中 500ms→1s / 手动 300ms→600ms；任务中心 todo·both 模式 30s→120s（每轮都要打微软 Graph）

### 修复
- **`/kb/courses` 把伪课程混进知识库列表**：`notlike(r"\_%")` 没带 ESCAPE，SQLite 不认 `\` → 条件恒真，`_notices` / `_nc:…` 共 10 个伪课程全被列出；改用 `~startswith("_", autoescape=True)`（实际入库文档全在真课程下，不丢数据）
- 排序精度：`julianday` 只有毫秒精度，真实库里有 due_at 只差 134 微秒的两条作业会排反 → 加原始字符串次级键（先剥 `Z`，否则 `…09:00:00Z` 会排在 `…09:00:00.000001Z` 之后）

### 变更
- `ruff check app tests` 归零（216 → 0）：`--fix` 194 项 + 手工 22 项；提示词正文（`parser/prompts.py`、`sync/planner.py`）按文件豁免 E501——折行会往 LLM 输入塞换行
- 版本号统一 bump → 1.5.9（nav / package.json / installer.nsi / FastAPI version）

### 测试
- 新增 `tests/test_v159_queries.py`（8 例）：亚毫秒截止排序、SQL 与 Python 排序等价、page_size 上限、三处接口的 SELECT 条数上限（防 N+1 回归）、伪课程过滤、进度缓存 TTL / force / 失效 / 失败不缓存
- 全量 **205 passed**；ruff **All checks passed**

## [1.5.8] - 2026-12-13

### 修复
- **测验/考试任务没有「去学习通打开」链接**：考试列表行 `onclick go(...refer=...)` 现提取 `examnotes` 直链；通知类任务用 `uuid + sendTag` 生成 detail 链接（`providers/chaoxing/exams.py`、`notices.py`）
- **新版「试卷名称 / 考试时间」考试通知不识别**（2026-12 模板改版，导致考试条目消失）：新增 `_T_EXAM_V2` 模板 + `extendParam.cparams` 权威元数据解析（课程名 / 毫秒时间戳 / examId-classId），并拦截「考试提醒通知」避免重复建任务
- **补链事务未提交**：`backfill_exam_urls` 循环后统一 `db.commit()`（此前回填结果随会话回滚丢失）
- **手动采集偶发 `database is locked`**：新增进程级 `_poll_lock`（`poll_once_guarded`），定时任务与手动触发互斥；DB 引擎/会话工厂改为进程内单例 + `NullPool` + `PRAGMA busy_timeout=30000`
- **日志滚动报 `PermissionError`、app.log 膨胀到 20MB**：`_ensure_streams()` 改写 `console.log`，短命 CLI 进程写 `cli.log`，`uvicorn` 传 `log_config=None` 避免重复挂 handler；新增 `AccessNoiseFilter` 丢弃高频轮询访问日志，apscheduler 系列降为 WARNING

### 变更
- 前端新增 `poll_running` 提示分支（已有采集在跑时不再重复发起）
- Service Worker 缓存名 `studysync-v146` → `studysync-v158`，强制客户端换缓存
- FastAPI `version` 由 1.4.3 校正为 1.5.8；`ruff check --fix` 自动修复 194 项（216 → 22）
- 版本号统一 bump：nav / package.json / installer.nsi → 1.5.8

### 测试
- 新增 `tests/test_v158_runtime.py`（9 例：poll 锁、引擎单例与并发、日志分流与降噪过滤器幂等）
- 新增考试链接提取、新版通知模板、补链回填等解析用例；全量 **197 passed**

## [0.0.0-spike] - 2026-11-07

### 新增
- 扫码登录全流程跑通（含会话过期自动刷新）
- 学习通接口实测：课程 20 门 / 考试 / 通知 40 条
- 作业截止时间经通知渠道拿到带年份的精确值
- 后端骨架：FastAPI + SQLAlchemy + Alembic + Provider 抽象 + 同步引擎雏形

### 结论
- **V0.0 Spike 通过，GO**：零风控触发；产出 [05-学习通接口清单](../05-学习通接口清单.md)
