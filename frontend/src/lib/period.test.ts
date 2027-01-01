import { afterEach, describe, expect, it } from 'vitest'
import { applyLocale, DEFAULT_LOCALE } from '../i18n/core'
import { azoresDay, azoresMonth, monthLabel, shiftDay, shiftMonth, shortDay, shortMonth } from './period'

afterEach(() => applyLocale(DEFAULT_LOCALE))

describe('azoresDay / azoresMonth', () => {
  it('gives the calendar day in the Azores, not in UTC', () => {
    expect(azoresDay(new Date('2026-11-12T12:00:00Z'))).toBe('2026-11-12')
    expect(azoresDay(new Date('2026-11-13T00:30:00Z'))).toBe('2026-11-12') // 23:30 on the 12th (winter, UTC-1)
    expect(azoresDay(new Date('2026-07-13T00:30:00Z'))).toBe('2026-07-13') // summer: UTC+0
  })

  it('gives the month of that day', () => {
    expect(azoresMonth(new Date('2026-11-12T12:00:00Z'))).toBe('2026-11')
    expect(azoresMonth(new Date('2026-12-01T00:30:00Z'))).toBe('2026-11') // still 30 November in the Azores
  })
})

describe('shiftDay', () => {
  it('moves forwards and backwards across months and years', () => {
    expect(shiftDay('2026-11-12', 1)).toBe('2026-11-13')
    expect(shiftDay('2026-11-12', -1)).toBe('2026-11-11')
    expect(shiftDay('2026-11-12', 0)).toBe('2026-11-12')
    expect(shiftDay('2026-03-01', -1)).toBe('2026-02-28')
    expect(shiftDay('2026-12-31', 1)).toBe('2027-01-01')
    expect(shiftDay('2026-11-12', 30)).toBe('2026-12-12')
  })

  it('is not thrown off by the clock changes', () => {
    expect(shiftDay('2026-03-28', 1)).toBe('2026-03-29') // summer time starts on the 29th
    expect(shiftDay('2026-03-29', 1)).toBe('2026-03-30')
    expect(shiftDay('2026-10-25', 1)).toBe('2026-10-26') // and ends on 25 October
  })
})

describe('shiftMonth', () => {
  it('moves forwards and backwards across years', () => {
    expect(shiftMonth('2026-11', 1)).toBe('2026-12')
    expect(shiftMonth('2026-11', 2)).toBe('2027-01')
    expect(shiftMonth('2026-01', -1)).toBe('2025-12')
    expect(shiftMonth('2026-03', 0)).toBe('2026-03')
    expect(shiftMonth('2026-03', -14)).toBe('2025-01')
  })
})

describe('month and day labels', () => {
  it('names the month in the language in use', () => {
    expect(monthLabel('2026-11')).toBe('novembro de 2026')
    applyLocale({ ...DEFAULT_LOCALE, language: 'en' })
    expect(monthLabel('2026-11')).toBe('November 2026')
    expect(monthLabel('2026-01')).toBe('January 2026')
  })

  it('shortens the month to its abbreviation and a two-digit year', () => {
    applyLocale({ ...DEFAULT_LOCALE, language: 'en' })
    expect(shortMonth('2026-11')).toBe('Nov 26')
    expect(shortMonth('2027-01')).toBe('Jan 27')
  })

  it('shows day and month in the chosen date order', () => {
    expect(shortDay('2026-11-02')).toBe('02/11')
    applyLocale({ ...DEFAULT_LOCALE, date_format: 'mdy' })
    expect(shortDay('2026-11-02')).toBe('11/02')
    applyLocale({ ...DEFAULT_LOCALE, date_format: 'ymd' })
    expect(shortDay('2026-11-02')).toBe('11-02')
  })
})
