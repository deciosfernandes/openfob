import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { WIDGETS, type WidgetId } from '../lib/dashboard'
import { DashboardGrid } from './DashboardGrid'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const widgets = Object.fromEntries(WIDGETS.map((w) => [w.id, <div key={w.id}>content {w.id}</div>])) as Record<WidgetId, ReactNode>

function setup(editing: boolean, dashboard: object = {}) {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  const f = vi.fn(async (_url: string, init?: RequestInit) => {
    const body = init?.method === 'PUT' ? { theme: 'system', selected_vin: null, dashboard: JSON.parse(init.body as string).dashboard } : { theme: 'system', selected_vin: null, dashboard }
    return new Response(JSON.stringify(body), { status: 200 })
  })
  vi.stubGlobal('fetch', f)
  const onDone = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DashboardGrid widgets={widgets} editing={editing} onDone={onDone} />
    </QueryClientProvider>,
  )
  return { f, onDone }
}
const puts = (f: ReturnType<typeof setup>['f']) => f.mock.calls.filter((c) => c[1]?.method === 'PUT').map((c) => JSON.parse(c[1]!.body as string))

it('shows every widget by default, and only the saved ones once a layout is saved', async () => {
  setup(false)
  expect(await screen.findByText('content battery')).toBeTruthy()
  expect(screen.getByText('content activity')).toBeTruthy()
  expect(screen.queryByText('Concluir')).toBeNull()
  cleanup()
  setup(false, { sm: [{ i: 'map', x: 0, y: 0, w: 2, h: 7 }] })
  expect(await screen.findByText('content map')).toBeTruthy()
  expect(screen.queryByText('content battery')).toBeNull()
})

it('removing and adding widgets is saved for this screen size when done', async () => {
  const { f, onDone } = setup(true)
  fireEvent.click(await screen.findByRole('button', { name: 'Remover Localização' }))
  fireEvent.click(screen.getByRole('button', { name: 'Remover Atividade' }))
  expect(screen.queryByText('content map')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Adicionar widget' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: 'Atividade' }))
  expect(screen.getByText('content activity')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Concluir' }))
  await waitFor(() => expect(onDone).toHaveBeenCalled())
  const sent = puts(f)
  expect(sent).toHaveLength(1)
  const ids = (sent[0].dashboard.sm as { i: string }[]).map((item) => item.i)
  expect(Object.keys(sent[0].dashboard)).toEqual(['sm']) // jsdom measures 0 px wide: the phone layout, the only one touched
  expect(ids).toContain('activity')
  expect(ids).not.toContain('map')
  expect(ids).toHaveLength(WIDGETS.length - 1)
})

it('cancel saves nothing; reset drops the saved layout of this size', async () => {
  const { f, onDone } = setup(true, { lg: [{ i: 'map', x: 0, y: 0, w: 12, h: 8 }] })
  fireEvent.click(await screen.findByRole('button', { name: 'Remover Localização' }))
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
  expect(onDone).toHaveBeenCalled()
  expect(puts(f)).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: 'Repor disposição' }))
  await waitFor(() => expect(puts(f)).toEqual([{ dashboard: { sm: null } }]))
})
