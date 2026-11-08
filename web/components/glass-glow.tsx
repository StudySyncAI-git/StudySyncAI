"use client";

/* 随鼠标移动的镜面高光（移植自作者个人博客 liquid-glass.js，MIT 自由使用）
   全局单监听 + rAF 节流；指针相对位置写入 --lg-mx/--lg-my 供 CSS 渲染。 */
import { useEffect } from "react";

const SELECTOR = ".glass-panel, .glass-lite";

export function GlassGlow() {
  useEffect(() => {
    if (window.matchMedia("(hover: none) and (pointer: coarse)").matches) {
      return; // 触屏设备无 hover，跳过
    }
    let queued = false;
    let last: MouseEvent | null = null;

    const apply = () => {
      queued = false;
      const e = last;
      if (!e || !e.target || !(e.target instanceof Element)) return;
      const el = e.target.closest<HTMLElement>(SELECTOR);
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return;
      el.style.setProperty(
        "--lg-mx", (((e.clientX - r.left) / r.width) * 100).toFixed(2) + "%");
      el.style.setProperty(
        "--lg-my", (((e.clientY - r.top) / r.height) * 100).toFixed(2) + "%");
    };

    const onMove = (e: MouseEvent) => {
      last = e;
      if (!queued) {
        queued = true;
        requestAnimationFrame(apply);
      }
    };
    document.addEventListener("mousemove", onMove, { passive: true });
    return () => document.removeEventListener("mousemove", onMove);
  }, []);
  return null;
}
