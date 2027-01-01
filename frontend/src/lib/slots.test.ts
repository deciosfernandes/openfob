import { describe, expect, it } from 'vitest'
import type { PeriodType, Slot } from '../api'
import { CELLS, cellsToSlots, isoToText, paintCells, slotsToCells, textToIso } from './slots'

const WEEKDAY: Slot[] = [
  { start: 0, end: 420, period: 'vazio' },
  { start: 420, end: 1110, period: 'cheias' },
  { start: 1110, end: 1290, period: 'ponta' },
  { start: 1290, end: 1440, period: 'cheias' },
]

describe('slotsToCells', () => {
  it('turns a day of slots into 96 quarter-hour cells, each slot ending where the next begins', () => {
    const cells = slotsToCells(WEEKDAY)
    expect(cells).toHaveLength(96)
    expect(CELLS).toBe(96)
    expect(cells.slice(0, 28)).toEqual(Array(28).fill('vazio')) // 00:00-07:00
    expect(cells[27]).toBe('vazio')
    expect(cells[28]).toBe('cheias') // 07:00
    expect(cells[73]).toBe('cheias')
    expect(cells[74]).toBe('ponta') // 18:30
    expect(cells[85]).toBe('ponta')
    expect(cells[86]).toBe('cheias') // 21:30
    expect(cells[95]).toBe('cheias')
  })

  it('leaves the minutes no slot covers as vazio', () => {
    const cells = slotsToCells([{ start: 60, end: 120, period: 'ponta' }])
    expect(cells.filter((c) => c === 'ponta')).toHaveLength(4)
    expect(cells.slice(4, 8)).toEqual(['ponta', 'ponta', 'ponta', 'ponta'])
    expect(cells[3]).toBe('vazio')
    expect(cells[8]).toBe('vazio')
  })
})

describe('cellsToSlots', () => {
  it('merges neighbouring cells of the same period into one slot', () => {
    expect(cellsToSlots(slotsToCells(WEEKDAY))).toEqual(WEEKDAY)
  })

  it('gives one slot for a day of a single period', () => {
    expect(cellsToSlots(Array<PeriodType>(96).fill('ponta'))).toEqual([{ start: 0, end: 1440, period: 'ponta' }])
  })

  it('keeps two separate runs of the same period as two slots', () => {
    const cells: PeriodType[] = ['vazio', 'cheias', 'vazio', 'vazio']
    expect(cellsToSlots(cells)).toEqual([
      { start: 0, end: 15, period: 'vazio' },
      { start: 15, end: 30, period: 'cheias' },
      { start: 30, end: 60, period: 'vazio' },
    ])
  })

  it('gives no slots for no cells', () => {
    expect(cellsToSlots([])).toEqual([])
  })
})

describe('paintCells', () => {
  const blank = Array<PeriodType>(8).fill('vazio')

  it('paints both ends of the range', () => {
    expect(paintCells(blank, 2, 4, 'ponta')).toEqual(['vazio', 'vazio', 'ponta', 'ponta', 'ponta', 'vazio', 'vazio', 'vazio'])
  })

  it('paints the same cells when dragged backwards', () => {
    expect(paintCells(blank, 4, 2, 'ponta')).toEqual(['vazio', 'vazio', 'ponta', 'ponta', 'ponta', 'vazio', 'vazio', 'vazio'])
  })

  it('paints a single cell on a click', () => {
    expect(paintCells(blank, 7, 7, 'cheias')).toEqual([...Array(7).fill('vazio'), 'cheias'])
  })

  it('returns a copy and leaves the given cells alone', () => {
    const painted = paintCells(blank, 0, 7, 'ponta')
    expect(painted).not.toBe(blank)
    expect(blank).toEqual(Array(8).fill('vazio'))
  })
})

describe('isoToText', () => {
  it('writes an ISO date in the chosen order, day first by default', () => {
    expect(isoToText('2026-11-02')).toBe('02/11/2026')
    expect(isoToText('2026-11-02', 'dmy')).toBe('02/11/2026')
    expect(isoToText('2026-11-02', 'mdy')).toBe('11/02/2026')
    expect(isoToText('2026-11-02', 'ymd')).toBe('2026-11-02')
  })
})

describe('textToIso', () => {
  it('reads a date typed in the chosen order, day first by default', () => {
    expect(textToIso('02/11/2026')).toBe('2026-11-02')
    expect(textToIso('02/11/2026', 'dmy')).toBe('2026-11-02')
    expect(textToIso('02/11/2026', 'mdy')).toBe('2026-02-11')
    expect(textToIso('2026-11-02', 'ymd')).toBe('2026-11-02')
  })

  it('ignores spaces around the date', () => {
    expect(textToIso('  02/11/2026 ')).toBe('2026-11-02')
  })

  it('refuses a date written in another order or with anything else around it', () => {
    expect(textToIso('2026-11-02')).toBeNull()
    expect(textToIso('02/11/2026', 'ymd')).toBeNull()
    expect(textToIso('2/11/2026')).toBeNull()
    expect(textToIso('02/11/26')).toBeNull()
    expect(textToIso('x02/11/2026')).toBeNull()
    expect(textToIso('02/11/2026x')).toBeNull()
    expect(textToIso('x2026-11-02', 'ymd')).toBeNull()
    expect(textToIso('2026-11-02x', 'ymd')).toBeNull()
    expect(textToIso('x11/02/2026', 'mdy')).toBeNull()
    expect(textToIso('11/02/2026x', 'mdy')).toBeNull()
    expect(textToIso('')).toBeNull()
  })

  it('refuses a day, month or year that is not on the calendar', () => {
    expect(textToIso('31/02/2026')).toBeNull() // would roll over to 3 March
    expect(textToIso('29/02/2026')).toBeNull()
    expect(textToIso('29/02/2028')).toBe('2028-02-29') // leap year
    expect(textToIso('00/01/2026')).toBeNull()
    expect(textToIso('01/13/2026')).toBeNull()
    expect(textToIso('01/00/2026')).toBeNull()
    expect(textToIso('31/12/2026')).toBe('2026-12-31')
    expect(textToIso('01/01/0050')).toBeNull() // Date.UTC reads years below 100 as 19xx
  })
})
