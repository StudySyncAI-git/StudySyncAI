"use client";

import { useCallback, useEffect, useState } from "react";
import { api, fmtDue, post, put } from "@/lib/api";
import { Btn, CheckCircle, Section, StatusPill, TypeBadge } from "@/components/ui";
import { AddTaskButton } from "@/components/add-task";
import { PairQrMini } from "@/components/lan-pair";

interface DoneItem {
  id: number; title: string; item_type: string; status: string; course: string;
}

interface HomeworkProgress {
  answered: number; total: number; percent: number; checked_at?: string;
}

interface Dash {
  cx_profile?: { name?: string; uid?: string; avatar?: string; platform?: string };
  courses: number;
  source_tasks: number;
  todo_mappings: number;
  sync_failed: number;
  manual_queue: number;
  by_status: Record<string, number>;
  recent_synced: { id: number; title: string; item_type: string; status: string;
    course: string; due_at: string | null; url: string | null;
    progress?: HomeworkProgress | null }[];
  recent_done?: DoneItem[];
  recent_deleted?: DoneItem[];
  last_sync_at: string | null;
}

interface PollResp {
  started?: boolean;
  ok?: boolean; error?: string; message?: string; note?: string;
  tasks?: number; created?: number; updated?: number;
  skipped?: number; requests?: number; elapsed_s?: number;
}

interface PollProgress {
  running: boolean; stage: string; done: number; total: number;
  percent: number; message: string; elapsed_s?: number | null;
  last_error?: { kind?: string; message?: string; at?: number } | null;
  last_stats?: PollResp | null;
  started_at?: number | null;
}

/* 三天内（含逾期）的待办：用主题色轻底 + 左侧色条突出 */
const dueWithin3Days = (due: string | null | undefined) => {
  if (!due) return false;
  const t = new Date(due).getTime();
  return Number.isFinite(t) && t < Date.now() + 3 * 86400e3;
};

/* 作业答题卡进度：只由后端从作业任务读取；考试/测验不会传 progress */
function HomeworkProgress({ progress }: { progress?: HomeworkProgress | null }) {
  const p = progress && progress.total > 0 ? progress : null;
  const percent = p ? Math.max(0, Math.min(100, p.percent)) : 0;
  return (
    <span
      className="flex w-20 shrink-0 flex-col gap-0.5 sm:w-24"
      title={p
        ? `作业已完成 ${p.answered}/${p.total} 题（${percent}%）${p.checked_at ? ` · ${p.checked_at.slice(5, 16)}` : ""}`
        : "这份作业暂无答题卡进度"}
    >
      <span className="flex items-center justify-between text-[10px] leading-none text-[var(--ink-dim)]">
        <span>进度</span>
        <span className="tabular">{p ? `${p.answered}/${p.total}` : "—"}</span>
      </span>
      <span className="block h-1.5 w-full overflow-hidden rounded-full bg-[var(--accent)]/15">
        <span
          className="block h-full rounded-full bg-[var(--accent)] transition-[width] duration-500"
          style={{ width: `${percent}%` }}
        />
      </span>
    </span>
  );
}

