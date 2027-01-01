import { describe, expect, it } from 'vitest'
import { hourTicks, timeTicks } from './ticks'

// Azores clock times (January: UTC-1), whatever the zone of the machine running the tests: the chart labels are
// formatted in Azores time, so that is where the ticks must be round.
const AZORES_WINTER_H = -1
const at = (day: number, h: number, m = 0, s = 0) => Date.UTC(2027, 0, day, h - AZORES_WINTER_H, m, s)
const azores = (ms: number) => new Date(ms + AZORES_WINTER_H * 3_600_000)
const hours = (ticks: number[]) => ticks.map((ms) => azores(ms).getUTCHours())
const clock = (ticks: number[]) => ticks.map((ms) => `${azores(ms).getUTCHours()}:${String(azores(ms).getUTCMinutes()).padStart(2, '0')}`)
const days = (ticks: number[]) => ticks.map((ms) => azores(ms).getUTCDate())

describe('hourTicks', () => {
  it('puts a few ticks on whole hours over a day, not one per sample', () => {
    const ticks = hourTicks(at(1, 16, 31), at(2, 9, 11))
    expect(hours(ticks)).toEqual([18, 21, 0, 3, 6, 9])
    expect(ticks.every((ms) => azores(ms).getUTCMinutes() === 0)).toBe(true)
  })

  it('uses every hour for a short span', () => {
    expect(hours(hourTicks(at(1, 9, 50), at(1, 13, 10)))).toEqual([10, 11, 12, 13])
  })

  it('never returns more than the limit', () => {
    expect(hourTicks(at(1, 0), at(8, 0), 8).length).toBeLessThanOrEqual(8)
    expect(days(hourTicks(at(1, 0), at(8, 0), 8))).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
  })

  it('stays inside the range and is empty for a span without a whole hour', () => {
    const [min, max] = [at(1, 16, 31), at(2, 9, 11)]
    expect(hourTicks(min, max).every((ms) => ms >= min && ms <= max)).toBe(true)
    expect(hourTicks(at(1, 9, 10), at(1, 9, 50))).toEqual([])
  })
})

describe('timeTicks', () => {
  it('labels a short charge on sub-hour steps: the smallest of 5, 10, 15, 30 min that fits', () => {
    expect(clock(timeTicks(at(1, 9, 2), at(1, 9, 22)))).toEqual(['9:05', '9:10', '9:15', '9:20'])
    expect(clock(timeTicks(at(1, 9, 2), at(1, 9, 47)))).toEqual(['9:10', '9:20', '9:30', '9:40'])
    expect(clock(timeTicks(at(1, 9, 2), at(1, 10, 17)))).toEqual(['9:15', '9:30', '9:45', '10:00', '10:15'])
    expect(clock(timeTicks(at(1, 9, 2), at(1, 11, 32)))).toEqual(['9:30', '10:00', '10:30', '11:00', '11:30'])
  })

  it('labels a long charge on whole hours, each a multiple of the step', () => {
    expect(clock(timeTicks(at(1, 9, 2), at(1, 14, 2)))).toEqual(['10:00', '11:00', '12:00', '13:00', '14:00'])
    expect(clock(timeTicks(at(1, 21, 10), at(2, 7, 40)))).toEqual(['22:00', '0:00', '2:00', '4:00', '6:00']) // 10.5 h
    expect(clock(timeTicks(at(1, 19, 40), at(2, 7, 40)))).toEqual(['20:00', '22:00', '0:00', '2:00', '4:00', '6:00']) // 12 h
    expect(clock(timeTicks(at(1, 19, 40), at(2, 8, 10)))).toEqual(['21:00', '0:00', '3:00', '6:00']) // 2 h steps would be 7
  })

  it('includes both ends when they fall on the step, and nothing before a start with seconds', () => {
    expect(clock(timeTicks(at(1, 9, 0), at(1, 9, 25)))).toEqual(['9:00', '9:05', '9:10', '9:15', '9:20', '9:25'])
    expect(clock(timeTicks(at(1, 9, 5, 30), at(1, 9, 21)))).toEqual(['9:10', '9:15', '9:20'])
  })

  it('never returns more than the limit', () => {
    expect(clock(timeTicks(at(1, 9, 2), at(1, 9, 22), 3))).toEqual(['9:10', '9:20'])
    for (const minutes of [20, 45, 90, 180, 360, 720, 1440, 4320, 43200]) {
      for (const limit of [2, 4, 6]) {
        const [min, max] = [at(1, 9, 2), at(1, 9, 2 + minutes)]
        const ticks = timeTicks(min, max, limit)
        expect(ticks.length).toBeLessThanOrEqual(limit)
        expect(ticks.length).toBeGreaterThan(0)
        expect(ticks.every((ms) => ms >= min && ms <= max)).toBe(true)
      }
    }
  })

  it('is empty when the span has no step boundary', () => {
    expect(timeTicks(at(1, 9, 1), at(1, 9, 4))).toEqual([])
  })

  it('falls back to midnights, thinned to the limit, past the 24 h step', () => {
    expect(days(timeTicks(at(1, 10), at(30, 10)))).toEqual([2, 7, 12, 17, 22, 27]) // 29 days: every 5th midnight
    expect(hours(timeTicks(at(1, 10), at(30, 10)))).toEqual([0, 0, 0, 0, 0, 0])
    expect(days(timeTicks(at(1, 0), at(7, 0)))).toEqual([1, 3, 5, 7]) // 7 midnights are over the limit of 6
  })

  it('answers at once and within the limit for a span of years or a reversed one', () => {
    expect(timeTicks(at(1, 0), at(1, 0) + 5 * 365 * 86_400_000).length).toBeLessThanOrEqual(6)
    expect(timeTicks(at(2, 0), at(1, 0))).toEqual([])
    expect(timeTicks(at(1, 9), at(1, 9))).toEqual([at(1, 9)]) // a single sample on a round time keeps its label
    expect(timeTicks(Number.NaN, at(1, 0))).toEqual([])
  })
})
