import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

function vendorChunk(id: string) {
  const path = id.split('/node_modules/').at(-1);
  if (path === id || !path) return;
  if (/^(react|react-dom|react-is|react-router|react-router-dom|scheduler|@remix-run\/router)\//.test(path)) return 'react-vendor';
  if (/^(antd\/|@ant-design\/|rc-|@rc-component\/)/.test(path)) return 'antd';
  if (/^(echarts|zrender)\//.test(path)) return 'echarts';
  if (/^(monaco-editor\/|@monaco-editor\/)/.test(path)) return 'monaco-editor';
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
 const env = loadEnv(mode, process.cwd(), '');
 const proxy = { '/api': { target: env.API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: true } };
 return {
  server: { proxy },
  preview: { proxy },
  build: { rollupOptions: { output: { manualChunks: vendorChunk } } },
  plugins: [
    react(),
  ],
 };
})