export default function Dashboard() {
  const [d, setD] = useState<Dash | null>(null);
  const [busy, setBusy] = useState(false);
  const [pg, setPg] = useState<PollProgress | null>(null);
  const [intervalMin, setIntervalMin] = useState("10");
  const [intervalMsg, setIntervalMsg] = useState("");
  const [note, setNote] = useState<{ tone: "ok" | "warn" | "err"; text: string } | null>(null);
  /* 后台轮次（启动采集 / 定时轮询）的失败提示：手动采集走 note，两者互不覆盖 */
  const [bgError, setBgError] = useState<{ kind?: string; message?: string } | null>(null);
  const [showTrash, setShowTrash] = useState(false);
  const [cxok, setCxok] = useState(false);
  const [q, setQ] = useState("");

  /* 主页搜索：回车带 ?q= 跳任务页（任务页会自动落地过滤） */
  const goSearch = () => {
    const s = q.trim();
    window.location.href = s ? `/tasks/?q=${encodeURIComponent(s)}` : "/tasks/";
  };

  /* 从登录页授权成功跳回（?cxok=1）：清 URL 参数 + 弹欢迎横幅 */
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("cxok") === "1") {
      setCxok(true);
      window.history.replaceState({}, "", "/");
    }
  }, []);
  useEffect(() => {
    if (!cxok) return;
    setNote({
      tone: "ok",
      text: `✓ 学习通授权成功${d?.cx_profile?.name ? `，欢迎回来，${d.cx_profile.name}` : "，会话已建立"}`,
    });
  }, [cxok, d?.cx_profile?.name]);

  const act = async (id: number, op: "delete" | "restore" | "reopen") => {
    await post(`/tasks/${id}/${op}`).catch(() => {});
    if (op === "delete") setShowTrash(true);  // 删除后立即展开回收站，恢复键触手可及
    load();
  };

  const load = useCallback(
    () => api<Dash>("/dashboard")
      .then(setD)
      .catch(() => setNote({ tone: "err", text: "无法连接本地服务——请确认后端已启动" })),
    []);
  useEffect(() => {
    load();
    api<{ settings: Record<string, string | number | boolean> }>("/settings")
      .then((d) => setIntervalMin(String(d.settings.poll_interval_minutes ?? 10)))
      .catch(() => {});
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  }, [load]);

  /* V1.5.8：后台轮次（启动采集/定时轮询）失败也要看得见。
     之前只有手动点「立即采集」才会显示结果，后台失败完全无感——
     用户把「2 秒就因会话过期失败」误判成「开关没生效」。
     V1.5.9：同时驱动 pg —— 自动/启动那一轮也要出进度条。 */
  useEffect(() => {
    const watch = () => {
      api<PollProgress>("/system/poll-progress")
        .then((p) => {
          setPg(p);
          setBgError(p.last_error ?? null);
        })
        .catch(() => {});
    };
    watch();
    // V1.5.9：空闲 2s → 5s。启动那一轮十几秒，5s 仍能撞见；真在跑时由下面的
    // running 轮询接管（1s），不必空闲也高频打 /system/poll-progress。
    const t = window.setInterval(watch, 5000);
    return () => window.clearInterval(t);
  }, []);

  /* 任何一轮在跑（手动/启动/定时）都要让进度条动起来：空闲 5s 一次，
     运行中提到 1s 一次，否则自动那一轮根本看不到过程。 */
  useEffect(() => {
    if (!pg?.running) return;
    const t = window.setInterval(() => {
      api<PollProgress>("/system/poll-progress").then(setPg).catch(() => {});
    }, 1000);
    return () => window.clearInterval(t);
  }, [pg?.running]);

  const saveInterval = async () => {
    const n = Number(intervalMin);
    if (!Number.isFinite(n) || n < 1 || n > 1440) {
      setIntervalMsg("请输入 1–1440 之间的分钟数");
      return;
    }
    const r = await put<{ rejected_keys?: string[] }>("/settings",
      { poll_interval_minutes: n }).catch(() => ({ rejected_keys: ["网络异常"] }));
    setIntervalMsg(r.rejected_keys?.length
      ? `保存失败：${r.rejected_keys.join(", ")}`
      : `已保存：每 ${n} 分钟自动采集一轮（即时生效）`);
  };

  const poll = async () => {
    setBusy(true);
    setNote(null);
    // V1.6：/poll 改为立即返回（后台线程采集），结果从 poll-progress 的
    // last_stats / last_error 读取。轮询直到本轮结束（running 由 true→false）。
    const r: PollResp = await post<PollResp>("/poll")
      .catch((e: Error): PollResp => ({ ok: false, error: "request_failed", message: e.message }));
    if (!r?.started && r?.error !== "request_failed") {
      setBusy(false);
      setNote({ tone: "warn", text: "已有一轮采集正在进行（定时或另一台设备触发），本轮未重复发起" });
      return;
    }
    if (r?.error === "request_failed") {
      setBusy(false);
      setNote({ tone: "err", text: `采集请求失败：${r.message ?? "网络异常"}` });
      return;
    }
    // 等后台轮次结束：running 熄灭（或 started_at 变化后熄灭）
    let final: PollProgress | null = null;
    for (let i = 0; i < 300; i++) {          // 最多 5 分钟，覆盖长轮次
      await new Promise((res) => window.setTimeout(res, 600));
      const cur = await api<PollProgress>("/system/poll-progress").catch(() => null);
      if (cur) { setPg(cur); final = cur; }
      if (cur && !cur.running && (cur.last_stats || cur.last_error)) break;
    }
    if (final?.last_error) {
      const e = final.last_error;
      if (e.kind === "login_expired") {
        setNote({ tone: "warn", text: "学习通会话已过期——请到「登录 / 重新授权」页扫码恢复" });
      } else if (e.kind === "antispider") {
        setNote({ tone: "warn", text: `触发学习通反爬验证，本轮已停止：${e.message ?? ""}（稍后会自动恢复）` });
      } else {
        setNote({ tone: "err", text: `采集失败：${e.message ?? "详见日志"}` });
      }
    } else if (final?.last_stats) {
      const s = final.last_stats;
      setNote({
        tone: "ok",
        text: `采集完成：${s.tasks} 条任务处理（新增 ${s.created} · 更新 ${s.updated} · 跳过 ${s.skipped}）· ${s.requests} 次请求 · ${s.elapsed_s ?? final.elapsed_s}s`,
      });
      setBgError(null);  // 手动采集成功 → 清掉后台失败横幅
    }
    await load();
    setBusy(false);
  };

  const active = (d?.by_status.synced ?? 0) + (d?.by_status.manual_required ?? 0);

  return (
    <div>
      {note && (
        <div
          className={`mb-4 rounded-xl px-4 py-2.5 text-xs ${
            note.tone === "ok"
              ? "bg-[var(--accent)]/12 text-[var(--accent)]"
              : note.tone === "warn"
                ? "bg-[var(--c-quiz)]/12 text-[var(--c-quiz)]"
                : "bg-[var(--c-exam)]/12 text-[var(--c-exam)]"
          }`}
        >
          {note.text}
        </div>
      )}
      {/* V1.5.8：后台轮次失败横幅（启动采集 / 定时轮询），常驻直到下一轮成功 */}
      {bgError && (
        <div className="mb-4 rounded-xl bg-[var(--c-quiz)]/12 px-4 py-2.5 text-xs text-[var(--c-quiz)]">
          {bgError.kind === "login_expired" ? (
            <>
              后台采集失败：学习通会话已过期，任务状态不会更新。
              <a href="/login/" className="ml-1 underline">去「登录 / 重新授权」扫码恢复</a>
            </>
          ) : bgError.kind === "antispider" ? (
            <>后台采集被学习通反爬拦截，本轮已停止（稍后自动重试）：{bgError.message ?? ""}</>
          ) : (
            <>后台采集失败：{bgError.message ?? "详见日志"}</>
          )}
        </div>
      )}
      {/* 签名时刻：今日焦点玻璃卡 */}
      <div className="glass-panel mb-8 rounded-3xl p-8">
        {(d?.cx_profile?.name || cxok) && (
          <div className="mb-5 flex items-center gap-3">
            {d?.cx_profile?.avatar ? (
              <img
                src={d.cx_profile.avatar}
                alt={d.cx_profile.name ?? "头像"}
                referrerPolicy="no-referrer"
                className="h-10 w-10 rounded-full object-cover ring-1 ring-white/25"
                onError={(e) => { e.currentTarget.style.display = "none"; }}
              />
            ) : null}
            <div>
              <div className="text-sm font-medium">
                你好{d?.cx_profile?.name ? `，${d.cx_profile.name}` : ""} 👋
              </div>
              {d?.cx_profile?.platform && (
                <div className="mt-0.5 text-[11px] text-[var(--ink-dim)]">
                  {d.cx_profile.platform} · 学习通账号已连接
                </div>
              )}
            </div>
          </div>
        )}
        <div className="flex flex-wrap items-end justify-between gap-6">
          <div>
            <div className="text-xs tracking-widest text-[var(--ink-dim)]">
              正在进行的学习任务
            </div>
            <div className="mt-2 flex items-baseline gap-3">
              <span className="tabular text-7xl font-semibold leading-none">
                {d ? active : "…"}
              </span>
              <span className="text-sm text-[var(--ink-dim)]">
                项待办在册
                {d && d.manual_queue > 0 && (
                  <span className="text-[var(--c-quiz)]">
                    （{d.manual_queue} 项待你确认）
                  </span>
                )}
              </span>
            </div>
          </div>
          <div className="flex gap-8">
            {[
              { n: d?.by_status.submitted ?? 0, l: "已提交" },
              { n: (d?.by_status.withdrawn ?? 0) + (d?.by_status.ended ?? 0), l: "已结束" },
              { n: d?.sync_failed ?? 0, l: "同步失败" },
            ].map((x, i) => (
              <div key={i} className="text-center">
                <div className="tabular text-2xl font-medium">{x.n}</div>
                <div className="mt-1 text-[11px] text-[var(--ink-dim)]">{x.l}</div>
              </div>
            ))}
          </div>
          <div className="flex flex-col items-end gap-3">
            {/* V1.3：手机互联缩小版二维码，压在「添加任务 / 立即采集」上方 */}
            <PairQrMini />
            <div className="flex flex-wrap items-center gap-2">
              <form onSubmit={(e) => { e.preventDefault(); goSearch(); }}
                className="flex items-center gap-2 rounded-xl bg-[color-mix(in_srgb,var(--ink)_8%,transparent)] px-3 py-1.5 transition-colors focus-within:bg-[color-mix(in_srgb,var(--ink)_14%,transparent)] focus-within:shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.35)]">
                <span className="text-xs opacity-50">🔍</span>
                <input value={q} onChange={(e) => setQ(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); goSearch(); } }}
                  placeholder="搜索任务…"
                  className="w-24 bg-transparent text-xs outline-none placeholder:text-[var(--ink-dim)] sm:w-36" />
              </form>
              <AddTaskButton onDone={load} />
              <Btn tone="primary" onClick={poll} disabled={busy || !!pg?.running}>
                {busy ? "采集中…" : pg?.running ? "后台采集中…" : "立即采集一轮"}
              </Btn>
            </div>
            {/* 采集进度：任何一轮在跑都显示（手动 busy / 启动 / 定时轮询 pg.running） */}
            {(busy || pg?.running) && pg && (
              <div className="w-64 rounded-xl bg-white/8 px-3 py-2 text-left">
                <div className="mb-1 flex items-center justify-between text-[11px]">
                  <span className="text-[var(--ink)]">
                    {!busy && <span className="mr-1 text-[var(--ink-dim)]">自动 ·</span>}
                    {pg.stage || "采集中"}
                  </span>
                  <span className="tabular text-[var(--ink-dim)]">
                    {pg.total > 0 ? `${pg.done}/${pg.total} · ` : ""}
                    {pg.percent}%
                    {pg.elapsed_s ? ` · ${pg.elapsed_s}s` : ""}
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-white/12">
                  <div className="h-full rounded-full bg-[var(--accent)] transition-all duration-300"
                    style={{ width: `${pg.percent}%` }} />
                </div>
                {pg.message && <div className="mt-1 text-[10px] text-[var(--ink-dim)]">{pg.message}</div>}
              </div>
            )}
            {/* 自定义自动采集间隔（等价于设置页 poll_interval_minutes，改完即时生效） */}
            <div className="flex items-center gap-2 text-[11px] text-[var(--ink-dim)]">
              <span>自动采集间隔</span>
              <input type="number" min={1} max={1440} value={intervalMin}
                onChange={(e) => setIntervalMin(e.target.value)}
                className="w-16 rounded-lg bg-white/8 px-2 py-1 text-right text-xs text-[var(--ink)] outline-none" />
              <span>分钟</span>
              <button type="button" onClick={saveInterval}
                className="rounded-lg px-2 py-1 text-[var(--accent)] transition-colors hover:bg-white/8">
                保存
              </button>
            </div>
            {intervalMsg && <div className="text-[10px] text-[var(--ink-dim)]">{intervalMsg}</div>}
          </div>
        </div>
      </div>

      <Section
        title="最近同步"
        right={
          <span className="text-xs text-[var(--ink-dim)]">
            按截止由近及远{d?.last_sync_at ? ` · 最近活动 ${d.last_sync_at.slice(5, 16)}` : ""}
          </span>
        }
      >
        <div className="glass-panel rounded-2xl px-2 py-1">
          {d?.recent_synced.length ? (
            d.recent_synced.map((t) => {
              const done = ["submitted", "ended", "withdrawn"].includes(t.status);
              return (
              <div
                key={t.id}
                className={`relative isolate flex items-center gap-3 rounded-xl px-4 py-3 transition-colors hover:bg-[var(--accent)]/8 ${
                  dueWithin3Days(t.due_at)
                    ? "before:pointer-events-none before:-z-10 before:absolute before:inset-0 before:rounded-xl before:bg-[rgba(var(--accent-rgb),0.16)] before:shadow-[inset_3px_0_0_0_var(--accent)] before:content-['']"
                    : ""}`}
              >
                <CheckCircle done={done} onCheck={() =>
                  post(`/tasks/${t.id}/complete`).then(load).catch(() => {})} />
                <TypeBadge type={t.item_type} />
                <span className={`min-w-0 flex-1 truncate text-sm ${done ? "line-through opacity-50" : ""}`}>
                  <span className="text-[var(--ink-dim)]">{t.course}</span>
                  <span className="mx-2 opacity-40">·</span>
                  {/* V1.4：任务名直通学习通详情页（有链接才可点，如作业 all-task 的直达链接） */}
                  {t.url ? (
                    <a href={t.url} target="_blank" rel="noreferrer"
                      title="在学习通打开"
                      className="transition-colors hover:text-[var(--accent)] hover:underline">
                      {t.title} <span className="text-[10px] opacity-60">↗</span>
                    </a>
                  ) : t.title}
                </span>
                {t.item_type === "homework" && <HomeworkProgress progress={t.progress} />}
                <span className={`tabular relative z-10 hidden w-52 text-right text-xs sm:block ${
                  dueWithin3Days(t.due_at) ? "font-medium text-[var(--ink)]" : "text-[var(--ink-dim)]"}`}>
                  {fmtDue(t.due_at)}
                  {dueWithin3Days(t.due_at) && (
                    <span className="ml-1.5 rounded-full bg-[var(--accent)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--bg-base)]">
                      3天内
                    </span>
                  )}
                </span>
                <StatusPill status={t.status} />
              </div>
              );
            })
          ) : (
            <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
              还没有同步的任务——点击上方「立即采集一轮」试试
            </div>
          )}
        </div>
      </Section>

      {/* 最近完成：粉灰划线 + 删除键；删除可从回收站一键恢复 */}
      <Section
        title="最近完成"
        right={
          <Btn tone={d?.recent_deleted?.length ? "primary" : "ghost"}
            onClick={() => setShowTrash((v) => !v)}>
            ↩ 回收站{d?.recent_deleted?.length ? `（${d.recent_deleted.length}）可恢复` : ""}
          </Btn>
        }
      >
        {showTrash && (
          <div className="glass-panel mb-2 rounded-2xl px-2 py-1">
            {d?.recent_deleted?.length ? d.recent_deleted.map((t) => (
              <div key={t.id} className="flex items-center gap-3 rounded-xl px-4 py-2.5">
                <span className="min-w-0 flex-1 truncate text-xs text-[var(--ink-dim)]">
                  {t.title}
                </span>
                <Btn tone="primary" onClick={() => act(t.id, "restore")}>恢复</Btn>
              </div>
            )) : (
              <div className="px-4 py-6 text-center text-xs text-[var(--ink-dim)]">
                回收站是空的——删除的任务会在这里等着你反悔
              </div>
            )}
          </div>
        )}
        <div className="glass-panel rounded-2xl px-2 py-1">
          {d?.recent_done?.length ? d.recent_done.map((t) => (
            <div key={t.id}
              className="group flex items-center gap-3 rounded-xl px-4 py-2.5 transition-colors hover:bg-[var(--accent)]/8">
              <span className="text-xs text-[var(--ink-dim)] opacity-60">
                {t.status === "ended" ? "已截止" : "已提交"}
              </span>
              <TypeBadge type={t.item_type} />
              <span className="min-w-0 flex-1 truncate text-sm text-[var(--ink-dim)] opacity-70 line-through">
                <span className="no-underline opacity-70">{t.course}</span>
                <span className="mx-2 opacity-40">·</span>
                {t.title}
              </span>
              <span className="flex shrink-0 items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                <button onClick={() => act(t.id, "reopen")} title="恢复为进行中（取消勾选）"
                  className="rounded-md px-2 py-1 text-xs text-[var(--ink-dim)] transition-colors hover:bg-[var(--accent)]/15 hover:text-[var(--accent)]">
                  ↩
                </button>
                <button onClick={() => act(t.id, "delete")} title="删除（可从回收站恢复）"
                  className="rounded-md px-2 py-1 text-xs text-[var(--ink-dim)] transition-colors hover:bg-[var(--c-exam)]/15 hover:text-[var(--c-exam)]">
                  ✕
                </button>
              </span>
            </div>
          )) : (
            <div className="px-4 py-8 text-center text-xs text-[var(--ink-dim)]">
              还没有做完的任务
            </div>
          )}
        </div>
      </Section>
    </div>
  );
}
