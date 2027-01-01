import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { PageHeader } from './ui'

afterEach(cleanup)

it('the browser tab shows the page title, or the given one, then the app name', () => {
  const { rerender, unmount } = render(<PageHeader title="Cargas" />)
  expect(document.title).toBe('Cargas · OpenFob')
  rerender(<PageHeader title="Painel" tabTitle="e-208 73%" />)
  expect(document.title).toBe('e-208 73% · OpenFob')
  unmount()
  expect(document.title).toBe('OpenFob')
})
