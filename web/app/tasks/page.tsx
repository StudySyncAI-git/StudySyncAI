"use client";

import { useCallback, useEffect, useState } from "react";
import { api, fmtDue, post, TYPES } from "@/lib/api";
import { Btn, CheckCircle, Section, StatusPill, TypeBadge } from "@/components/ui";
import { AddTaskButton } from "@/components/add-task";

interface Task {
  id: number; title: string; item_type: string; status: string;
  course: string; due_at: string | null; url: string | null;
  recurrence?: string;
  remote_status: string | null;
}

const RECURRENCE_LABEL: Record<string, string> = {
  daily: "每天", weekly: "每周", monthly: "每月", yearly: "每年",
};

/* 默认落在「待办」= 已同步在册的任务，不再把全部 106 条（含已阅通知、
   已结束、去重合并）一次性倒出来。「全部」仍可查看完整历史。 */
const STATUS_TABS = [
  ["synced", "待办"], ["", "全部"], ["manual_required", "待确认"],
  ["ignored", "已忽略"], ["submitted", "已提交"], ["withdrawn", "已撤回"],
] as const;

/* 当前页按截止时间升序，最紧急的排在最前；无截止时间的沉底。 */
const byDueAt = (a: Task, b: Task) => {
  if (!a.due_at && !b.due_at) return 0;
  if (!a.due_at) return 1;
  if (!b.due_at) return -1;
  return new Date(a.due_at).getTime() - new Date(b.due_at).getTime();
};

