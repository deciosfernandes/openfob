import { expect, it } from 'vitest'
import { PAGE_SIZE, pageQuery } from './paging'

it('asks for one row more than a page, starting at the first row of that page', () => {
  expect(PAGE_SIZE).toBe(25)
  expect(pageQuery(0)).toBe('limit=26&offset=0')
  expect(pageQuery(1)).toBe('limit=26&offset=25')
  expect(pageQuery(3)).toBe('limit=26&offset=75')
})
