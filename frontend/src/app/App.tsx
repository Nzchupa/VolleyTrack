import { Navigate, Route, Routes } from 'react-router-dom'

import { Layout } from '@/app/layout'
import { PasswordGate } from '@/features/auth/PasswordGate'
import CalibrationPage from '@/pages/CalibrationPage'
import ComparePage from '@/pages/ComparePage'
import EventPage from '@/pages/EventPage'
import EventsPage from '@/pages/EventsPage'
import HelpPage from '@/pages/HelpPage'
import ProfilePage from '@/pages/ProfilePage'
import QueuePage from '@/pages/QueuePage'
import ScoutPage from '@/pages/ScoutPage'
import SettingsPage from '@/pages/SettingsPage'
import TeamsPage from '@/pages/TeamsPage'
import TrackEditorPage from '@/pages/TrackEditorPage'

export default function App() {
  return (
    <PasswordGate>
      <Pages />
    </PasswordGate>
  )
}

function Pages() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<EventsPage />} />
        <Route path="events/:eventId" element={<EventPage />} />
        <Route
          path="events/:eventId/videos/:videoId/calibrate"
          element={<CalibrationPage />}
        />
        <Route
          path="events/:eventId/videos/:videoId/editor"
          element={<TrackEditorPage />}
        />
        <Route path="teams" element={<TeamsPage />} />
        <Route path="teams/:teamId/players/:number" element={<ProfilePage />} />
        <Route path="teams/:teamId/scout" element={<ScoutPage />} />
        <Route path="compare" element={<ComparePage />} />
        <Route path="queue" element={<QueuePage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="help" element={<HelpPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
