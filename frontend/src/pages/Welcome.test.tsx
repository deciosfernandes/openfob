import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocaleProvider } from '../i18n'
import { applyLocale, DEFAULT_LOCALE } from '../i18n/core'
import Welcome from './Welcome'

vi.mock('../components/SetupWizard', () => ({ SetupWizard: () => <div>assistente PSA</div> }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  applyLocale(DEFAULT_LOCALE)
})

const LOCALE = { language: 'pt', date_format: 'dmy', units: 'metric', currency: 'EUR', consumption: 'per_100' }
const HOME = { id: 1, name: 'Casa', kind: 'home', lat: 37.74, lon: -25.67, radius_m: 150, price_eur_kwh: null }
const CONNECTED = { psa_connected: true, otp_ready: true, psa_state: 'ok', vin: 'VIN1', vins: ['VIN1'] }
const DISCONNECTED = { psa_connected: false, otp_ready: false, psa_state: 'login_required', vin: null, vins: [] }
const PARKED = { car: { soc: 50 }, position_age_min: 4 }

interface World {
  loggedIn?: boolean
  setup?: object
  status?: object
  places?: object[]
  fromCarFails?: boolean
}

function setup(w: World = {}) {
  const places = [...(w.places ?? [])]
  const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status })
  const f = vi.fn(async (path: string, init?: RequestInit) => {
    const put = init?.method === 'PUT'
    if (path === '/api/auth/state') return json({ configured: true, logged_in: w.loggedIn ?? true, language: 'pt' })
    if (path === '/api/settings') return json({ locale: { ...LOCALE, ...(put ? JSON.parse(String(init?.body)).locale : {}) } })
    if (path === '/api/setup/state') return json(w.setup ?? DISCONNECTED)
    if (path === '/api/status') return json(w.status ?? { car: null, position_age_min: null })
    if (path === '/api/places') return json(places)
    if (path === '/api/places/from-car') {
      if (w.fromCarFails) return json({ detail: 'Posição do carro desatualizada' }, 409)
      places.push(HOME)
      return json(HOME)
    }
    return json({})
  })
  vi.stubGlobal('fetch', f)
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <LocaleProvider>
        <MemoryRouter initialEntries={['/bem-vindo']}>
          <Routes>
            <Route path="/bem-vindo" element={<Welcome />} />
            <Route path="/login" element={<div>login page</div>} />
            <Route path="/" element={<div>painel page</div>} />
          </Routes>
        </MemoryRouter>
      </LocaleProvider>
    </QueryClientProvider>,
  )
  return f
}

const call = (f: ReturnType<typeof setup>, path: string, method: string) =>
  f.mock.calls.find(([p, i]) => p === path && i?.method === method) as [string, RequestInit] | undefined
const body = (c: [string, RequestInit] | undefined) => JSON.parse(String(c?.[1].body))
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))
const step = (name: string) => screen.findByRole('heading', { level: 2, name })

async function toAccount() {
  await step('Região')
  click('Continuar')
  await step('Conta PSA')
}
async function toHome() {
  await toAccount()
  click('Saltar por agora')
  await step('Casa')
}

