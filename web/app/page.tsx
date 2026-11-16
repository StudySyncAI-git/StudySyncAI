"use client";

import { useCallback, useEffect, useState } from "react";
import { api, fmtDue, post } from "@/lib/api";
import { Btn, CheckCircle, Section, StatusPill, TypeBadge } from "@/components/ui";
import { AddTaskButton } from "@/components/add-task";
import { PairQrMini } from "@/components/lan-pair";

interface DoneItem {
  id: number; title: string; item_type: string; status: string; course: string;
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
    course: string; due_at: string | null; url: string | null }[];
  recent_done?: DoneItem[];
  recent_deleted?: DoneItem[];
  last_sync_at: string | null;
}

interface PollResp {
  ok?: boolean; error?: string; message?: string; note?: string;
  tasks?: number; created?: number; updated?: number;
  skipped?: number; requests?: number; elapsed_s?: number;
}

export default function Dashboard() {
  const [d, setD] = useState<Dash | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "warn" | "err"; text: string } | null>(null);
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
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  }, [load]);

  const poll = async () => {
    setBusy(true);
    setNote(null);
    const r: PollResp = await post<PollResp>("/poll")
      .catch((e: Error): PollResp => ({ ok: false, error: "request_failed", message: e.message }));
    if (r?.error === "login_expired") {
      setNote({ tone: "warn", text: "学习通会话已过期——请到「登录 / 重新授权」页扫码恢复" });
    } else if (r?.error === "antispider") {
      setNote({ tone: "warn", text: `触发学习通反爬验证，本轮已停止：${r.message ?? ""}（稍后会自动恢复）` });
    } else if (r?.error === "request_failed") {
      setNote({ tone: "err", text: `采集请求失败：${r.message ?? "网络异常"}` });
    } else if (r?.ok) {
      setNote({
        tone: "ok",
        text: `采集完成：${r.tasks} 条任务处理（新增 ${r.created} · 更新 ${r.updated} · 跳过 ${r.skipped}）· ${r.requests} 次请求 · ${r.elapsed_s}s`,
      });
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
              <Btn tone="primary" onClick={poll} disabled={busy}>
                {busy ? "采集中…" : "立即采集一轮"}
              </Btn>
            </div>
          </div>
        </div>
      </div>

      <Section
        title="最近同步"
        right={
          <span className="text-xs text-[var(--ink-dim)]">
            {d?.last_sync_at ? `最近活动 ${d.last_sync_at.slice(5, 16)}` : ""}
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
                className="flex items-center gap-3 rounded-xl px-4 py-3 transition-colors hover:bg-[var(--accent)]/8"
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
                <span className="tabular hidden w-44 text-right text-xs text-[var(--ink-dim)] sm:block">
                  {fmtDue(t.due_at)}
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
