"""V1.2.7：已提交状态广播 + 弱源跨课程族判重。

用户报的 bug：学习通已提交 3-1/3-4 作业，待办里还挂着。根因有三层：
1. 手机列表（mwork 弱源）撞通知源让位时 return 短路，「已提交」随之被埋；
2. 同名任务散在双课程行（「高等数学(1)」vs「2026级高等数学（1）过程考核」），
   只标 mwork 自己，用户看到的通知源行不动；
3. 弱源课程挂靠歧义导致影子任务（retry_exhausted）重复建待办。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import SourceTask, TodoTask
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync.engine import SyncEngine, course_family

UTC = timezone.utc
TITLE = "3-4作业-少题版"


def _course(pid: str, name: str) -> CanonicalCourse:
    return CanonicalCourse(provider="chaoxing", provider_course_id=pid,
                           clazz_id=pid + "z", name=name)


COURSE_A = _course("cA", "高等数学(1)")
COURSE_B = _course("cB", "2026级高等数学（1）过程考核")   # 同族双课程行
COURSE_X = _course("cX", "线性代数A(1)")                   # 不同族


def _mk(pid: str, submitted: bool, course: CanonicalCourse) -> CanonicalTask:
    due = datetime.now(UTC) + timedelta(days=2)
    return CanonicalTask(
        provider="chaoxing", provider_course_id=course.provider_course_id,
        clazz_id=course.clazz_id, item_type="homework", provider_item_id=pid,
        title=TITLE, due_at=due,
        raw_payload={"submitted": submitted,
                     "submit_state": "已完成" if submitted else "未提交"})


def _twin(db, engine: SyncEngine, course: CanonicalCourse, pid: str,
          status: str = "synced", with_mapping: bool = True) -> SourceTask:
    """直接造一条历史孪生行（模拟双课程行遗留），可选带 To Do 映射。"""
    st = SourceTask(provider="chaoxing",
                    course_id=engine.upsert_course(course).id,
                    item_type="homework", provider_item_id=pid, title=TITLE,
                    status=status, raw_json="{}", content_hash="h" + pid)
    db.add(st)
    db.commit()
    if with_mapping:
        db.add(TodoTask(source_task_id=st.id, ms_list_id="l",
                        ms_task_id="t-" + pid, status="active",
                        remote_status="active", last_synced_hash="h" + pid))
        db.commit()
    return st


# ---------------- 课程名族 ----------------

def test_course_family():
    assert course_family("高等数学(1)", "2026级高等数学（1）过程考核")
    assert not course_family("高等数学(1)", "高等数学(2)")    # 学期序号不同≠同族
    assert not course_family("高等数学(1)", "线性代数A(1)")
    assert course_family("线代", "线代")                       # 自身


# ---------------- 已提交广播 ----------------

def test_submitted_broadcast_marks_family_twins(db, fake_graph):
    """手机列表报「已完成」：mwork 自己 + 双课程行的通知源孪生全部 submitted，
    各自的 To Do 待办全部打勾——用户界面挂的那条终于动了。"""
    engine = SyncEngine(db, fake_graph, "")
    r = engine.push(COURSE_A, _mk("HEXAAA", submitted=False, course=COURSE_A))
    assert r.action == "created"            # 通知源行建了待办（有映射）
    _twin(db, engine, COURSE_B, "HEXBBB")   # 另一课程行的孪生（带映射）

    r = engine.push(COURSE_B, _mk("mwork:hash1", submitted=True, course=COURSE_B))
    assert r.action == "skipped" and "已提交" in r.detail and "联动 2" in r.detail

    statuses = {st.provider_item_id: st.status
                for st in db.scalars(select(SourceTask)).all()}
    assert statuses["mwork:hash1"] == "submitted"
    assert statuses["HEXAAA"] == "submitted"
    assert statuses["HEXBBB"] == "submitted"
    # 两条映射都补了完成补丁
    patches = [p for _, p in fake_graph.updated]
    assert sum(1 for p in patches if p.get("status") == "completed") == 2


def test_submitted_broadcast_no_cross_family(db, fake_graph):
    """不同族课程里恰好同名的作业（线代也有 3-4）不能被误标。"""
    engine = SyncEngine(db, fake_graph, "")
    st_x = _twin(db, engine, COURSE_X, "XXX1")
    engine.push(COURSE_B, _mk("mwork:h2", submitted=True, course=COURSE_B))
    db.refresh(st_x)
    assert st_x.status == "synced"


def test_submitted_broadcast_skips_manual(db, fake_graph):
    """用户手动建的同名任务不代做主。"""
    engine = SyncEngine(db, fake_graph, "")
    st_m = SourceTask(provider="manual",
                      course_id=engine.upsert_course(COURSE_A).id,
                      item_type="homework", provider_item_id="man:1",
                      title=TITLE, status="synced", raw_json="{}",
                      content_hash="hm")
    db.add(st_m)
    db.commit()
    engine.push(COURSE_B, _mk("mwork:h3", submitted=True, course=COURSE_B))
    db.refresh(st_m)
    assert st_m.status == "synced"


# ---------------- 弱源跨课程族判重 ----------------

def test_weak_source_superseded_across_family_courses(db, fake_graph):
    """弱源挂错课程行（挂到 B，孪生在 A）：判重让位，不再重复建待办
    ——治「影子任务 retry_exhausted 后建出重复待办」。"""
    engine = SyncEngine(db, fake_graph, "")
    r1 = engine.push(COURSE_A, _mk("HEXCCC", submitted=False, course=COURSE_A))
    assert r1.action == "created"

    r2 = engine.push(COURSE_B, _mk("mwork:h4", submitted=False, course=COURSE_B))
    assert r2.action == "skipped" and "重复" in r2.detail
    st_mw = db.scalars(select(SourceTask).where(
        SourceTask.provider_item_id == "mwork:h4")).one()
    assert st_mw.status == "superseded"
    assert len(fake_graph.created) == 1      # 没有第二个待办


# ---------------- 类型错位 + 伪课程兜底（第三章章测案例） ----------------

def test_submitted_broadcast_type_mismatch(db, fake_graph):
    """通知源判 exam、考试列表判 quiz 的章测：类型错位也能广播到。"""
    engine = SyncEngine(db, fake_graph, "")
    # 通知源行（exam，真课程，用户看到的那条）
    st_notice = _twin(db, engine, COURSE_A, "HEXEEE")
    st_notice.item_type = "exam"
    db.commit()
    # 考试列表行（quiz，挂在伪课程「通知中心」），raw 无课程名
    pseudo = _course("cN", "通知中心")
    exam_task = CanonicalTask(
        provider="chaoxing", provider_course_id="", clazz_id="",
        item_type="quiz", provider_item_id="examlist:zzz", title=TITLE,
        raw_payload={"submitted": True, "submit_state": "已交"})
    engine.push(pseudo, exam_task)
    db.refresh(st_notice)
    assert st_notice.status == "submitted"   # 唯一族兜底命中


def test_submitted_broadcast_pseudo_two_families_no_guess(db, fake_graph):
    """伪课程 + 同名考试散在两个不同课程族：不猜，一个都不标。"""
    engine = SyncEngine(db, fake_graph, "")
    st_a = _twin(db, engine, COURSE_A, "HEXFFF")
    st_x = _twin(db, engine, COURSE_X, "HEXGGG")
    pseudo = _course("cN", "通知中心")
    engine.push(pseudo, CanonicalTask(
        provider="chaoxing", provider_course_id="", clazz_id="",
        item_type="quiz", provider_item_id="examlist:yyy", title=TITLE,
        raw_payload={"submitted": True, "submit_state": "已交"}))
    db.refresh(st_a)
    db.refresh(st_x)
    assert st_a.status == "synced" and st_x.status == "synced"


# ---------------- 考试未交白名单（用户规则） ----------------

def test_exam_pending_whitelist(db, fake_graph):
    """窗口内 + 不在考试列表任何行 → 已交；未开考/已结束/在列表的不动。"""
    from datetime import datetime, timedelta, timezone
    import json as _json
    from app.models import Course as CourseModel
    from app.sync.pipeline import exam_pending_whitelist

    engine = SyncEngine(db, fake_graph, "")
    course_row = engine.upsert_course(COURSE_A)

    def _mk_exam(pid: str, start_off_h: float, end_off_h: float) -> SourceTask:
        now = datetime.now(timezone.utc)
        raw = {"exam_start_at": (now + timedelta(hours=start_off_h)).isoformat(),
               "exam_end_at": (now + timedelta(hours=end_off_h)).isoformat()}
        st = SourceTask(provider="chaoxing", course_id=course_row.id,
                        item_type="exam", provider_item_id=pid, title=TITLE,
                        status="synced", raw_json=_json.dumps(raw),
                        content_hash="h" + pid)
        db.add(st)
        db.commit()
        return st

    in_window = _mk_exam("N1", -10, +8)     # 开考中、窗口内、不在列表 → 标
    not_started = _mk_exam("N2", +10, +30)  # 未开考 → 不动
    finished = _mk_exam("N3", -50, -10)     # 已结束 → 不动

    from app.schemas.canonical import CanonicalTask as CT
    listed = CT(provider="chaoxing", provider_course_id="", clazz_id="",
                item_type="quiz", provider_item_id="examlist:in1",
                title="军事理论", raw_payload={"submitted": False, "submit_state": "未交"})
    n = exam_pending_whitelist(db, engine, [listed])
    assert n == 1
    db.refresh(in_window)
    db.refresh(not_started)
    db.refresh(finished)
    assert in_window.status == "submitted"
    assert not_started.status == "synced"
    assert finished.status == "synced"
