"use client";

import { useState } from "react";
import { createPortal } from "react-dom";
import { post } from "@/lib/api";
import { Btn } from "@/components/ui";

/* 添加任务入口（手动任务 + 学习通链接登记），首页与任务页共用 */

/* 提醒预设档（分钟，截止前）：与全局默认一致 */
const PRESET_REMINDERS = [
  { m: 180, l: "3小时" }, { m: 120, l: "2小时" },
  { m: 60, l: "1小时" }, { m: 15, l: "15分钟" },
];
const RECURRENCE_OPTIONS = [
  ["", "不重复"], ["daily", "每天"], ["weekly", "每周"],
  ["monthly", "每月"], ["yearly", "每年"],
] as const;

const fmtMin = (m: number) =>
  m >= 60 && m % 60 === 0 ? `${m / 60}小时` : `${m}分钟`;

export function AddTaskButton({ onDone, label = "＋ 添加任务" }: {
  onDone?: () => void; label?: string }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"manual" | "link">("manual");
  const [form, setForm] = useState({ title: "", course_name: "", item_type: "homework", due_at: "", url: "", recurrence: "" });
  /* 提醒时间（分钟，截止前）：默认 = 之前的 3小时/2小时/1小时/15分钟 */
  const [reminders, setReminders] = useState<number[]>([180, 120, 60, 15]);
  const [customMin, setCustomMin] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const toggleReminder = (m: number) =>
    setReminders((rs) => rs.includes(m) ? rs.filter((x) => x !== m) : [...rs, m]);

  const addCustomReminder = () => {
    const m = parseInt(customMin, 10);
    if (!Number.isFinite(m) || m < 1 || m > 43200) return;
    setReminders((rs) => (rs.includes(m) ? rs : [...rs, m].sort((a, b) => b - a)));
    setCustomMin("");
  };

  interface CustomResp { action?: string; detail?: string; error?: string; title?: string }
  const submit = async () => {
    setBusy(true);
    const body = mode === "link"
      ? { url: form.url }
      : { title: form.title, course_name: form.course_name || undefined,
          item_type: form.item_type, due_at: form.due_at || undefined,
          recurrence: form.recurrence || undefined,
          reminder_times: reminders };
    const r = await post<CustomResp>("/tasks/custom", body)
      .catch((e: Error): CustomResp => ({ error: e.message }));
    setBusy(false);
    if (r.error) {
      setMsg(r.error);
      return;
    }
    setMsg(`已添加：${r.title ?? ""}`);
    setForm({ title: "", course_name: "", item_type: "homework", due_at: "", url: "", recurrence: "" });
    setReminders([180, 120, 60, 15]);
    setTimeout(() => { setOpen(false); setMsg(""); onDone?.(); }, 800);
  };

  const modal = open ? createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-6"
      onClick={() => setOpen(false)}>
          <div className="glass-panel w-full max-w-md rounded-2xl p-6" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex gap-2">
              <button onClick={() => setMode("manual")}
                className={`rounded-lg px-3 py-1.5 text-xs ${mode === "manual" ? "bg-white/14" : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                手动添加
              </button>
              <button onClick={() => setMode("link")}
                className={`rounded-lg px-3 py-1.5 text-xs ${mode === "link" ? "bg-white/14" : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                学习通链接
              </button>
            </div>
            {mode === "manual" ? (
              <div className="flex flex-col gap-3">
                <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })}
                  placeholder="任务标题（如：写论文 / 交实验报告）"
                  className="rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
                <div className="flex gap-2">
                  <input value={form.course_name} onChange={(e) => setForm({ ...form, course_name: e.target.value })}
                    placeholder="分类（可选，如：个人）"
                    className="w-1/2 rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
                  <select value={form.item_type}
                    onChange={(e) => setForm({ ...form, item_type: e.target.value })}
                    className="w-1/2 rounded-lg bg-white/8 px-3 py-2 text-sm outline-none">
                    <option value="homework">作业</option>
                    <option value="exam">考试</option>
                    <option value="quiz">测验</option>
                    <option value="important_notice">重要事务</option>
                  </select>
                </div>
                <input value={form.due_at} onChange={(e) => setForm({ ...form, due_at: e.target.value })}
                  placeholder="截止时间（可选，如 2026-11-20 18:00，北京时间）"
                  className="rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
                <div className="flex gap-2">
                  <select value={form.recurrence}
                    onChange={(e) => setForm({ ...form, recurrence: e.target.value })}
                    className="w-1/2 rounded-lg bg-white/8 px-3 py-2 text-sm outline-none">
                    {RECURRENCE_OPTIONS.map(([v, l]) => (
                      <option key={v} value={v}>重复：{l}</option>
                    ))}
                  </select>
                  <p className="w-1/2 self-center text-[11px] leading-snug text-[var(--ink-dim)]">
                    完成后自动生成下一轮待办（学微软 To Do）
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] text-[var(--ink-dim)]">截止前提醒：</span>
                  {PRESET_REMINDERS.map((p) => (
                    <button key={p.m} type="button" onClick={() => toggleReminder(p.m)}
                      className={`rounded-full px-2.5 py-1 text-[11px] transition-colors ${
                        reminders.includes(p.m)
                          ? "bg-[var(--accent)]/30 text-[var(--ink)]"
                          : "bg-white/8 text-[var(--ink-dim)] hover:bg-white/14"}`}>
                      {p.l}
                    </button>
                  ))}
                  {reminders.filter((m) => !PRESET_REMINDERS.some((p) => p.m === m)).map((m) => (
                    <button key={m} type="button" onClick={() => toggleReminder(m)}
                      title="点按移除"
                      className="rounded-full bg-[var(--accent)]/30 px-2.5 py-1 text-[11px] text-[var(--ink)]">
                      {fmtMin(m)} ✕
                    </button>
                  ))}
                  <input value={customMin}
                    onChange={(e) => setCustomMin(e.target.value.replace(/[^0-9]/g, ""))}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addCustomReminder(); } }}
                    onBlur={addCustomReminder}
                    placeholder="+分钟"
                    className="w-16 rounded-full bg-white/8 px-2.5 py-1 text-[11px] outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/14" />
                  {reminders.length === 0 && (
                    <span className="text-[11px] text-[var(--ink-dim)]">已全部关闭（不提醒）</span>
                  )}
                </div>
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                <textarea value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })}
                  placeholder="粘贴学习通任务页的浏览器地址（目前支持 AI 实践模块，如期末论文）"
                  className="h-24 rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
                <p className="text-[11px] leading-relaxed text-[var(--ink-dim)]">
                  登记一次即可：系统会持续跟踪该任务的截止时间和提交状态，交了自动打勾。
                </p>
              </div>
            )}
            <div className="mt-5 flex items-center justify-between">
              {msg && <span className="text-xs text-[var(--accent)]">{msg}</span>}
              <div className="ml-auto flex gap-2">
                <Btn onClick={() => setOpen(false)}>取消</Btn>
                <Btn tone="primary" onClick={submit} disabled={busy}>添加</Btn>
              </div>
            </div>
          </div>
        </div>,
    document.body) : null;

  return (
    <>
      <Btn tone="primary" onClick={() => { setOpen(true); setMsg(""); }}>{label}</Btn>
      {modal}
    </>
  );
}
