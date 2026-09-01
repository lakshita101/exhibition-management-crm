import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', '')
  const target = env.VITE_DEV_API_PROXY_TARGET?.trim()
  const proxy = target
    ? Object.fromEntries(
        ['/api', '/auth', '/uploads', '/branding-files', '/client-files'].map((path) => [
          path,
          { target, changeOrigin: true },
        ]),
      )
    : {}
  return {
    plugins: [react()],
    server: { proxy },
  }
})
