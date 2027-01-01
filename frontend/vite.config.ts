import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  test: {
    environment: 'jsdom',
    // `npm run coverage`: report in coverage/ (html) and on the terminal
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.{ts,tsx}', 'src/main.tsx', 'src/**/*.d.ts'],
      reporter: ['text-summary', 'html'],
      // Measured on 01/01/2027: statements 77.8 %, branches 70.2 %, functions 73.0 %, lines 78.2 % overall, and
      // 100 % (branches of format.ts: 95.6 %) for the pure modules. The gates sit a little below, so only a real
      // drop fails.
      thresholds: {
        statements: 75,
        branches: 65,
        functions: 70,
        lines: 75,
        'src/lib/**': { statements: 95, branches: 95, functions: 95, lines: 95 },
        'src/format.ts': { statements: 95, branches: 90, functions: 95, lines: 95 },
      },
    },
  },
})
