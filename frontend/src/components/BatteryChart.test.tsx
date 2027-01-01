import { describe, expect, it } from 'vitest'
import { hourTicks } from './BatteryChart'

const at = (day: number, h: number, m = 0) => new Date(2027, 0, day, h, m).getTime()
const hours = (ticks: number[]) => ticks.map((ms) => new Date(ms).getHours())

describe('hourTicks', () => {
  it('puts a few ticks on whole hours over a day, not one per sample', () => {
    const ticks = hourTicks(at(1, 16, 31), at(2, 9, 11))
    expect(hours(ticks)).toEqual([18, 21, 0, 3, 6, 9])
    expect(ticks.every((ms) => new Date(ms).getMinutes() === 0)).toBe(true)
  })

  it('uses every hour for a short span', () => {
    expect(hours(hourTicks(at(1, 9, 50), at(1, 13, 10)))).toEqual([10, 11, 12, 13])
  })

  it('never returns more than the limit', () => {
    expect(hourTicks(at(1, 0), at(8, 0), 8).length).toBeLessThanOrEqual(8)
  })

  it('stays inside the range and is empty for a span without a whole hour', () => {
    const [min, max] = [at(1, 16, 31), at(2, 9, 11)]
    expect(hourTicks(min, max).every((ms) => ms >= min && ms <= max)).toBe(true)
    expect(hourTicks(at(1, 9, 10), at(1, 9, 50))).toEqual([])
  })
})
