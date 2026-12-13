"""学习通解析器单测（伪造夹具，结构对齐 V0.0 真实样本，不含真实个人信息）。"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from app.providers.chaoxing.mapper import bj_noyear_to_utc, bj_to_utc
from app.providers.chaoxing.notices import notice_to_task

UTC = UTC


# ---------------- 时间转换 ----------------

def test_bj_to_utc_full():
    # 北京 2026-11-06 09:36 = UTC 01:36
    dt = bj_to_utc("开始时间：2026-11-06 09:36结束")
    assert dt == datetime(2026, 11, 6, 1, 36, tzinfo=UTC)


def test_bj_to_utc_with_seconds():
    dt = bj_to_utc("2026-11-08 23:59:00")
    assert dt == datetime(2026, 11, 8, 15, 59, tzinfo=UTC)


def test_bj_to_utc_none():
    assert bj_to_utc("无时间内容") is None


def test_noyear_same_year():
    ref = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)
    dt = bj_noyear_to_utc("作答时间: 11-10 18:51 至 11-20 18:51", ref)
    assert dt is not None and dt == datetime(2026, 11, 10, 10, 51, tzinfo=UTC)


def test_noyear_cross_year():
    ref = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    # 12-28 在参考日之后 → 同年
    dt = bj_noyear_to_utc("12-28 08:00", ref)
    assert dt is not None and dt.year == 2026
    # 01-05 早于参考日 30 天以上 → 跨年取下一年
    dt2 = bj_noyear_to_utc("01-05 08:00", ref)
    assert dt2 is not None and dt2.year == 2027


# ---------------- 系统通知模板解析 ----------------

def _raw(title, content, idcode="N1"):
    return {"title": title, "content": content, "idCode": idcode,
            "createrName": "学习通知", "sendTime": "2026-11-06 09:38:32",
            "toclazzs": None}


def test_homework_notice():
    t, ev = notice_to_task(_raw(
        "作业:《高等数学（1）》3-2作业",
        "课程名称：高等数学（1）作业名称：3-2作业"
        "开始时间：2026-11-06 09:36结束时间：2026-11-10 23:55"))
    assert ev is None and t is not None
    assert t.item_type == "homework"
    assert t.title == "3-2作业"
    assert t.raw_payload["courseName"] == "高等数学（1）"
    assert t.due_at == datetime(2026, 11, 10, 15, 55, tzinfo=UTC)  # 23:55 UTC+8
    assert t.publish_at == datetime(2026, 11, 6, 1, 36, tzinfo=UTC)


def test_homework_notice_with_cr_linebreaks():
    # 真实接口的正文在字段间带 \r（V0.2 实测踩坑），必须归一化后再匹配
    t, ev = notice_to_task(_raw(
        "作业:《高等数学（1）》3-2作业",
        "课程名称：高等数学（1）\r作业名称：3-2作业\r"
        "开始时间：2026-11-06 09:36\r结束时间：2026-11-10 23:55"))
    assert ev is None and t is not None
    assert t.item_type == "homework"
    assert "\r" not in t.raw_payload["courseName"]


def test_exam_notice_self_paced_due_is_window_end():
    # 自主考试（窗口期内随时可考）→ due = 窗口关闭时间
    t, ev = notice_to_task(_raw(
        "考试通知",
        "课程名称：线性代数A考试名称：期中考试"
        "开始时间：2026-11-20 18:00结束时间：2026-11-20 20:00考试形式：自主考试"))
    assert t is not None and t.item_type == "exam"
    assert t.importance == "high"
    assert t.due_at == t.exam_end_at == datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    assert t.exam_start_at == datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def test_exam_notice_fixed_window_due_is_start():
    # 固定时段考试（两小时卷）→ due = 开考时间（开考即无法准备）
    t, ev = notice_to_task(_raw(
        "考试通知",
        "课程名称：线性代数A考试名称：期末考试"
        "开始时间：2026-12-25 08:00结束时间：2026-12-25 10:00"))
    assert t is not None and t.item_type == "exam"
    assert t.due_at == t.exam_start_at == datetime(2026, 12, 25, 0, 0, tzinfo=UTC)
    assert t.exam_end_at == datetime(2026, 12, 25, 2, 0, tzinfo=UTC)


def test_new_exam_notice_template_with_cparams():
    """2026-12 新版考试通知：无课程名/无年份，元数据在 extendParam.cparams。"""
    raw = _raw(
        "考试通知",
        "试卷名称：第四章单元测验\r考试时间：12-10 12:00:00 至 12-16 22:00:00"
        "\r答题时长：9240分钟\r考试过程中如果出现页面卡死请重试")
    raw["uuid"] = "$CACG$04811f95-9e4b-4a8c-a80e-57e8849821e6"
    raw["sendTag"] = 0
    raw["extendParam"] = {"cparams": json.dumps({
        "funConfig": {"content": {
            "courseName": "线性代数A 2026~2027（1）",
            "startTime": str(int(datetime(2026, 12, 10, 4, 0, tzinfo=UTC).timestamp() * 1000)),
            "endTime": str(int(datetime(2026, 12, 16, 14, 0, tzinfo=UTC).timestamp() * 1000)),
            "title": "第四章单元测验", "courseId": 267166493,
            "key": "11510386-154893264"}}})}
    t, ev = notice_to_task(raw)
    assert ev is None and t is not None
    assert t.item_type == "quiz"                       # 「测验」归测验而非考试
    assert t.title == "第四章单元测验"
    assert t.exam_start_at == datetime(2026, 12, 10, 4, 0, tzinfo=UTC)
    assert t.exam_end_at == datetime(2026, 12, 16, 14, 0, tzinfo=UTC)
    assert t.due_at == t.exam_end_at                   # >12h 自主考试 → 窗口关闭
    assert t.raw_payload["courseName"] == "线性代数A 2026~2027（1）"
    assert t.raw_payload["examId"] == "11510386"
    assert t.url == ("https://notice.chaoxing.com/pc/notice/"
                     "$CACG$04811f95-9e4b-4a8c-a80e-57e8849821e6/detail"
                     "?sendTag=0&noticeIframe=true")


def test_new_exam_notice_without_cparams_infers_year():
    raw = _raw(
        "考试通知",
        "试卷名称：26级四级模拟考试时间：12-08 08:00:00 至 12-08 23:55:00答题时长：120分钟")
    raw["sendTime"] = "2026-12-07 22:20:01"
    t, _ = notice_to_task(raw)
    assert t is not None and t.item_type == "exam"
    assert t.exam_start_at == datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
    assert t.exam_end_at == datetime(2026, 12, 8, 15, 55, tzinfo=UTC)


def test_notice_detail_url_on_regular_task():
    raw = _raw("作业:X", "课程名称：A作业名称：X"
               "开始时间：2026-11-06 09:36结束时间：2026-11-10 23:55", "Z9")
    raw["uuid"] = "$CACG$94b68610-38cd-456e-9953-73f73d744ef1"
    raw["sendTag"] = 0
    t, _ = notice_to_task(raw)
    assert t is not None and t.url is not None and "noticeIframe=true" in t.url


def test_status_event_not_a_task():
    t, ev = notice_to_task(_raw(
        "作业打回通知",
        "课程名称：高等数学（1）作业名称：第二章综合作业"
        "开始时间：2026-11-01 22:15结束时间：2026-11-05 23:55作业形式：打回重做"))
    # 打回通知含完整模板但属状态事件 → 不生成新任务
    assert t is None and ev == "returned"


def test_exam_reminder_not_a_task():
    t, ev = notice_to_task(_raw(
        "考试提醒通知",
        "试卷名称：第四章单元测验考试时间：12-10 12:00:00 至 12-16 22:00:00"
        "答题时长：9240分钟你的考试仍未提交，请尽快作答！"))
    assert t is None and ev == "exam_reminder"


def test_teacher_notice_goes_to_notice_bucket():
    t, ev = notice_to_task(_raw(
        "第二章章测本周五-周日开放",
        "各位同学，本周五11月6日18:00-周日11月8日23:59进行第二章的章测，"
        "25个题，请合理安排时间。"))
    assert ev is None and t is not None
    assert t.item_type == "notice"          # 手写通知 V0.3 才走 AI
    assert "courseName" not in t.raw_payload


def test_notice_id_stability():
    # 相同 idCode → 相同 provider_item_id（幂等基础）
    t1, _ = notice_to_task(_raw("作业:X", "课程名称：A作业名称：X"
                                "开始时间：2026-11-06 09:36结束时间：2026-11-10 23:55", "Z9"))
    t2, _ = notice_to_task(_raw("作业:X", "课程名称：A作业名称：X"
                                "开始时间：2026-11-06 09:36结束时间：2026-11-10 23:55", "Z9"))
    assert t1.provider_item_id == t2.provider_item_id == "Z9"
