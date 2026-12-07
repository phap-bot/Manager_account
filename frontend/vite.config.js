import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { createLogger, defineConfig, loadEnv } from 'vite';

const workspace = fileURLToPath(new URL('../', import.meta.url));

export default defineConfig(({ mode }) => {
  const { MANAGER_BASE_URL = 'http://localhost:8000' } = loadEnv(mode, workspace, 'MANAGER_BASE_URL');
  const { hostname } = new URL(MANAGER_BASE_URL);
  const backend = process.env.MANAGER_API_TARGET || 'http://127.0.0.1:8001';
  const logger = createLogger();
  const logError = logger.error.bind(logger);
  // Vite includes the request URL in proxy failures. Keep OAuth callback parameters out of logs.
  logger.error = (message, options) => logError(
    message.replace(/(\/api\/oauth\/(?:facebook|tiktok)\/callback)\?[^\s\x1b]*/g, '$1'), options,
  );
  const localServer = {
    host: '127.0.0.1',
    port: 8000,
    strictPort: true,
    allowedHosts: [hostname],
    headers: {
      'Referrer-Policy': 'no-referrer',
      'X-Content-Type-Options': 'nosniff',
      'X-Frame-Options': 'DENY',
    },
    proxy: {
      '^/(?:api|health|docs|redoc|openapi\\.json)(?:/|\\?|$)': { target: backend, changeOrigin: false },
    },
  };

  return {
    customLogger: logger,
    plugins: [react()],
    server: localServer,
    preview: localServer,
  };
});
