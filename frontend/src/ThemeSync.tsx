import { useColorScheme } from '@mui/material/styles'
import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { apiGet, type AuthState } from './api'

/** Applies the theme stored on the server (public in `/api/auth/state`, so the login screen has it too). Nothing is
 *  kept in the browser: until the answer arrives the page follows the OS. */
export function ThemeSync() {
  const { setMode } = useColorScheme()
  const auth = useQuery({ queryKey: ['auth'], queryFn: () => apiGet<AuthState>('/api/auth/state') })
  const theme = auth.data?.theme
  useEffect(() => {
    if (theme) setMode(theme)
  }, [theme, setMode])
  return null
}
