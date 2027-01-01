import MyLocation from '@mui/icons-material/MyLocation'
import Alert from '@mui/material/Alert'
import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Card from '@mui/material/Card'
import CardContent from '@mui/material/CardContent'
import Chip from '@mui/material/Chip'
import Divider from '@mui/material/Divider'
import Link from '@mui/material/Link'
import Stack from '@mui/material/Stack'
import Step from '@mui/material/Step'
import StepLabel from '@mui/material/StepLabel'
import Stepper from '@mui/material/Stepper'
import { useTheme } from '@mui/material/styles'
import Typography from '@mui/material/Typography'
import useMediaQuery from '@mui/material/useMediaQuery'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Navigate, Link as RouterLink } from 'react-router'
import { apiGet, apiSend, type AuthState, type Place, type PsaState } from '../api'
import { RegionFields, type Region } from '../components/LocaleFields'
import { SetupWizard } from '../components/SetupWizard'
import { Brand, Hint } from '../components/ui'
import { ageText } from '../format'
import { useLocale, type Locale, type MessageKey, type TFunction } from '../i18n'
import { useStatus } from '../useStatus'

interface SetupState {
  psa_connected: boolean
  otp_ready: boolean
  psa_state?: PsaState
}

const STEPS: MessageKey[] = ['welcome.step.password', 'welcome.step.region', 'welcome.step.account', 'welcome.step.home', 'welcome.step.done']
const REGION = 1
const ACCOUNT = 2
const HOME = 3
const DONE = 4
const errorText = (e: unknown, t: TFunction) => (e instanceof Error ? e.message : t('common.unexpectedError'))

/** Buttons of a step: stacked on phones, one row from sm up, under a rule that sets them apart from the step's own form. */
function Actions({ children }: { children: ReactNode }) {
  return (
    <>
      <Divider sx={{ mt: 3 }} />
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mt: 2 }}>
        {children}
      </Stack>
    </>
  )
}

