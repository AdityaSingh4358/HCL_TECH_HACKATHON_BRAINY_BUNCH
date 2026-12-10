import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const { API_PROXY_TARGET = 'http://127.0.0.1:5000' } = loadEnv(
    mode,
    process.cwd(),
    'API_PROXY_TARGET',
  );

  const server = {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api': { target: API_PROXY_TARGET } },
  };

  return { plugins: [react(), tailwindcss()], server, preview: server };
});
