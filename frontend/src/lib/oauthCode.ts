/** The authorization code from what the user pasted: the whole `mymap://…?code=…` address, or the code alone. */
export function oauthCode(pasted: string): string {
  return /[?&]code=([^&\s'"]+)/.exec(pasted)?.[1] ?? pasted.trim()
}
