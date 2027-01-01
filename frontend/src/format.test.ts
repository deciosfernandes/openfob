import { afterEach, describe, expect, it } from 'vitest'
import {
  ageText,
  consumptionUnit,
  consumptionUnitFor,
  consumptionValue,
  currencySymbol,
  distanceUnit,
  distanceValue,
  fmtClock,
  fmtConsumption,
  fmtConsumptionNumber,
  fmtConsumptionValue,
  fmtCostPer100,
  fmtDate,
  fmtDateTime,
  fmtDistance,
  fmtHour,
  fmtInt,
  fmtMinutes,
  fmtMoney,
  fmtNum,
  fmtPct,
  fmtShortDate,
  fmtSpeed,
  fmtWeekday,
  intlLocale,
  per100Value,
  speedUnit,
} from './format'
import { applyLocale, DEFAULT_LOCALE } from './i18n/core'
import type { Locale } from './i18n/types'
import { monthLabel, shortDay } from './lib/period'

const use = (l: Partial<Locale>) => applyLocale({ ...DEFAULT_LOCALE, ...l })
afterEach(() => applyLocale(DEFAULT_LOCALE))

describe('format (pt-PT, Atlantic/Azores)', () => {
  it('formats the hour in Azores time', () => {
    expect(fmtHour('2026-11-12T07:50:00Z')).toBe('06h50')
    expect(fmtHour(new Date('2026-07-12T07:05:00Z'))).toBe('07h05') // summer: UTC+0
  })
  it('formats the date as DD/MM/AAAA', () => {
    expect(fmtDate('2026-11-12T12:00:00Z')).toBe('12/11/2026')
    expect(fmtDate('2026-11-12T00:30:00Z')).toBe('11/11/2026') // still the 11th in Azores
  })
  it('formats percent, km and EUR', () => {
    expect(fmtPct(78)).toBe('78 %')
    expect(fmtDistance(312.4)).toBe('312 km')
    expect(fmtMoney(0.1234)).toBe('0,12 €')
    expect(fmtNum(15.24)).toBe('15,2')
    expect(fmtConsumption(15.24)).toBe('15,2 kWh/100 km')
    expect(ageText(12)).toBe('há 12 min')
  })
})

describe('format: date formats', () => {
  const at = '2026-11-12T12:00:00Z'
  it('dmy', () => {
    expect(fmtDate(at)).toBe('12/11/2026')
    expect(fmtShortDate(at)).toBe('12/11')
    expect(shortDay('2026-11-12')).toBe('12/11')
  })
  it('ymd', () => {
    use({ date_format: 'ymd' })
    expect(fmtDate(at)).toBe('2026-11-12')
    expect(fmtShortDate(at)).toBe('11-12')
  })
  it('mdy', () => {
    use({ date_format: 'mdy' })
    expect(fmtDate(at)).toBe('11/12/2026')
    expect(shortDay('2026-11-12')).toBe('11/12')
  })
})

describe('format: English', () => {
  it('uses a decimal point, 24 h colon times and English month names', () => {
    use({ language: 'en' })
    expect(fmtNum(15.24)).toBe('15.2')
    expect(fmtHour('2026-11-12T19:05:00Z')).toBe('18:05')
    expect(fmtMinutes(18 * 60)).toBe('18:00')
    expect(fmtPct(78)).toBe('78%')
    expect(monthLabel('2026-11')).toBe('November 2026')
    expect(ageText(12)).toBe('12 min ago')
  })
})

describe('format: imperial units', () => {
  it('converts km to miles for display only', () => {
    use({ units: 'imperial' })
    expect(fmtDistance(160.9344)).toBe('100 mi')
    expect(distanceValue(1.609344)).toBeCloseTo(1)
    expect(fmtSpeed(16.09344)).toBe('10 mph')
    expect(fmtConsumption(10)).toBe('16,1 kWh/100 mi') // 10 kWh/100 km = 16.09 kWh/100 mi
    expect(fmtCostPer100(1)).toBe('1,61 €/100 mi')
  })
})

describe('format: currency (symbol only, never converted)', () => {
  it('GBP and USD', () => {
    use({ language: 'en', currency: 'GBP' })
    expect(fmtMoney(1.5)).toBe('£1.50')
    expect(currencySymbol()).toBe('£')
    use({ language: 'en', currency: 'USD' })
    expect(fmtMoney(1.5)).toBe('$1.50')
    use({ language: 'pt', currency: 'USD' })
    expect(fmtMoney(1.5)).toBe('1,50 $')
    expect(currencySymbol()).toBe('$')
  })
  it('EUR in English', () => {
    use({ language: 'en' })
    expect(fmtMoney(0.1234)).toBe('€0.12')
  })
})

