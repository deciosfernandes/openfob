import Box from '@mui/material/Box'
import FormControl from '@mui/material/FormControl'
import FormControlLabel from '@mui/material/FormControlLabel'
import FormLabel from '@mui/material/FormLabel'
import Radio from '@mui/material/Radio'
import RadioGroup from '@mui/material/RadioGroup'
import { consumptionUnitFor } from '../format'
import { useT, type ConsumptionUnit, type Currency, type DateFormat, type Locale, type Units } from '../i18n'
import { azoresDay } from '../lib/period'
import { Hint } from './ui'

export type Region = Pick<Locale, 'date_format' | 'units' | 'currency' | 'consumption'>

const DATE_FORMATS: DateFormat[] = ['dmy', 'ymd', 'mdy']
const CONSUMPTION_UNITS: ConsumptionUnit[] = ['per_100', 'wh_per_unit', 'efficiency']
const CURRENCIES: { value: Currency; symbol: string }[] = [
  { value: 'EUR', symbol: '€' },
  { value: 'GBP', symbol: '£' },
  { value: 'USD', symbol: '$' },
]

/** Today (Azores) written in the given order, as the example next to each date format. */
function dateExample(order: DateFormat): string {
  const [y, m, d] = azoresDay(new Date()).split('-')
  return order === 'ymd' ? `${y}-${m}-${d}` : order === 'mdy' ? `${m}/${d}/${y}` : `${d}/${m}/${y}`
}

export function Choice<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (v: T) => void; options: { value: T; label: string }[] }) {
  return (
    <FormControl component="fieldset" sx={{ minWidth: 0 }}>
      <FormLabel component="legend" sx={{ typography: 'subtitle2', mb: 0.5 }}>
        {label}
      </FormLabel>
      <RadioGroup value={value} onChange={(e) => onChange(e.target.value as T)}>
        {options.map((o) => (
          <FormControlLabel key={o.value} value={o.value} control={<Radio size="small" />} label={o.label} />
        ))}
      </RadioGroup>
    </FormControl>
  )
}

/** Date order, units, consumption unit and currency symbol: four grid cells, shared by Definições and the first-run wizard. */
export function RegionFields({ value, onChange }: { value: Region; onChange: (patch: Partial<Region>) => void }) {
  const t = useT()
  return (
    <>
      <Choice<DateFormat>
        label={t('locale.dateFormat')}
        value={value.date_format}
        onChange={(v) => onChange({ date_format: v })}
        options={DATE_FORMATS.map((f) => ({ value: f, label: `${t(`locale.pattern.${f}`)} — ${dateExample(f)}` }))}
      />
      <Choice<Units>
        label={t('locale.units')}
        value={value.units}
        onChange={(v) => onChange({ units: v })}
        options={[
          { value: 'metric', label: t('locale.units.metric') },
          { value: 'imperial', label: t('locale.units.imperial') },
        ]}
      />
      <Box sx={{ minWidth: 0 }}>
        <Choice<ConsumptionUnit>
          label={t('locale.consumption')}
          value={value.consumption}
          onChange={(v) => onChange({ consumption: v })}
          options={CONSUMPTION_UNITS.map((c) => ({ value: c, label: consumptionUnitFor(c, value.units) }))}
        />
        <Hint sx={{ mt: 0.5 }}>{t(value.consumption === 'efficiency' ? 'locale.consumption.higherBetter' : 'locale.consumption.lowerBetter')}</Hint>
      </Box>
      <Box sx={{ minWidth: 0 }}>
        <Choice<Currency>
          label={t('locale.currency')}
          value={value.currency}
          onChange={(v) => onChange({ currency: v })}
          options={CURRENCIES.map((c) => ({ value: c.value, label: `${c.symbol} ${c.value}` }))}
        />
        <Hint sx={{ mt: 0.5 }}>{t('locale.currency.hint')}</Hint>
      </Box>
    </>
  )
}
