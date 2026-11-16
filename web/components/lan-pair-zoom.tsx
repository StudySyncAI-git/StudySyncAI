"use client";

/* 二维码放大弹层（V1.4）：首页小二维码点击 → 大图 + 说明 + 更多选项。
   Esc 关闭、点遮罩关闭。 */
export function PairQrZoom({ qr, onClose }: { qr: string; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      role="dialog" aria-modal="true" aria-label="手机配对二维码放大"
      onClick={onClose}
      onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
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
        <div className="text-center text-xs leading-relaxed text-[var(--ink-dim)]">
          手机连同一 WiFi 扫码打开 → 自动配对同一账户<br />
          （任务、专注多端实时同步）<br />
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
    </div>
  );
}
