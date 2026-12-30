// The Painel as a grid of widgets. One layout per screen size is saved on the server (`/api/ui`); a size that was
// never arranged is derived from the desktop one (same widgets, same order, that size's default widths).
import type { GridItem, ScreenSize, UiPrefs } from '../api'
import type { MessageKey } from '../i18n'

export const SIZES: ScreenSize[] = ['lg', 'md', 'sm']
/** Grid columns and the container width (px) each size starts at. */
export const COLS: Record<ScreenSize, number> = { lg: 12, md: 6, sm: 2 }
export const BREAKPOINTS: Record<ScreenSize, number> = { lg: 1000, md: 560, sm: 0 }
export const ROW_HEIGHT = 24
export const GAP = 12

export type WidgetId = 'battery' | 'automation' | 'cost' | 'cable' | 'mileage' | 'health' | 'actions' | 'map' | 'tariff' | 'chart' | 'activity'

interface WidgetMeta {
  id: WidgetId
  title: MessageKey
  /** Default [width, height] in grid units, per screen size. */
  size: Record<ScreenSize, [number, number]>
  minH: number
}

/** In the default order (reading order of the original dashboard). */
export const WIDGETS: WidgetMeta[] = [
  { id: 'battery', title: 'painel.batteryRange', size: { lg: [8, 6], md: [6, 6], sm: [2, 6] }, minH: 4 },
  { id: 'automation', title: 'widget.automation', size: { lg: [4, 6], md: [6, 6], sm: [2, 6] }, minH: 4 },
  { id: 'cost', title: 'painel.cost30', size: { lg: [3, 4], md: [3, 4], sm: [1, 4] }, minH: 3 },
  { id: 'cable', title: 'painel.cable', size: { lg: [3, 4], md: [3, 4], sm: [1, 4] }, minH: 3 },
  { id: 'mileage', title: 'widget.mileage', size: { lg: [3, 4], md: [3, 4], sm: [1, 4] }, minH: 3 },
  { id: 'health', title: 'widget.health', size: { lg: [3, 4], md: [3, 4], sm: [1, 4] }, minH: 3 },
  { id: 'actions', title: 'painel.quickActions', size: { lg: [12, 3], md: [6, 3], sm: [2, 5] }, minH: 3 },
  { id: 'map', title: 'painel.location', size: { lg: [12, 8], md: [6, 8], sm: [2, 7] }, minH: 5 },
  { id: 'tariff', title: 'widget.tariff', size: { lg: [12, 3], md: [6, 3], sm: [2, 3] }, minH: 3 },
  { id: 'chart', title: 'painel.battery24h', size: { lg: [8, 8], md: [6, 8], sm: [2, 7] }, minH: 5 },
  { id: 'activity', title: 'painel.activity', size: { lg: [4, 8], md: [6, 8], sm: [2, 8] }, minH: 4 },
]
const META = new Map<string, WidgetMeta>(WIDGETS.map((w) => [w.id, w]))

/** `ids` in order, left to right and wrapping, each with its default size for that screen. */
export function flow(ids: string[], size: ScreenSize): GridItem[] {
  const cols = COLS[size]
  let x = 0
  let y = 0
  let rowH = 0
  const out: GridItem[] = []
  for (const id of ids) {
    const meta = META.get(id)
    if (!meta || out.some((o) => o.i === id)) continue
    const [w, h] = meta.size[size]
    if (x + w > cols) {
      x = 0
      y += rowH
      rowH = 0
    }
    out.push({ i: id, x, y, w, h })
    x += w
    rowH = Math.max(rowH, h)
  }
  return out
}

/** Reading order of a layout: top to bottom, then left to right. */
const order = (layout: GridItem[]): string[] => [...layout].sort((a, b) => a.y - b.y || a.x - b.x).map((item) => item.i)

/** The layout of a screen size: the saved one, else derived from the saved desktop one, else the default. Unknown
 *  widgets (from another version) are dropped and sizes kept inside the grid. */
export function layoutFor(saved: UiPrefs['dashboard'] | undefined, size: ScreenSize): GridItem[] {
  const own = saved?.[size]
  if (!own) return flow(saved?.lg ? order(saved.lg) : WIDGETS.map((w) => w.id), size)
  const cols = COLS[size]
  return own
    .filter((item, n) => META.has(item.i) && own.findIndex((o) => o.i === item.i) === n)
    .map((item) => {
      const w = Math.min(Math.max(item.w, 1), cols)
      return { i: item.i, x: Math.min(Math.max(item.x, 0), cols - w), y: Math.max(item.y, 0), w, h: Math.max(item.h, META.get(item.i)!.minH) }
    })
}

/** Widgets not on the layout (removed by the user, or new in this version). */
export const hiddenWidgets = (layout: GridItem[]): WidgetMeta[] => WIDGETS.filter((w) => !layout.some((item) => item.i === w.id))

/** `layout` with one more widget, at the bottom, in its default size. */
export function withWidget(layout: GridItem[], id: WidgetId, size: ScreenSize): GridItem[] {
  if (layout.some((item) => item.i === id)) return layout
  const [w, h] = META.get(id)!.size[size]
  return [...layout, { i: id, x: 0, y: Math.max(0, ...layout.map((item) => item.y + item.h)), w, h }]
}

export const minHeight = (id: string): number => META.get(id)?.minH ?? 1

export const sameLayout = (a: GridItem[], b: GridItem[]): boolean =>
  a.length === b.length && a.every((p) => b.some((q) => q.i === p.i && q.x === p.x && q.y === p.y && q.w === p.w && q.h === p.h))
