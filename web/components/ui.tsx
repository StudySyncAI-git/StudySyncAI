"use client";

import { useState } from "react";
import { STATUS_LABEL, TYPES } from "@/lib/api";

/* 完成音效：点击勾选框瞬间播放（浏览器本地资源，零延迟） */
let _completeAudio: HTMLAudioElement | null = null;
export function playCompleteSound() {
  try {
    _completeAudio ??= new Audio("/complete.wav");
    _completeAudio.currentTime = 0;
    void _completeAudio.play();
  } catch {
    /* 自动播放策略拦截时静默 */
  }
}

/* To Do 风格圆形完成勾选框：空圈 → 悬停显淡√ → 点击填充打勾 */
export function CheckCircle({
  done,
  disabled,
  onCheck,
}: {
  done: boolean;
  disabled?: boolean;
  onCheck?: () => void;
}) {
  const [hover, setHover] = useState(false);
  const showFaint = hover && !done && !disabled;
  return (
    <button
      onClick={(e) => {
        e.stopPropagation();
        if (!done && !disabled) {
          playCompleteSound();
          onCheck?.();
        }
      }}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      title={done ? "已完成" : "标记完成"}
      aria-label={done ? "已完成" : "标记完成"}
      className={`grid h-5 w-5 shrink-0 place-items-center rounded-full border transition-all duration-200 ${
        disabled ? "cursor-default" : "cursor-pointer hover:scale-110"
      }`}
      style={{
        borderColor: done ? "var(--accent)" : "rgba(160,165,170,.5)",
        background: done ? "var(--accent)" : "transparent",
        boxShadow: done ? "0 0 10px rgba(var(--accent-rgb),.35)" : undefined,
      }}
    >
      {done ? (
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none">
          <path d="M4 12.5 9.5 18 20 6.5" stroke="#fff" strokeWidth="3.2"
            strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      ) : showFaint ? (
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none">
          <path d="M4 12.5 9.5 18 20 6.5" stroke="rgba(160,165,170,.9)" strokeWidth="3.2"
            strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      ) : null}
    </button>
  );
}

export function TypeBadge({ type }: { type: string }) {
  const t = TYPES[type] ?? { label: type, color: "var(--ink-dim)" };
  return (
    <span
      className="inline-flex shrink-0 items-center rounded-md px-1.5 py-0.5 text-[11px] font-medium"
      style={{
        color: t.color,
        background: `color-mix(in srgb, ${t.color} 14%, transparent)`,
        boxShadow: `inset 0 0 0 1px color-mix(in srgb, ${t.color} 30%, transparent)`,
      }}
    >
      {t.label}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  const label = STATUS_LABEL[status] ?? status;
  const tone =
    status === "synced" || status === "submitted" || status === "ended"
      ? "text-[var(--accent)]"
      : status === "manual_required" || status === "retry_exhausted"
        ? "text-[var(--c-quiz)]"
        : status === "withdrawn" || status === "ignored" || status === "superseded"
          ? "text-[var(--ink-dim)]"
          : "text-[var(--ink)]";
  return <span className={`text-xs ${tone}`}>{label}</span>;
}

export function Section({
  title,
  right,
  children,
}: {
  title: string;
  right?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="mb-6">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="text-sm font-medium tracking-wide text-[var(--ink-dim)]">
          {title}
        </h2>
        {right}
      </div>
      {children}
    </section>
  );
}

export function Btn({
  children,
  onClick,
  tone = "ghost",
  disabled,
}: {
  children: React.ReactNode;
  onClick?: () => void;
  tone?: "primary" | "ghost" | "danger";
  disabled?: boolean;
}) {
  const cls =
    tone === "primary"
      ? "bg-[var(--accent)]/20 shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] hover:bg-[var(--accent)]/30"
      : tone === "danger"
        ? "text-[var(--c-exam)] hover:bg-[var(--c-exam)]/12"
        : "text-[var(--ink-dim)] hover:bg-white/8 hover:text-[var(--ink)]";
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`rounded-lg px-3 py-1.5 text-xs transition-all disabled:opacity-40 ${cls}`}
    >
      {children}
    </button>
  );
}
