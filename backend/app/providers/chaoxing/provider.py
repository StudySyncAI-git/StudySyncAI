"""ChaoxingProvider：LearningProvider 协议的学习通实现（V0.2 范围）。

数据源优先级（V0.0 实测结论）：
  通知中心（作业/考试发布事件的事实主源）→ 考试列表（全量对账）
  → 作业列表（V0.0 实测对部分新课程为空，暂不启用，见接口清单 §3.2/§四-2）
"""
from __future__ import annotations

import logging

from app.providers.base import LoginExpiredError
from app.providers.chaoxing import auth, courses, exams, notices
from app.providers.chaoxing.client import ChaoxingHTTP
from app.schemas.canonical import CanonicalCourse, CanonicalTask

log = logging.getLogger("cx.provider")


class ChaoxingProvider:
    name = "chaoxing"

    def __init__(self, http: ChaoxingHTTP | None = None) -> None:
        self.http = http or ChaoxingHTTP()
        self._courses_cache: list[CanonicalCourse] | None = None
        self._fid: str = ""

    # ---- 协议方法 ----

    def is_healthy(self) -> bool:
        if not self.http.has_session():
            return False
        ok = self.http.is_healthy()
        if ok:
            # 探活页与取 fid 是同一个 URL：复用响应，省掉一次限速请求（约 2s）
            self._fid = courses.fid_from_html(self.http.last_base_html)
        return ok

    def login(self, on_qr=None, on_status=None) -> bool:
        """扫码登录（产品入口；不碰密码/验证码，过期自动刷新二维码）。"""
        ok = auth.login_flow(self.http, on_qr=on_qr, on_status=on_status)
        if ok:
            self._courses_cache = None
        return ok

    def logout(self) -> None:
        self.http.clear_cookies()

    def fetch_courses(self) -> list[CanonicalCourse]:
        if self._courses_cache is not None:
            return self._courses_cache
        fid = self._fid or courses.fetch_fid(self.http)
        if not fid:
            raise LoginExpiredError("无法获取 fid（会话可能已过期）")
        self._courses_cache = courses.fetch_courses(self.http, fid)
        log.info("课程 %d 门（fid=%s）", len(self._courses_cache), fid)
        return self._courses_cache

    def fetch_tasks(self, course: CanonicalCourse | None = None,
                    notice_pages: int = 1,
                    extra_ai_urls: str = "") -> list[CanonicalTask]:
        """全局任务流（通知 + 考试 + 作业列表 + AI 实践）。course 参数忽略。

        notice_pages：通知拉取页数（20 条/页）。首次运行传大值做历史回溯。
        extra_ai_urls：设置页手工补的 AI 实践作业链接（消息里没带链接时用）。
        """
        from app.providers.chaoxing import ai_practice
        from app.providers.chaoxing import homework as hw
        from app.sync import progress as prog  # V1.5.9：抓取阶段细分，进度条才动得起来
        prog.update("读取通知")
        raw_notices = notices.fetch_notices(self.http, pages=notice_pages)
        tasks: list[CanonicalTask] = []
        for raw in raw_notices:
            t, event = notices.notice_to_task(raw)
            if t is not None:
                tasks.append(t)
            elif event:
                log.debug("状态事件通知（暂不处理）: %s", event)
        prog.update("读取考试列表")
        tasks.extend(exams.fetch_exams(self.http))
        prog.update("读取作业列表")
        tasks.extend(hw.fetch_homework_status(self.http))
        # AI 实践作业不进 all-task，只能从消息里识别链接并补详情（用户裁定）
        prog.update("识别 AI 实践作业")
        tasks.extend(ai_practice.fetch_ai_practice(
            self.http, raw_notices, self._courses_cache or []))
        # 设置页手工补的链接（同一 publishRelationUuid 去重）
        extra = ai_practice.parse_extra_urls(extra_ai_urls)
        known = {t.provider_item_id for t in tasks}
        for url in extra:
            t = ai_practice.task_from_url(self.http, url, self._courses_cache or [])
            if t is not None and t.provider_item_id not in known:
                tasks.append(t)
                known.add(t.provider_item_id)
        return tasks
