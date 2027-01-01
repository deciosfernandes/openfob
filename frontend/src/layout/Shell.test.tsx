import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocaleProvider } from '../i18n/LocaleProvider'
import { Shell } from './Shell'

let status: object = {}
vi.mock('../useStatus', () => ({ useStatus: () => ({ data: status }) }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function setup(over: object, path = '/controlo') {
  status = { car: null, car_name: null, psa_connected: false, override: null, updated_at: null, ...over }
  const body = (p: string): unknown => {
    if (p === '/api/auth/state') return { configured: true, logged_in: true, language: 'pt' }
    if (p.startsWith('/api/activity') || p === '/api/cars') return []
    return {}
  }
  vi.stubGlobal('fetch', vi.fn(async (p: string) => new Response(JSON.stringify(body(p)), { status: 200 })))
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <LocaleProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<Shell />}>
              <Route path="controlo" element={<div>page</div>} />
              <Route path="definicoes" element={<div>page</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </LocaleProvider>
    </QueryClientProvider>,
  )
}

const OTP = 'A PSA pede nova validação: refaça o SMS e o PIN em Definições.'
const NO_ACCOUNT = 'A conta PSA ainda não está configurada.'
const EXPIRED = 'Sessão PSA expirada: inicie sessão novamente em Definições.'

describe('Shell PSA banner', () => {
  it('shows the SMS/PIN banner for otp_required', async () => {
    setup({ psa_state: 'otp_required', car: { soc: 50 } })
    expect(await screen.findByText(new RegExp(OTP))).toBeTruthy()
    expect(screen.queryByText(new RegExp(NO_ACCOUNT))).toBeNull()
  })

  it('hides the SMS/PIN banner on Definições', async () => {
    setup({ psa_state: 'otp_required' }, '/definicoes')
    await screen.findByText('page')
    expect(screen.queryByText(new RegExp(OTP))).toBeNull()
  })

  it('shows the account banner for login_required without a car', async () => {
    setup({ psa_state: 'login_required' })
    expect(await screen.findByText(new RegExp(NO_ACCOUNT))).toBeTruthy()
  })

  it('shows the session-expired banner for login_required with stale car data', async () => {
    setup({ psa_state: 'login_required', car: { soc: 50 } })
    expect(await screen.findByText(new RegExp(EXPIRED))).toBeTruthy()
    expect(screen.queryByText(new RegExp(NO_ACCOUNT))).toBeNull()
  })

  it('hides the session-expired banner on Definições', async () => {
    setup({ psa_state: 'login_required', car: { soc: 50 } }, '/definicoes')
    await screen.findByText('page')
    expect(screen.queryByText(new RegExp(EXPIRED))).toBeNull()
  })

  it('shows no banner with car data when psa_state is missing (as before)', async () => {
    setup({ car: { soc: 50 } })
    await screen.findByText('page')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('behaves as before when psa_state is missing', async () => {
    setup({})
    expect(await screen.findByText(new RegExp(NO_ACCOUNT))).toBeTruthy()
    cleanup()
    setup({ psa_connected: true })
    await screen.findByText('page')
    expect(screen.queryByText(new RegExp(NO_ACCOUNT))).toBeNull()
  })

  it('shows no banner for ok or degraded', async () => {
    setup({ psa_state: 'degraded', psa_connected: true })
    await screen.findByText('page')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  const href = async (name: string) => (await screen.findByRole('link', { name })).getAttribute('href')

  it('sends an account that was never set up to the first-run wizard', async () => {
    setup({ psa_state: 'login_required' })
    expect(await href('Abrir a configuração guiada')).toBe('/bem-vindo')
    expect(screen.queryByRole('link', { name: 'Configurar em Definições' })).toBeNull()
  })

  it('keeps sending a new SMS/PIN validation to Definições', async () => {
    setup({ psa_state: 'otp_required', car: { soc: 50 } })
    expect(await href('Configurar em Definições')).toBe('/definicoes')
  })

  it('keeps sending an expired session to Definições', async () => {
    setup({ psa_state: 'login_required', car: { soc: 50 } })
    expect(await href('Configurar em Definições')).toBe('/definicoes')
  })
})