describe('format: every formatter right after a locale change', () => {
  // the formatters are rebuilt when the locale changes: each one must keep its own options
  const night = '2026-11-13T00:30:00Z' // Thursday 12/11, 23:30 in the Azores (winter, UTC-1)

  it('English: Azores day, weekday names, whole numbers, one decimal', () => {
    use({ language: 'en' })
    expect(intlLocale()).toBe('en-GB')
    expect(fmtDate(night)).toBe('12/11/2026')
    expect(fmtShortDate(night)).toBe('12/11')
    expect(fmtHour(night)).toBe('23:30')
    expect(fmtDateTime(night)).toBe('12/11/2026 23:30')
    expect(fmtWeekday(night)).toBe('Thu')
    expect(fmtWeekday(night, 'short')).toBe('Thu')
    expect(fmtWeekday(night, 'long')).toBe('Thursday')
    expect(fmtInt(312.6)).toBe('313')
    expect(fmtDistance(312.6)).toBe('313 km')
    expect(fmtPct(79.6)).toBe('80%')
    expect(fmtNum(15)).toBe('15.0')
    expect(fmtNum(15.26)).toBe('15.3')
  })

  it('Portuguese: Azores day, weekday names, whole numbers, one decimal', () => {
    use({ language: 'en' })
    use({ language: 'pt' })
    expect(intlLocale()).toBe('pt-PT')
    expect(fmtDate(night)).toBe('12/11/2026')
    expect(fmtHour(night)).toBe('23h30')
    expect(fmtDateTime('2026-11-12T10:05:00Z')).toBe('12/11/2026 09h05')
    expect(fmtWeekday(night, 'long')).toBe('quinta-feira')
    expect(fmtWeekday(night)).not.toBe('quinta-feira')
    expect(fmtWeekday(night)).toMatch(/^qui/)
    expect(fmtInt(312.6)).toBe('313')
    expect(fmtPct(79.6)).toBe('80 %')
    expect(fmtNum(15)).toBe('15,0')
  })
})

describe('format: units', () => {
  it('metric names and values are the stored ones', () => {
    expect([distanceUnit(), speedUnit(), consumptionUnit()]).toEqual(['km', 'km/h', 'kWh/100 km'])
    expect(distanceValue(100)).toBe(100)
    expect(per100Value(15.2)).toBe(15.2)
    expect(fmtSpeed(25.4)).toBe('25 km/h')
    expect(fmtCostPer100(2.1)).toBe('2,10 €/100 km')
  })
  it('imperial names, and values converted both ways round', () => {
    use({ units: 'imperial' })
    expect([distanceUnit(), speedUnit(), consumptionUnit()]).toEqual(['mi', 'mph', 'kWh/100 mi'])
    expect(distanceValue(160.9344)).toBeCloseTo(100)
    expect(per100Value(10)).toBeCloseTo(16.09344) // per 100 mi is more than per 100 km
  })
})

