import { Navigate, createHashRouter } from 'react-router-dom'
import App from './App'
import BrowseView from './views/BrowseView'
import LibraryView from './views/LibraryView'
import SmartPlaylistsView from './views/SmartPlaylistsView'
import StaticPlaylistsView from './views/StaticPlaylistsView'

// D1: createHashRouter only. `#/` redirects to `#/library`.
// U4: the Providers *view* is gone — the drawer's tree is the provider
// navigation (D3), and the central pane for it is `providers/:providerId`
// (the browse view; the `?path=` query is the observable level stack the
// app-bar breadcrumb reads).
export function createAppRouter() {
  return createHashRouter([
    {
      path: '/',
      element: <App />,
      children: [
        { index: true, element: <Navigate to="/library" replace /> },
        { path: 'library', element: <LibraryView />, handle: { title: 'Library' } },
        {
          path: 'providers/:providerId',
          element: <BrowseView />,
          handle: { title: 'Browse' },
        },
        {
          path: 'playlists/smart',
          element: <SmartPlaylistsView />,
          handle: { title: 'Smart Playlists' },
        },
        {
          path: 'playlists/static',
          element: <StaticPlaylistsView />,
          handle: { title: 'Static Playlists' },
        },
        { path: '*', element: <Navigate to="/library" replace /> },
      ],
    },
  ])
}
