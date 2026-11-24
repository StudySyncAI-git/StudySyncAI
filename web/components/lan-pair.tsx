"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { PairQrZoom } from "@/components/lan-pair-zoom";

export interface LanInfo {
  enabled: boolean;
  token: string;
  port: number;
  urls: string[];
}

export interface PairQr {
  url: string;
  qr: string;
  kind: "ipv4" | "ipv6" | "other";
  label: string;
}

function urlKind(url: string): PairQr["kind"] {
  if (url.startsWith("http://[")) return "ipv6";
  if (/^http:\/\/\d+\./.test(url)) return "ipv4";
  return "other";
}

/** 手机互联配对信息 + 二维码（V1.2.4 抽公共 hook，V1.5 改为多地址各出一码）。
    V1.5：不再猜哪个地址能通——本机探测不可靠（跨 SSID 时 IPv4 通 IPv6 不通，
    同 SSID 时反过来）。改为每个候选地址各生成一个二维码，用户按手机所在网络自己扫。 */
export function useLanPair() {
  const [info, setInfo] = useState<LanInfo | null>(null);
  const [qrs, setQrs] = useState<PairQr[]>([]);
  const lastKey = useRef("");

  const reload = useCallback(() => {
    api<LanInfo>("/system/lan-info").then(async (d) => {
      setInfo(d);
      // 排除虚拟/无效地址（172.x 多为 WSL/Hyper-V、169.254 链路本地）；
      // 不再按类型去重——双网卡（网线+WiFi）时两个 IPv6/IPv4 是不同网段，
      // 手机连哪个网就得扫哪个码，砍掉一个必然连不上（2026-11-24 实测）。
      const urls = d.urls.filter((u) => !/\/\/172\.|\/\/169\.254\./.test(u));
      const key = `${urls.join("|")}|${d.token}`;
      if (key === lastKey.current) return;
      lastKey.current = key;
      setQrs([]);
      if (!d.enabled || !urls.length || !d.token) return;
      const QRCode = (await import("qrcode")).default;
      const built = await Promise.all(urls.map(async (url) => {
        const kind = urlKind(url);
        // label 带上网段尾缀：双网卡时区分「网线 2a::」和「WiFi 8000::」
        // Tailscale CGNAT 段（100.64~127）单独标注——这是跨网/跨校园网
        // 唯一稳定的地址，手机电脑不在同一 WiFi 时应扫这个码。
        const tsMatch = url.match(/\/\/(\d+)\.(\d+)\./);
        const isTailscale = tsMatch && tsMatch[1] === "100" &&
          Number(tsMatch[2]) >= 64 && Number(tsMatch[2]) <= 127;
        let label = isTailscale ? "Tailscale（跨网推荐）"
          : kind === "ipv6" ? "IPv6" : kind === "ipv4" ? "IPv4" : "其他";
        const m = url.match(/\[([0-9a-f:]+)\]|\/\/(\d+\.\d+\.)/i);
        if (m) {
          // IPv6 取前 4 段（含网段标识 2a/8000），IPv4 取前三段
          const seg = m[1]
            ? (() => { const p = m[1].split(":"); return p.filter(Boolean).slice(0, 4).join(":") + "::"; })()
            : m[2] + "x";
          label += ` · ${seg}`;
        }
        return {
          url,
          qr: await QRCode.toDataURL(`${url}/#pair=${d.token}`, { width: 220, margin: 1 }),
          kind,
          label,
        };
      }));
      setQrs(built);
    }).catch(() => {});
  }, []);
  // 换 WiFi 后地址会变，5s 轮询重建；地址没变则跳过（key 比较）
  useEffect(() => {
    reload();
    const timer = setInterval(reload, 5000);
    return () => clearInterval(timer);
  }, [reload]);

  return { info, qrs, reload };
}

/** 首页缩小版配对二维码（V1.3）：放在「立即采集 / 添加任务」上方。
    V1.4：点击二维码放大成弹层（原跳设置页改为弹层内「更多选项」）。
    未开启时降级为一行引导文案；加载失败静默不占位。 */
export function PairQrMini() {
  const { info, qrs } = useLanPair();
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
  const first = qrs[0];
  return (
    <div className="flex items-center gap-3">
      <div className="max-w-44 text-right text-[11px] leading-relaxed text-[var(--ink-dim)]">
        <div className="text-xs font-medium text-[var(--ink)]">📱 手机互联</div>
        手机扫码接入同一账户——任务、专注多端实时同步
        （多个地址各一个码，扫能通的那个；点击放大）
      </div>
      <button type="button" onClick={() => setZoom(true)}
        title="点击放大二维码"
        className="block shrink-0 cursor-zoom-in rounded-xl bg-white p-1.5 shadow-md transition-transform hover:scale-105">
        {first ? (
          <img src={first.qr} alt="手机配对二维码" width={76} height={76} />
        ) : (
          <div className="h-[76px] w-[76px] animate-pulse rounded-lg bg-black/10" />
        )}
      </button>
      {zoom && <PairQrZoom pairs={qrs} onClose={() => setZoom(false)} />}
    </div>
  );
}
