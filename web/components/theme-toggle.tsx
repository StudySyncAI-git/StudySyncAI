"use client";

import { useEffect, useState } from "react";

const KEY = "ss-theme";
const THEMES = [
  { id: "", label: "樱粉夜色", swatch: "#ff7ca2" },
  { id: "light", label: "鼠尾草晨光", swatch: "#ccddb0" },
];

export function ThemeToggle() {
  const [cur, setCur] = useState("");

  useEffect(() => {
    try {
      const saved = localStorage.getItem(KEY) ?? "";
      setCur(saved);
      document.documentElement.dataset.theme = saved;
    } catch {
      /* localStorage 不可用时保持默认 */
    }
  }, []);

  const switchTo = (id: string) => {
    setCur(id);
    document.documentElement.dataset.theme = id;
    try {
      localStorage.setItem(KEY, id);
    } catch {
      /* 忽略 */
    }
  };

  return (
    <div className="flex items-center gap-1 rounded-xl bg-white/6 p-1">
      {THEMES.map((t) => (
        <button
          key={t.id}
          title={t.label}
          onClick={() => switchTo(t.id)}
          className={`flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] transition-all ${
            cur === t.id
              ? "bg-white/14 text-[var(--ink)]"
              : "text-[var(--ink-dim)] hover:text-[var(--ink)]"
          }`}
        >
          <span
            className="inline-block h-2.5 w-2.5 rounded-full border border-white/30"
            style={{ background: t.swatch }}
          />
          {t.label}
        </button>
      ))}
    </div>
  );
}
