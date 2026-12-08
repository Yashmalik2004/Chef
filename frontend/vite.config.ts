import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// The browser always talks to its own origin (/api, /ws), so the session cookie
// is first-party. In development Vite forwards those paths to the backend at
// VITE_API_URL; in production FastAPI serves the built app itself.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = (env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      proxy: {
        '/api': { target, changeOrigin: false },
        '/health': { target, changeOrigin: false },
        '/ws': { target: target.replace(/^http/, 'ws'), ws: true, changeOrigin: false },
      },
    },
    build: {
      // three.js is lazy-loaded in its own chunk; it is inherently large.
      chunkSizeWarningLimit: 1000,
    },
  }
})
