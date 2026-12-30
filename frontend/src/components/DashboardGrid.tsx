import AddIcon from '@mui/icons-material/Add'
import CloseIcon from '@mui/icons-material/Close'
import DragIndicatorIcon from '@mui/icons-material/DragIndicator'
import Alert from '@mui/material/Alert'
import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import IconButton from '@mui/material/IconButton'
import Menu from '@mui/material/Menu'
import MenuItem from '@mui/material/MenuItem'
import Stack from '@mui/material/Stack'
import Typography from '@mui/material/Typography'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { GridLayout, useContainerWidth } from 'react-grid-layout'
import 'react-grid-layout/css/styles.css'
import { apiGet, apiSend, type GridItem, type ScreenSize, type UiPrefs } from '../api'
import { useT } from '../i18n'
import { BREAKPOINTS, COLS, GAP, ROW_HEIGHT, SIZES, WIDGETS, hiddenWidgets, layoutFor, minHeight, sameLayout, withWidget, type WidgetId } from '../lib/dashboard'

const sizeOf = (width: number): ScreenSize => SIZES.find((s) => width >= BREAKPOINTS[s]) ?? 'sm'

/** The Painel grid. Outside edit mode it only lays the widgets out; in edit mode each widget gets a bar to drag it
 *  by and a remove button, a corner to resize it, and a toolbar adds hidden widgets back. The layout of the screen
 *  size being edited is saved on the server when the user is done; other sizes are untouched. */
