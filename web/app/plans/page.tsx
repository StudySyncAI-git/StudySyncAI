"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, fmtDue, post } from "@/lib/api";
import { Btn, Section, TypeBadge } from "@/components/ui";

interface PlanStep { title: string; note: string; date: string }
interface Plan { steps: PlanStep[]; generated_at?: string; model?: string;
  end?: string; materials?: number }
interface PlanResp { plan?: Plan; todo?: string; error?: string }
interface PlanTask {
  id: number; title: string; item_type: string; status: string;
  course: string; due_at: string | null; has_plan: boolean; plan: Plan | null;
}
interface CourseItem {
  id: number; name: string; teacher: string; materials: number;
  has_plan: boolean; plan: Plan | null;
}

/* AI 计划页（FR-6 / FR-7.4）：
   任务模式 = 把单个任务拆成 3~7 步，附在 To Do 待办内；
   课程模式 = 整门课的复习计划，基于知识库资料，落成一条独立 To Do 待办。 */
export default function Plans() {
  /* 默认按课程（用户主用场景），按任务作为备选 */
  const [mode, setMode] = useState<"task" | "course">("course");
  const [items, setItems] = useState<PlanTask[]>([]);
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [sel, setSel] = useState<number | null>(null);
  const [courseSel, setCourseSel] = useState<number | null>(null);
  const [endDate, setEndDate] = useState("");
  const [busy, setBusy] = useState(0);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (mode === "task") {
        const d = await api<{ items: PlanTask[] }>("/plan/tasks");
        setItems(d.items);
        setSel((s) => (s && d.items.some((t) => t.id === s) ? s
          : (d.items.find((t) => t.has_plan) ?? d.items[0])?.id ?? null));
      } else {
        const d = await api<{ items: CourseItem[] }>("/plan/courses");
        setCourses(d.items);
        setCourseSel((s) => (s && d.items.some((c) => c.id === s) ? s
          : (d.items.find((c) => c.has_plan) ?? d.items[0])?.id ?? null));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "请求失败");
    } finally {
      setLoading(false);
    }
  }, [mode]);

  useEffect(() => { const t = setTimeout(load, 150); return () => clearTimeout(t); }, [load]);

  const cur = items.find((t) => t.id === sel) ?? null;
  const curCourse = courses.find((c) => c.id === courseSel) ?? null;

  const genTask = async (id: number, again = false) => {
    if (again && !window.confirm("重新生成会覆盖当前计划（包括 To Do 里的清单项），继续？"))
      return;
    setBusy(id);
    setMsg(null);
    const r = await post<PlanResp>(`/tasks/${id}/plan`, {})
      .catch((e: Error): PlanResp => ({ error: e.message }));
    setBusy(0);
    if (r.error) { setMsg({ kind: "err", text: r.error }); return; }
    setMsg({ kind: "ok", text: `已生成 ${r.plan?.steps.length ?? 0} 步计划${r.todo ?? ""}` });
    load();
  };

  const genCourse = async (id: number, again = false) => {
    if (again && !window.confirm("重新生成会覆盖当前复习计划（更新同一条 To Do 待办），继续？"))
      return;
    setBusy(id);
    setMsg(null);
    const r = await post<PlanResp>(`/plan/course/${id}`, { end_date: endDate || undefined })
      .catch((e: Error): PlanResp => ({ error: e.message }));
    setBusy(0);
    if (r.error) { setMsg({ kind: "err", text: r.error }); return; }
    setMsg({ kind: "ok", text: `已生成 ${r.plan?.steps.length ?? 0} 阶段复习计划${r.todo ?? ""}` });
    load();
  };

  const stepsBlock = (plan: Plan | null, emptyHint: string) =>
    plan?.steps?.length ? (
      <ol className="flex flex-col gap-2">
        {plan.steps.map((s, i) => (
          <li key={i} className="glass-lite flex items-start gap-3 rounded-xl px-4 py-3">
            <span className="tabular mt-0.5 shrink-0 rounded-lg bg-[var(--accent)]/18 px-2 py-1 text-xs text-[var(--accent)]">
              {s.date}
            </span>
            <span className="min-w-0">
              <span className="block text-sm">{i + 1}. {s.title}</span>
              {s.note && (
                <span className="mt-0.5 block text-xs text-[var(--ink-dim)]">{s.note}</span>
              )}
            </span>
          </li>
        ))}
      </ol>
    ) : (
      <div className="rounded-xl border border-dashed border-white/12 px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
        {emptyHint}
      </div>
    );

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">AI 计划</h1>
        {/* 模式切换：按任务拆解 / 按课程复习 */}
        <div className="flex gap-1 rounded-xl bg-white/6 p-1">
          <button onClick={() => setMode("course")}
            className={`rounded-lg px-3 py-1.5 text-xs transition-colors ${
              mode === "course" ? "bg-[var(--accent)]/22 text-[var(--ink)]" : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
            按课程
          </button>
          <button onClick={() => setMode("task")}
            className={`rounded-lg px-3 py-1.5 text-xs transition-colors ${
              mode === "task" ? "bg-[var(--accent)]/22 text-[var(--ink)]" : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
            按任务
          </button>
        </div>
        <span className="text-xs text-[var(--ink-dim)]">
          {mode === "task"
            ? "把单个任务拆成分步计划，附在 To Do 待办内照着做"
            : "整门课的复习计划，基于知识库资料生成，落成一条独立待办"}
        </span>
      </div>

      {error && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl bg-[var(--c-exam)]/12 px-4 py-2.5 text-xs text-[var(--c-exam)]">
          <span>加载失败：{error.slice(0, 80)} —— 请确认本地服务已启动</span>
          <button onClick={load}
            className="rounded-lg bg-[var(--c-exam)]/15 px-2.5 py-1 transition-colors hover:bg-[var(--c-exam)]/25">
            重试
          </button>
        </div>
      )}
      {msg && (
        <div className={`mb-4 flex items-center justify-between gap-3 rounded-xl px-4 py-2.5 text-xs ${
          msg.kind === "ok"
            ? "bg-[var(--accent)]/14 text-[var(--ink)]"
            : "bg-[var(--c-exam)]/12 text-[var(--c-exam)]"}`}>
          <span>{msg.kind === "ok" ? `✓ ${msg.text}` : `⚠ ${msg.text}`}</span>
          {msg.kind === "err" && msg.text.includes("AI 接口") && (
            <Link href="/settings" className="shrink-0 underline">去设置 →</Link>
          )}
          <button onClick={() => setMsg(null)} className="ml-auto shrink-0 opacity-60">✕</button>
        </div>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[22rem_1fr]">
        {mode === "task" ? (
          <>
            <Section title={loading ? "加载中…" : `可规划任务 · ${items.length}`}>
              {/* 外层 glass-panel 不滚动（::after 高光才不会被滚走），滚动交给内层普通 div */}
              <div className="glass-panel rounded-2xl">
                <div className="max-h-[70vh] overflow-y-auto px-2 py-1">
                {loading ? (
                  Array.from({ length: 3 }).map((_, i) => (
                    <div key={i} className="flex items-center gap-3 rounded-xl px-4 py-3" aria-hidden="true">
                      <div className="h-3 w-10 shrink-0 animate-pulse rounded bg-white/10" />
                      <div className="h-3 flex-1 animate-pulse rounded bg-white/10" />
                    </div>
                  ))
                ) : items.length ? items.map((t) => (
                  <button key={t.id} onClick={() => { setSel(t.id); setMsg(null); }}
                    className={`flex w-full items-center gap-2.5 rounded-xl px-4 py-3 text-left transition-colors ${
                      sel === t.id ? "bg-[var(--accent)]/14" : "hover:bg-[var(--accent)]/8"}`}>
                    <TypeBadge type={t.item_type} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm">{t.title}</span>
                      <span className="block truncate text-xs text-[var(--ink-dim)]">
                        {t.course || "—"} · {fmtDue(t.due_at)}
                      </span>
                    </span>
                    {t.has_plan && (
                      <span className="shrink-0 rounded-full bg-[var(--accent)]/18 px-1.5 py-0.5 text-[10px] text-[var(--accent)]">
                        已有计划
                      </span>
                    )}
                  </button>
                )) : (
                  <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
                    暂无可规划的任务（需要有截止时间的作业/考试/测验）
                  </div>
                )}
                </div>
              </div>
            </Section>

            <Section title={cur ? "计划详情" : "选择一个任务"}>
              {cur ? (
                <div className="glass-panel rounded-2xl p-5">
                  <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate text-base font-medium">{cur.title}</div>
                      <div className="mt-0.5 text-xs text-[var(--ink-dim)]">
                        {cur.course || "—"} · 截止 {cur.due_at ? fmtDue(cur.due_at) : "无"}
                      </div>
                    </div>
                    <Btn tone="primary" onClick={() => genTask(cur.id, cur.has_plan)} disabled={busy === cur.id}>
                      {busy === cur.id ? "生成中…" : cur.has_plan ? "重新生成" : "生成计划"}
                    </Btn>
                  </div>
                  {stepsBlock(cur.plan,
                    "还没有计划。点「生成计划」，AI 会把任务拆成 3~7 步，每步带建议完成日期（自动避开截止后的时间）。")}
                  {cur.plan?.generated_at && (
                    <div className="mt-4 text-[11px] text-[var(--ink-dim)]">
                      生成于 {new Date(cur.plan.generated_at + "Z").toLocaleString()} · 模型 {cur.plan.model ?? "—"} · 步骤已同步到 To Do 待办清单
                    </div>
                  )}
                </div>
              ) : (
                <div className="glass-panel rounded-2xl px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
                  ← 从左侧选择一个任务开始
                </div>
              )}
            </Section>
          </>
        ) : (
          <>
            <Section title={loading ? "加载中…" : `课程 · ${courses.length}`}>
              {/* 外层 glass-panel 不滚动（::after 高光才不会被滚走），滚动交给内层普通 div */}
              <div className="glass-panel rounded-2xl">
                <div className="max-h-[70vh] overflow-y-auto px-2 py-1">
                {loading ? (
                  Array.from({ length: 3 }).map((_, i) => (
                    <div key={i} className="flex items-center gap-3 rounded-xl px-4 py-3" aria-hidden="true">
                      <div className="h-3 w-16 shrink-0 animate-pulse rounded bg-white/10" />
                      <div className="h-3 flex-1 animate-pulse rounded bg-white/10" />
                    </div>
                  ))
                ) : courses.length ? courses.map((c) => (
                  <button key={c.id} onClick={() => { setCourseSel(c.id); setMsg(null);
                      setEndDate(c.plan?.end ? c.plan.end.slice(0, 10) : ""); }}
                    className={`flex w-full items-center gap-2.5 rounded-xl px-4 py-3 text-left transition-colors ${
                      courseSel === c.id ? "bg-[var(--accent)]/14" : "hover:bg-[var(--accent)]/8"}`}>
                    <span className="shrink-0 text-sm">📚</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm">{c.name}</span>
                      <span className="block truncate text-xs text-[var(--ink-dim)]">
                        {c.materials ? `${c.materials} 份资料` : "知识库暂无资料"}{c.teacher ? ` · ${c.teacher}` : ""}
                      </span>
                    </span>
                    {c.has_plan && (
                      <span className="shrink-0 rounded-full bg-[var(--accent)]/18 px-1.5 py-0.5 text-[10px] text-[var(--accent)]">
                        已有计划
                      </span>
                    )}
                  </button>
                )) : (
                  <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">暂无课程</div>
                )}
                </div>
              </div>
            </Section>

            <Section title={curCourse ? "复习计划" : "选择一门课程"}>
              {curCourse ? (
                <div className="glass-panel rounded-2xl p-5">
                  <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate text-base font-medium">{curCourse.name}</div>
                      <div className="mt-0.5 text-xs text-[var(--ink-dim)]">
                        {curCourse.teacher || "—"} · {curCourse.materials ? `知识库 ${curCourse.materials} 份资料` : "知识库暂无资料（按课程名常规安排）"}
                      </div>
                    </div>
                    <Btn tone="primary" onClick={() => genCourse(curCourse.id, curCourse.has_plan)}
                      disabled={busy === curCourse.id}>
                      {busy === curCourse.id ? "生成中…" : curCourse.has_plan ? "重新生成" : "生成复习计划"}
                    </Btn>
                  </div>
                  <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-[var(--ink-dim)]">
                    复习终点：
                    <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)}
                      className="rounded-lg bg-white/8 px-2.5 py-1.5 text-xs text-[var(--ink)] outline-none focus:bg-white/12" />
                    <span>（留空 = 自动取该课最晚任务截止，默认 14 天）</span>
                  </div>
                  {stepsBlock(curCourse.plan,
                    "还没有复习计划。点「生成复习计划」，AI 按资料把课程拆成 4~8 个阶段，日期均匀排到终点。")}
                  {curCourse.plan?.generated_at && (
                    <div className="mt-4 text-[11px] text-[var(--ink-dim)]">
                      生成于 {new Date(curCourse.plan.generated_at + "Z").toLocaleString()} · 模型 {curCourse.plan.model ?? "—"} · 计划已写入 To Do（一条复习计划待办 + 清单项）
                    </div>
                  )}
                </div>
              ) : (
                <div className="glass-panel rounded-2xl px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
                  ← 从左侧选择一门课程开始
                </div>
              )}
            </Section>
          </>
        )}
      </div>
    </div>
  );
}
