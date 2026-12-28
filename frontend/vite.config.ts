import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'node:path'
import { defineConfig } from 'vitest/config'

const API_PROXY_TARGET = process.env.VITE_API_PROXY_TARGET ?? 'http://127.0.0.1:8000'

const proxy = {
  '/api': { target: API_PROXY_TARGET, changeOrigin: false },
  '/health': { target: API_PROXY_TARGET, changeOrigin: false },
}

// Vite 8: pass `--configLoader native` on the CLI (dev/build/preview scripts)
// so this file runs as native ESM and `import.meta.dirname` is available
// without a __dirname shim (TS 7 has no baseUrl / CJS globals here).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  server: { proxy },
  preview: { proxy },
  test: {
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    css: true,
    // Keep the per-test budget above asyncUtilTimeout (5s) so slow CI reports
    // the failing assertion instead of a bare TestTimeoutError.
    testTimeout: 15_000,
  },
})
