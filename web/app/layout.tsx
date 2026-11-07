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
      <body>
        <div className="aurora">
          <div className="glow3" />
        </div>
        <div className="flex min-h-screen">
          <Nav />
          <main className="flex-1 px-8 py-8 md:px-10 max-w-6xl">{children}</main>
        </div>
      </body>
    </html>
  );
}
