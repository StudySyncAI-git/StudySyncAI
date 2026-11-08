"use client";

import { useCallback, useEffect, useState } from "react";
import { api, patch } from "@/lib/api";
import { Section } from "@/components/ui";

interface Course {
  id: number; name: string; teacher: string; provider: string;
  provider_course_id: string;
  sync_enabled: boolean; total_tasks: number;
  task_counts: Record<string, number>;
}

export default function Courses() {
  const [list, setList] = useState<Course[]>([]);
  const load = useCallback(
    () => api<Course[]>("/courses").then(setList).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);

  const toggle = async (c: Course) => {
    await patch(`/courses/${c.id}`, { sync_enabled: !c.sync_enabled });
    load();
  };

  const real = list.filter((c) => !c.provider_course_id.startsWith("_"));
  const buckets = list.filter((c) => c.provider_course_id.startsWith("_"));

  const Row = ({ c }: { c: Course }) => (
    <div className="flex items-center gap-3 rounded-xl px-4 py-3 transition-colors hover:bg-white/5">
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm">{c.name}</div>
        <div className="mt-0.5 text-xs text-[var(--ink-dim)]">
          {c.teacher || "—"}
          {c.total_tasks > 0 && ` · ${c.total_tasks} 条任务`}
        </div>
      </div>
      <button
        onClick={() => toggle(c)}
        className={`h-6 w-11 shrink-0 rounded-full transition-colors ${
          c.sync_enabled
            ? "bg-[var(--accent)]/70 shadow-[0_0_10px_rgba(var(--accent-rgb),.35)]"
            : "bg-white/12"
        }`}
      >
        <span
          className={`block h-5 w-5 translate-x-0.5 rounded-full bg-white transition-transform ${
            c.sync_enabled ? "translate-x-[22px]" : ""
          }`}
        />
      </button>
    </div>
  );

  return (
    <div>
      <h1 className="mb-6 text-xl font-semibold">课程</h1>
      <Section title={`本学期课程（${real.length} 门）—— 关闭开关即暂停该课的任务同步`}>
        <div className="glass-panel rounded-2xl px-2 py-1">
          {real.map((c) => <Row key={c.id} c={c} />)}
        </div>
      </Section>
      {buckets.length > 0 && (
        <Section title="系统分组（通知等无课程归属的任务）">
          <div className="glass-panel rounded-2xl px-2 py-1">
            {buckets.map((c) => <Row key={c.id} c={c} />)}
          </div>
        </Section>
      )}
    </div>
  );
}
