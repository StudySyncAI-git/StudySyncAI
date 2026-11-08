import type { Metadata } from "next";
import "./globals.css";
import { Nav } from "@/components/nav";

export const metadata: Metadata = {
  title: "StudySync AI",
  description: "学习通任务 · 自动同步到 Microsoft To Do",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <head>
        {/* 同步脚本：首帧前按日出/日落设定 data-theme，避免主题闪烁 */}
        <script src="/theme-boot.js" />
      </head>
      <body>
        <div className="aurora">
          <div className="glow3" />
        </div>
        <div className="flex min-h-screen w-full">
          <Nav />
          {/* min-w-0 让 flex 子项可以收缩；窄屏留出顶部条的高度，缩小内边距 */}
          <main className="min-w-0 max-w-6xl flex-1 px-4 pb-8 pt-20 sm:px-6 md:px-10 md:pt-8">
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
