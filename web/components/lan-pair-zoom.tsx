"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

/* 二维码放大弹层（V1.4.1 修复遮挡）：
   必须 Portal 挂到 body——弹层原本渲染在首页 hero 玻璃卡内部，
   而 backdrop-filter 会创建层叠上下文，fixed/z-50 被困在卡片里，
   「项待办在册」大字就盖到了二维码上。Esc / 点遮罩关闭。 */
export function PairQrZoom({ qr, onClose, url, note }: { qr: string; onClose: () => void; url?: string; note?: string }) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!mounted) return null;  // 静态导出/SSR 首帧安全

  return createPortal(
    <div className="fixed inset-0 z-[999] flex items-center justify-center bg-black/60 p-4"
      role="dialog" aria-modal="true" aria-label="手机配对二维码放大"
      onClick={onClose}>
      <div
        className="glass-panel flex w-full max-w-xs flex-col items-center gap-4 rounded-3xl p-6"
        style={{ backgroundColor: "var(--glass-fallback)" }}
        onClick={(e) => e.stopPropagation()}>
        {qr ? (
          <img src={qr} alt="手机配对二维码（放大）"
            width={240} height={240} className="rounded-2xl bg-white p-2.5" />
        ) : (
          <div className="h-[240px] w-[240px] animate-pulse rounded-2xl bg-black/10" />
        )}
        {url && (
          <div className="w-full break-all rounded-lg bg-[color-mix(in_srgb,var(--ink)_6%,transparent)] px-2.5 py-1.5 text-center font-mono text-[10px] text-[var(--ink-dim)]">
            {url}
          </div>
        )}
        <div className="text-center text-xs leading-relaxed text-[var(--ink-dim)]">
          {note || "手机连同一 WiFi 扫码打开 → 自动配对同一账户"}<br />
          （任务、专注多端实时同步；换网后地址与说明自动更新）<br />
          再在浏览器菜单「添加到主屏幕」即可常驻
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
