"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { PairQrZoom } from "@/components/lan-pair-zoom";

export interface LanInfo {
  enabled: boolean;
  token: string;
  port: number;
  urls: string[];
  reach?: { url: string; kind: string; note: string };
}

/** 手机互联配对信息 + 二维码（V1.2.4 设置页逻辑抽公共 hook，V1.3 首页复用）。
    qr 为 220px 的 dataURL——展示端用 img 宽高自由缩小。 */
export function useLanPair() {
  const [info, setInfo] = useState<LanInfo | null>(null);
  const [qr, setQr] = useState("");
  const lastPair = useRef("");

  const reload = useCallback(() => {
    api<LanInfo>("/system/lan-info").then(async (d) => {
      const key = `${d.urls[0]}|${d.token}`;
      setInfo(d);
      if (key === lastPair.current) return;  // 地址没变就不重算二维码
      lastPair.current = key;
      setQr("");
      if (d.enabled && d.urls.length && d.token) {
        const QRCode = (await import("qrcode")).default;
        setQr(await QRCode.toDataURL(`${d.urls[0]}/#pair=${d.token}`,
          { width: 220, margin: 1 }));
      }
    }).catch(() => {});
  }, []);
  // 换 WiFi 后本机 IP 会变（校园网 DHCP/802.1X 尤其频繁），定期重查地址重建二维码
  useEffect(() => {
    reload();
    const timer = setInterval(reload, 5000);
    return () => clearInterval(timer);
  }, [reload]);

  return { info, qr, reload };
}

/** 首页缩小版配对二维码（V1.3）：放在「立即采集 / 添加任务」上方。
    V1.4：点击二维码放大成弹层（原跳设置页改为弹层内「更多选项」）。
    未开启时降级为一行引导文案；加载失败静默不占位。 */
export function PairQrMini() {
  const { info, qr } = useLanPair();
  const [zoom, setZoom] = useState(false);
  if (!info) return null;
  if (!info.enabled) {
    return (
      <a href="/settings"
        className="rounded-lg px-2 py-1 text-[11px] text-[var(--ink-dim)] transition-colors hover:bg-white/6 hover:text-[var(--ink)]">
        📱 手机互联未开启——设置页开启后，手机扫码即可接入同一账户
      </a>
    );
  }
  return (
    <div className="flex items-center gap-3">
      <div className="max-w-44 text-right text-[11px] leading-relaxed text-[var(--ink-dim)]">
        <div className="text-xs font-medium text-[var(--ink)]">📱 手机互联</div>
        手机扫码接入同一账户——任务、专注多端实时同步
        （同 WiFi 即可，校园网走 IPv6 直连；点击二维码放大）
      </div>
      <button type="button" onClick={() => setZoom(true)}
        title="点击放大二维码"
        className="block shrink-0 cursor-zoom-in rounded-xl bg-white p-1.5 shadow-md transition-transform hover:scale-105">
        {qr ? (
          <img src={qr} alt="手机配对二维码" width={76} height={76} />
        ) : (
          <div className="h-[76px] w-[76px] animate-pulse rounded-lg bg-black/10" />
        )}
      </button>
      {zoom && <PairQrZoom qr={qr} onClose={() => setZoom(false)} url={info.urls[0]} note={info.reach?.note} />}
    </div>
  );
}
