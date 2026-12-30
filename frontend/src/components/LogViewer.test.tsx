import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { LogViewer } from './LogViewer'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('shows the log, asks again with the chosen range and level, and links the download of that range', async () => {
  const fetchMock = vi.fn(async (_path: string) => {
    const entries = [{ at: '2026-12-30 10:30:00', level: 'ERROR', text: '2026-12-30 10:30:00,000 ERROR: psacc.x - boom' }]
    return new Response(JSON.stringify({ entries, truncated: true }), { status: 200 })
  })
  vi.stubGlobal('fetch', fetchMock)
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <LogViewer />
    </QueryClientProvider>,
  )
  expect(await screen.findByText(/psacc\.x - boom/)).toBeTruthy()
  expect(fetchMock.mock.calls[0][0]).toBe('/api/logs')
  expect(screen.getByText(/só as 1 mais recentes/i)).toBeTruthy()

  fireEvent.change(screen.getByLabelText('De'), { target: { value: '2026-12-30T10:00' } })
  fireEvent.change(screen.getByLabelText('Até'), { target: { value: '2026-12-30T11:00' } })
  fireEvent.click(screen.getByRole('button', { name: 'Avisos e erros' }))
  const query = 'start=2026-12-30T10%3A00&end=2026-12-30T11%3A00'
  await waitFor(() => expect(fetchMock.mock.calls.at(-1)?.[0]).toBe(`/api/logs?${query}&level=warning`))
  expect(screen.getByRole('link', { name: 'Descarregar' }).getAttribute('href')).toBe(`/api/logs/download?${query}`)
})
