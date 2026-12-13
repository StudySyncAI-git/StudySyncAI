"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ThemeToggle } from "@/components/theme-toggle";
import { GlassGlow } from "@/components/glass-glow";

// 发版时同步更新：侧栏品牌下方的小字版本号
const APP_VERSION = "V1.5.9";

const LINKS = [
  { href: "/", label: "仪表盘" },
  { href: "/center", label: "任务中心" },
  { href: "/courses", label: "课程" },
  { href: "/progress", label: "进度" },
  { href: "/tasks", label: "任务" },
  { href: "/focus", label: "专注" },
  { href: "/plans", label: "AI 计划" },
  { href: "/kb", label: "知识库" },
  { href: "/sync", label: "同步" },
  { href: "/parse", label: "AI 解析" },
  { href: "/settings", label: "设置" },
];

interface Health {
  chaoxing_session: boolean;
  ms_authed: boolean;
  db: boolean;
}

/* 静态导出下路径可能带尾斜杠（/tasks/），统一去掉再比较，否则菜单永不高亮 */
const norm = (p: string) => p.replace(/\/+$/, "") || "/";

export function Nav() {
  const path = usePathname();
  const [h, setH] = useState<Health | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const tick = () => api<Health>("/system/health").then(setH).catch(() => {});
    tick();
    const t = setInterval(tick, 30000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { setOpen(false); }, [path]);

  const Light = ({ on, label }: { on: boolean; label: string }) => (
    <div className="flex items-center gap-2">
      <span
        className={`inline-block h-2 w-2 rounded-full transition-all ${
          on ? "bg-[var(--accent)] shadow-[0_0_8px_var(--accent)]" : "bg-white/20"
        }`}
      />
      <span className="text-xs text-[var(--ink-dim)]">{label}</span>
    </div>
  );

  const links = (
    <nav className="flex flex-col gap-1">
      {LINKS.map((l) => {
        const active = norm(path) === norm(l.href);
        return (
          <Link
            key={l.href}
            href={l.href}
            onClick={() => setOpen(false)}
            className={`rounded-xl px-3 py-2 text-sm transition-all ${
              active
                ? "bg-[var(--accent)]/18 font-medium text-[var(--ink)] shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.35)]"
                : "text-[var(--ink-dim)] hover:bg-white/6 hover:text-[var(--ink)]"
            }`}
          >
            {l.label}
          </Link>
        );
      })}
    </nav>
  );

  const footer = (
    <div className="flex flex-col gap-2 px-1">
      <ThemeToggle />
      <div className="mt-2" />
      <Light on={!!h?.chaoxing_session} label="学习通会话" />
      <Light on={!!h?.ms_authed} label="Microsoft 授权" />
      <Light on={!!h?.db} label="本地数据库" />
      <Link
        href="/login"
        onClick={() => setOpen(false)}
        className="mt-3 rounded-lg px-3 py-2 text-xs text-[var(--ink-dim)] transition-colors hover:bg-white/6 hover:text-[var(--ink)]"
      >
        登录 / 重新授权
      </Link>
    </div>
  );

  const brand = (
    <div className="px-1">
      <div className="text-lg font-semibold tracking-wide">StudySync</div>
      <div className="mt-0.5 text-[11px] text-[var(--ink-dim)]">
        学习任务自动同步
      </div>
      <div className="mt-0.5 text-[10px] text-[var(--ink-dim)] opacity-70">
        {APP_VERSION}
      </div>
    </div>
  );

  return (
    <>
      <GlassGlow />

      {/* 窄屏：底部标签栏（PWA 手机形态的主导航，四个高频页 + 抽屉补全） */}
      <nav className="fixed inset-x-0 bottom-0 z-40 flex items-stretch justify-around border-t border-white/10 pb-[env(safe-area-inset-bottom)] md:hidden"
        style={{ backgroundColor: "var(--bg-base)" }}
        aria-label="底部导航">
        {[
          { href: "/", label: "主页", icon: "⌂" },
          { href: "/center", label: "任务", icon: "✓" },
          { href: "/focus", label: "专注", icon: "⏱" },
          { href: "/tasks", label: "清单", icon: "▤" },
        ].map((t) => {
          const active = norm(path) === norm(t.href);
          return (
            <Link key={t.href} href={t.href}
              className={`flex flex-1 flex-col items-center gap-0.5 py-2 text-[10px] transition-colors ${
                active ? "text-[var(--accent)]" : "text-[var(--ink-dim)]"}`}>
              <span className="text-base leading-none">{t.icon}</span>
              {t.label}
            </Link>
          );
        })}
        <button type="button" aria-label="打开导航菜单" onClick={() => setOpen(true)}
          className="flex flex-1 flex-col items-center gap-0.5 py-2 text-[10px] text-[var(--ink-dim)]">
          <span className="text-base leading-none">☰</span>
          更多
        </button>
      </nav>

      {/* 桌面：固定侧栏 */}
      <aside className="studysync-sidebar sticky top-0 hidden h-screen w-56 shrink-0 p-4 md:block">
        <div className="glass-panel flex h-full flex-col rounded-3xl p-5">
          <div className="mb-8">{brand}</div>
          {links}
          <div className="mt-auto pt-6">{footer}</div>
        </div>
      </aside>

      {/* 窄屏：顶部条 + 抽屉；侧栏不再占掉 224px 导致整页横向溢出 */}
      <header
        className="fixed inset-x-0 top-0 z-40 flex h-14 items-center gap-3 border-b border-white/10 px-4 md:hidden"
        style={{ backgroundColor: "var(--bg-base)" }}
      >
        <button
          type="button"
          aria-label="打开导航菜单"
          onClick={() => setOpen(true)}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-xl text-base text-[var(--ink)] transition-colors hover:bg-white/10"
        >
          ☰
        </button>
        <span className="text-base font-semibold tracking-wide">StudySync</span>
        <span className="ml-auto flex items-center gap-1.5" aria-label="服务状态">
          <span title="学习通会话" className={`h-2 w-2 rounded-full ${h?.chaoxing_session ? "bg-[var(--accent)]" : "bg-white/20"}`} />
          <span title="Microsoft 授权" className={`h-2 w-2 rounded-full ${h?.ms_authed ? "bg-[var(--accent)]" : "bg-white/20"}`} />
          <span title="本地数据库" className={`h-2 w-2 rounded-full ${h?.db ? "bg-[var(--accent)]" : "bg-white/20"}`} />
        </span>
      </header>

      {open && (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="导航菜单">
          <button
            type="button"
            aria-label="关闭导航菜单"
            className="absolute inset-0 h-full w-full bg-black/60"
            onClick={() => setOpen(false)}
          />
          <div
            className="glass-panel absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col rounded-r-3xl p-5"
            style={{ backgroundColor: "var(--glass-fallback)" }}
          >
            <div className="mb-8 flex items-start justify-between gap-2">
              {brand}
              <button
                type="button"
                aria-label="关闭"
                onClick={() => setOpen(false)}
                className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-sm text-[var(--ink-dim)] transition-colors hover:bg-white/10 hover:text-[var(--ink)]"
              >
                ✕
              </button>
            </div>
            {links}
            <div className="mt-auto pt-6">{footer}</div>
          </div>
        </div>
      )}
    </>
  );
}
