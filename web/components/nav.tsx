"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// WebGL 组件只在客户端加载
const LiquidGlass = dynamic(() => import("liquid-glass-react"), { ssr: false });

const LINKS = [
  { href: "/", label: "仪表盘" },
  { href: "/courses", label: "课程" },
  { href: "/tasks", label: "任务" },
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
        className={`inline-block h-2 w-2 rounded-full transition-colors ${on ? "bg-[var(--pine)] shadow-[0_0_8px_var(--pine)]" : "bg-white/20"}`}
      />
      <span className="text-xs text-[var(--ink-dim)]">{label}</span>
    </div>
  );

  return (
    <aside className="sticky top-0 h-screen w-56 shrink-0 p-4">
      <LiquidGlass
        displacementScale={40}
        blurAmount={0.125}
        saturation={130}
        aberrationIntensity={1.5}
        elasticity={0.25}
        cornerRadius={22}
        className="h-full"
      >
        <div className="flex h-full flex-col p-5">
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
                      ? "bg-[var(--pine)]/18 text-[var(--ink)] font-medium shadow-[inset_0_0_0_1px_rgba(76,175,142,.35)]"
                      : "text-[var(--ink-dim)] hover:bg-white/6 hover:text-[var(--ink)]"
                  }`}
                >
                  {l.label}
                </Link>
              );
            })}
          </nav>
          <div className="mt-auto flex flex-col gap-2 px-1 pt-6">
            <Light on={!!h?.chaoxing_session} label="学习通会话" />
            <Light on={!!h?.ms_authed} label="Microsoft 授权" />
            <Light on={!!h?.db} label="本地数据库" />
            <Link
              href="/login"
              className="mt-3 rounded-lg px-3 py-2 text-xs text-[var(--ink-dim)] transition-colors hover:bg-white/6 hover:text-[var(--ink)]"
            >
              登录 / 重新授权 →
            </Link>
          </div>
        </div>
      </LiquidGlass>
    </aside>
  );
}
