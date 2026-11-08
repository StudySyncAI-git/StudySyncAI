"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ThemeToggle } from "@/components/theme-toggle";
import { GlassGlow } from "@/components/glass-glow";

const LINKS = [
  { href: "/", label: "仪表盘" },
  { href: "/courses", label: "课程" },
  { href: "/tasks", label: "任务" },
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

export function Nav() {
  const path = usePathname();
  const [h, setH] = useState<Health | null>(null);

  useEffect(() => {
    const tick = () => api<Health>("/system/health").then(setH).catch(() => {});
    tick();
    const t = setInterval(tick, 30000);
    return () => clearInterval(t);
  }, []);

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

  return (
    <>
    <GlassGlow />
    <aside className="sticky top-0 h-screen w-56 shrink-0 p-4">
      <div className="glass-panel flex h-full flex-col rounded-3xl p-5">
        <div className="mb-8 px-1">
          <div className="text-lg font-semibold tracking-wide">StudySync</div>
          <div className="mt-0.5 text-[11px] text-[var(--ink-dim)]">
            学习任务自动同步
          </div>
        </div>
        <nav className="flex flex-col gap-1">
          {LINKS.map((l) => {
            const active = path === l.href;
            return (
              <Link
                key={l.href}
                href={l.href}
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
        <div className="mt-auto flex flex-col gap-2 px-1 pt-6">
          <ThemeToggle />
          <div className="mt-2" />
          <Light on={!!h?.chaoxing_session} label="学习通会话" />
          <Light on={!!h?.ms_authed} label="Microsoft 授权" />
          <Light on={!!h?.db} label="本地数据库" />
          <Link
            href="/login"
            className="mt-3 rounded-lg px-3 py-2 text-xs text-[var(--ink-dim)] transition-colors hover:bg-white/6 hover:text-[var(--ink)]"
          >
            登录 / 重新授权
          </Link>
        </div>
      </div>
    </aside>
    </>
  );
}
