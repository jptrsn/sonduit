import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { CssBaseline } from '@mui/material'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { RouterProvider } from 'react-router-dom'
import { createAppRouter } from './router'

// The default MUI theme (D3: MUI default theme + system preference, D11 —
// no dark-mode toggle).
const theme = createTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      {/* D1: hash router — view state lives in #/<route>, so the document
          path and asset resolution never change on navigation and no
          server-side catch-all is needed. A browser-history router is
          never wanted here (no server rewrite exists to support it). */}
      <RouterProvider router={createAppRouter()} />
    </ThemeProvider>
  </StrictMode>,
)
