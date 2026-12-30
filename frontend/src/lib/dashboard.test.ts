import { expect, it } from 'vitest'
import { COLS, WIDGETS, flow, hiddenWidgets, layoutFor, sameLayout, withWidget } from './dashboard'

it('the default layout shows every widget once, inside the grid, at every screen size', () => {
  for (const size of ['lg', 'md', 'sm'] as const) {
    const layout = layoutFor(undefined, size)
    expect(layout.map((item) => item.i).sort()).toEqual(WIDGETS.map((w) => w.id).sort())
    expect(layout.every((item) => item.x >= 0 && item.x + item.w <= COLS[size])).toBe(true)
    expect(hiddenWidgets(layout)).toEqual([])
  }
  expect(layoutFor(undefined, 'lg').slice(0, 3)).toEqual([
    { i: 'battery', x: 0, y: 0, w: 8, h: 6 },
    { i: 'automation', x: 8, y: 0, w: 4, h: 6 },
    { i: 'cost', x: 0, y: 6, w: 3, h: 4 },
  ])
})

it('a size never arranged follows the desktop layout: same widgets, in its reading order', () => {
  const lg = [
    { i: 'map', x: 6, y: 0, w: 6, h: 8 },
    { i: 'battery', x: 0, y: 0, w: 6, h: 5 },
    { i: 'cost', x: 0, y: 5, w: 6, h: 3 },
  ]
  expect(layoutFor({ lg }, 'sm')).toEqual([
    { i: 'battery', x: 0, y: 0, w: 2, h: 6 },
    { i: 'map', x: 0, y: 6, w: 2, h: 7 },
    { i: 'cost', x: 0, y: 13, w: 1, h: 4 },
  ])
  const sm = [{ i: 'cable', x: 0, y: 0, w: 2, h: 4 }]
  expect(layoutFor({ lg, sm }, 'sm')).toEqual(sm) // arranged on the phone: its own layout wins
})

it('a saved layout is cleaned: unknown or repeated widgets go, sizes stay inside the grid and above the minimum', () => {
  const sm = [
    { i: 'gone', x: 0, y: 0, w: 1, h: 1 },
    { i: 'map', x: 5, y: 2, w: 9, h: 1 },
    { i: 'map', x: 0, y: 9, w: 1, h: 9 },
  ]
  expect(layoutFor({ sm }, 'sm')).toEqual([{ i: 'map', x: 0, y: 2, w: 2, h: 5 }])
})

it('a removed widget is listed as hidden and comes back at the bottom', () => {
  const layout = flow(['battery', 'cost'], 'lg')
  expect(hiddenWidgets(layout).map((w) => w.id)).toContain('map')
  const back = withWidget(layout, 'map', 'lg')
  expect(back.at(-1)).toEqual({ i: 'map', x: 0, y: 6, w: 12, h: 8 })
  expect(withWidget(back, 'map', 'lg')).toBe(back)
  expect(sameLayout(layout, [...layout].reverse())).toBe(true)
  expect(sameLayout(layout, back)).toBe(false)
})