describe('format: consumption unit chosen by the user', () => {
  it('per 100 (default): kWh/100 km with one decimal, kWh/100 mi when imperial', () => {
    expect(consumptionUnit()).toBe('kWh/100 km')
    expect(consumptionValue(15.24)).toBe(15.24)
    expect(fmtConsumptionValue(15.24)).toBe('15,2')
    expect(fmtConsumption(15.24)).toBe('15,2 kWh/100 km')
    expect(fmtConsumption(0)).toBe('0,0 kWh/100 km')
    use({ units: 'imperial' })
    expect(consumptionUnit()).toBe('kWh/100 mi')
    expect(consumptionValue(10)).toBeCloseTo(16.09344)
    expect(fmtConsumptionValue(10)).toBe('16,1')
    expect(fmtConsumption(10)).toBe('16,1 kWh/100 mi')
  })
  it('Wh per unit: an integer, Wh/km or Wh/mi', () => {
    use({ consumption: 'wh_per_unit' })
    expect(consumptionUnit()).toBe('Wh/km')
    expect(consumptionValue(15)).toBe(150) // 15 kWh/100 km = 150 Wh/km
    expect(fmtConsumptionValue(15.24)).toBe('152')
    expect(fmtConsumption(15.24)).toBe('152 Wh/km')
    expect(fmtConsumption(0)).toBe('0 Wh/km')
    expect(fmtConsumptionNumber(152.4)).toBe('152')
    use({ consumption: 'wh_per_unit', units: 'imperial' })
    expect(consumptionUnit()).toBe('Wh/mi')
    expect(consumptionValue(10)).toBeCloseTo(160.9344)
    expect(fmtConsumption(10)).toBe('161 Wh/mi')
  })
  it('efficiency: distance per kWh with two decimals, km/kWh or mi/kWh', () => {
    use({ consumption: 'efficiency' })
    expect(consumptionUnit()).toBe('km/kWh')
    expect(consumptionValue(15)).toBeCloseTo(6.6667, 4) // 15 kWh/100 km = 6.67 km/kWh
    expect(consumptionValue(20)).toBe(5)
    expect(fmtConsumptionValue(15)).toBe('6,67')
    expect(fmtConsumption(15)).toBe('6,67 km/kWh')
    expect(fmtConsumption(20)).toBe('5,00 km/kWh')
    expect(fmtConsumptionNumber(6.666)).toBe('6,67')
    use({ consumption: 'efficiency', units: 'imperial', language: 'en' })
    expect(consumptionUnit()).toBe('mi/kWh')
    expect(consumptionValue(16.09344)).toBeCloseTo(100 / 16.09344 / 1.609344, 6) // fewer miles than km per kWh
    expect(consumptionValue(15)).toBeCloseTo(4.1425, 4)
    expect(fmtConsumption(15)).toBe('4.14 mi/kWh')
  })
  it('efficiency of a zero or negative consumption is unknown, never Infinity', () => {
    use({ consumption: 'efficiency' })
    for (const v of [0, -0, -3, Number.NaN]) {
      expect(consumptionValue(v)).toBeNull()
      expect(fmtConsumptionValue(v)).toBe('—')
      expect(fmtConsumption(v)).toBe('—')
    }
    expect(consumptionValue(0.001)).toBeCloseTo(100000)
    use({ consumption: 'efficiency', units: 'imperial' })
    expect(consumptionValue(0)).toBeNull()
    expect(fmtConsumption(0)).toBe('—')
  })
  it('the other modes keep zero as a value', () => {
    expect(consumptionValue(0)).toBe(0)
    use({ consumption: 'wh_per_unit' })
    expect(consumptionValue(0)).toBe(0)
  })
  it('one decimal for a per-100 number already in display units', () => {
    expect(fmtConsumptionNumber(16.09)).toBe('16,1')
  })
  it('names the unit of any mode and distance unit (settings labels), whatever the active locale', () => {
    use({ consumption: 'efficiency', units: 'imperial' })
    expect((['per_100', 'wh_per_unit', 'efficiency'] as const).map((m) => consumptionUnitFor(m, 'metric'))).toEqual(['kWh/100 km', 'Wh/km', 'km/kWh'])
    expect((['per_100', 'wh_per_unit', 'efficiency'] as const).map((m) => consumptionUnitFor(m, 'imperial'))).toEqual(['kWh/100 mi', 'Wh/mi', 'mi/kWh'])
  })
  it('cost per 100 and per100Value do not follow the consumption unit', () => {
    use({ consumption: 'efficiency' })
    expect(per100Value(2.1)).toBe(2.1)
    expect(fmtCostPer100(2.1)).toBe('2,10 €/100 km')
    use({ consumption: 'wh_per_unit', units: 'imperial' })
    expect(per100Value(10)).toBeCloseTo(16.09344)
    expect(fmtCostPer100(1)).toBe('1,61 €/100 mi')
  })
})

describe('format: currency symbol', () => {
  it('is the euro by default', () => {
    expect(currencySymbol()).toBe('€')
  })
})

describe('format: minutes since midnight', () => {
  it('as prose in Portuguese, dropping the minutes on the hour', () => {
    expect(fmtMinutes(6 * 60 + 50)).toBe('06h50')
    expect(fmtMinutes(18 * 60)).toBe('18h')
    expect(fmtMinutes(5)).toBe('00h05')
    expect(fmtMinutes(0)).toBe('00h')
    expect(fmtMinutes(1440)).toBe('24h')
  })
  it('as prose in English, always with the minutes', () => {
    use({ language: 'en' })
    expect(fmtMinutes(6 * 60 + 50)).toBe('06:50')
    expect(fmtMinutes(5)).toBe('00:05')
    expect(fmtMinutes(0)).toBe('00:00')
  })
  it('as the value of a time input, whatever the language', () => {
    expect(fmtClock(6 * 60 + 50)).toBe('06:50')
    expect(fmtClock(5)).toBe('00:05')
    expect(fmtClock(0)).toBe('00:00')
    expect(fmtClock(1440)).toBe('24:00')
    expect(fmtClock(13 * 60 + 7)).toBe('13:07')
  })
})

describe('format: age of the data', () => {
  it('is unknown when the age is unknown', () => {
    expect(ageText(null)).toBeNull()
  })
  it('is "just now" under a minute, then minutes, then whole hours', () => {
    expect(ageText(0)).toBe('agora mesmo')
    expect(ageText(0.9)).toBe('agora mesmo')
    expect(ageText(1)).toBe('há 1 min')
    expect(ageText(59)).toBe('há 59 min')
    expect(ageText(60)).toBe('há 1 h')
    expect(ageText(119)).toBe('há 1 h')
    expect(ageText(150)).toBe('há 2 h')
  })
  it('in English', () => {
    use({ language: 'en' })
    expect(ageText(0)).toBe('just now')
    expect(ageText(150)).toBe('2 h ago')
  })
})

describe('format: short date from an ISO day or an instant', () => {
  it('takes an ISO day as written, with no time zone involved', () => {
    expect(fmtShortDate('2026-11-02')).toBe('02/11')
  })
  it('takes an instant on the Azores calendar', () => {
    expect(fmtShortDate('2026-11-13T00:30:00Z')).toBe('12/11')
    expect(fmtShortDate(new Date('2026-11-13T00:30:00Z'))).toBe('12/11')
  })
})
