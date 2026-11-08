"use client";

import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import { Btn, Section } from "@/components/ui";

interface Rec {
  id: number; action: string; status: string; task_title: string;
  error: string; attempt: number; next_retry_at: string | null; created_at: string;
}
interface Data { counts: Record<string, number>; records: Rec[]; }

const ACTION_LABEL: Record<string, string> = {
  create: "创建", update: "更新", complete: "完成", delete: "删除", skip: "跳过",
};

export default function Sync() {
  const [d, setD] = useState<Data | null>(null);
  const [tab, setTab] = useState("");
  const [retrying, setRetrying] = useState(false);

  const load = useCallback(() => {
    api<Data>(`/sync/records${tab ? `?status=${tab}` : ""}`).then(setD).catch(() => {});
  }, [tab]);
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]);

  /* 立即重试到期的失败记录（不等 60s 调度） */
  const retry = async () => {
    setRetrying(true);
    const r = await post<{ retried?: number; error?: string }>("/sync/retry-failed", {})
      .catch((e: Error) => ({ error: e.message }));
    setRetrying(false);
    if (r.error) alert(r.error);
    load();
  };

  const tabs = [
    ["", "全部"], ["success", "成功"], ["failed", "失败"], ["resolved", "已恢复"],
  ] as const;

  return (
    <div>
      <div className="mb-6 flex items-center gap-2">
        <h1 className="mr-4 text-xl font-semibold">同步</h1>
        {tabs.map(([v, l]) => (
          <button key={v} onClick={() => setTab(v)}
            className={`rounded-lg px-3 py-1.5 text-xs transition-colors ${
              tab === v ? "bg-white/12" : "text-[var(--ink-dim)] hover:bg-white/6"}`}>
            {l}
            {d?.counts[v] !== undefined && v !== "" ? ` ${d.counts[v]}` : ""}
          </button>
        ))}
        <Btn onClick={load}>刷新</Btn>
        {!!d?.counts?.failed && (
          <Btn tone="primary" onClick={retry} disabled={retrying}>
            {retrying ? "重试中…" : `重试失败 (${d.counts.failed})`}
          </Btn>
        )}
      </div>

      <Section
        title={d ? `共 ${Object.values(d.counts).reduce((a, b) => a + b, 0)} 条记录（每次写 To Do 的操作都可追溯）` : "…"}
      >
        <div className="glass-panel rounded-2xl px-2 py-1">
          {d?.records.length ? d.records.map((r) => (
            <div key={r.id} className="flex items-center gap-3 rounded-xl px-4 py-2.5 text-xs">
              <span className="tabular w-36 text-[var(--ink-dim)]">{r.created_at.slice(5, 19)}</span>
              <button type="button" title="在任务页查看这条任务"
                onClick={() => {
                  window.location.href =
                    `/tasks/?q=${encodeURIComponent(r.task_title.slice(0, 15))}`;
                }}
                className="w-12 shrink-0 cursor-pointer rounded-md px-1 py-0.5 transition-colors hover:bg-white/8"
                style={{
                  color: r.status === "success" ? "var(--accent)"
                    : r.status === "failed" ? "var(--c-exam)" : "var(--c-quiz)" }}>
                {ACTION_LABEL[r.action] ?? r.action}
              </button>
              <span className="min-w-0 flex-1 truncate">{r.task_title}</span>
              {r.attempt > 1 && <span className="text-[var(--ink-dim)]">第{r.attempt}次</span>}
              {r.next_retry_at && (
                <span className="text-[var(--c-quiz)]">
                  {r.status === "failed" ? `重试 ${r.next_retry_at.slice(11, 16)}` : ""}
                </span>
              )}
              <span className="max-w-64 truncate text-[var(--ink-dim)]" title={r.error}>
                {r.error}
              </span>
            </div>
          )) : (
            <div className="px-4 py-10 text-center text-sm text-[var(--ink-dim)]">暂无记录</div>
          )}
        </div>
      </Section>
    </div>
  );
}
