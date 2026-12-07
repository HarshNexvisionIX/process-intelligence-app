import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
// Served by the FastAPI app at /studio (app/api/server.py); dev server proxies /api to it.
export default defineConfig({
  base: '/studio/',
  plugins: [react()],
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } } }
})