export function DashboardGrid({ widgets, editing, onDone }: { widgets: Record<WidgetId, ReactNode>; editing: boolean; onDone: () => void }) {
  const t = useT()
  const qc = useQueryClient()
  const ui = useQuery({ queryKey: ['ui'], queryFn: () => apiGet<UiPrefs>('/api/ui'), staleTime: Infinity })
  const { width, containerRef, mounted } = useContainerWidth()
  const [drafts, setDrafts] = useState<Partial<Record<ScreenSize, GridItem[]>>>({})
  const [addAnchor, setAddAnchor] = useState<HTMLElement | null>(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)

  const size = sizeOf(width)
  const saved = ui.data?.dashboard
  const layout = (editing && drafts[size]) || layoutFor(saved, size)
  const hidden = hiddenWidgets(layout)
  const setDraft = (next: GridItem[]) => setDrafts((d) => ({ ...d, [size]: next }))

  const store = async (dashboard: Partial<Record<ScreenSize, GridItem[] | null>>) => {
    setBusy(true)
    setFailed(false)
    try {
      qc.setQueryData(['ui'], await apiSend<UiPrefs>('PUT', '/api/ui', { dashboard }))
      return true
    } catch {
      setFailed(true)
      return false
    } finally {
      setBusy(false)
    }
  }
  const close = () => {
    setDrafts({})
    setFailed(false)
    onDone()
  }
  const done = async () => {
    const changed = Object.fromEntries(Object.entries(drafts).filter(([s, d]) => !sameLayout(d, layoutFor(saved, s as ScreenSize))))
    if (Object.keys(changed).length === 0 || (await store(changed))) close()
  }
  const reset = async () => {
    if (await store({ [size]: null })) setDrafts((d) => ({ ...d, [size]: undefined }))
  }

  return (
    <Box ref={containerRef} sx={editing ? { userSelect: 'none' } : undefined}>
      {editing && (
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          useFlexGap
          sx={{ position: 'sticky', top: 8, zIndex: 3, mb: 1.5, p: 1, borderRadius: 2, border: 1, borderColor: 'primary.main', bgcolor: 'background.paper', alignItems: { sm: 'center' }, flexWrap: 'wrap' }}
        >
          <Typography variant="body2" sx={{ flexGrow: 1, minWidth: 0, color: 'text.secondary' }}>
            {t('dash.hint')}
          </Typography>
          <Button size="small" startIcon={<AddIcon />} disabled={hidden.length === 0} onClick={(e) => setAddAnchor(e.currentTarget)}>
            {t('dash.add')}
          </Button>
          <Button size="small" disabled={busy} onClick={() => void reset()}>
            {t('dash.reset')}
          </Button>
          <Button size="small" disabled={busy} onClick={close}>
            {t('dash.cancel')}
          </Button>
          <Button size="small" variant="contained" loading={busy} onClick={() => void done()}>
            {t('dash.done')}
          </Button>
          <Menu anchorEl={addAnchor} open={addAnchor !== null} onClose={() => setAddAnchor(null)}>
            {hidden.map((w) => (
              <MenuItem
                key={w.id}
                onClick={() => {
                  setAddAnchor(null)
                  setDraft(withWidget(layout, w.id, size))
                }}
              >
                {t(w.title)}
              </MenuItem>
            ))}
          </Menu>
        </Stack>
      )}
      {failed && <Alert severity="error" sx={{ mb: 1.5 }}>{t('dash.saveError')}</Alert>}
      {mounted && !ui.isLoading && (
        // We pick the screen size ourselves (three saved layouts, each derived when missing), so this is the plain
        // grid, remounted when the size changes: the library's responsive wrapper would make up its own layouts.
        <GridLayout
          key={size}
          width={width}
          layout={layout.map((item) => ({ ...item, minH: minHeight(item.i) }))}
          gridConfig={{ cols: COLS[size], rowHeight: ROW_HEIGHT, margin: [GAP, GAP], containerPadding: [0, 0] }}
          dragConfig={{ enabled: editing, handle: '.widget-bar', cancel: '.widget-remove' }}
          resizeConfig={{ enabled: editing }}
          onLayoutChange={(next) => {
            if (!editing) return
            // The grid only decides positions: which widgets are shown is ours (it can report a widget just removed,
            // or miss one just added, while it catches up with the new children).
            const items = layout.map((own) => {
              const moved = next.find((n) => n.i === own.i)
              return moved ? { i: own.i, x: moved.x, y: moved.y, w: moved.w, h: moved.h } : own
            })
            if (!sameLayout(items, layout)) setDraft(items)
          }}
        >
          {layout.map((item) => {
            const title = t(WIDGETS.find((w) => w.id === item.i)!.title)
            return (
              <div key={item.i} data-widget={item.i}>
                {editing && (
                  <Stack
                    direction="row"
                    className="widget-bar"
                    sx={{ position: 'absolute', inset: '0 0 auto 0', zIndex: 2, height: 30, pl: 0.5, alignItems: 'center', gap: 0.5, cursor: 'grab', touchAction: 'none', color: 'primary.contrastText', bgcolor: 'primary.main', borderRadius: '12px 12px 0 0' }}
                  >
                    <DragIndicatorIcon sx={{ fontSize: 18 }} />
                    <Typography noWrap sx={{ flexGrow: 1, minWidth: 0, fontSize: 12, fontWeight: 700 }}>
                      {title}
                    </Typography>
                    <IconButton className="widget-remove" size="small" color="inherit" aria-label={t('dash.remove', { name: title })} onClick={() => setDraft(layout.filter((o) => o.i !== item.i))}>
                      <CloseIcon sx={{ fontSize: 16 }} />
                    </IconButton>
                  </Stack>
                )}
                <Box
                  inert={editing}
                  sx={{
                    height: '100%',
                    opacity: editing ? 0.6 : 1,
                    // the card fills the widget and scrolls when its content does not fit; a map or chart inside
                    // (.widget-fill) takes the height left instead of its fixed one
                    '& > .MuiCard-root': { height: '100%', overflow: 'auto', display: 'flex', flexDirection: 'column' },
                    '& > .MuiCard-root > .MuiCardContent-root': { flex: '1 1 auto', minHeight: 0, display: 'flex', flexDirection: 'column' },
                    '& .widget-fill': { flex: '1 1 0', height: 'auto', minHeight: 110 },
                  }}
                >
                  {widgets[item.i as WidgetId]}
                </Box>
              </div>
            )
          })}
        </GridLayout>
      )}
    </Box>
  )
}
