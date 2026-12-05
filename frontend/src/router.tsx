import { Navigate, createHashRouter } from 'react-router-dom'
import App from './App'
import BrowseView from './views/BrowseView'
import LibraryView from './views/LibraryView'
import PlaylistView from './views/PlaylistView'
import StatsView from './views/StatsView'
import StatusView from './views/StatusView'

// D1: createHashRouter only. `#/` redirects to `#/library`.
// U4: the Providers *view* is gone — the drawer's tree is the provider
// navigation (D3), and the central pane for it is `providers/:providerId`
// (the browse view; the `?path=` query is the observable level stack the
// app-bar breadcrumb reads).
// U5 step 3: the `playlists/smart` + `playlists/static` LINK sections are
// gone too — the drawer's PlaylistsDrawer sections are the playlist
// navigation (D3), and entries navigate to `playlists/:playlistId` (the
// items view lands in step 4; the stub renders the placeholder line).
export function createAppRouter() {
  return createHashRouter([
    {
      path: '/',
      element: <App />,
      children: [
        { index: true, element: <Navigate to="/library" replace /> },
        { path: 'library', element: <LibraryView />, handle: { title: 'Library' } },
        // Intent 9 U5/D6: "Listening stats" (drawer item + hash route).
        { path: 'stats', element: <StatsView />, handle: { title: 'Listening stats' } },
        // App-distribution U04: the MA connection truth (GET /api/ma/status).
        { path: 'status', element: <StatusView />, handle: { title: 'Status' } },
        {
          path: 'providers/:providerId',
          element: <BrowseView />,
          handle: { title: 'Browse' },
        },
        {
          path: 'playlists/:playlistId',
          element: <PlaylistView />,
          handle: { title: 'Playlist' },
        },
        { path: '*', element: <Navigate to="/library" replace /> },
      ],
    },
  ])
}
