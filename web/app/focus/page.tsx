"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, del, post } from "@/lib/api";
import { Btn, Section } from "@/components/ui";

interface Cell { date: string; minutes: number; sessions: number; level: number }
interface Stats {
  today_min: number; week_min: number; total_min: number; sessions: number;
  active_days: number; streak: number; best_streak: number; days: number;
  heatmap: Cell[];
}
interface SessionItem {
  id: number; started_at: string; duration_min: number; course: string; note: string;
}
interface CourseLite { id: number; name: string }

/* 专注页（FR-9）：计时器 + GitHub 风格热力图 + 打卡统计。
   热度档位与后端 level_of 对齐：空 / <30 / <60 / <120 / ≥120 分钟。 */
const LEVEL_ALPHA = [0, 0.25, 0.45, 0.68, 0.95];
const PRESETS = [25, 45, 90];

/* 会话持久化：跳到站内其他页面会卸载本组件，计时状态全丢（回来归零）。
   把起点/累计暂停/目标存进 localStorage，回到本页按时间戳精确恢复 ——
   真实秒表语义：人在别的页面/关掉浏览器再开，专注照常计时。 */
const SK = "focus:session";
interface SavedSession {
  start: number; pausedTotal: number; pausedAt: number; target: number; running: boolean;
}
const saveSession = (s: SavedSession) => {
  try { localStorage.setItem(SK, JSON.stringify(s)); } catch { /* 私隐模式等存不进就算了 */ }
};
const clearSession = () => {
  try { localStorage.removeItem(SK); } catch { /* 同上 */ }
};

const p2 = (n: number) => String(n).padStart(2, "0");
/* 记住上次选的目标（含自定义），下次进页自动套上——「自动设置目标时间」 */
const TARGET_KEY = "focus:last-target";
const loadLastTarget = (): number => {
  const v = parseInt(localStorage.getItem(TARGET_KEY) || "", 10);
  return Number.isFinite(v) && v >= 0 && v <= 1440 ? v : 0;
};
const fmtSec = (s: number) => s >= 3600
  ? `${Math.floor(s / 3600)}:${p2(Math.floor((s % 3600) / 60))}:${p2(s % 60)}`
  : `${p2(Math.floor(s / 60))}:${p2(s % 60)}`;
const fmtMin = (m: number) => m === 0 ? "0 分"
  : m < 60 ? `${m} 分` : `${Math.floor(m / 60)} 时${m % 60 ? ` ${m % 60} 分` : ""}`;
