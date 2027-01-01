import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocaleProvider } from '../i18n'
import { applyLocale, DEFAULT_LOCALE } from '../i18n/core'
import Login from './Login'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function setup() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path: string) =>
      path === '/api/auth/state'
        ? new Response(JSON.stringify({ configured: true, logged_in: false }), { status: 200 })
        : new Response(JSON.stringify({ detail: 'Palavra-passe incorreta' }), { status: 401 }),
    ),
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <Login />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Login', () => {
  it('toggles password visibility', async () => {
    setup()
    const input = (await screen.findByLabelText('Palavra-passe')) as HTMLInputElement
    expect(input.type).toBe('password')
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar palavra-passe' }))
    expect(input.type).toBe('text')
  })

  it('shows the error from the server', async () => {
    setup()
    fireEvent.change(await screen.findByLabelText('Palavra-passe'), { target: { value: 'errada123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Palavra-passe incorreta')
  })

  it('points to the password reset when a password is already set', async () => {
    setup()
    expect(await screen.findByText(/Esqueceu-se da palavra-passe\?/)).toBeTruthy()
  })
})

describe('Login first run', () => {
  afterEach(() => applyLocale(DEFAULT_LOCALE))

  function setupFirstRun() {
    vi.stubGlobal('navigator', { language: 'pt-PT' })
    const fetchMock = vi.fn(async (path: string) =>
      path === '/api/auth/state'
        ? new Response(JSON.stringify({ configured: false, logged_in: false, language: 'pt' }), { status: 200 })
        : new Response(JSON.stringify({ ok: true }), { status: 200 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(
      <QueryClientProvider client={new QueryClient()}>
        <LocaleProvider>
          <MemoryRouter>
            <Login />
          </MemoryRouter>
        </LocaleProvider>
      </QueryClientProvider>,
    )
    return fetchMock
  }

  it('switches the screen to English and sends the language with the setup', async () => {
    const fetchMock = setupFirstRun()
    expect(await screen.findByRole('heading', { name: 'Defina uma palavra-passe' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'English' }))
    expect(await screen.findByRole('heading', { name: 'Set a password' })).toBeTruthy()
    expect(document.documentElement.lang).toBe('en-GB')
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'segredo123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Set password' }))
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([p]) => p === '/api/auth/setup') as unknown as [string, RequestInit] | undefined
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({ password: 'segredo123', language: 'en' })
    })
  })

  it('does not mention a forgotten password on the first run', async () => {
    setupFirstRun()
    await screen.findByRole('heading', { name: 'Defina uma palavra-passe' })
    expect(screen.queryByText(/Esqueceu-se da palavra-passe\?/)).toBeNull()
  })

  it('sends pt by default', async () => {
    const fetchMock = setupFirstRun()
    fireEvent.change(await screen.findByLabelText('Palavra-passe'), { target: { value: 'segredo123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Definir palavra-passe' }))
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([p]) => p === '/api/auth/setup') as unknown as [string, RequestInit] | undefined
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({ password: 'segredo123', language: 'pt' })
    })
  })
})

describe('Login destination', () => {
  afterEach(() => applyLocale(DEFAULT_LOCALE))

  // The server answers like the real one: once the password is accepted the session is open.
  function setupApp(configured: boolean) {
    vi.stubGlobal('navigator', { language: 'pt-PT' })
    let loggedIn = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/auth/login') loggedIn = true
        const body = path === '/api/auth/state' ? { configured: configured || loggedIn, logged_in: loggedIn, language: 'pt' } : { ok: true }
        return new Response(JSON.stringify(body), { status: 200 })
      }),
    )
    render(
      <QueryClientProvider client={new QueryClient()}>
        <LocaleProvider>
          <MemoryRouter initialEntries={['/login']}>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route path="/bem-vindo" element={<div>welcome page</div>} />
              <Route path="/" element={<div>painel page</div>} />
            </Routes>
          </MemoryRouter>
        </LocaleProvider>
      </QueryClientProvider>,
    )
  }

  it('opens the first-run wizard after the password is set', async () => {
    setupApp(false)
    fireEvent.change(await screen.findByLabelText('Palavra-passe'), { target: { value: 'segredo123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Definir palavra-passe' }))
    expect(await screen.findByText('welcome page')).toBeTruthy()
  })

  it('opens the dashboard after a normal login', async () => {
    setupApp(true)
    fireEvent.change(await screen.findByLabelText('Palavra-passe'), { target: { value: 'segredo123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByText('painel page')).toBeTruthy()
  })
})
