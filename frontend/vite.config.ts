import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: 'katex-vendor',
              test: /node_modules[\\/]katex/,
              priority: 3,
            },
            {
              name: 'icons-vendor',
              test: /node_modules[\\/]lucide-react/,
              priority: 2,
            },
            {
              name: 'react-vendor',
              test: /node_modules[\\/](react|react-dom|scheduler)/,
              priority: 2,
            },
          ],
        },
      },
    },
  },
})
