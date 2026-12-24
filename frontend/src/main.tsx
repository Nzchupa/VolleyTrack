import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import App from '@/app/App'
import { Providers } from '@/app/providers'
import { applyTextSize } from '@/app/textSize'

// Served by the app itself: v1 works offline and asks no other server for fonts.
// DE: Von der App selbst geliefert: v1 läuft offline und fragt keinen fremden Server.
import '@fontsource-variable/inter'
import '@fontsource-variable/roboto-condensed'

import './styles/tokens.css'
import './index.css'

applyTextSize()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Providers>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </Providers>
  </StrictMode>,
)
