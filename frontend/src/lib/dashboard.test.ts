import { expect, it } from 'vitest'
import { COLS, WIDGETS, flow, hiddenWidgets, layoutFor, minHeight, sameLayout, withWidget } from './dashboard'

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

it('flow skips unknown and repeated widgets without leaving a hole', () => {
  expect(flow(['gone', 'battery', 'battery', 'gone', 'automation'], 'lg')).toEqual([
    { i: 'battery', x: 0, y: 0, w: 8, h: 6 },
    { i: 'automation', x: 8, y: 0, w: 4, h: 6 },
  ])
})

it('flow wraps to a new row, as tall as the tallest widget of the row above, when the next widget does not fit', () => {
  // lg has 12 columns: cost (3) + map (12) cannot share a row; chart (8) + activity (4) fill one exactly
  expect(flow(['cost', 'map', 'chart', 'activity', 'cable'], 'lg')).toEqual([
    { i: 'cost', x: 0, y: 0, w: 3, h: 4 },
    { i: 'map', x: 0, y: 4, w: 12, h: 8 },
    { i: 'chart', x: 0, y: 12, w: 8, h: 8 },
    { i: 'activity', x: 8, y: 12, w: 4, h: 8 },
    { i: 'cable', x: 0, y: 20, w: 3, h: 4 },
  ])
})

it('the reading order of the desktop layout is top to bottom first, then left to right', () => {
  const lg = [
    { i: 'battery', x: 6, y: 0, w: 6, h: 5 },
    { i: 'cost', x: 0, y: 5, w: 6, h: 3 },
    { i: 'map', x: 0, y: 8, w: 6, h: 8 },
    { i: 'cable', x: 0, y: 0, w: 6, h: 5 },
  ]
  expect(layoutFor({ lg }, 'sm').map((item) => item.i)).toEqual(['cable', 'battery', 'cost', 'map'])
})

it('a saved widget hanging off any edge of the grid is pulled back inside', () => {
  const lg = [
    { i: 'cost', x: -3, y: -2, w: 3, h: 4 }, // left of and above the grid
    { i: 'cable', x: 11, y: 4, w: 3, h: 4 }, // sticking out on the right
    { i: 'health', x: 2, y: 8, w: 0, h: 4 }, // no width
    { i: 'map', x: 0, y: 12, w: 40, h: 8 }, // wider than the grid
  ]
  expect(layoutFor({ lg }, 'lg')).toEqual([
    { i: 'cost', x: 0, y: 0, w: 3, h: 4 },
    { i: 'cable', x: 9, y: 4, w: 3, h: 4 },
    { i: 'health', x: 2, y: 8, w: 1, h: 4 },
    { i: 'map', x: 0, y: 12, w: 12, h: 8 },
  ])
})

it('a widget comes back at the top of an empty layout', () => {
  expect(withWidget([], 'cost', 'sm')).toEqual([{ i: 'cost', x: 0, y: 0, w: 1, h: 4 }])
})

it('every widget has a minimum height and an unknown one falls back to a single row', () => {
  expect(minHeight('map')).toBe(5)
  expect(minHeight('cost')).toBe(3)
  expect(minHeight('gone')).toBe(1)
})

it('two layouts are the same only when every widget has the same place and size', () => {
  const a = [
    { i: 'battery', x: 0, y: 0, w: 8, h: 6 },
    { i: 'cost', x: 8, y: 0, w: 3, h: 4 },
  ]
  const moved = (change: Partial<(typeof a)[number]>) => [a[0], { ...a[1], ...change }]
  expect(sameLayout(a, moved({}))).toBe(true)
  expect(sameLayout(a, moved({ x: 9 }))).toBe(false)
  expect(sameLayout(a, moved({ y: 1 }))).toBe(false)
  expect(sameLayout(a, moved({ w: 4 }))).toBe(false)
  expect(sameLayout(a, moved({ h: 5 }))).toBe(false)
  expect(sameLayout(a, moved({ i: 'cable' }))).toBe(false)
  expect(sameLayout(a, [a[0]])).toBe(false)
  expect(sameLayout([a[0]], a)).toBe(false)
  expect(sameLayout([], [])).toBe(true)
})
