"use client";

import { useEffect, useState } from "react";
import { fmtClock, themeApi, THEME_EVENT, type ThemeId, type ThemeMode } from "@/lib/theme";

const MODES: { id: ThemeMode; label: string; title: string }[] = [
  { id: "auto", label: "自动", title: "按本地日出/日落自动切换" },
  { id: "dark", label: "夜色", title: "樱粉夜色（固定）" },
  { id: "light", label: "晴昼", title: "麦金晴昼（固定）" },
];

interface Snapshot {
  mode: ThemeMode;
  theme: ThemeId;
  sunrise: string;
  sunset: string;
  next: string;
  polar: boolean;
}

export function ThemeToggle() {
  const [snap, setSnap] = useState<Snapshot | null>(null);

  useEffect(() => {
    const refresh = () => {
      const t = themeApi();
      if (!t) return;
      t.tick(); // 自动模式下到点即切换
      const s = t.sunTimes();
      setSnap({
        mode: t.getMode(),
        theme: t.resolve(),
        sunrise: fmtClock(s.sunrise),
        sunset: fmtClock(s.sunset),
        next: fmtClock(t.nextSwitch()),
        polar: s.polar,
      });
    };
    refresh();
    window.addEventListener(THEME_EVENT, refresh);
    window.addEventListener("storage", refresh);
    const timer = setInterval(refresh, 60000);
    return () => {
      window.removeEventListener(THEME_EVENT, refresh);
      window.removeEventListener("storage", refresh);
      clearInterval(timer);
    };
  }, []);

  const choose = (mode: ThemeMode) => themeApi()?.setMode(mode);

  const hint = !snap
    ? "…"
    : snap.mode === "auto"
      ? `☀ ${snap.sunrise} · ☾ ${snap.sunset} · 当前${snap.theme === "light" ? "晴昼" : "夜色"}`
      : `${snap.mode === "light" ? "固定晴昼" : "固定夜色"} · 点「自动」恢复`;

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-0.5 rounded-xl bg-white/6 p-1">
        {MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            title={m.title}
            aria-label={m.title}
            aria-pressed={snap?.mode === m.id}
            onClick={() => choose(m.id)}
            className={`flex-1 whitespace-nowrap rounded-lg px-1 py-1 text-[11px] transition-all ${
              snap?.mode === m.id
                ? "bg-white/14 text-[var(--ink)]"
                : "text-[var(--ink-dim)] hover:text-[var(--ink)]"
            }`}
          >
            {m.label}
          </button>
        ))}
      </div>
      <div
        className="truncate px-1 text-[10px] leading-tight text-[var(--ink-dim)]"
        title={snap ? `下次切换 ${snap.next}${snap.polar ? "（极昼/极夜，已按夜色兜底）" : ""}` : undefined}
      >
        {hint}
      </div>
    </div>
  );
}
