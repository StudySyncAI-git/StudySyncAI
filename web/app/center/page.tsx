"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, fmtDue, post } from "@/lib/api";
import { Btn, CheckCircle, TypeBadge } from "@/components/ui";

/* 任务中心（FR-8 V1.2）：local / todo / both 三模式，To Do 式两栏（分组 + 列表）。 */

type Mode = "local" | "todo" | "both";

interface Item {
  key: string;
  source: "local" | "todo";
  st_id: number | null;
  title: string;
  item_type: string;
  status: string;
  course: string;
  list_name: string;
  due_at: string | null;
  url: string | null;
  done: boolean;
  important: boolean;
  recurrence: string;
  ms_task_id: string | null;
  list_id: string | null;
  task_id: string | null;
}

interface Resp {
  mode: Mode;
  authed: boolean;
  default_list_name: string;
  lists: { id: string; name: string }[];
  items: Item[];
  total_active: number;
}

interface Group {
  key: string;
  label: string;
  icon: string;
  items: Item[];
}

const MODES: { key: Mode; label: string; hint: string }[] = [
  { key: "local", label: "本地", hint: "只看 StudySync 库里的任务（无需微软账号）" },
  { key: "todo", label: "To Do", hint: "直接看 Microsoft To Do 的全部列表" },
  { key: "both", label: "合并", hint: "本地任务 + 只在 To Do 里建的任务，一个不漏" },
];

const RECURRENCE_LABEL: Record<string, string> = {
  daily: "每天", weekly: "每周", monthly: "每月", yearly: "每年",
};

function buildGroups(d: Resp): Group[] {
  const now = new Date();
  const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const act = d.items.filter((i) => !i.done);
  const done = d.items.filter((i) => i.done);
  // 「我的一天」按北京日期判断：local 任务的 due_at 是 UTC（带 Z），
  // 直接 slice(0,10) 会把北京深夜 0~8 点截止的任务错归前一天
  const dueDay = (i: Item): string => {
    if (!i.due_at) return "";
    if (i.source === "local") {
      const d0 = new Date(i.due_at);
      if (!Number.isNaN(d0.getTime())) {
        return new Date(d0.getTime() + 8 * 3600e3).toISOString().slice(0, 10);
      }
    }
    return i.due_at.slice(0, 10);  // To Do 的 dueDateTime 是纯日期语义
  };
  const groups: Group[] = [];

  if (d.mode === "todo") {
    const imp = act.filter((i) => i.important);
    if (imp.length) groups.push({ key: "important", label: "重要", icon: "★", items: imp });
    for (const lst of d.lists) {
      const its = act.filter((i) => i.list_id === lst.id);
      if (its.length) groups.push({ key: `list:${lst.id}`, label: lst.name, icon: "▤", items: its });
    }
  } else {
    const day = act.filter((i) => dueDay(i) && dueDay(i) <= todayStr);
    if (day.length) groups.push({ key: "day", label: "我的一天", icon: "☀", items: day });
    const imp = act.filter((i) => i.important);
    if (imp.length) groups.push({ key: "important", label: "重要 · 考试", icon: "★", items: imp });
    const planned = act.filter((i) => dueDay(i) > todayStr);
    if (planned.length) groups.push({ key: "planned", label: "已计划", icon: "🗓", items: planned });
    const noDue = act.filter((i) => !dueDay(i));
    if (noDue.length) groups.push({ key: "nodue", label: "无截止", icon: "⋯", items: noDue });
    if (d.mode === "both") {
      const only = act.filter((i) => i.source === "todo");
      if (only.length) groups.push({ key: "todoonly", label: "仅 To Do", icon: "▤", items: only });
    }
    // 课程分组（local/both）：每门课一行导航
    const byCourse = new Map<string, Item[]>();
    for (const i of act) {
      if (!i.course) continue;
      byCourse.set(i.course, [...(byCourse.get(i.course) ?? []), i]);
    }
    for (const [name, its] of byCourse) {
      groups.push({ key: `course:${name}`, label: name, icon: "📘", items: its });
    }
  }
  if (done.length) {
    groups.push({ key: "done", label: `已完成 · ${done.length}`, icon: "✓", items: done });
  }
  return groups;
}

