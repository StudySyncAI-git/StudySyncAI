import type { Metadata } from "next";
import "./globals.css";
import { Nav } from "@/components/nav";

export const metadata: Metadata = {
  title: "StudySync AI",
  description: "学习通任务 · 自动同步到 Microsoft To Do",
};

const themeBoot = `try{var t=localStorage.getItem("ss-theme");if(t)document.documentElement.dataset.theme=t}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <head>
        {/* 首帧前应用主题，避免闪烁 */}
        <script dangerouslySetInnerHTML={{ __html: themeBoot }} />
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
