import Visibility from '@mui/icons-material/Visibility'
import VisibilityOff from '@mui/icons-material/VisibilityOff'
import Alert from '@mui/material/Alert'
import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Card from '@mui/material/Card'
import CardContent from '@mui/material/CardContent'
import IconButton from '@mui/material/IconButton'
import InputAdornment from '@mui/material/InputAdornment'
import TextField from '@mui/material/TextField'
import ToggleButton from '@mui/material/ToggleButton'
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup'
import Typography from '@mui/material/Typography'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router'
import { apiGet, apiSend, type AuthState } from '../api'
import { useLocale, type Language } from '../i18n'
import { Brand } from '../components/ui'

export default function Login() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const auth = useQuery({ queryKey: ['auth'], queryFn: () => apiGet<AuthState>('/api/auth/state') })
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [firstRun, setFirstRun] = useState(false) // this visit set the password: the guided setup comes next
  const { t, locale, setPreviewLanguage } = useLocale()

  if (auth.isPending) return null
  if (auth.data?.logged_in) return <Navigate to={firstRun ? '/bem-vindo' : '/'} replace />
  const first = auth.data ? !auth.data.configured : false
  const tooShort = first && password !== '' && password.length < 8

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!password || tooShort) return
    setBusy(true)
    setError(null)
    try {
      await apiSend('POST', first ? '/api/auth/setup' : '/api/auth/login', first ? { password, language: locale.language } : { password })
      if (first) await apiSend('POST', '/api/auth/login', { password })
      setFirstRun(first)
      await queryClient.invalidateQueries({ queryKey: ['auth'] })
      void queryClient.invalidateQueries({ queryKey: ['status'] })
      navigate(first ? '/bem-vindo' : '/', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : t('login.failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Box sx={{ minHeight: '100dvh', display: 'flex', alignItems: 'center', justifyContent: 'center', px: 2, py: 4, bgcolor: 'background.default' }}>
      <Card sx={{ width: '100%', maxWidth: 400 }}>
        <CardContent sx={{ p: { xs: 3, sm: 4 }, '&:last-child': { pb: { xs: 3, sm: 4 } } }}>
          <Box component="form" noValidate onSubmit={submit} aria-labelledby="login-title">
            <Box sx={{ mb: 2.5 }}>
              <Brand />
            </Box>
            <Typography id="login-title" variant="h1" component="h1">
              {first ? t('login.setTitle') : t('login.title')}
            </Typography>
            <Typography variant="body2" sx={{ color: 'text.secondary', mt: 0.5, mb: 3 }}>
              {first ? t('login.setHint') : t('login.hint')}
            </Typography>
            {first && (
              <ToggleButtonGroup
                exclusive
                fullWidth
                size="small"
                value={locale.language}
                aria-label={t('login.language')}
                onChange={(_, v: Language | null) => v && setPreviewLanguage(v)}
                sx={{ mb: 2.5 }}
              >
                <ToggleButton value="pt" lang="pt-PT">
                  Português
                </ToggleButton>
                <ToggleButton value="en" lang="en-GB">
                  English
                </ToggleButton>
              </ToggleButtonGroup>
            )}
            <TextField
              id="password"
              label={t('login.password')}
              type={show ? 'text' : 'password'}
              fullWidth
              size="medium"
              autoComplete={first ? 'new-password' : 'current-password'}
              autoFocus
              value={password}
              onChange={(e) => {
                setPassword(e.target.value)
                setError(null)
              }}
              error={error != null || tooShort}
              helperText={tooShort ? t('login.tooShort', { n: password.length }) : undefined}
              slotProps={{
                htmlInput: {
                  maxLength: 1024,
                  'aria-describedby': error ? 'login-error' : undefined,
                },
                input: {
                  endAdornment: (
                    <InputAdornment position="end">
                      <IconButton
                        edge="end"
                        aria-label={show ? t('login.hide') : t('login.show')}
                        aria-pressed={show}
                        onClick={() => setShow((s) => !s)}
                        onMouseDown={(e) => e.preventDefault()}
                      >
                        {show ? <VisibilityOff /> : <Visibility />}
                      </IconButton>
                    </InputAdornment>
                  ),
                },
              }}
            />
            {error && (
              <Alert id="login-error" severity="error" sx={{ mt: 2 }}>
                {error}
              </Alert>
            )}
            <Button type="submit" variant="contained" size="large" fullWidth loading={busy} disabled={!password || tooShort} sx={{ mt: 3 }}>
              {first ? t('login.setSubmit') : t('login.title')}
            </Button>
            {!first && (
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 2, textAlign: 'center' }}>
                {t('login.forgot')}
              </Typography>
            )}
          </Box>
        </CardContent>
      </Card>
    </Box>
  )
}