const localDate = (d = new Date()) =>
  `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
const fmtSession = (iso: string) => {
  const d = new Date(iso);
  return `${d.getMonth() + 1}月${d.getDate()}日 ${p2(d.getHours())}:${p2(d.getMinutes())}`;
};

export default function Focus() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [courses, setCourses] = useState<CourseLite[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // 计时器：idle → run ⇄ pause → save（结束不足 1 分钟直接打回 idle）
  const [phase, setPhase] = useState<"idle" | "run" | "pause" | "save">("idle");
  const [sec, setSec] = useState(0);
  const [target, setTarget] = useState(0); // 0 = 自由计时
  const [customT, setCustomT] = useState(""); // 自定义目标输入框内容
  const [startEpoch, setStartEpoch] = useState(0);
  const [saveCourse, setSaveCourse] = useState("");
  const [saveNote, setSaveNote] = useState("");

  // 计时真相源：时间戳差值（浏览器后台会节流 setInterval，累加秒数会越走越慢；
  // 改成「现在 − 起点 − 累计暂停」，回前台一次 tick 就自动校正）
  const startRef = useRef(0);
  const pausedTotalRef = useRef(0);
  const pausedAtRef = useRef(0);
  const elapsedSec = () =>
    Math.max(0, Math.floor((Date.now() - startRef.current - pausedTotalRef.current) / 1000));

  // 手动补录
  const [mMin, setMMin] = useState("");
  const [mDate, setMDate] = useState(localDate());
  const [mCourse, setMCourse] = useState("");
  const [mNote, setMNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (phase !== "run") return;
    const tick = () => setSec(elapsedSec());
    tick();
    const t = setInterval(tick, 1000);
    // 从别的标签页切回来时立刻校正一次，不等下一秒
    const onVis = () => { if (!document.hidden) tick(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", onVis); };
  }, [phase]);

  // 回到本页：恢复进行中的计时（浏览器重启也能接上；超 24h 的残留视为早已放弃）
  useEffect(() => {
    let s: SavedSession | null = null;
    try { s = JSON.parse(localStorage.getItem(SK) || "null") as SavedSession | null; } catch { /* 损坏当没有 */ }
    if (!s || !s.start) { setTarget(loadLastTarget()); return; } // 没有进行中的计时 → 套用上次目标
    const now = Date.now();
    const elapsed = Math.max(0,
      Math.floor(((s.running ? now : s.pausedAt || now) - s.start - s.pausedTotal) / 1000));
    if (elapsed > 86400) { clearSession(); return; }
    startRef.current = s.start;
    pausedTotalRef.current = s.pausedTotal;
    setTarget(s.target || 0);
    setStartEpoch(s.start);
    if (s.running) {
      pausedAtRef.current = 0;
      setPhase("run"); // interval effect 立即 tick 一次，表针直接校到正确位置
    } else {
      // 暂停中恢复：把暂停期间流逝的墙钟并入累计暂停，表针冻结在按下暂停那一刻
      pausedTotalRef.current += Math.max(0, now - (s.pausedAt || now));
      pausedAtRef.current = now;
      setSec(elapsed);
      setPhase("pause");
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [st, ss] = await Promise.all([
        api<Stats>("/focus/stats?days=182"),
        api<{ items: SessionItem[] }>("/focus/sessions?page_size=20"),
      ]);
      setStats(st);
      setSessions(ss.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : "请求失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api<CourseLite[]>("/courses").then(setCourses).catch(() => {});
  }, []);

  const reset = () => {
    clearSession();
    setPhase("idle"); setSec(0); setTarget(0);
    setSaveCourse(""); setSaveNote("");
  };

  const finish = () => {
    const minutes = Math.floor(sec / 60);
    if (minutes < 1) {
      setMsg({ kind: "err", text: "这次专注不足 1 分钟，先不记录啦" });
      reset();
      return;
    }
    clearSession(); // 进入保存阶段即视为计时结束，别再恢复
    setPhase("save");
  };

  const savePending = async () => {
    setBusy(true);
    const r = await post<{ ok?: boolean; error?: string }>("/focus", {
      duration_min: Math.floor(sec / 60),
      started_ms: startEpoch,
      course_id: saveCourse || undefined,
      note: saveNote,
    }).catch((e: Error) => ({ error: e.message }));
    setBusy(false);
    if (r.error) { setMsg({ kind: "err", text: r.error }); return; }
    setMsg({ kind: "ok", text: `已记录 ${Math.floor(sec / 60)} 分钟专注 🔥` });
    reset();
    load();
  };

  const addManual = async () => {
    const m = parseInt(mMin, 10);
    if (!m || m < 1 || m > 1440) {
      setMsg({ kind: "err", text: "分钟数需在 1~1440 之间" });
      return;
    }
    setBusy(true);
    const r = await post<{ ok?: boolean; error?: string }>("/focus", {
      duration_min: m,
      started_ms: mDate && mDate !== localDate()
        ? new Date(`${mDate}T12:00:00`).getTime() : undefined,
      course_id: mCourse || undefined,
      note: mNote,
    }).catch((e: Error) => ({ error: e.message }));
    setBusy(false);
    if (r.error) { setMsg({ kind: "err", text: r.error }); return; }
    setMsg({ kind: "ok", text: `已补录 ${m} 分钟` });
    setMMin(""); setMNote(""); setMCourse("");
    load();
  };

  const rm = async (id: number) => {
    await del(`/focus/${id}`).catch(() => {});
    load();
  };

  const courseSelect = (v: string, set: (s: string) => void) => (
    <select value={v} onChange={(e) => set(e.target.value)}
      className="w-full rounded-lg bg-white/8 px-2.5 py-1.5 text-xs text-[var(--ink)] outline-none focus:bg-white/12">
      <option value="">不关联课程</option>
      {courses.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </select>
  );

  const StatCard = ({ big, sub }: { big: string; sub: string }) => (
    <div className="glass-lite rounded-2xl px-4 py-3">
      <div className="tabular text-lg font-semibold">{big}</div>
      <div className="mt-0.5 text-[11px] text-[var(--ink-dim)]">{sub}</div>
    </div>
  );

  const pct = target > 0 ? Math.min(100, (sec / 60 / target) * 100) : 0;

  /* 带记忆的目标设置：预设与自定义统一走这里，localStorage 存最近一次选择 */
  const pickTarget = (m: number) => {
    setTarget(m);
    try { localStorage.setItem(TARGET_KEY, String(m)); } catch { /* 存不进就算了 */ }
  };
  const applyCustom = () => {
    const m = parseInt(customT, 10);
    if (!Number.isFinite(m) || m < 1 || m > 1440) {
      setMsg({ kind: "err", text: "自定义目标需在 1~1440 分钟之间" });
      return;
    }
    pickTarget(m);
  };

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">专注</h1>
        <span className="text-xs text-[var(--ink-dim)]">
          计时学习，攒起你的热力图 —— 每一格都是真实专注的分钟数
        </span>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatCard big={`${stats?.today_min ?? 0} 分`} sub="今日专注" />
        <StatCard big={fmtMin(stats?.week_min ?? 0)} sub="近 7 天" />
        <StatCard big={`🔥 ${stats?.streak ?? 0} 天`} sub={`连续打卡 · 最长 ${stats?.best_streak ?? 0} 天`} />
        <StatCard big={fmtMin(stats?.total_min ?? 0)} sub={`累计 · ${stats?.sessions ?? 0} 次 · ${stats?.active_days ?? 0} 天有记录`} />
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
          msg.kind === "ok" ? "bg-[var(--accent)]/14 text-[var(--ink)]"
            : "bg-[var(--c-exam)]/12 text-[var(--c-exam)]"}`}>
          <span>{msg.kind === "ok" ? `✓ ${msg.text}` : `⚠ ${msg.text}`}</span>
          <button onClick={() => setMsg(null)} className="ml-auto shrink-0 opacity-60">✕</button>
        </div>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[22rem_1fr]">
        <div className="flex flex-col gap-4">
          {phase === "save" ? (
            <Section title="保存这次专注">
              <div className="glass-panel rounded-2xl p-5">
                <div className="text-center">
                  <div className="tabular text-3xl font-semibold text-[var(--accent)]">
                    {Math.floor(sec / 60)} 分钟
                  </div>
                  <div className="mt-1 text-xs text-[var(--ink-dim)]">
                    {new Date(startEpoch).toLocaleString()} 开始
                  </div>
                </div>
                <div className="mt-4 flex flex-col gap-2">
                  {courseSelect(saveCourse, setSaveCourse)}
                  <input value={saveNote} onChange={(e) => setSaveNote(e.target.value)}
                    placeholder="备注（可选），如：线代第三章"
                    className="rounded-lg bg-white/8 px-2.5 py-1.5 text-xs outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/12" />
                  <div className="mt-1 flex gap-2">
                    <button onClick={savePending} disabled={busy}
                      className="flex-1 rounded-xl bg-[var(--accent)]/20 px-4 py-2 text-sm shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] transition-colors hover:bg-[var(--accent)]/30 disabled:opacity-40">
                      保存记录
                    </button>
                    <Btn onClick={reset}>放弃</Btn>
                  </div>
                </div>
              </div>
            </Section>
          ) : (
            <Section title="计时器">
              <div className="glass-panel rounded-2xl p-5">
                <div className="text-center">
                  <div className="tabular text-5xl font-semibold transition-colors"
                    style={phase === "run" ? { color: "var(--accent)" } : undefined}>
                    {fmtSec(sec)}
                  </div>
                  <div className="mt-1 text-xs text-[var(--ink-dim)]">
                    {phase === "idle" ? "准备好了就开始" : phase === "run" ? "专注中…" : "已暂停"}
                  </div>
                </div>

                {target > 0 && phase !== "idle" && (
                  <div className="mt-4">
                    <div className="mb-1 flex justify-between text-[11px] text-[var(--ink-dim)]">
                      <span>目标 {target} 分钟</span>
                      <span className="tabular">{Math.round(pct)}%</span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-white/8">
                      <div className="h-full rounded-full transition-all"
                        style={{ width: `${pct}%`, background: "var(--accent)" }} />
                    </div>
                  </div>
                )}

                <div className="mt-4 flex flex-wrap items-center justify-center gap-1.5">
                  <span className="text-[11px] text-[var(--ink-dim)]">目标</span>
                  {PRESETS.map((m) => (
                    <button key={m} onClick={() => pickTarget(m)} disabled={phase !== "idle"}
                      className={`rounded-lg px-2.5 py-1 text-xs transition-colors disabled:opacity-40 ${
                        target === m ? "bg-[var(--accent)]/22 text-[var(--ink)]"
                          : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                      {m} 分
                    </button>
                  ))}
                  <button onClick={() => pickTarget(0)} disabled={phase !== "idle"}
                    className={`rounded-lg px-2.5 py-1 text-xs transition-colors disabled:opacity-40 ${
                      target === 0 ? "bg-[var(--accent)]/22 text-[var(--ink)]"
                        : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                    自由
                  </button>
                  {/* 自定义目标：输入分钟数回车或点「设」；选中后与预设一样进目标条 */}
                  <span className="flex items-center gap-1">
                    <input type="number" min={1} max={1440} value={customT}
                      onChange={(e) => setCustomT(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); applyCustom(); } }}
                      disabled={phase !== "idle"} placeholder="自定义"
                      className="w-20 rounded-lg bg-white/8 px-2 py-1 text-xs tabular outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/12 disabled:opacity-40" />
                    <button onClick={applyCustom} disabled={phase !== "idle"}
                      className={`rounded-lg px-2 py-1 text-xs transition-colors disabled:opacity-40 ${
                        target > 0 && !PRESETS.includes(target)
                          ? "bg-[var(--accent)]/22 text-[var(--ink)]"
                          : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
                      设
                    </button>
                  </span>
                </div>
                {target > 0 && !PRESETS.includes(target) && phase === "idle" && (
                  <div className="mt-1.5 text-center text-[11px] text-[var(--accent)]">
                    本次目标 {target} 分钟（自定义）
                  </div>
                )}

                <div className="mt-5">
                  {phase === "idle" && (
                    <button onClick={() => {
                      startRef.current = Date.now();
                      pausedTotalRef.current = 0;
                      pausedAtRef.current = 0;
                      setStartEpoch(startRef.current);
                      setSec(0); setPhase("run");
                      saveSession({ start: startRef.current, pausedTotal: 0, pausedAt: 0, target, running: true });
                    }}
                      className="w-full rounded-xl bg-[var(--accent)]/20 px-4 py-2.5 text-sm shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] transition-colors hover:bg-[var(--accent)]/30">
                      ▶ 开始专注
                    </button>
                  )}
                  {phase === "run" && (
                    <div className="flex gap-2">
                      <button onClick={() => {
                        pausedAtRef.current = Date.now();
                        saveSession({
                          start: startRef.current, pausedTotal: pausedTotalRef.current,
                          pausedAt: pausedAtRef.current, target, running: false,
                        });
                        setPhase("pause");
                      }}
                        className="flex-1 rounded-xl bg-white/8 px-4 py-2 text-sm transition-colors hover:bg-white/12">
                        ⏸ 暂停
                      </button>
                      <button onClick={finish}
                        className="flex-1 rounded-xl bg-[var(--accent)]/20 px-4 py-2 text-sm shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] transition-colors hover:bg-[var(--accent)]/30">
                        ⏹ 结束
                      </button>
                    </div>
                  )}
                  {phase === "pause" && (
                    <div className="flex gap-2">
                      <button onClick={() => {
                        if (pausedAtRef.current) {
                          pausedTotalRef.current += Date.now() - pausedAtRef.current;
                          pausedAtRef.current = 0;
                        }
                        saveSession({
                          start: startRef.current, pausedTotal: pausedTotalRef.current,
                          pausedAt: 0, target, running: true,
                        });
                        setPhase("run");
                      }}
                        className="flex-1 rounded-xl bg-[var(--accent)]/20 px-4 py-2 text-sm shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] transition-colors hover:bg-[var(--accent)]/30">
                        ▶ 继续
                      </button>
                      <button onClick={finish}
                        className="flex-1 rounded-xl bg-white/8 px-4 py-2 text-sm transition-colors hover:bg-white/12">
                        ⏹ 结束
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </Section>
          )}

          <Section title="手动补录">
            <div className="glass-panel rounded-2xl p-5">
              <div className="flex flex-col gap-2">
                <div className="flex gap-2">
                  <input type="number" min={1} max={1440} value={mMin}
                    onChange={(e) => setMMin(e.target.value)} placeholder="分钟"
                    className="w-24 rounded-lg bg-white/8 px-2.5 py-1.5 text-xs outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/12" />
                  <input type="date" value={mDate} max={localDate()}
                    onChange={(e) => setMDate(e.target.value)} title="补录到哪一天（默认今天）"
                    className="flex-1 rounded-lg bg-white/8 px-2.5 py-1.5 text-xs text-[var(--ink)] outline-none focus:bg-white/12" />
                </div>
                {courseSelect(mCourse, setMCourse)}
                <input value={mNote} onChange={(e) => setMNote(e.target.value)}
                  placeholder="备注（可选）"
                  className="rounded-lg bg-white/8 px-2.5 py-1.5 text-xs outline-none placeholder:text-[var(--ink-dim)] focus:bg-white/12" />
                <button onClick={addManual} disabled={busy}
                  className="mt-1 rounded-xl bg-white/8 px-4 py-2 text-sm transition-colors hover:bg-white/12 disabled:opacity-40">
                  ＋ 添加记录
                </button>
              </div>
            </div>
          </Section>
        </div>

        <div className="flex flex-col gap-4">
          <Section
            title={loading && !stats ? "加载中…" : "学习热力图 · 近 26 周"}
            right={<span className="text-xs text-[var(--ink-dim)]">颜色 = 当日专注分钟（＜30 / ＜60 / ＜120 / ≥120）</span>}
          >
            <div className="glass-panel rounded-2xl p-5">
              {stats ? <Heatmap cells={stats.heatmap} /> : (
                <div className="py-10 text-center text-sm text-[var(--ink-dim)]">加载中…</div>
              )}
            </div>
          </Section>

          <Section title={sessions.length ? `最近专注 · ${sessions.length}` : "最近专注"}>
            <div className="glass-panel rounded-2xl">
              <div className="max-h-80 overflow-y-auto px-2 py-1">
                {loading && !sessions.length ? (
                  <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">加载中…</div>
                ) : sessions.length ? sessions.map((s) => (
                  <div key={s.id}
                    className="group flex items-center gap-3 rounded-xl px-4 py-2.5 transition-colors hover:bg-[var(--accent)]/8">
                    <span className="tabular shrink-0 text-sm text-[var(--accent)]">
                      {s.duration_min} 分
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm">
                        {s.course || "专注"}{s.note ? ` · ${s.note}` : ""}
                      </div>
                      <div className="mt-0.5 text-xs text-[var(--ink-dim)]">
                        {fmtSession(s.started_at)}
                      </div>
                    </div>
                    <Btn tone="danger" onClick={() => rm(s.id)}>删除</Btn>
                  </div>
                )) : (
                  <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">
                    还没有记录 —— 从左侧计时器开始第一次专注吧
                  </div>
                )}
              </div>
            </div>
          </Section>
        </div>
      </div>
    </div>
  );
}

/* GitHub Contribution 风格热力图：列 = 周（周日起），行 = 星期。
   空位补齐让每列正好一周；今日格描边；hover 放大 + title 提示。 */
function Heatmap({ cells }: { cells: Cell[] }) {
  if (!cells.length) return null;
  const pad = new Date(`${cells[0].date}T00:00:00`).getDay();
  const padded: (Cell | null)[] = [...Array(pad).fill(null), ...cells];
  const cols: (Cell | null)[][] = [];
  for (let i = 0; i < padded.length; i += 7) cols.push(padded.slice(i, i + 7));

  let lastMonth = -1;
  const labels = cols.map((col) => {
    const c = col.find(Boolean);
    if (!c) return "";
    const m = new Date(`${c.date}T00:00:00`).getMonth();
    if (m === lastMonth) return "";
    lastMonth = m;
    return `${m + 1}月`;
  });

  const todayStr = localDate();

  return (
    <div className="overflow-x-auto pb-1">
      <div className="inline-block min-w-full">
        <div className="mb-1.5 flex gap-[3px]">
          {labels.map((l, i) => (
            <div key={i} className="w-[11px] text-[9px] leading-none text-[var(--ink-dim)]">
              {l}
            </div>
          ))}
        </div>
        <div className="flex gap-[3px]">
          {cols.map((col, ci) => (
            <div key={ci} className="flex flex-col gap-[3px]">
              {col.map((c, ri) => c ? (
                <div key={c.date}
                  title={`${c.date} · ${c.minutes} 分钟${c.sessions ? ` · ${c.sessions} 次` : ""}`}
                  className="h-[11px] w-[11px] rounded-[3px] transition-transform hover:scale-125"
                  style={{
                    background: c.level === 0
                      ? "color-mix(in srgb, var(--ink) 8%, transparent)"
                      : `rgba(var(--accent-rgb), ${LEVEL_ALPHA[c.level]})`,
                    boxShadow: c.date === todayStr ? "0 0 0 1px var(--accent)" : undefined,
                  }} />
              ) : (
                <div key={`b-${ci}-${ri}`} className="h-[11px] w-[11px]" />
              ))}
            </div>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-1.5 text-[10px] text-[var(--ink-dim)]">
          少
          {LEVEL_ALPHA.map((a, i) => (
            <span key={i} className="h-[11px] w-[11px] rounded-[3px]"
              style={{
                background: i === 0
                  ? "color-mix(in srgb, var(--ink) 8%, transparent)"
                  : `rgba(var(--accent-rgb), ${a})`,
              }} />
          ))}
          多
        </div>
      </div>
    </div>
  );
}
