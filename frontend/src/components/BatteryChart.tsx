import Box from '@mui/material/Box'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { BatterySample } from '../api'
import { fmtHour, fmtPct } from '../format'
import { useT } from '../i18n'
import { Hint } from './ui'

const TICK = { fill: 'var(--muted)', fontSize: 11 }

const STEPS_H = [1, 2, 3, 4, 6, 12, 24]

/** Whole local hours between two instants, at most `limit` of them: recharts would otherwise label every sample. */
export function hourTicks(min: number, max: number, limit = 6): number[] {
  for (const step of [...STEPS_H, Infinity]) {
    const d = new Date(min)
    d.setMinutes(0, 0, 0)
    while (d.getTime() < min || (Number.isFinite(step) && d.getHours() % step !== 0)) d.setHours(d.getHours() + 1)
    const ticks: number[] = []
    // past the longest step: midnights, thinned to the limit
    const jump = Number.isFinite(step) ? step : 24 * Math.ceil((max - min) / 86_400_000 / limit)
    if (!Number.isFinite(step)) while (d.getHours() !== 0) d.setHours(d.getHours() + 1)
    for (; d.getTime() <= max; d.setHours(d.getHours() + jump)) ticks.push(d.getTime())
    if (ticks.length <= limit) return ticks
  }
  return []
}

export function BatteryChart({ samples }: { samples: BatterySample[] }) {
  const t = useT()
  if (samples.length < 2) return <Hint sx={{ mt: 1.5 }}>{t('chart.noBatteryData')}</Hint>
  const data = samples.map((s) => ({ t: new Date(s.at).getTime(), soc: s.soc }))
  return (
    <Box className="widget-fill" sx={{ mt: 1, height: { xs: 170, md: 210 } }} role="img" aria-label={t('chart.battery24h')}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: -18 }}>
          <defs>
            <linearGradient id="soc-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--primary)" stopOpacity={0.3} />
              <stop offset="100%" stopColor="var(--primary)" stopOpacity={0.03} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis
            dataKey="t"
            type="number"
            scale="time"
            domain={['dataMin', 'dataMax']}
            ticks={hourTicks(data[0].t, data[data.length - 1].t)}
            tickFormatter={(ms: number) => fmtHour(new Date(ms))}
            tick={TICK}
            stroke="var(--border)"
            minTickGap={40}
          />
          <YAxis domain={[0, 100]} ticks={[0, 50, 100]} tickFormatter={(v: number) => `${v}%`} tick={TICK} stroke="var(--border)" />
          <Tooltip
            labelFormatter={(ms) => fmtHour(new Date(Number(ms)))}
            formatter={(v) => [fmtPct(Number(v)), t('chart.battery')]}
            contentStyle={{ background: 'var(--card)', border: '1px solid var(--border)', borderRadius: 8, color: 'var(--text)' }}
          />
          <Area type="monotone" dataKey="soc" stroke="var(--primary)" strokeWidth={2.5} fill="url(#soc-fill)" isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </Box>
  )
}
