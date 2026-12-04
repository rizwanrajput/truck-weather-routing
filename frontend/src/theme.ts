import { createTheme } from '@mui/material/styles'

export const theme = createTheme({
  palette: {
    primary: { main: '#0b4a5c' },
    secondary: { main: '#e4572e' },
    background: { default: '#f3f5f7', paper: '#ffffff' },
    text: { primary: '#16242b', secondary: '#586972' },
  },
  shape: { borderRadius: 10 },
  typography: {
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
    h6: { fontWeight: 700, letterSpacing: -0.2 },
    subtitle2: { fontWeight: 700 },
    button: { textTransform: 'none', fontWeight: 600 },
  },
})
