import Alert from '@mui/material/Alert'
import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Stack from '@mui/material/Stack'
import TextField from '@mui/material/TextField'
import Typography from '@mui/material/Typography'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { apiGet } from '../api'
import { useT } from '../i18n'
import { Hint, Section, Segmented } from './ui'

interface LogEntry {
  at: string | null
  level: string | null
  text: string
}

const COLOR: Record<string, string> = { ERROR: 'error.main', CRITICAL: 'error.main', WARNING: 'warning.main' }

/** The server's application log, for debugging: the newest entries, or those of a time range (log time). */
export function LogViewer() {
  const t = useT()
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [level, setLevel] = useState<'all' | 'warning'>('all')

  const range = new URLSearchParams()
  if (start) range.set('start', start)
  if (end) range.set('end', end)
  const query = new URLSearchParams(range)
  if (level === 'warning') query.set('level', 'warning')
  const url = (path: string, q: URLSearchParams) => (q.size ? `${path}?${q}` : path)

  const logs = useQuery({
    queryKey: ['logs', start, end, level],
    queryFn: () => apiGet<{ entries: LogEntry[]; truncated: boolean }>(url('/api/logs', query)),
  })
  const entries = logs.data?.entries ?? []

  return (
    <Section title={t('settings.tab.logs')}>
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={1.5} useFlexGap sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap' }}>
        <TextField label={t('logs.from')} type="datetime-local" size="small" value={start} onChange={(e) => setStart(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField label={t('logs.to')} type="datetime-local" size="small" value={end} onChange={(e) => setEnd(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
        <Segmented
          label={t('logs.level')}
          value={level}
          onChange={setLevel}
          options={[
            { value: 'all', label: t('logs.all') },
            { value: 'warning', label: t('logs.warnings') },
          ]}
        />
        <Box sx={{ flexGrow: 1 }} />
        <Button variant="outlined" loading={logs.isFetching} onClick={() => logs.refetch()}>
          {t('logs.refresh')}
        </Button>
        <Button variant="contained" component="a" href={url('/api/logs/download', range)} download>
          {t('logs.download')}
        </Button>
      </Stack>
      <Hint>{t('logs.hint')}</Hint>
      {logs.isError && <Alert severity="error" sx={{ mt: 1.5 }}>{t('logs.error')}</Alert>}
      {logs.data?.truncated && <Alert severity="info" sx={{ mt: 1.5 }}>{t('logs.truncated', { n: entries.length })}</Alert>}
      {logs.data && entries.length === 0 && <Typography variant="body2" sx={{ mt: 2, color: 'text.secondary' }}>{t('logs.empty')}</Typography>}
      {entries.length > 0 && (
        <Box
          tabIndex={0}
          aria-label={t('settings.tab.logs')}
          sx={{ mt: 1.5, p: 1.5, maxHeight: '65vh', overflow: 'auto', borderRadius: 1, border: 1, borderColor: 'divider', bgcolor: 'action.hover', fontFamily: 'monospace', fontSize: 12, lineHeight: 1.5 }}
        >
          {entries.map((e, i) => (
            <Box key={i} sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', color: COLOR[e.level ?? ''] }}>
              {e.text}
            </Box>
          ))}
        </Box>
      )}
    </Section>
  )
}
