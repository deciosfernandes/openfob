// Vitest config used only by Stryker (`npm run mutation`): the unit tests of the pure modules it mutates, so a
// mutation run neither depends on nor pays for the page and component tests.
import { defineConfig, mergeConfig } from 'vitest/config'
import base from './vite.config'

export default mergeConfig(base, defineConfig({ test: { include: ['src/lib/**/*.test.ts', 'src/format.test.ts'] } }))
