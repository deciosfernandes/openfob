import CssBaseline from '@mui/material/CssBaseline'
import { ThemeProvider } from '@mui/material/styles'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './styles.css'
import { theme } from './theme'

// Preferences live on the server (/api/ui): drop what earlier versions left in this browser.
try {
  for (const key of ['psacc.vin', 'mui-mode', 'mui-color-scheme-light', 'mui-color-scheme-dark']) localStorage.removeItem(key)
} catch {
  /* storage blocked: nothing to clean */
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider theme={theme} defaultMode="system" storageManager={null}>
      <CssBaseline enableColorScheme />
      <App />
    </ThemeProvider>
  </StrictMode>,
)
