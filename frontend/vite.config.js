import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// During development (npm run dev) the browser talks to Vite on :5173,
// and Vite forwards every /api request to the Flask backend on :5000.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:5000' } },
})