import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://127.0.0.1:8000',
        ws: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'vendor-flow', test: /node_modules[/\\](@reactflow|reactflow)[/\\]/ },
            { name: 'vendor-motion', test: /node_modules[/\\]framer-motion[/\\]/ },
            { name: 'vendor-ui', test: /node_modules[/\\](lucide-react|date-fns|axios)[/\\]/ },
          ],
        },
      },
    },
  },
})
