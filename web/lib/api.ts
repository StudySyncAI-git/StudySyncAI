"use client";

/* 手机互联配对令牌（V1.2.4）：设置页二维码打开 http://<pc>:8710/#pair=<token>
   ——锚点不会发到服务端（不进访问日志）；存 localStorage 后剥掉 URL。
   之后所有 /api 请求带上 Authorization 头，PC 端守卫只认这个。 */
const PAIR_KEY = "ss:lan-token";
export function pairToken(): string | null {
  try { return localStorage.getItem(PAIR_KEY); } catch { return null; }
}
function capturePairToken(): void {
  try {
    const m = window.location.hash.match(/(?:^#|&)pair=([A-Za-z0-9_-]+)/);
    if (m) {
      localStorage.setItem(PAIR_KEY, m[1]);
      history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  } catch { /* 存不进就算了 */ }
}
if (typeof window !== "undefined") capturePairToken();

export async function api<T = unknown>(path: string, opts?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const tok = pairToken();
  if (tok) headers.Authorization = `Bearer ${tok}`;
  const r = await fetch(`/api${path}`, {
    headers,
    cache: "no-store",
    ...opts,
  });
  if (!r.ok) {
    if (r.status === 401 && tok) {
      throw new Error("配对令牌失效——请在 PC 设置页「手机互联」重新扫码配对");
    }
    throw new Error(`${r.status} ${await r.text()}`.slice(0, 120));
  }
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
