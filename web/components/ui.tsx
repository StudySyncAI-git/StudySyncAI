"use client";

import { STATUS_LABEL, TYPES } from "@/lib/api";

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
