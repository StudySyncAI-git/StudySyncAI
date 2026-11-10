/* 注册 PWA Service Worker（http/https 且非隐身模式才注册） */
if ("serviceWorker" in navigator
  && (location.protocol === "https:" || ["localhost", "127.0.0.1"].includes(location.hostname))) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
