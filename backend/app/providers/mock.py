"""MockProvider：为 V0.1–V0.3 开发解耦学习通风险的假数据源。

稳定 ID；bump_due=True 时修改第二份作业的截止时间，用于演示/测试「更新不新建」。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.schemas.canonical import CanonicalCourse, CanonicalTask

_U = timezone.utc


def _at(days: int, hour: int = 23, minute: int = 55) -> datetime:
    return datetime.now(_U).replace(hour=hour, minute=minute, second=0, microsecond=0) \
        + timedelta(days=days)


class MockProvider:
    name = "mock"

    def __init__(self, bump_due: bool = False) -> None:
        self.bump_due = bump_due
        self._courses = [
            CanonicalCourse(provider="mock", provider_course_id="1001",
                            clazz_id="2001", name="高等数学（1）", teacher="庄建红"),
            CanonicalCourse(provider="mock", provider_course_id="1002",
                            clazz_id="2002", name="程序设计基础B", teacher="刘文正"),
        ]

    def is_healthy(self) -> bool:
        return True

    def fetch_courses(self) -> list[CanonicalCourse]:
        return self._courses

    def fetch_tasks(self, course: CanonicalCourse) -> list[CanonicalTask]:
        # provider_item_id 全局唯一（对齐真实数据源：通知 idCode/考试行哈希均含课程维度）
        pfx = course.provider_course_id
        common = dict(provider=self.name,
                      provider_course_id=course.provider_course_id,
                      clazz_id=course.clazz_id)
        hw2_due = _at(6 if self.bump_due else 3)
        tasks = [
            CanonicalTask(
                **common, item_type="homework", provider_item_id=f"{pfx}-hw-001",
                title="3-1 作业", description="第三章习题集",
                url="https://example.com/hw1", publish_at=_at(-1, 9, 36),
                due_at=_at(2), importance="normal",
                raw_payload={"source": "notice", "sender": "学习通知"}),
            CanonicalTask(
                **common, item_type="homework", provider_item_id=f"{pfx}-hw-002",
                title="3-2 作业", description="含编程题",
                url="https://example.com/hw2", publish_at=_at(0, 9, 38),
                due_at=hw2_due, importance="normal",
                raw_payload={"source": "notice"}),
            CanonicalTask(
                **common, item_type="exam", provider_item_id=f"{pfx}-exam-001",
                title="第二章章测", description="25 题 / 100 分 / 60 分钟",
                url="https://example.com/exam1", publish_at=_at(-1, 18, 0),
                due_at=_at(1, 18, 0), exam_end_at=_at(3, 23, 59),
                importance="high",
                raw_payload={"source": "examlist"}),
            CanonicalTask(
                **common, item_type="notice", provider_item_id=f"{pfx}-notice-001",
                title="关于期中教学评估的通知", description="普通公告，不应进待办",
                publish_at=_at(-2), importance="low",
                raw_payload={"source": "notice", "sender": "教务处"}),
        ]
        return tasks
