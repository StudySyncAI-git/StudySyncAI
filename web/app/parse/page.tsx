"use client";

import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import { Btn, Section, TypeBadge } from "@/components/ui";

interface Pending {
  id: number; title: string; item_type: string; course: string;
  ai: { classification: string; title: string; description: string;
    due_at: string | null; confidence: number; reason: string } | null;
  ai_confidence: number | null; ai_issues: string;
}

const CLASS_LABEL: Record<string, string> = {
  homework: "作业", exam: "考试", quiz: "测验",
  important_notice: "重要通知", announcement: "普通公告",
};

export default function Parse() {
  const [list, setList] = useState<Pending[]>([]);
  const [editing, setEditing] = useState<Pending | null>(null);
  const [form, setForm] = useState({ item_type: "important_notice", title: "", due_at: "" });
  const [msg, setMsg] = useState("");

  const load = useCallback(
    () => api<Pending[]>("/parse/pending").then(setList).catch(() => {}), []);
  useEffect(() => { load(); const t = setInterval(load, 20000); return () => clearInterval(t); }, [load]);

  const openEdit = (p: Pending) => {
    setEditing(p);
    setForm({
      item_type: p.ai?.classification ?? "important_notice",
      title: p.ai?.title || p.title,
      due_at: p.ai?.due_at ?? "",
    });
  };

  const confirm = async () => {
    if (!editing) return;
    const r = await post<{ action: string; detail: string }>(
      `/parse/${editing.id}/confirm`,
      { item_type: form.item_type, title: form.title, due_at: form.due_at || null },
    ).catch((e: Error) => ({ action: "error", detail: e.message }));
    setMsg(`#${editing.id} ${r.action}: ${r.detail}`);
    setEditing(null);
    load();
  };

  const reject = async (id: number) => {
    await post(`/parse/${id}/reject`).catch(() => {});
    load();
  };

  return (
    <div>
      <h1 className="mb-2 text-xl font-semibold">AI 解析</h1>
      <p className="mb-6 text-xs text-[var(--ink-dim)]">
        老师手写的通知会先由 AI 判断（系统模板通知不走 AI）。AI 拿不准的进入这里，由你一锤定音——未经确认绝不进待办。
      </p>
      {msg && <div className="mb-4 rounded-xl bg-[var(--accent)]/12 px-4 py-2 text-xs text-[var(--accent)]">{msg}</div>}

      <Section title={`待人工确认（${list.length}）`}>
        <div className="glass-panel rounded-2xl px-2 py-1">
          {list.length ? list.map((p) => (
            <div key={p.id} className="rounded-xl px-4 py-4 transition-colors hover:bg-white/5">
              <div className="flex items-center gap-3">
                <TypeBadge type={p.item_type} />
                <span className="min-w-0 flex-1 truncate text-sm">{p.title}</span>
                <span className="text-xs text-[var(--ink-dim)]">{p.course || "—"}</span>
                <Btn tone="primary" onClick={() => openEdit(p)}>确认入待办</Btn>
                <Btn tone="danger" onClick={() => reject(p.id)}>不是任务</Btn>
              </div>
              {p.ai && (
                <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 pl-1 text-xs text-[var(--ink-dim)]">
                  <span>AI 判断：
                    <span style={{ color: p.ai.confidence >= 0.75 ? "var(--accent)" : "var(--c-quiz)" }}>
                      {CLASS_LABEL[p.ai.classification] ?? p.ai.classification}
                      （置信度 {(p.ai.confidence * 100).toFixed(0)}%）
                    </span>
                  </span>
                  {p.ai.due_at && <span>时间：{p.ai.due_at.replace("T", " ")}</span>}
                  <span className="italic opacity-70">{p.ai.reason}</span>
                  {p.ai_issues && <span className="text-[var(--c-quiz)]">{p.ai_issues}</span>}
                </div>
              )}
            </div>
          )) : (
            <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
              队列空——AI 都拿得准，或还没有手写通知
            </div>
          )}
        </div>
      </Section>

      {editing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-6"
          onClick={() => setEditing(null)}>
          <div className="glass-panel w-full max-w-md rounded-2xl p-6" onClick={(e) => e.stopPropagation()}>
            <h3 className="mb-4 text-sm font-medium">确认任务（可修正 AI 的判断）</h3>
            <label className="mb-1 block text-xs text-[var(--ink-dim)]">类型</label>
            <div className="mb-4 flex gap-2">
              {["homework", "exam", "quiz", "important_notice"].map((t) => (
                <button key={t} onClick={() => setForm({ ...form, item_type: t })}
                  className={`rounded-lg px-3 py-1.5 text-xs ${form.item_type === t ? "bg-white/14" : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                  {CLASS_LABEL[t]}
                </button>
              ))}
            </div>
            <label className="mb-1 block text-xs text-[var(--ink-dim)]">标题</label>
            <input value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              className="mb-4 w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            <label className="mb-1 block text-xs text-[var(--ink-dim)]">
              截止时间（北京时间，可留空）
            </label>
            <input value={form.due_at} placeholder="2026-11-20 18:00"
              onChange={(e) => setForm({ ...form, due_at: e.target.value })}
              className="mb-6 w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            <div className="flex justify-end gap-2">
              <Btn onClick={() => setEditing(null)}>取消</Btn>
              <Btn tone="primary" onClick={confirm}>创建待办</Btn>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
