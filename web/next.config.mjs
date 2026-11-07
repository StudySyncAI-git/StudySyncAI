/** @type {import('next').NextConfig} */
const nextConfig = {
  async rewrites() {
    // 前端同源代理到本地后端（开发与生产一致，无需 CORS）
    return [
      {
        source: '/api/:path*',
        destination: 'http://127.0.0.1:8710/api/:path*',
      },
    ];
  },
};

export default nextConfig;
