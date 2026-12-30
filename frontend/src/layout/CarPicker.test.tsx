import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Sidebar } from './Sidebar'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const cars = [
  { vin: 'VIN1', name: 'Peugeot e-208', soc: 62, plugged: true, charging: false, default: true },
  { vin: 'VIN2', name: 'Peugeot e-2008', soc: 40, plugged: false, charging: false, default: false },
]
const status = (vin: string, name: string) => ({
  car: { vin, at: new Date().toISOString(), soc: 62, range_km: 100, plugged: true, charging: false },
  car_name: name, mqtt_connected: true, updated_at: new Date().toISOString(),
})

function setup() {
  let vin = 'VIN1' // the car the server has selected
  const f = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/ui' && init?.method === 'PUT') vin = (JSON.parse(init.body as string) as { selected_vin: string }).selected_vin
    const body = url === '/api/cars' ? cars : url === '/api/status' ? (vin === 'VIN2' ? status('VIN2', 'Peugeot e-2008') : status('VIN1', 'Peugeot e-208')) : {}
    return new Response(JSON.stringify(body), { status: 200 })
  })
  vi.stubGlobal('fetch', f)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <Sidebar />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return f
}

describe('car selection', () => {
  it('switches car from the sidebar card by saving the choice on the server', async () => {
    const f = setup()
    fireEvent.click(await screen.findByRole('button', { name: /Mudar de carro/ }))
    fireEvent.click(await screen.findByText('Peugeot e-2008'))
    await waitFor(() => expect(f.mock.calls.some((c) => c[0] === '/api/ui' && c[1]?.body === JSON.stringify({ selected_vin: 'VIN2' }))).toBe(true))
    expect(await screen.findByRole('button', { name: /Carro: Peugeot e-2008/ })).toBeTruthy()
  })
})