describe('Welcome', () => {
  it('redirects to the login when logged out', async () => {
    setup({ loggedIn: false })
    expect(await screen.findByText('login page')).toBeTruthy()
  })

  it('starts on the region step and saves it with a partial locale', async () => {
    const f = setup()
    await step('Região')
    fireEvent.click(screen.getByRole('radio', { name: /AAAA-MM-DD/ }))
    fireEvent.click(screen.getByRole('radio', { name: /Imperial/ }))
    fireEvent.click(screen.getByRole('radio', { name: /GBP/ }))
    fireEvent.click(screen.getByRole('radio', { name: 'Wh/mi' }))
    click('Continuar')
    const heading = await step('Conta PSA')
    expect(body(call(f, '/api/settings', 'PUT'))).toEqual({ locale: { date_format: 'ymd', units: 'imperial', currency: 'GBP', consumption: 'wh_per_unit' } })
    expect(document.activeElement).toBe(heading)
  })

  it('keeps Continue disabled on the PSA step until the account is connected, and lets it be skipped', async () => {
    setup()
    await toAccount()
    expect(screen.getByText('assistente PSA')).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Continuar' }) as HTMLButtonElement).disabled).toBe(true)
    click('Saltar por agora')
    expect(await step('Casa')).toBeTruthy()
  })

  it('enables Continue on the PSA step once the account is connected', async () => {
    setup({ setup: CONNECTED })
    await toAccount()
    await waitFor(() => expect((screen.getByRole('button', { name: 'Continuar' }) as HTMLButtonElement).disabled).toBe(false))
    click('Continuar')
    expect(await step('Casa')).toBeTruthy()
  })

  it('does not count an account that still needs the SMS and PIN as connected', async () => {
    setup({ setup: { ...CONNECTED, otp_ready: false } })
    await toAccount()
    await screen.findByText('assistente PSA')
    expect((screen.getByRole('button', { name: 'Continuar' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('creates Home from the position of the car', async () => {
    const f = setup({ setup: CONNECTED, status: PARKED })
    await toHome()
    click(/Criar Casa na posição do carro/)
    expect(await step('Tudo pronto')).toBeTruthy()
    expect(body(call(f, '/api/places/from-car', 'POST'))).toEqual({ name: 'Casa', kind: 'home' })
    const items = within(screen.getByRole('list', { name: 'Resumo' })).getAllByRole('listitem').map((li) => li.textContent)
    expect(items.some((s) => s?.includes('Casa') && s.includes('Configurado'))).toBe(true)
    expect(items.some((s) => s?.includes('Por configurar'))).toBe(false)
  })

  it('shows the server error when Home cannot be created and still lets the step be skipped', async () => {
    setup({ setup: CONNECTED, status: PARKED, fromCarFails: true })
    await toHome()
    click(/Criar Casa na posição do carro/)
    expect((await screen.findByRole('alert')).textContent).toContain('Posição do carro desatualizada')
    click('Saltar por agora')
    expect(await step('Tudo pronto')).toBeTruthy()
  })

  it('offers only to skip Home while the car has no position', async () => {
    setup({ setup: CONNECTED })
    await toHome()
    expect(await screen.findByText(/O carro ainda não comunicou a posição/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Criar Casa/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Saltar por agora' })).toBeTruthy()
  })

  it('offers only to skip Home when the PSA account was skipped', async () => {
    setup()
    await toHome()
    expect(await screen.findByText(/Sem a conta PSA ligada/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Criar Casa/ })).toBeNull()
  })

  it('shows an existing Home as done', async () => {
    setup({ setup: CONNECTED, status: PARKED, places: [{ ...HOME, name: 'Ribeira Grande' }] })
    await toHome()
    expect(await screen.findByText(/Ribeira Grande/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Criar Casa/ })).toBeNull()
    click('Continuar')
    expect(await step('Tudo pronto')).toBeTruthy()
  })

  it('lists what was skipped on the last step, with the links and the way to the dashboard', async () => {
    setup()
    await toHome()
    click('Saltar por agora')
    await step('Tudo pronto')
    const items = within(screen.getByRole('list', { name: 'Resumo' })).getAllByRole('listitem').map((li) => li.textContent ?? '')
    expect(items.find((s) => s.includes('Região'))).toContain('Configurado')
    expect(items.find((s) => s.includes('Conta PSA'))).toContain('Por configurar')
    expect(items.find((s) => s.includes('Casa'))).toContain('Por configurar')
    expect(screen.getByRole('link', { name: /Automação/ }).getAttribute('href')).toBe('/automacao')
    expect(screen.getByRole('link', { name: /Notificações/ }).getAttribute('href')).toBe('/definicoes?tab=notificacoes')
    fireEvent.click(screen.getByRole('link', { name: 'Ir para o painel' }))
    expect(await screen.findByText('painel page')).toBeTruthy()
  })

  it('goes back to the previous step', async () => {
    setup()
    await toAccount()
    click('Voltar')
    expect(await step('Região')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Voltar' })).toBeNull()
  })
})
