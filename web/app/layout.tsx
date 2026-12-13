import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Nav } from "@/components/nav";
import { WindowTitleBar } from "@/components/window-titlebar";

export const metadata: Metadata = {
  title: "StudySync AI",
  description: "学习通任务 · 自动同步到 Microsoft To Do",
  manifest: "/manifest.webmanifest",
  icons: {
    icon: "/favicon.ico",
    apple: "/icon-180.png",
  },
  appleWebApp: {
    capable: true,
    title: "StudySync",
    statusBarStyle: "black-translucent",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#dec68a" },
    { media: "(prefers-color-scheme: dark)", color: "#000000" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <head>
        {/* 同步脚本：首帧前按日出/日落设定 data-theme，避免主题闪烁 */}
        <script src="/theme-boot.js" />
        {/* PWA Service Worker（localhost/https 才注册） */}
        <script src="/sw-register.js" defer />
      </head>
      <body>
        <WindowTitleBar />
        <div className="aurora">
          <div className="glow3" />
        </div>
        <div className="flex min-h-screen w-full">
          <Nav />
          {/* min-w-0 让 flex 子项可以收缩；窄屏留出顶部条与底部标签栏的高度，缩小内边距 */}
          <main className="studysync-main min-w-0 max-w-6xl flex-1 px-4 pb-28 pt-20 sm:px-6 md:px-10 md:pb-8 md:pt-8">
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