export default function Tasks() {
  const [list, setList] = useState<Task[]>([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("synced");
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const p = new URLSearchParams({ page: String(page), page_size: "20" });
    if (status) p.set("status", status);
    if (type) p.set("item_type", type);
    if (q) p.set("q", q);
    try {
      const d = await api<{ total: number; page: number; pages: number; items: Task[] }>(`/tasks?${p}`);
      setList([...d.items].sort(byDueAt));
      setPages(d.pages);
      setTotal(d.total);
    } catch (e) {
      // 失败时保留上一次成功的数据，但绝不把「请求失败」伪装成「没有任务」
      setError(e instanceof Error ? e.message : "请求失败");
    } finally {
      setLoading(false);
    }
  }, [status, type, q, page]);

  useEffect(() => {
    const t = setTimeout(load, 150);
    return () => clearTimeout(t);
  }, [load]);
  useEffect(() => { setPage(1); }, [status, type, q]);

  /* 从同步页等处跳转带 ?q=标题 时，落地即过滤（否则白跳） */
  useEffect(() => {
    const q0 = new URLSearchParams(window.location.search).get("q");
    if (q0) setQ(q0);
  }, []);

  const act = async (id: number, op: "ignore" | "resync" | "complete") => {
    await post(`/tasks/${id}/${op}`).catch(() => {});
    load();
  };

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-2">
        <h1 className="mr-4 text-xl font-semibold">任务</h1>
        <AddTaskButton onDone={load} />
        {STATUS_TABS.map(([v, l]) => (
          <button key={v} onClick={() => setStatus(v)}
            className={`rounded-lg px-3 py-1.5 text-xs transition-colors ${
              status === v ? "bg-white/12 text-[var(--ink)]" : "text-[var(--ink-dim)] hover:bg-white/6"}`}>
            {l}
          </button>
        ))}
        <span className="mx-2 hidden h-4 w-px bg-white/10 sm:block" />
        <button onClick={() => setType("")}
          className={`rounded-lg px-2.5 py-1.5 text-xs ${type === "" ? "bg-white/12" : "text-[var(--ink-dim)] hover:bg-white/6"}`}>
          全类型
        </button>
        {Object.entries(TYPES).filter(([k]) => k !== "important_notice").map(([k, t]) => (
          <button key={k} onClick={() => setType(type === k ? "" : k)}
            className="rounded-lg px-2.5 py-1.5 text-xs transition-colors"
            style={type === k
              ? { color: t.color, background: `color-mix(in srgb, ${t.color} 16%, transparent)` }
              : { color: "var(--ink-dim)" }}>
            {t.label}
          </button>
        ))}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜索标题…"
          className="ml-auto w-full rounded-lg bg-white/6 px-3 py-1.5 text-xs outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/10 sm:w-48" />
      </div>

      {error && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl bg-[var(--c-exam)]/12 px-4 py-2.5 text-xs text-[var(--c-exam)]">
          <span>加载失败：{error.slice(0, 80)} —— 请确认本地服务已启动</span>
          <button onClick={load}
            className="rounded-lg bg-[var(--c-exam)]/15 px-2.5 py-1 text-xs transition-colors hover:bg-[var(--c-exam)]/25">
            重试
          </button>
        </div>
      )}

      <Section
        title={loading ? "加载中…" : `共 ${total} 条`}
        right={loading ? null : <span className="text-xs text-[var(--ink-dim)]">按截止时间排序</span>}
      >
        <div className="glass-panel rounded-2xl px-2 py-1">
          {loading ? (
            Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="flex items-center gap-3 rounded-xl px-4 py-3" aria-hidden="true">
                <div className="h-5 w-5 shrink-0 animate-pulse rounded-full bg-white/10" />
                <div className="h-3 w-10 shrink-0 animate-pulse rounded bg-white/10" />
                <div className="h-3 flex-1 animate-pulse rounded bg-white/10" />
                <div className="hidden h-3 w-24 animate-pulse rounded bg-white/10 sm:block" />
              </div>
            ))
          ) : list.length ? list.map((t) => {
            const done = ["submitted", "ended"].includes(t.status);
            return (
              <div key={t.id} className="group flex items-center gap-3 rounded-xl px-4 py-3 transition-colors hover:bg-white/5">
                <CheckCircle done={done} onCheck={() => act(t.id, "complete")} />
                <TypeBadge type={t.item_type} />
                <div className="min-w-0 flex-1">
                  <div className={`truncate text-sm ${done ? "line-through opacity-50" : ""}`} title={t.title}>
                    {t.url ? (
                      <a href={t.url} target="_blank" rel="noreferrer"
                        className="hover:text-[var(--accent)] hover:underline">{t.title}</a>
                    ) : t.title}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-[var(--ink-dim)]" title={t.course || undefined}>
                    {t.course || "—"}
                  </div>
                </div>
                <span className="tabular hidden w-48 text-right text-xs text-[var(--ink-dim)] md:block">
                  {t.item_type === "notice" ? "—" : fmtDue(t.due_at)}
                  {t.recurrence && RECURRENCE_LABEL[t.recurrence] && (
                    <span title="重复任务：完成后自动生成下一轮"
                      className="ml-1.5 rounded-full bg-[var(--accent)]/18 px-1.5 py-0.5 text-[10px] text-[var(--accent)]">
                      🔁{RECURRENCE_LABEL[t.recurrence]}
                    </span>
                  )}
                </span>
                <StatusPill status={t.status} />
                {/* 操作常驻：触屏没有 hover，之前的 opacity-0 会让「同步/忽略」完全不可达 */}
                <div className="flex shrink-0 items-center gap-1 opacity-70 transition-opacity group-hover:opacity-100">
                  {(t.status === "manual_required" || t.status === "ignored"
                    || t.status === "retry_exhausted") && (
                    <Btn onClick={() => act(t.id, "resync")}>同步</Btn>
                  )}
                  {!["ignored", "withdrawn", "ended", "submitted"].includes(t.status) && (
                    <Btn onClick={() => act(t.id, "ignore")}>忽略</Btn>
                  )}
                </div>
              </div>
            );
          }) : error ? (
            <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
              数据暂时不可用，请点上方「重试」
            </div>
          ) : (
            <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
              没有匹配的任务
            </div>
          )}
        </div>
        {pages > 1 && (
          <div className="mt-4 flex flex-wrap items-center justify-center gap-1">
            <Btn disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>‹ 上一页</Btn>
            {(() => {
              const nums: (number | string)[] = [];
              for (let i = 1; i <= pages; i++) {
                if (i === 1 || i === pages || Math.abs(i - page) <= 2) nums.push(i);
                else if (nums[nums.length - 1] !== "…") nums.push("…");
              }
              return nums.map((n, i) =>
                typeof n === "number" ? (
                  <button key={i} onClick={() => setPage(n)}
                    className={`tabular min-w-8 rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                      n === page ? "bg-[var(--accent)]/22 text-[var(--ink)]"
                        : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                    {n}
                  </button>
                ) : (
                  <span key={i} className="px-1 text-xs text-[var(--ink-dim)]">…</span>
                ));
            })()}
            <Btn disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>下一页 ›</Btn>
          </div>
        )}
      </Section>
    </div>
  );
}
