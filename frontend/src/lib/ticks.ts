// Ticks of a time axis. Given none, recharts labels every sample of a numeric time axis and the labels overlap.
// The labels are written in Azores time (format.ts), so the ticks are round on the Azores clock, whatever the
// browser's own zone.

const MIN_MS = 60_000
const DAY_MS = 86_400_000
const HOUR_STEPS_MIN = [1, 2, 3, 4, 6, 12, 24].map((h) => h * 60)
const STEPS_MIN = [5, 10, 15, 30, ...HOUR_STEPS_MIN]

const AZORES = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Atlantic/Azores',
  hourCycle: 'h23',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
})

/** Azores clock minus UTC at an instant, in ms (-1 h in winter, 0 in summer). */
function azoresOffset(ms: number): number {
  const part: Record<string, number> = {}
  for (const p of AZORES.formatToParts(new Date(ms))) part[p.type] = Number(p.value)
  const wall = Date.UTC(part.year, part.month - 1, part.day, part.hour, part.minute, part.second)
  return wall - Math.floor(ms / 1000) * 1000
}

/**
 * At most `limit` ticks between two instants, on the smallest step that allows it: 5, 10, 15 or 30 min, then 1, 2, 3,
 * 4, 6, 12 or 24 h (each tick on an Azores-clock multiple of the step), then midnights every few days. Empty when no
 * step boundary falls inside the span: pass `undefined` to recharts then, an empty `ticks` hides every label.
 */
export function timeTicks(min: number, max: number, limit = 6, steps: readonly number[] = STEPS_MIN): number[] {
  if (!(max >= min)) return [] // also NaN
  // ponytail: one offset for the whole span; across a daylight saving change the later ticks are an hour off round.
  // Per-tick offsets if that one day a year matters.
  const off = azoresOffset(min)
  const everyDays = Math.floor((max - min) / DAY_MS / limit) + 1
  for (const step of [...steps.map((m) => m * MIN_MS), everyDays * DAY_MS]) {
    // the clock as a number: its multiples of a step up to 24 h are the round times of day
    const first = Math.ceil((min + off) / Math.min(step, DAY_MS)) * Math.min(step, DAY_MS)
    const count = Math.max(0, Math.floor((max + off - first) / step) + 1)
    if (count <= limit) return Array.from({ length: count }, (_, i) => first + i * step - off)
  }
  return []
}

/** The same on whole hours only (a chart of a day): empty for a span without a whole hour. */
export const hourTicks = (min: number, max: number, limit = 6): number[] => timeTicks(min, max, limit, HOUR_STEPS_MIN)
