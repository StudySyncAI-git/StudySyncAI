"use client";

import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";

interface CxState {
  status: string; qr_b64: string; msg: string;
  profile?: { name?: string; platform?: string; avatar?: string };
}
interface MsState { authed: boolean; flow: { status: string; user_code: string; url: string; msg: string; }; }
interface CxAuthed {
  has_session: boolean;
  session_expired?: boolean;
  last_error?: { kind?: string; message?: string; at?: number } | null;
  profile?: { name?: string; platform?: string; avatar?: string };
}

export default function Login() {
  const [cx, setCx] = useState<CxState | null>(null);
  const [ms, setMs] = useState<MsState | null>(null);
  const [cxAuthed, setCxAuthed] = useState<CxAuthed | null>(null);

  const loadStatus = useCallback(() => {
    api<CxAuthed>("/auth/chaoxing/status").then(setCxAuthed).catch(() => {});
    api<CxState>("/auth/chaoxing/qr/poll").then(setCx).catch(() => {});
    api<MsState>("/auth/microsoft/status").then(setMs).catch(() => {});
  }, []);
  useEffect(() => { loadStatus(); }, [loadStatus]);

  // 扫码轮询
  useEffect(() => {
    if (!cx || !["waiting", "scanned", "starting"].includes(cx.status)) return;
    const t = setInterval(
      () => api<CxState>("/auth/chaoxing/qr/poll").then(setCx).catch(() => {}), 2500);
    return () => clearInterval(t);
  }, [cx?.status]);

  // 微软授权轮询
  useEffect(() => {
    if (!ms || ms.flow.status !== "waiting") return;
    const t = setInterval(
      () => api<MsState>("/auth/microsoft/status").then(setMs).catch(() => {}), 4000);
    return () => clearInterval(t);
  }, [ms?.flow.status]);

  // 授权成功 → 展示姓名并自动回首页（首页带 ?cxok=1 弹欢迎横幅）
  useEffect(() => {
    if (cx?.status !== "success") return;
    const t = setTimeout(() => { window.location.href = "/?cxok=1"; }, 1600);
    return () => clearTimeout(t);
  }, [cx?.status]);

  const startQr = () => {
    post<CxState>("/auth/chaoxing/qr/start").then(setCx).catch(() => {});
  };
  const startMs = () => {
    post("/auth/microsoft/device/start").catch(() => {});
    loadStatus();
  };

  const dot = (ok: boolean) =>
    `inline-block h-2 w-2 rounded-full ${ok ? "bg-[var(--accent)]" : "bg-white/25"}`;

  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="mb-8 text-center text-xl font-semibold">账号连接</h1>

      {/* 签名时刻：扫码悬浮玻璃卡 */}
      <div id="cx-qr-card" className="glass-panel mx-auto mb-8 w-88 max-w-full rounded-3xl p-8 text-center">
        <div className="mb-1 text-sm font-medium">学习通</div>
        <div className="mb-5 text-xs text-[var(--ink-dim)]">
          扫码登录 · 不碰密码 · 不碰验证码
        </div>

        {cx?.status === "success" ? (
          <div className="py-10">
            <div className="text-3xl">✓</div>
            <div className="mt-3 text-sm text-[var(--accent)]">授权成功</div>
            {cx.profile?.name && (
              <div className="mt-1 text-sm">
                欢迎你，{cx.profile.name}
                {cx.profile.platform ? (
                  <span className="ml-1.5 text-xs text-[var(--ink-dim)]">
                    （{cx.profile.platform}）
                  </span>
                ) : null}
              </div>
            )}
            <div className="mt-1 text-xs text-[var(--ink-dim)]">正在返回首页…</div>
          </div>
        ) : cx?.qr_b64 && ["waiting", "scanned"].includes(cx.status) ? (
          <div>
            <img
              src={`data:image/png;base64,${cx.qr_b64}`}
              alt="学习通登录二维码"
              width={210}
              height={210}
              className="mx-auto rounded-xl bg-white p-2"
            />
            <div className="mt-4 text-xs text-[var(--ink-dim)]">
              {cx.msg || "打开学习通 App → 扫一扫 → 确认登录"}
            </div>
          </div>
        ) : (
          <div className="py-8">
            <div className="mb-4 text-xs text-[var(--ink-dim)]">
              {cx?.status === "failed" ? cx.msg : "二维码约 3 分钟有效，过期自动刷新"}
            </div>
            <button onClick={startQr}
              className="rounded-xl bg-[var(--accent)]/20 px-6 py-2.5 text-sm shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] transition-colors hover:bg-[var(--accent)]/30">
              {cx?.status === "failed" ? "重试" : "显示二维码"}
            </button>
          </div>
        )}
      </div>

      {/* Microsoft 设备码 */}
      <div className="glass-panel rounded-2xl p-6">
        <div className="mb-1 flex items-center gap-2 text-sm font-medium">
          <span className={dot(!!ms?.authed)} />
          Microsoft To Do
        </div>
        <div className="mb-4 text-xs text-[var(--ink-dim)]">
          设备码授权 · 仅访问你自己的待办列表
        </div>
        {ms?.authed && ms.flow.status !== "waiting" ? (
          <div className="text-sm text-[var(--accent)]">已授权</div>
        ) : ms?.flow.status === "waiting" ? (
          <div className="flex flex-wrap items-center gap-4">
            <div className="rounded-xl bg-white/10 px-5 py-3">
              <div className="text-[10px] uppercase tracking-widest text-[var(--ink-dim)]">代码</div>
              <div className="tabular text-xl font-semibold tracking-[0.2em]">
                {ms.flow.user_code}
              </div>
            </div>
            <div className="text-xs leading-relaxed text-[var(--ink-dim)]">
              浏览器打开 <span className="text-[var(--ink)]">{ms.flow.url}</span>
              <br />输入上方代码并登录确认
            </div>
          </div>
        ) : (
          <button onClick={startMs}
            className="rounded-xl bg-white/10 px-5 py-2 text-sm transition-colors hover:bg-white/16">
            {ms?.flow.status === "failed" ? "重试授权" : "开始授权"}
          </button>
        )}
      </div>

      {/* 学习通会话状态（仿 To Do 卡：一眼看清两个账号是否都在线） */}
      <div className="glass-panel mt-4 rounded-2xl p-6">
        <div className="mb-1 flex items-center gap-2 text-sm font-medium">
          <span className={dot(
            cx?.status === "success"
              || (!!cxAuthed?.has_session && !cxAuthed?.session_expired))} />
          超星学习通
        </div>
        <div className="mb-4 text-xs text-[var(--ink-dim)]">
          采集作业 / 考试 / 通知 · 只读
        </div>
        {/* V1.5.8：cookie 还在但会话已过期 → 必须重新扫码。
            之前只判断 cookie 存不存在，过期了也显示「已连接」，误导排查。 */}
        {cxAuthed?.has_session && cxAuthed?.session_expired && cx?.status !== "success" ? (
          <div>
            <div className="mb-2 text-sm text-[var(--c-quiz)]">
              会话已过期{cxAuthed.profile?.name ? ` · ${cxAuthed.profile.name}` : ""}
            </div>
            <div className="mb-3 text-xs text-[var(--ink-dim)]">
              登录凭据还在，但学习通已不接受——后台采集会全部失败，任务状态不会更新。
            </div>
            <button
              onClick={() => {
                startQr();
                document.getElementById("cx-qr-card")?.scrollIntoView({ behavior: "smooth" });
              }}
              className="rounded-xl bg-white/10 px-5 py-2 text-sm transition-colors hover:bg-white/16">
              重新扫码
            </button>
          </div>
        ) : cxAuthed?.has_session || cx?.status === "success" ? (
          <div className="flex items-center gap-3">
            {cxAuthed?.profile?.avatar ? (
              <img
                src={cxAuthed.profile.avatar}
                alt={cxAuthed.profile.name ?? "头像"}
                referrerPolicy="no-referrer"
                onError={(e) => { e.currentTarget.style.display = "none"; }}
                className="h-8 w-8 rounded-full object-cover ring-1 ring-white/25"
              />
            ) : null}
            <div className="text-sm text-[var(--accent)]">
              已连接{cxAuthed?.profile?.name ? ` · ${cxAuthed.profile.name}` : ""}
              {cxAuthed?.profile?.platform ? (
                <span className="ml-1.5 text-xs text-[var(--ink-dim)]">
                  （{cxAuthed.profile.platform}）
                </span>
              ) : null}
            </div>
          </div>
        ) : (
          <button
            onClick={() => {
              startQr();
              document.getElementById("cx-qr-card")?.scrollIntoView({ behavior: "smooth" });
            }}
            className="rounded-xl bg-white/10 px-5 py-2 text-sm transition-colors hover:bg-white/16">
            去上方扫码连接
          </button>
        )}
      </div>
    </div>
  );
}
