export type Language = 'pt' | 'en'
export type DateFormat = 'dmy' | 'ymd' | 'mdy'
export type Units = 'metric' | 'imperial'
export type Currency = 'EUR' | 'GBP' | 'USD'
/** How consumption is shown: kWh/100 km, Wh/km or km/kWh (mi when the units are imperial). Display only. */
export type ConsumptionUnit = 'per_100' | 'wh_per_unit' | 'efficiency'

/** Mirrors `locale` of GET/PUT /api/settings. */
export interface Locale {
  language: Language
  date_format: DateFormat
  units: Units
  currency: Currency
  consumption: ConsumptionUnit
}

/** Plural forms picked with Intl.PluralRules (`zero` wins for a count of 0 when present). */
export interface Plural {
  zero?: string
  one: string
  other: string
}
export type Msg = string | Plural

/** Another language's dictionary for an area: exactly the keys of the pt one. */
export type Dict<T> = { [K in keyof T]: Msg }

export type Params = Record<string, string | number>
