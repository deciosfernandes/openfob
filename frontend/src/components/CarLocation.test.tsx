import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { Status } from '../api'
import { CarLocation } from './CarLocation'

vi.mock('./MiniMap', () => ({
  MiniMap: ({ markers }: { markers: { lat: number; lon: number }[] }) => <div>mapa {markers.map((m) => `${m.lat},${m.lon}`).join(';')}</div>,
}))

afterEach(cleanup)

const status = (car: object | null, extra: object = {}) =>
  ({ car, where: 'home', place_name: 'Casa', position_age_min: 12, ...extra }) as unknown as Status

it('shows the car on the map with where it is and how old the position is', () => {
  render(<CarLocation status={status({ latitude: 37.74, longitude: -25.66 })} />)
  expect(screen.getByText('mapa 37.74,-25.66')).toBeTruthy()
  expect(screen.getByText(/em Casa · posição há 12 min/)).toBeTruthy()
})

it('says the position is unknown instead of drawing an empty map', () => {
  render(<CarLocation status={status({ latitude: null, longitude: null }, { place_name: null, where: 'unknown', position_age_min: null })} />)
  expect(screen.queryByText(/^mapa/)).toBeNull()
  expect(screen.getByText('Posição do carro desconhecida.')).toBeTruthy()
})
