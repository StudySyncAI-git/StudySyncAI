"use client";

import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";

type WindowApi = {
  minimize?: () => Promise<void>;
  toggle_zoom?: () => Promise<boolean>;
  toggle_fullscreen?: () => Promise<boolean>;
  close?: () => Promise<void>;
  is_zoomed?: () => Promise<boolean>;
  is_fullscreen?: () => Promise<boolean>;
  resize?: (dx: number, dy: number, edge: string) => Promise<void>;
};

declare global {
  interface Window {
    pywebview?: { api?: WindowApi; platform?: string };
  }
}

const EDGES = ["n", "s", "e", "w", "ne", "nw", "se", "sw"] as const;

/**
 * 无边框 pywebview 窗口的自绘标题栏：macOS 红绿灯 + 居中标题。
 * 浏览器/PWA 里不渲染（没有 pywebview 桥）；?titlebar=1 可强制预览外观。
 */
export function WindowTitleBar() {
  const [visible, setVisible] = useState(false);
  const [zoomed, setZoomed] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const drag = useRef<{ edge: string; x: number; y: number } | null>(null);

  useEffect(() => {
    let timer = 0;
    let attached = false;
    const attach = () => {
      if (attached) return;
      const forced = new URLSearchParams(window.location.search).has("titlebar");
      if (!window.pywebview?.api && !forced) return;
      attached = true;
      setVisible(true);
      document.documentElement.classList.add("has-native-titlebar");
      window.clearInterval(timer);
      const api = window.pywebview?.api;
      api?.is_zoomed?.().then((v) => setZoomed(!!v)).catch(() => {});
      api?.is_fullscreen?.().then((v) => setFullscreen(!!v)).catch(() => {});
    };
    window.addEventListener("pywebviewready", attach);
    timer = window.setInterval(attach, 120);
    attach();
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("pywebviewready", attach);
      document.documentElement.classList.remove("has-native-titlebar");
    };
  }, []);

  const apiCall = (name: string, ...args: unknown[]) => {
    const api = window.pywebview?.api as
      | Record<string, ((...a: unknown[]) => Promise<unknown>) | undefined>
      | undefined;
    api?.[name]?.(...args)?.catch?.(() => {});
  };

  const onZoom = () => {
    const fn = window.pywebview?.api?.toggle_zoom;
    if (!fn) return;
    fn().then((v) => setZoomed(!!v)).catch(() => {});
  };

  const onFullscreen = () => {
    const fn = window.pywebview?.api?.toggle_fullscreen;
    if (!fn) return;
    fn().then((v) => setFullscreen(!!v)).catch(() => {});
  };

  const stopDrag = (e: ReactPointerEvent | ReactMouseEvent) => e.stopPropagation();

  const onResizeDown = (edge: string) => (e: ReactPointerEvent<HTMLDivElement>) => {
    stopDrag(e);
    drag.current = { edge, x: e.clientX, y: e.clientY };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onResizeMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!dx && !dy) return;
    drag.current = { ...d, x: e.clientX, y: e.clientY };
    apiCall("resize", dx, dy, d.edge);
  };
  const onResizeUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    drag.current = null;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      /* pointer 已释放 */
    }
  };

  if (!visible) return null;

  return (
    <>
      <div className="window-titlebar pywebview-drag-region" role="toolbar" aria-label="窗口控制"
        onDoubleClick={onFullscreen}>
        <div className="traffic-lights" onMouseDown={stopDrag} onDoubleClick={stopDrag}>
          <button type="button" aria-label="关闭窗口" title="关闭（驻留后台）"
            className="traffic-dot traffic-red" onClick={() => apiCall("close")}>
            <span className="traffic-glyph" aria-hidden="true">×</span>
          </button>
          <button type="button" aria-label="最小化窗口" title="最小化"
            className="traffic-dot traffic-yellow" onClick={() => apiCall("minimize")}>
            <span className="traffic-glyph" aria-hidden="true">−</span>
          </button>
          <button type="button" aria-label={zoomed ? "还原窗口" : "放大窗口"}
            title={fullscreen ? "退出全屏" : "放大 / 双击标题栏全屏"}
            className="traffic-dot traffic-green" onClick={onZoom}>
            <span className="traffic-glyph" aria-hidden="true">{zoomed ? "❐" : "+"}</span>
          </button>
        </div>
        <span className="window-title">StudySync AI</span>
      </div>

      {/* 无边框后没有原生拉伸边，自绘 8 条热区；最大化/全屏时撤掉 */}
      {!zoomed && !fullscreen && EDGES.map((edge) => (
        <div key={edge} data-edge={edge} className={`window-resize window-resize-${edge}`}
          onMouseDown={stopDrag}
          onPointerDown={onResizeDown(edge)}
          onPointerMove={onResizeMove}
          onPointerUp={onResizeUp}
          onLostPointerCapture={() => { drag.current = null; }}
        />
      ))}
    </>
  );
}
