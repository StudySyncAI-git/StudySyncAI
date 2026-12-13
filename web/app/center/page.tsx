"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fmtDue, post, TYPES } from "@/lib/api";
import { Btn, CheckCircle, TypeBadge } from "@/components/ui";

/* 任务中心（FR-8 V1.2）：local / todo / both 三模式，To Do 式两栏（分组 + 列表）。
   V1.2 锦上添花：拖拽（行间排序 + 拖到分组改期）、JSON/CSV 导出、To Do 导入、
   快捷键 + 紧凑模式。 */

type Mode = "local" | "todo" | "both";

interface Item {
  key: string;
  source: "local" | "todo";
  st_id: number | null;
  provider: string; // manual/todo 可拖拽改期；chaoxing 截止以老师为准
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

// 拖拽改期只对这三个分组生效（todo 模式没有它们 → 自动不可用）
const ACCEPT_DROP = new Set(["day", "planned", "nodue"]);
const isEditable = (i: Item) =>
  i.source === "todo" || i.provider === "manual" || i.provider === "todo";

const ORDER_KEY = "center:order";
const COMPACT_KEY = "center:compact";

/* 分组内手动排序：localStorage 记住每个分组的 key 顺序；
   拖过的按记忆顺序在前，没拖过的保持默认（截止升序）排后面。 */
function applyOrder(items: Item[], saved: string[] | undefined): Item[] {
  if (!saved?.length) return items;
  const rank = new Map(saved.map((k, n) => [k, n]));
  return [...items].sort((a, b) => {
    const ra = rank.get(a.key);
    const rb = rank.get(b.key);
    if (ra !== undefined && rb !== undefined) return ra - rb;
    if (ra !== undefined) return -1;
    if (rb !== undefined) return 1;
    return 0; // Array.sort 稳定 → 未拖过的保持原顺序
  });
}

function buildGroups(d: Resp, order: Record<string, string[]>): Group[] {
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
  // 默认视图：全部未完成待办，按截止时间由近及远（无截止沉底）
  groups.push({ key: "all", label: "全部（按截止）", icon: "▤", items: act });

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
  for (const g of groups) g.items = applyOrder(g.items, order[g.key]);
  return groups;
}

const p2 = (n: number) => String(n).padStart(2, "0");

export default function Center() {
  const [mode, setMode] = useState<Mode>("both");
  const [d, setD] = useState<Resp | null>(null);
  const [group, setGroup] = useState<string>("all");
  const [sel, setSel] = useState<string | null>(null); // 选中行（展开详情 + 快捷键光标）
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [nt, setNt] = useState(""); // 快速添加：标题
  const [nd, setNd] = useState(""); // 快速添加：截止日期（可选）
  const [note, setNote] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  // 拖拽 / 排序 / 紧凑 / 帮助 / 导入
  const [order, setOrder] = useState<Record<string, string[]>>({});
  const [drag, setDrag] = useState<Item | null>(null);
  const [overRow, setOverRow] = useState<{ key: string; pos: "before" | "after" } | null>(null);
  const [dropNav, setDropNav] = useState<string | null>(null);
  const [compact, setCompact] = useState(false);
  const [help, setHelp] = useState(false);
  const [impOpen, setImpOpen] = useState(false);
  const [impList, setImpList] = useState("");
  const [impBusy, setImpBusy] = useState(false);
  const addRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const saved = window.localStorage.getItem("center:mode") as Mode | null;
    if (saved && MODES.some((m) => m.key === saved)) setMode(saved);
    setCompact(window.localStorage.getItem(COMPACT_KEY) === "1");
    try { setOrder(JSON.parse(window.localStorage.getItem(ORDER_KEY) || "{}")); } catch { /* 损坏当没有 */ }
  }, []);
  useEffect(() => {
    window.localStorage.setItem("center:mode", mode);
  }, [mode]);
  useEffect(() => {
    window.localStorage.setItem(COMPACT_KEY, compact ? "1" : "0");
  }, [compact]);

  const load = useCallback(
    () => api<Resp>(`/center/tasks?mode=${mode}`)
      .then(setD)
      .catch(() => setNote({ tone: "err", text: "无法连接本地服务" })),
    [mode],
  );
  useEffect(() => {
    load();
    // V1.5.9：todo/both 模式每轮都要打微软 Graph（列清单 + 每清单任务），
    // 30s 一轮太密；本地模式只读库，保持 30s。外部改动由每小时对账兜底。
    const t = setInterval(load, mode === "local" ? 30000 : 120000);
    return () => clearInterval(t);
  }, [load, mode]);

  const groups = useMemo(() => (d ? buildGroups(d, order) : []), [d, order]);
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
        const r = await post<{ ok?: boolean; error?: string }>("/center/todo/complete", {
          list_id: i.list_id, task_id: i.task_id,
          done: !i.done, st_id: i.st_id ?? undefined,
        });
        if (r && r.ok === false) setNote({ tone: "err", text: r.error || "操作失败" });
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

  // ---------------- 拖拽：拖到左栏分组 = 改期 ----------------
  const reschedule = async (i: Item, gkey: string) => {
    if (!ACCEPT_DROP.has(gkey)) {
      setNote({ tone: "err", text: "这个分组按规则自动归类——改期请拖到「我的一天 / 已计划 / 无截止」" });
      return;
    }
    if (!isEditable(i)) {
      setNote({ tone: "err", text: "学习通任务的截止以老师设置为准，不能拖拽改期（手动建的可以）" });
      return;
    }
    const bj = new Date(Date.now() + 8 * 3600e3); // 北京「今天」
    const today = bj.toISOString().slice(0, 10);
    const dueDate = gkey === "day" ? today
      : gkey === "planned"
        ? new Date(bj.getTime() + 86400e3).toISOString().slice(0, 10) : "";
    const label = gkey === "day" ? "我的一天" : gkey === "planned" ? "已计划（明天截止）" : "无截止";
    try {
      const r = i.source === "todo"
        ? await post<{ ok?: boolean; error?: string }>("/center/todo/update",
            { list_id: i.list_id, task_id: i.task_id, due_date: dueDate })
        : await post<{ ok?: boolean; error?: string }>("/center/task/due",
            { st_id: i.st_id, due_date: dueDate });
      if (r && r.ok === false) {
        setNote({ tone: "err", text: r.error || "改期失败" });
        return;
      }
      setNote({ tone: "ok", text: `已把「${i.title.slice(0, 20)}」移到${label}` });
    } catch (e) {
      setNote({ tone: "err", text: e instanceof Error ? e.message : "改期失败" });
    }
    load();
  };

  // ---------------- 拖拽：行间拖动 = 组内排序 ----------------
  const reorder = (g: Group, dragKey: string, overKey: string, pos: "before" | "after") => {
    const keys = g.items.map((i) => i.key).filter((k) => k !== dragKey);
    const at = keys.indexOf(overKey);
    keys.splice(at < 0 ? keys.length : at + (pos === "after" ? 1 : 0), 0, dragKey);
    const next = { ...order, [g.key]: keys };
    setOrder(next);
    try { window.localStorage.setItem(ORDER_KEY, JSON.stringify(next)); } catch { /* 存不进就算了 */ }
  };

  // ---------------- 导出（纯前端，当前视图有什么导什么） ----------------
  const download = (name: string, mime: string, text: string, bom = false) => {
    const blob = new Blob([bom ? "﻿" + text : text], { type: mime });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  const stamp = () => {
    const t = new Date(Date.now() + 8 * 3600e3);
    return `${t.getUTCFullYear()}${p2(t.getUTCMonth() + 1)}${p2(t.getUTCDate())}`;
  };
  const exportJson = () => {
    if (!d) return;
    download(`studysync-${stamp()}.json`, "application/json",
      JSON.stringify({
        exported_at: new Date().toISOString(), mode: d.mode,
        count: d.items.length, items: d.items,
      }, null, 2));
    setNote({ tone: "ok", text: `已导出 ${d.items.length} 条（JSON）` });
  };
  const exportCsv = () => {
    if (!d) return;
    const esc = (v: unknown) => {
      const s = String(v ?? "");
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const head = ["标题", "来源", "类型", "课程", "列表", "状态", "截止", "重复", "重要", "链接"];
    const rows = d.items.map((i) => [
      i.title, i.source === "local" ? "本地" : "To Do",
      TYPES[i.item_type]?.label ?? i.item_type,
      i.course, i.list_name, i.done ? "已完成" : "进行中",
      i.due_at ?? "", RECURRENCE_LABEL[i.recurrence] ?? i.recurrence,
      i.important ? "是" : "", i.url ?? "",
    ].map(esc).join(","));
    download(`studysync-${stamp()}.csv`, "text/csv",
      [head.join(","), ...rows].join("\r\n"), true); // BOM：Excel 直接认 UTF-8
    setNote({ tone: "ok", text: `已导出 ${d.items.length} 条（CSV）` });
  };

  // ---------------- To Do 导入（只在 To Do 建的任务收进本地库） ----------------
  const doImport = async () => {
    const listId = impList || d?.lists[0]?.id || "";
    if (!listId) return;
    setImpBusy(true);
    setNote(null);
    try {
      const r = await post<{ ok?: boolean; error?: string; imported?: number;
        skipped?: number; course?: string }>("/center/todo/import", { list_id: listId });
      if (r && r.ok === false) {
        setNote({ tone: "err", text: r.error || "导入失败" });
      } else {
        setNote({ tone: "ok",
          text: `从「${r.course}」导入 ${r.imported} 条（跳过 ${r.skipped} 条已完成/已存在）` });
        setImpOpen(false);
      }
    } catch (e) {
      setNote({ tone: "err", text: e instanceof Error ? e.message : "导入失败" });
    }
    setImpBusy(false);
    load();
  };

  // ---------------- 快捷键 ----------------
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
        || t.tagName === "SELECT" || t.isContentEditable)) {
        if (e.key === "Escape") t.blur(); // 输入框里 Esc = 失焦，把键盘还给快捷键
        return;
      }
      if (e.key === "Escape") {
        if (help) setHelp(false);
        else setSel(null);
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const items = activeGroup?.items ?? [];
      const idx = items.findIndex((i) => i.key === sel);
      const jump = (k: string | null) => {
        setSel(k);
        if (k) document.querySelector(`[data-rowkey="${k}"]`)
          ?.scrollIntoView({ block: "nearest" });
      };
      switch (e.key) {
        case "?":
          setHelp((v) => !v);
          e.preventDefault();
          break;
        case "n":
          e.preventDefault();
          addRef.current?.focus();
          break;
        case "1": setMode("local"); setGroup("day"); break;
        case "2": setMode("todo"); setGroup("day"); break;
        case "3": setMode("both"); setGroup("day"); break;
        case "j": {
          const nx = items[Math.min(items.length - 1, idx + 1)] ?? items[0];
          if (nx) { e.preventDefault(); jump(nx.key); }
          break;
        }
        case "k": {
          const pv = items[idx <= 0 ? 0 : idx - 1] ?? items[0];
          if (pv) { e.preventDefault(); jump(pv.key); }
          break;
        }
        case " ": case "x": {
          const it = idx >= 0 ? items[idx] : null;
          if (it) { e.preventDefault(); toggle(it); } // 空格默认滚屏，吃掉
          break;
        }
        case "c": setCompact((v) => !v); break;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const navDrop = (g: Group) => ({
    onDragOver: (e: React.DragEvent) => {
      if (!drag) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      setDropNav(g.key);
    },
    onDragLeave: () => setDropNav((v) => (v === g.key ? null : v)),
    onDrop: (e: React.DragEvent) => {
      if (!drag) return;
      e.preventDefault();
      const item = drag;
      setDrag(null);
      setDropNav(null);
      reschedule(item, g.key);
    },
  });

  const navItem = (g: Group) => (
    <button
      key={g.key}
      onClick={() => { setGroup(g.key); setSel(null); }}
      {...navDrop(g)}
      className={`flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm transition-colors ${
        dropNav === g.key
          ? "bg-[var(--accent)]/24 shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.6)]"
          : activeGroup?.key === g.key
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
        <div
          data-rowkey={i.key}
          draggable={!i.done}
          onDragStart={(e) => {
            setDrag(i);
            setSel(i.key);
            e.dataTransfer.effectAllowed = "move";
            e.dataTransfer.setData("text/plain", i.key); // Firefox 必须 setData
          }}
          onDragEnd={() => { setDrag(null); setOverRow(null); setDropNav(null); }}
          onDragOver={(e) => {
            if (!drag || drag.key === i.key) return;
            e.preventDefault();
            e.dataTransfer.dropEffect = "move";
            const r = e.currentTarget.getBoundingClientRect();
            setOverRow({ key: i.key, pos: e.clientY < r.top + r.height / 2 ? "before" : "after" });
          }}
          onDrop={(e) => {
            if (!drag) return;
            e.preventDefault();
            e.stopPropagation(); // 别冒泡给外层（避免触发分组逻辑）
            if (drag.key !== i.key && activeGroup) {
              reorder(activeGroup, drag.key, i.key,
                overRow?.key === i.key ? overRow.pos : "before");
            }
            setDrag(null);
            setOverRow(null);
          }}
          className={`flex items-start gap-3 rounded-xl transition-colors hover:bg-[var(--accent)]/8 ${
            compact ? "px-3 py-1" : "px-4 py-2.5"
          } ${drag?.key === i.key ? "opacity-40" : ""} ${
            overRow?.key === i.key
              ? overRow.pos === "before"
                ? "shadow-[inset_0_2px_0_0_var(--accent)]"
                : "shadow-[inset_0_-2px_0_0_var(--accent)]"
              : ""
          }`}
        >
          <div className="pt-0.5">
            <CheckCircle done={i.done} disabled={busyKey === i.key} onCheck={() => toggle(i)} />
          </div>
          <button
            className="min-w-0 flex-1 text-left"
            onClick={() => setSel(open ? null : i.key)}
          >
            <div className={`${compact ? "text-[13px] leading-5" : "text-sm"} ${
              i.done ? "line-through opacity-50" : ""}`}>
              {i.title}
            </div>
            <div className={`${compact ? "mt-0.5" : "mt-1"} flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-[var(--ink-dim)]`}>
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
            {!i.done && isEditable(i) && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] opacity-70">改期：</span>
                {[["day", "今天"], ["planned", "明天"], ["nodue", "无截止"]].map(([k, l]) => (
                  <button key={k}
                    onClick={() => reschedule(i, k)}
                    className="rounded-lg bg-[color-mix(in_srgb,var(--ink)_8%,transparent)] px-2 py-1 text-[11px] transition-colors hover:bg-[var(--accent)]/16 hover:text-[var(--ink)]">
                    {l}
                  </button>
                ))}
              </div>
            )}
            <div className="mt-2 opacity-70">
              {i.source === "local"
                ? isEditable(i)
                  ? "勾选 = 标记已提交（To Do 同步完成，重复任务自动生成下一轮）；可拖到左栏分组改期"
                  : "勾选 = 标记已提交（To Do 待办同步完成，重复任务自动生成下一轮）；截止时间以学习通为准，不支持拖拽改期"
                : "在 To Do 端创建的任务；勾选只作用于远端待办；可拖到左栏分组改期，或「从 To Do 导入」收进本地库"}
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
          <button
            onClick={() => setCompact((v) => !v)}
            title="紧凑模式（C）"
            className="rounded-xl px-3 py-1.5 text-xs text-[var(--ink-dim)] transition-colors hover:bg-[var(--accent)]/8 hover:text-[var(--ink)]"
          >
            ⇵ {compact ? "舒适" : "紧凑"}
          </button>
          <button
            onClick={() => setHelp(true)}
            title="快捷键（?）"
            className="rounded-xl px-3 py-1.5 text-xs text-[var(--ink-dim)] transition-colors hover:bg-[var(--accent)]/8 hover:text-[var(--ink)]"
          >
            ?
          </button>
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
          ref={addRef}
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
        {/* 左栏：分组导航（可作拖拽改期的落点） */}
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
                {...navDrop(g)}
                className={`shrink-0 rounded-full px-3 py-1.5 text-xs transition-colors ${
                  dropNav === g.key
                    ? "bg-[var(--accent)]/30 text-[var(--ink)]"
                    : activeGroup?.key === g.key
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
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 px-2 text-[11px] text-[var(--ink-dim)]">
              <span>
                {d.total_active} 项进行中 · 模式「{MODES.find((m) => m.key === mode)?.label}」
                {mode !== "local" && d.authed && d.lists.length > 0 &&
                  ` · To Do ${d.lists.length} 个列表`}
              </span>
              <span className="ml-auto flex items-center gap-1">
                <button onClick={exportJson}
                  className="rounded-lg px-2 py-1 transition-colors hover:bg-[var(--accent)]/8 hover:text-[var(--ink)]">
                  ⤓ JSON
                </button>
                <button onClick={exportCsv}
                  className="rounded-lg px-2 py-1 transition-colors hover:bg-[var(--accent)]/8 hover:text-[var(--ink)]">
                  ⤓ CSV
                </button>
                {d.authed && (
                  <button onClick={() => setImpOpen((v) => !v)}
                    className="rounded-lg px-2 py-1 transition-colors hover:bg-[var(--accent)]/8 hover:text-[var(--ink)]">
                    ↑ 从 To Do 导入
                  </button>
                )}
              </span>
            </div>
          )}
          <div className="mt-1.5 px-2 text-[11px] text-[var(--ink-dim)] opacity-70">
            {activeGroup?.key === "all" && "当前按截止时间由近及远排列（无截止沉底）；"}
            拖任务到左栏「我的一天 / 已计划 / 无截止」改期（手动/To Do 任务）；行间上下拖动排序
          </div>

          {impOpen && d?.authed && (
            <div className="glass-panel mt-2 flex flex-wrap items-center gap-2 rounded-2xl p-3 text-xs">
              <span className="text-[var(--ink-dim)]">
                把 To Do 列表里「只在 To Do」的任务收进本地库（获得提醒/重复/搜索）：
              </span>
              <select
                value={impList}
                onChange={(e) => setImpList(e.target.value)}
                className="rounded-lg bg-[color-mix(in_srgb,var(--ink)_8%,transparent)] px-2.5 py-1.5 text-xs text-[var(--ink)] outline-none"
              >
                {!impList && <option value="">选择列表…</option>}
                {d.lists.map((l) => (
                  <option key={l.id} value={l.id}>{l.name}</option>
                ))}
              </select>
              <Btn tone="primary" onClick={doImport} disabled={impBusy || !(impList || d.lists[0])}>
                {impBusy ? "导入中…" : "导入"}
              </Btn>
              <Btn tone="ghost" onClick={() => setImpOpen(false)}>取消</Btn>
            </div>
          )}
        </div>
      </div>

      {/* 快捷键帮助 */}
      {help && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          onClick={() => setHelp(false)}
        >
          <div
            className="glass-panel max-w-sm rounded-2xl p-5"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 text-base font-semibold text-[var(--ink)]">键盘快捷键</div>
            <ul className="flex flex-col gap-1.5 text-xs text-[var(--ink-dim)]">
              {[
                ["N", "聚焦快速添加"],
                ["J / K", "下一条 / 上一 条（光标）"],
                ["空格 / X", "完成 / 重开光标所在任务"],
                ["1 / 2 / 3", "本地 / To Do / 合并"],
                ["C", "紧凑模式"],
                ["Esc", "收起详情 / 关闭弹层"],
                ["?", "本帮助"],
              ].map(([k, v]) => (
                <li key={k} className="flex items-center gap-3">
                  <kbd className="rounded-md bg-[color-mix(in_srgb,var(--ink)_10%,transparent)] px-2 py-0.5 font-mono text-[11px] text-[var(--ink)]">
                    {k}
                  </kbd>
                  <span>{v}</span>
                </li>
              ))}
            </ul>
            <div className="mt-3 text-[11px] opacity-60">点任意处关闭</div>
          </div>
        </div>
      )}
    </div>
  );
}
