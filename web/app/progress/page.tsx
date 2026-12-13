"use client";

import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import { Btn, Section } from "@/components/ui";

interface Scan {
  chapters: number; knowledge: number; scanned_kbs: number; scanned_at: string;
  taskpoints: { video: number; document: number; other: number; total: number };
}
interface CourseP {
  id: number; name: string; teacher: string | null;
  homework: { submitted: number; pending: number };
  scan: Scan | null;
}

/* 课程进度看板（V1.4，只读）：
   作业提交率/未交考试实时（各 1 个只读请求）；章节任务点统计按需扫描
   （约 1 分钟/课，缓存）。视频观看百分比平台不开放只读接口——
   模拟播放器上报属于刷课工具链路，本工具不做（页面底部有说明）。 */
export default function Progress() {
  const [data, setData] = useState<
    { courses: CourseP[]; exams_pending: number; cached?: boolean } | null
  >(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [scanning, setScanning] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);

  /* V1.5.9：后端对两个实时只读请求加了 90s 缓存（切页/刷新不再反复打学习通）；
     需要最新数据时点「刷新」走 ?force=true 回源。 */
  const load = useCallback((force = false) => {
    setLoading(true);
    return api<{ courses: CourseP[]; exams_pending: number; cached?: boolean }>(
      `/progress/courses${force ? "?force=true" : ""}`)
      .then(setData)
      .catch((e: Error) => setErr(e.message))
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => { load(); }, [load]);

  const scan = async (id: number) => {
    setScanning(id);
    setMsg("扫描中——逐知识点统计，约 1 分钟，请稍候…");
    try {
      const r = await post<{ ok?: boolean; error?: string }>(`/progress/scan/${id}`);
      setMsg(r.error ? `扫描失败：${r.error}` : "扫描完成 ✓");
      if (!r.error) load();
    } catch (e) {
      setMsg(`扫描失败：${e instanceof Error ? e.message : "网络异常"}`);
    } finally {
      setScanning(null);
    }
  };

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">进度</h1>
        <span className="text-xs text-[var(--ink-dim)]">每门课的结构与提交状态一览</span>
        {data && data.exams_pending > 0 && (
          <span className="rounded-full bg-[var(--c-exam)]/14 px-3 py-1 text-xs text-[var(--c-exam)]">
            ⚠ {data.exams_pending} 场考试未交
          </span>
        )}
        <Btn onClick={() => load(true)} disabled={loading || scanning !== null}>
          {loading ? "刷新中…" : "刷新（回源学习通）"}
        </Btn>
        {data?.cached && (
          <span className="text-[11px] text-[var(--ink-dim)]">
            作业/考试为 90 秒内缓存，点刷新取最新
          </span>
        )}
      </div>

      {err && (
        <div className="mb-4 rounded-xl bg-[var(--c-exam)]/12 px-4 py-2.5 text-xs text-[var(--c-exam)]">
          加载失败：{err.slice(0, 80)}
        </div>
      )}
      {msg && (
        <div className="mb-4 rounded-xl bg-[var(--accent)]/12 px-4 py-2.5 text-xs text-[var(--accent)]">
          {msg}
        </div>
      )}

      <Section title={data ? `${data.courses.length} 门课` : "加载中…"}>
        <div className="grid gap-3 md:grid-cols-2">
          {data?.courses.map((c) => {
            const hw_total = c.homework.submitted + c.homework.pending;
            const pct = hw_total ? Math.round((c.homework.submitted / hw_total) * 100) : null;
            return (
              <div key={c.id} className="glass-panel rounded-2xl p-5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium">{c.name}</div>
                    {c.teacher && (
                      <div className="mt-0.5 truncate text-[11px] text-[var(--ink-dim)]">{c.teacher}</div>
                    )}
                  </div>
                  {c.scan && (
                    <span className="shrink-0 text-[10px] text-[var(--ink-dim)]">
                      扫描于 {c.scan.scanned_at.slice(5, 16).replace("T", " ")}
                    </span>
                  )}
                </div>

                {/* 作业提交率（实时） */}
                <div className="mt-3">
                  <div className="mb-1 flex justify-between text-[11px] text-[var(--ink-dim)]">
                    <span>作业提交 {c.homework.submitted}/{hw_total || 0}</span>
                    {pct !== null && <span className="tabular">{pct}%</span>}
                  </div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-white/8">
                    <div className="h-full rounded-full transition-all"
                      style={{ width: `${pct ?? 0}%`, background: "var(--accent)" }} />
                  </div>
                </div>

                {/* 章节任务点（按需扫描缓存） */}
                {c.scan ? (
                  <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--ink-dim)]">
                    <span>📘 {c.scan.chapters} 章 · {c.scan.knowledge} 知识点</span>
                    <span>🎬 视频 {c.scan.taskpoints.video}</span>
                    <span>📄 文档 {c.scan.taskpoints.document}</span>
                    {c.scan.taskpoints.other > 0 && <span>◻ 其他 {c.scan.taskpoints.other}</span>}
                    <span className="text-[var(--ink)]">共 {c.scan.taskpoints.total} 任务点</span>
                  </div>
                ) : (
                  <div className="mt-3">
                    <Btn onClick={() => scan(c.id)} disabled={scanning !== null}>
                      {scanning === c.id ? "扫描中…" : "扫描章节任务点（约 1 分钟）"}
                    </Btn>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </Section>

      <p className="mt-4 px-2 text-[11px] leading-relaxed text-[var(--ink-dim)]">
        说明：作业提交状态与考试列表实时只读获取；章节任务点为按需扫描的静态结构统计。
        视频「观看百分比」平台不提供只读接口（只开放给播放器的上报链路，模拟它属于
        刷课工具的核心技术），本工具不做——进度看板反映的是结构与你的提交状态。
      </p>
    </div>
  );
}
