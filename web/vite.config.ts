import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    allowedHosts: true,
    proxy: {
      '/qmie': {
        target: 'http://127.0.0.1:8080',
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/qmie/, ''),
      },
      // Direct API paths (no /qmie prefix) — same as web/vercel.json rewrites.
      ...[
        '/health',
        '/platform',
        '/universe',
        '/signals',
        '/allocation',
        '/radar',
        '/screens',
        '/guide',
        '/paper',
        '/charts',
        '/journal',
        '/agents',
        '/flow',
        '/api/flow',
        '/rules',
        '/channel',
        '/longvol',
      ].reduce(
        (acc, prefix) => ({
          ...acc,
          [prefix]: { target: 'http://127.0.0.1:8080', changeOrigin: true },
        }),
        {} as Record<string, { target: string; changeOrigin: boolean }>,
      ),
    },
  },
})
