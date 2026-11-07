"use client";

import { useCallback, useEffect, useState } from "react";
import { api, fmtDue, post, TYPES } from "@/lib/api";
import { Btn, CheckCircle, Section, StatusPill, TypeBadge } from "@/components/ui";
import { AddTaskButton } from "@/components/add-task";

interface Task {
  id: number; title: string; item_type: string; status: string;
  course: string; due_at: string | null; url: string | null;
  remote_status: string | null;
}

const STATUS_TABS = [
  ["", "全部"], ["synced", "已同步"], ["manual_required", "待确认"],
  ["ignored", "已忽略"], ["submitted", "已提交"], ["withdrawn", "已撤回"],
] as const;

export default function Tasks() {
  const [list, setList] = useState<Task[]>([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("");
  const [type, setType] = useState("");
  const [q, setQ] = useState("");

  const load = useCallback(() => {
    const p = new URLSearchParams({ page: String(page), page_size: "20" });
    if (status) p.set("status", status);
    if (type) p.set("item_type", type);
    if (q) p.set("q", q);
    api<{ total: number; page: number; pages: number; items: Task[] }>(`/tasks?${p}`)
      .then((d) => { setList(d.items); setPages(d.pages); setTotal(d.total); })
      .catch(() => {});
  }, [status, type, q, page]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);
  useEffect(() => { setPage(1); }, [status, type, q]);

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
        <span className="mx-2 h-4 w-px bg-white/10" />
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
          className="ml-auto w-48 rounded-lg bg-white/6 px-3 py-1.5 text-xs outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/10" />
      </div>

      <Section title={`共 ${total} 条`}>
        <div className="glass-panel rounded-2xl px-2 py-1">
          {list.length ? list.map((t) => {
            const done = ["submitted", "ended"].includes(t.status);
            return (
            <div key={t.id} className="group flex items-center gap-3 rounded-xl px-4 py-3 transition-colors hover:bg-white/5">
              <CheckCircle done={done} onCheck={() => act(t.id, "complete")} />
              <TypeBadge type={t.item_type} />
              <div className="min-w-0 flex-1">
                <div className={`truncate text-sm transition-all ${done ? "line-through opacity-50" : ""}`}>
                  {t.url ? (
                    <a href={t.url} target="_blank" rel="noreferrer"
                      className="hover:text-[var(--accent)] hover:underline">{t.title}</a>
                  ) : t.title}
                </div>
                <div className="mt-0.5 text-xs text-[var(--ink-dim)]">{t.course || "—"}</div>
              </div>
              <span className="tabular hidden w-48 text-right text-xs text-[var(--ink-dim)] md:block">
                {t.item_type === "notice" ? "—" : fmtDue(t.due_at)}
              </span>
              <StatusPill status={t.status} />
              <div className="w-24 shrink-0 text-right opacity-0 transition-opacity group-hover:opacity-100">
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
          }) : (
            <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">没有匹配的任务</div>
          )}
        </div>
        {pages > 1 && (
          <div className="mt-4 flex items-center justify-center gap-1">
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
