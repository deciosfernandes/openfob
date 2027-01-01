// Mutation testing of the pure frontend logic: `npm run mutation` (report in reports/mutation/).
//
// A host clock far from the Azores, inherited by the test-runner processes: a formatter that loses its `timeZone`
// then gives another day or hour on any machine (in the Azores, or on a UTC runner in summer, such a mutant would
// otherwise survive, and the score would depend on where it runs).
process.env.TZ = 'Pacific/Auckland'

/** @type {import('@stryker-mutator/api/core').PartialStrykerOptions} */
export default {
  testRunner: 'vitest',
  plugins: ['@stryker-mutator/vitest-runner'],
  // only the unit tests of the mutated modules: see vitest.stryker.config.ts
  vitest: { configFile: 'vitest.stryker.config.ts', related: false },
  mutate: ['src/lib/**/*.ts', 'src/format.ts', '!src/**/*.test.ts'],
  coverageAnalysis: 'perTest',
  // Module-level constants (widget table, Intl option objects): the vitest runner cannot re-run them per test and
  // reports them as timeouts, which would count as killed. Left out so the score only holds real results.
  ignoreStatic: true,
  reporters: ['clear-text', 'progress', 'html', 'json'],
  htmlReporter: { fileName: 'reports/mutation/mutation.html' },
  jsonReporter: { fileName: 'reports/mutation/mutation.json' },
  tempDirName: '.stryker-tmp',
  // measured 97.58 % on 01/01/2027 (455 mutants, 9 survivors that change nothing observable)
  thresholds: { high: 98, low: 96, break: 95 },
}