export default function Center() {
  const [mode, setMode] = useState<Mode>("both");
  const [d, setD] = useState<Resp | null>(null);
  const [group, setGroup] = useState<string>("day");
  const [sel, setSel] = useState<string | null>(null); // 展开详情的行
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [nt, setNt] = useState(""); // 快速添加：标题
  const [nd, setNd] = useState(""); // 快速添加：截止日期（可选）
  const [note, setNote] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    const saved = window.localStorage.getItem("center:mode") as Mode | null;
    if (saved && MODES.some((m) => m.key === saved)) setMode(saved);
  }, []);
  useEffect(() => {
    window.localStorage.setItem("center:mode", mode);
  }, [mode]);

  const load = useCallback(
    () => api<Resp>(`/center/tasks?mode=${mode}`)
      .then(setD)
      .catch(() => setNote({ tone: "err", text: "无法连接本地服务" })),
    [mode],
  );
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [load]);

  const groups = useMemo(() => (d ? buildGroups(d) : []), [d]);
  const activeGroup = groups.find((g) => g.key === group) ?? groups[0] ?? null;
  const currentListId =
    group.startsWith("list:") ? group.slice(5) : d?.lists[0]?.id ?? "";
  const canAdd =
    mode !== "todo" || (d?.authed === true && !!currentListId);

  const toggle = async (i: Item) => {
    setBusyKey(i.key);
    setNote(null);
    try {
      if (i.source === "local" && i.st_id) {
        // 本地全链路：To Do 打勾 + 重复任务生成下一轮 + 系统提醒注销
        await post(`/tasks/${i.st_id}/${i.done ? "reopen" : "complete"}`);
      } else if (i.list_id && i.task_id) {
        await post("/center/todo/complete", {
          list_id: i.list_id, task_id: i.task_id,
          done: !i.done, st_id: i.st_id ?? undefined,
        });
      }
    } catch {
      setNote({ tone: "err", text: "操作失败，请稍后重试" });
    }
    setBusyKey(null);
    load();
  };

  const add = async () => {
    const title = nt.trim();
    if (!title) return;
    setNote(null);
    try {
      if (mode === "todo") {
        await post("/center/todo/task", {
          title, list_id: currentListId, due_date: nd || undefined,
        });
      } else {
        await post("/tasks/custom", { title, due_at: nd || undefined });
      }
      setNt("");
      setNd("");
      setNote({ tone: "ok", text: `已添加「${title.slice(0, 24)}」` });
    } catch {
      setNote({ tone: "err", text: "添加失败，请稍后重试" });
    }
    load();
  };

  const navItem = (g: Group) => (
    <button
      key={g.key}
      onClick={() => { setGroup(g.key); setSel(null); }}
      className={`flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm transition-colors ${
        activeGroup?.key === g.key
          ? "bg-[var(--accent)]/16 font-medium text-[var(--ink)] shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.3)]"
          : "text-[var(--ink-dim)] hover:bg-[var(--accent)]/8 hover:text-[var(--ink)]"
      }`}
    >
      <span className="w-4 shrink-0 text-center text-xs opacity-70">{g.icon}</span>
      <span className="min-w-0 flex-1 truncate">{g.label}</span>
      <span className="tabular shrink-0 text-[11px] opacity-60">{g.items.length}</span>
    </button>
  );

  const row = (i: Item) => {
    const open = sel === i.key;
    return (
      <div key={i.key}>
        <div className="flex items-start gap-3 rounded-xl px-4 py-2.5 transition-colors hover:bg-[var(--accent)]/8">
          <div className="pt-0.5">
            <CheckCircle done={i.done} disabled={busyKey === i.key} onCheck={() => toggle(i)} />
          </div>
          <button
            className="min-w-0 flex-1 text-left"
            onClick={() => setSel(open ? null : i.key)}
          >
            <div className={`text-sm ${i.done ? "line-through opacity-50" : ""}`}>
              {i.title}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-[var(--ink-dim)]">
              {i.source === "local" ? (
                <TypeBadge type={i.item_type} />
              ) : (
                <span className="rounded-md bg-[var(--accent)]/12 px-1.5 py-0.5 text-[var(--accent)]">
                  To Do
                </span>
              )}
              {i.course && <span className="max-w-40 truncate">{i.course}</span>}
              {i.source === "todo" && i.list_name && (
                <span className="max-w-40 truncate">{i.list_name}</span>
              )}
              {i.due_at && <span className="tabular">{fmtDue(i.due_at)}</span>}
              {i.recurrence && (
                <span>🔁 {RECURRENCE_LABEL[i.recurrence] ?? i.recurrence}</span>
              )}
              {i.important && <span className="text-[var(--c-exam)]">★</span>}
              {i.status === "manual_required" && (
                <span className="text-[var(--c-quiz)]">待确认</span>
              )}
            </div>
          </button>
        </div>

        {open && (
          <div className="mx-4 mb-2 rounded-xl bg-[color-mix(in_srgb,var(--ink)_6%,transparent)] px-4 py-3 text-xs leading-relaxed text-[var(--ink-dim)]">
            <div className="mb-1 text-[11px] uppercase tracking-widest opacity-60">
              {i.source === "local" ? "学习通 / 本地任务" : `To Do · ${i.list_name}`}
            </div>
            <div className="text-sm text-[var(--ink)]">{i.title}</div>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
              {i.course && <span>课程：{i.course}</span>}
              {i.due_at && <span>截止：{i.due_at.replace("T", " ").slice(0, 16)}</span>}
              {i.recurrence && <span>重复：{RECURRENCE_LABEL[i.recurrence] ?? i.recurrence}</span>}
              <span>状态：{i.done ? "已完成" : "进行中"}</span>
            </div>
            {i.url && (
              <a
                href={i.url}
                target="_blank"
                rel="noreferrer"
                className="mt-2 inline-block text-[var(--accent)] hover:underline"
              >
                去学习通打开 ↗
              </a>
            )}
            <div className="mt-2 opacity-70">
              {i.source === "local"
                ? "勾选 = 标记已提交（To Do 待办同步完成，重复任务自动生成下一轮）"
                : "在 To Do 端创建的任务；勾选只作用于远端待办"}
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">任务中心</h1>
        <div className="flex items-center gap-2">
          <div className="flex rounded-xl bg-[color-mix(in_srgb,var(--ink)_8%,transparent)] p-1">
            {MODES.map((m) => (
              <button
                key={m.key}
                title={m.hint}
                onClick={() => { setMode(m.key); setGroup("day"); }}
                className={`rounded-lg px-3.5 py-1.5 text-xs transition-colors ${
                  mode === m.key
                    ? "bg-[var(--accent)]/20 font-medium text-[var(--ink)] shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.35)]"
                    : "text-[var(--ink-dim)] hover:text-[var(--ink)]"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
          <Btn tone="ghost" onClick={load}>↻ 刷新</Btn>
        </div>
      </div>

      {note && (
        <div
          className={`mb-4 rounded-xl px-4 py-2.5 text-xs ${
            note.tone === "ok"
              ? "bg-[var(--accent)]/12 text-[var(--accent)]"
              : "bg-[var(--c-exam)]/12 text-[var(--c-exam)]"
          }`}
        >
          {note.text}
        </div>
      )}

      {mode !== "local" && d?.authed === false && (
        <div className="mb-4 rounded-xl bg-[var(--c-quiz)]/12 px-4 py-2.5 text-xs text-[var(--c-quiz)]">
          Microsoft To Do 未授权——「{MODES.find((m) => m.key === mode)?.label}」视图已降级为本地数据，
          可到「登录 / 重新授权」页连接
        </div>
      )}

      {/* 快速添加 */}
      <div className="glass-panel mb-4 flex flex-wrap items-center gap-2 rounded-2xl p-3">
        <span className="pl-1 text-sm opacity-50">＋</span>
        <input
          value={nt}
          onChange={(e) => setNt(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }}
          placeholder={
            mode === "todo"
              ? `添加到 To Do${activeGroup?.key.startsWith("list:") ? ` · ${activeGroup.label}` : ""}…`
              : "添加任务，回车保存…"
          }
          className="min-w-40 flex-1 bg-transparent text-sm outline-none placeholder:text-[var(--ink-dim)]"
        />
        <input
          type="date"
          value={nd}
          onChange={(e) => setNd(e.target.value)}
          className="rounded-lg bg-[color-mix(in_srgb,var(--ink)_8%,transparent)] px-2 py-1.5 text-xs text-[var(--ink-dim)] outline-none"
        />
        <Btn tone="primary" onClick={add} disabled={!canAdd || !nt.trim()}>
          添加
        </Btn>
      </div>

      <div className="flex gap-5">
        {/* 左栏：分组导航 */}
        <aside className="hidden w-52 shrink-0 md:block">
          <div className="glass-panel sticky top-6 rounded-2xl p-2">
            <div className="flex flex-col gap-1">
              {groups.length ? groups.map(navItem) : (
                <div className="px-3 py-6 text-center text-xs text-[var(--ink-dim)]">
                  {d ? "暂无任务" : "加载中…"}
                </div>
              )}
            </div>
          </div>
        </aside>

        {/* 主区：选中分组的任务列表 */}
        <div className="min-w-0 flex-1">
          {/* 小屏：分组横向 chips */}
          <div className="mb-3 flex gap-2 overflow-x-auto pb-1 md:hidden">
            {groups.map((g) => (
              <button
                key={g.key}
                onClick={() => { setGroup(g.key); setSel(null); }}
                className={`shrink-0 rounded-full px-3 py-1.5 text-xs transition-colors ${
                  activeGroup?.key === g.key
                    ? "bg-[var(--accent)]/20 text-[var(--ink)] shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.35)]"
                    : "bg-[color-mix(in_srgb,var(--ink)_8%,transparent)] text-[var(--ink-dim)]"
                }`}
              >
                {g.icon} {g.label} {g.items.length}
              </button>
            ))}
          </div>

          <div className="glass-panel rounded-2xl px-2 py-1">
            {activeGroup?.items.length ? (
              activeGroup.items.map(row)
            ) : (
              <div className="px-4 py-12 text-center text-sm text-[var(--ink-dim)]">
                {d ? "这个分组下没有任务——享受清净吧 ☕" : "加载中…"}
              </div>
            )}
          </div>

          {d && (
            <div className="mt-3 px-2 text-[11px] text-[var(--ink-dim)]">
              {d.total_active} 项进行中 · 模式「{MODES.find((m) => m.key === mode)?.label}」
              {mode !== "local" && d.authed && d.lists.length > 0 &&
                ` · To Do ${d.lists.length} 个列表`}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
