"use client";

export async function api<T = unknown>(path: string, opts?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
    ...opts,
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`.slice(0, 120));
  return r.json() as Promise<T>;
}

export const post = <T,>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
export const patch = <T,>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const put = <T,>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const del = <T,>(path: string) =>
  api<T>(path, { method: "DELETE" });

/* ===== 类型语义系统（四色编码）===== */
export const TYPES: Record<string, { label: string; color: string }> = {
  homework: { label: "作业", color: "var(--c-homework)" },
  exam: { label: "考试", color: "var(--c-exam)" },
  quiz: { label: "测验", color: "var(--c-quiz)" },
  notice: { label: "通知", color: "var(--c-notice)" },
  important_notice: { label: "重要通知", color: "var(--c-notice)" },
  todo: { label: "To Do", color: "var(--accent)" },
};

export const STATUS_LABEL: Record<string, string> = {
  discovered: "已发现", parsed: "已解析", queued: "排队中", synced: "已同步",
  ignored: "已忽略", recorded: "已入库", superseded: "去重合并",
  manual_required: "待人工确认", parse_failed: "解析失败", sync_failed: "同步失败",
  withdrawn: "已撤回", ended: "已结束", submitted: "已提交",
  retry_exhausted: "重试超限", course_disabled: "课程已关同步",
  viewed: "已阅读", deleted: "已删除",
};

export function fmtDue(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const diff = d.getTime() - Date.now();
  const days = Math.round(diff / 86400000);
  const date = `${d.getMonth() + 1}月${d.getDate()}日 ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (diff < 0) return `${date}（已过）`;
  if (days >= 1) return `${date}（${days}天后）`;
  return `${date}（${Math.max(1, Math.round(diff / 3600000))}小时后）`;
}
