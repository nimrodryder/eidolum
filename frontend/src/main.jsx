import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { SavedPredictionsProvider } from './context/SavedPredictionsContext'
import { AuthProvider } from './context/AuthContext'
import { FeatureProvider } from './context/FeatureContext'
import { LimitReachedProvider } from './context/LimitReachedContext'
import { Analytics } from '@vercel/analytics/react'
import './index.css'

// Visitor counts (Vercel Web Analytics, free on Hobby): no cookies, no
// personal data. Query strings are dropped so search terms, tokens or
// emails in links never reach the analytics service.
function stripQuery(event) {
  try {
    const u = new URL(event.url)
    u.search = ''
    u.hash = ''
    return { ...event, url: u.toString() }
  } catch {
    return event
  }
}

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <FeatureProvider>
          <LimitReachedProvider>
            <SavedPredictionsProvider>
              <App />
            </SavedPredictionsProvider>
          </LimitReachedProvider>
        </FeatureProvider>
      </AuthProvider>
    </BrowserRouter>
    <Analytics beforeSend={stripQuery} />
  </React.StrictMode>
)
// Build trigger 1775084771
