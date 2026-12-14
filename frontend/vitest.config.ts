import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    coverage: {
      provider: 'v8',
      reporter: ['text', 'lcov'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/main.tsx', 'src/test/**'],
      // Measured at 84.9% statements/lines, 80.3% branches, 60.9% functions.
      // Thresholds sit ~5 points below so ordinary churn does not fail CI while a
      // real drop still does.
      thresholds: {
        statements: 79,
        branches: 75,
        functions: 55,
        lines: 79,
      },
    },
  },
})
