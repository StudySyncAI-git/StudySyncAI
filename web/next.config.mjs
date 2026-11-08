/** @type {import('next').NextConfig} */
const isStatic = process.env.BUILD_MODE === "static";

const nextConfig = {
  // 静态导出模式（BUILD_MODE=static npm run build → web/out/）：
  // 由后端 FastAPI 托管，单进程单端口（http://127.0.0.1:8710），
  // 前端相对路径 /api 同源直连，无需代理。开发模式仍走 3000 + rewrites。
  ...(isStatic ? { output: "export", trailingSlash: true } : {}),
  async rewrites() {
    if (isStatic) return [];
    // 开发模式：前端同源代理到本地后端
    return [
      {
        source: "/api/:path*",
        destination: "http://127.0.0.1:8710/api/:path*",
      },
    ];
  },
};

export default nextConfig;
