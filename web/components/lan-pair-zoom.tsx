"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { PairQr } from "@/components/lan-pair";

/* 二维码放大弹层（V1.5 多码）：
   每个候选地址一个码，点标签/方向键切换——手机连哪个网就扫哪个码，
   不再靠本机探测猜（跨 SSID 时 IPv4 通、同 SSID 时 IPv6 通，猜不准）。
   Portal 挂到 body：首页 hero 玻璃卡的 backdrop-filter 会建层叠上下文，
   fixed/z-50 被困卡片里被「项待办在册」大字盖住，必须提到 body。 */
export function PairQrZoom({ pairs, onClose }: { pairs: PairQr[]; onClose: () => void }) {
  const [mounted, setMounted] = useState(false);
  const [idx, setIdx] = useState(0);
  useEffect(() => {
    setMounted(true);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight") setIdx((i) => pairs.length ? (i + 1) % pairs.length : 0);
      if (e.key === "ArrowLeft") setIdx((i) => pairs.length ? (i - 1 + pairs.length) % pairs.length : 0);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, pairs.length]);

  if (!mounted) return null;  // 静态导出/SSR 首帧安全
  const cur = pairs[idx];

  return createPortal(
    <div className="fixed inset-0 z-[999] flex items-center justify-center bg-black/60 p-4"
      role="dialog" aria-modal="true" aria-label="手机配对二维码放大"
      onClick={onClose}>
      <div
        className="glass-panel flex w-full max-w-sm flex-col items-center gap-4 rounded-3xl p-6"
        style={{ backgroundColor: "var(--glass-fallback)" }}
        onClick={(e) => e.stopPropagation()}>
        {cur ? (
          <>
            <img src={cur.qr} alt={`手机配对二维码 ${cur.label}`}
              width={240} height={240} className="rounded-2xl bg-white p-2.5" />
            <div className="w-full break-all rounded-lg bg-[color-mix(in_srgb,var(--ink)_6%,transparent)] px-2.5 py-1.5 text-center font-mono text-[10px] text-[var(--ink-dim)]">
              {cur.url}
            </div>
            {pairs.length > 1 && (
              <>
                <div className="flex flex-wrap justify-center gap-1.5">
                  {pairs.map((p, i) => (
                    <button key={p.url} type="button" onClick={() => setIdx(i)}
                      className={`rounded-lg px-2.5 py-1 text-[11px] transition-colors ${i === idx
                        ? "bg-[var(--accent)]/25 text-[var(--ink)]"
                        : "bg-white/8 text-[var(--ink-dim)] hover:bg-white/14"}`}>
                      {p.label}
                    </button>
                  ))}
                </div>
                <div className="text-[10px] text-[var(--ink-dim)]">← → 键切换 · 手机连哪个网就扫哪个码</div>
              </>
            )}
          </>
        ) : (
          <div className="h-[240px] w-[240px] animate-pulse rounded-2xl bg-black/10" />
        )}
        <div className="text-center text-xs leading-relaxed text-[var(--ink-dim)]">
          扫码打开 → 自动配对同一账户（任务、专注多端实时同步）<br />
          换网后地址与二维码自动更新 · 再在浏览器菜单「添加到主屏幕」常驻
        </div>
        <div className="flex items-center gap-2">
          <a href="/settings"
            className="rounded-xl bg-[var(--accent)]/20 px-4 py-2 text-xs shadow-[inset_0_0_0_1px_rgba(var(--accent-rgb),.4)] transition-colors hover:bg-[var(--accent)]/30">
            更多选项
          </a>
          <button type="button" onClick={onClose}
            className="rounded-xl bg-white/8 px-4 py-2 text-xs transition-colors hover:bg-white/14">
            关闭
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
