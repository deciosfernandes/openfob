import { expect, it } from 'vitest'
import { oauthCode } from './oauthCode'

it('takes the code out of a pasted redirect address, or keeps a bare code', () => {
  const code = '12345678-abcd-abcd-abcd-1234567890ab'
  expect(oauthCode(`mymap://oauth2redirect/pt?code=${code}&state=xyz`)).toBe(code)
  expect(oauthCode(`Failed to launch 'mymap://oauth2redirect/pt?state=x&code=${code}' because…`)).toBe(code)
  expect(oauthCode(`  ${code} `)).toBe(code)
})
