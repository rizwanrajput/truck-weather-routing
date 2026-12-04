import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  // In development the browser talks only to Vite, which forwards /api to Django.
  server: { proxy: { '/api': 'http://localhost:8000' } },
})
