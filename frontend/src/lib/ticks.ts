// Ticks of a time axis. Given none, recharts labels every sample of a numeric time axis and the labels overlap.

const HOUR_STEPS_MIN = [1, 2, 3, 4, 6, 12, 24].map((h) => h * 60)
const STEPS_MIN = [5, 10, 15, 30, ...HOUR_STEPS_MIN]
const DAY_MS = 86_400_000

/** Instants of [min, max] whose local time of day is a multiple of `step` minutes (a step that divides a day). */
function onStep(min: number, max: number, step: number): number[] {
  const ticks: number[] = []
  const d = new Date(min)
  d.setMinutes(0, 0, 0)
  // walks the clock (not a fixed number of ms), so a tick stays on its multiple across a daylight saving change
  for (; d.getTime() <= max; d.setMinutes(d.getMinutes() + Math.min(step, 60))) {
    if (d.getTime() >= min && (d.getHours() * 60 + d.getMinutes()) % step === 0) ticks.push(d.getTime())
  }
  return ticks
}

/** Local midnights of [min, max], every so many days that at most `limit` are left. */
function midnights(min: number, max: number, limit: number): number[] {
  const every = Math.floor((max - min) / DAY_MS / limit) + 1
  const ticks: number[] = []
  const d = new Date(min)
  d.setHours(0, 0, 0, 0)
  if (d.getTime() < min) d.setDate(d.getDate() + 1)
  for (; d.getTime() <= max; d.setDate(d.getDate() + every)) ticks.push(d.getTime())
  return ticks
}

/**
 * At most `limit` ticks between two instants, on the smallest step that allows it: 5, 10, 15 or 30 min, then 1, 2, 3,
 * 4, 6, 12 or 24 h (each tick on a local-time multiple of the step), then whole days. Empty when no step boundary
 * falls inside the span: pass `undefined` to recharts then, an empty `ticks` hides every label.
 */
export function timeTicks(min: number, max: number, limit = 6, steps: readonly number[] = STEPS_MIN): number[] {
  for (const step of steps) {
    const ticks = onStep(min, max, step)
    if (ticks.length <= limit) return ticks
  }
  return midnights(min, max, limit)
}

/** The same on whole hours only (a chart of a day): empty for a span without a whole hour. */
export const hourTicks = (min: number, max: number, limit = 6): number[] => timeTicks(min, max, limit, HOUR_STEPS_MIN)