function Wizard() {
  const { t, locale } = useLocale()
  const qc = useQueryClient()
  const narrow = useMediaQuery(useTheme().breakpoints.down('sm'))
  // ponytail: nothing records that the first run was finished (no server flag, no browser storage), and the step is
  // plain component state. Ceiling: whoever closes the tab mid-way restarts at Region, and only gets back here through
  // the "account not set up" banner of the Shell; once the account is connected nothing points here again.
  const [step, setStep] = useState(REGION)
  const [draft, setDraft] = useState<Partial<Region>>({})
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [step])

  const setup = useQuery({ queryKey: ['setup-state'], queryFn: () => apiGet<SetupState>('/api/setup/state') })
  const places = useQuery({ queryKey: ['places'], queryFn: () => apiGet<Place[]>('/api/places') })
  const status = useStatus()
  // same rule as SetupWizard's "done": logged in, SMS/PIN activated and no new validation asked for
  const connected = !!setup.data && setup.data.psa_connected && setup.data.otp_ready && setup.data.psa_state !== 'otp_required'
  const home = places.data?.find((p) => p.kind === 'home')
  const positionAge = status.data?.position_age_min ?? null

  const region: Region = {
    date_format: draft.date_format ?? locale.date_format,
    units: draft.units ?? locale.units,
    currency: draft.currency ?? locale.currency,
    consumption: draft.consumption ?? locale.consumption,
  }
  const saveRegion = useMutation({
    mutationFn: (r: Region) => apiSend<{ locale?: Locale }>('PUT', '/api/settings', { locale: r }),
    onSuccess: (d, r) => {
      qc.setQueryData(['settings'], { ...d, locale: d.locale ?? { ...locale, ...r } })
      setStep(ACCOUNT)
    },
  })
  const createHome = useMutation({
    mutationFn: () => apiSend<Place>('POST', '/api/places/from-car', { name: t('place.home'), kind: 'home' }),
    onSuccess: (place) => {
      qc.setQueryData<Place[]>(['places'], (list) => [...(list ?? []), place])
      void qc.invalidateQueries({ queryKey: ['places'] })
      void qc.invalidateQueries({ queryKey: ['status'] })
      setStep(DONE)
    },
  })

  const back = step > REGION && <Button onClick={() => setStep(step - 1)}>{t('welcome.back')}</Button>
  const skip = <Button onClick={() => setStep(step + 1)}>{t('welcome.skip')}</Button>
  const isSet = [true, true, connected, !!home]

  return (
    <>
      <Stepper aria-label={t('welcome.steps')} activeStep={step} orientation={narrow ? 'vertical' : 'horizontal'} alternativeLabel={!narrow} sx={{ my: 3 }}>
        {STEPS.map((key, i) => (
          <Step key={key} completed={i < step && (isSet[i] ?? true)}>
            <StepLabel>{t(key)}</StepLabel>
          </Step>
        ))}
      </Stepper>

      <Typography variant="caption" sx={{ color: 'text.secondary' }}>
        {t('welcome.stepOf', { n: step + 1, total: STEPS.length })}
      </Typography>
      <Typography ref={heading} variant="h2" component="h2" tabIndex={-1} sx={{ mb: 1.5, outline: 'none' }}>
        {t(STEPS[step])}
      </Typography>

      {step === REGION && (
        <Box
          component="form"
          noValidate
          onSubmit={(e: FormEvent) => {
            e.preventDefault()
            if (!saveRegion.isPending) saveRegion.mutate(region)
          }}
        >
          <Hint sx={{ mb: 2 }}>{t('welcome.region.hint')}</Hint>
          <Box sx={{ display: 'grid', gap: 2.5, gridTemplateColumns: { xs: 'minmax(0, 1fr)', sm: 'repeat(3, minmax(0, 1fr))' } }}>
            <RegionFields value={region} onChange={(patch) => setDraft((d) => ({ ...d, ...patch }))} />
          </Box>
          {saveRegion.isError && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {errorText(saveRegion.error, t)}
            </Alert>
          )}
          <Actions>
            <Button variant="contained" type="submit" loading={saveRegion.isPending}>
              {t('welcome.continue')}
            </Button>
          </Actions>
        </Box>
      )}

      {step === ACCOUNT && (
        <>
          <Hint sx={{ mb: 2.5 }}>{t('welcome.account.hint')}</Hint>
          <SetupWizard />
          <Actions>
            <Button variant="contained" disabled={!connected} onClick={() => setStep(HOME)}>
              {t('welcome.continue')}
            </Button>
            {skip}
            {back}
          </Actions>
        </>
      )}

      {step === HOME && (
        <>
          <Hint sx={{ mb: 2 }}>{t('welcome.home.hint')}</Hint>
          {home ? (
            <Alert severity="success">{t('welcome.home.exists', { name: home.name })}</Alert>
          ) : !connected ? (
            <Alert severity="info">{t('welcome.home.noAccount')}</Alert>
          ) : positionAge === null ? (
            <Alert severity="info">{t('welcome.home.noPosition')}</Alert>
          ) : null}
          {createHome.isError && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {errorText(createHome.error, t)}
            </Alert>
          )}
          <Actions>
            {home ? (
              <Button variant="contained" onClick={() => setStep(DONE)}>
                {t('welcome.continue')}
              </Button>
            ) : (
              <>
                {connected && positionAge !== null && (
                  <Button variant="contained" startIcon={<MyLocation />} loading={createHome.isPending} onClick={() => createHome.mutate()} sx={{ whiteSpace: 'normal' }}>
                    {t('welcome.home.create')} ({ageText(positionAge)})
                  </Button>
                )}
                {skip}
              </>
            )}
            {back}
          </Actions>
        </>
      )}

      {step === DONE && (
        <>
          <Box component="ul" aria-label={t('welcome.done.summary')} sx={{ listStyle: 'none', m: 0, p: 0, border: 1, borderColor: 'divider', borderRadius: 2 }}>
            {isSet.map((ok, i) => (
              <Box component="li" key={STEPS[i]} sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, px: 1.5, py: 1, borderTop: i ? 1 : 0, borderColor: 'divider' }}>
                <Typography sx={{ fontWeight: 600, minWidth: 0 }}>{t(STEPS[i])}</Typography>
                <Chip size="small" variant="outlined" color={ok ? 'success' : 'default'} label={t(ok ? 'welcome.done.set' : 'welcome.done.skipped')} />
              </Box>
            ))}
          </Box>
          {isSet.includes(false) && <Hint sx={{ mt: 1 }}>{t('welcome.done.hint')}</Hint>}
          <Typography variant="h3" sx={{ mt: 3, mb: 1 }}>
            {t('welcome.done.next')}
          </Typography>
          <Typography component="ul" variant="body2" sx={{ pl: 2.5, m: 0, '& li': { mb: 0.75 } }}>
            <li>
              <Link component={RouterLink} to="/automacao" sx={{ fontWeight: 600 }}>
                {t('welcome.done.automation')}
              </Link>
              {': '}
              {t('welcome.done.automationHint')}
            </li>
            <li>
              <Link component={RouterLink} to="/definicoes?tab=notificacoes" sx={{ fontWeight: 600 }}>
                {t('welcome.done.notifications')}
              </Link>
              {': '}
              {t('welcome.done.notificationsHint')}
            </li>
          </Typography>
          <Actions>
            <Button variant="contained" component={RouterLink} to="/">
              {t('welcome.done.dashboard')}
            </Button>
            {back}
          </Actions>
        </>
      )}
    </>
  )
}

/** First-run wizard, outside the Shell: region, PSA account, Home, summary. Password and language were set on Login. */
export default function Welcome() {
  const auth = useQuery({ queryKey: ['auth'], queryFn: () => apiGet<AuthState>('/api/auth/state') })
  const { t } = useLocale()
  if (auth.isPending) return null
  if (auth.isError || !auth.data.logged_in) return <Navigate to="/login" replace />
  return (
    <Box sx={{ minHeight: '100dvh', display: 'flex', alignItems: { xs: 'flex-start', sm: 'center' }, justifyContent: 'center', px: 2, py: 4, bgcolor: 'background.default' }}>
      <Card component="main" sx={{ width: '100%', maxWidth: 720 }}>
        <CardContent sx={{ p: { xs: 3, sm: 4 }, '&:last-child': { pb: { xs: 3, sm: 4 } } }}>
          <Box sx={{ mb: 2.5 }}>
            <Brand />
          </Box>
          <Typography variant="h1" component="h1">
            {t('welcome.title')}
          </Typography>
          <Typography variant="body2" sx={{ color: 'text.secondary', mt: 0.5 }}>
            {t('welcome.intro')}
          </Typography>
          <Wizard />
        </CardContent>
      </Card>
    </Box>
  )
}
