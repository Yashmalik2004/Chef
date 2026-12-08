import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173 },
  build: {
    // three.js is lazy-loaded in its own chunk; it is inherently large.
    chunkSizeWarningLimit: 1000,
  },
})
