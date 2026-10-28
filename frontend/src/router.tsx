import { Navigate, createHashRouter } from 'react-router-dom'
import App from './App'
import LibraryView from './views/LibraryView'
import ProvidersView from './views/ProvidersView'
import SmartPlaylistsView from './views/SmartPlaylistsView'
import StaticPlaylistsView from './views/StaticPlaylistsView'

// D1: createHashRouter only. `#/` redirects to `#/library`.
export function createAppRouter() {
  return createHashRouter([
    {
      path: '/',
      element: <App />,
      children: [
        { index: true, element: <Navigate to="/library" replace /> },
        { path: 'library', element: <LibraryView />, handle: { title: 'Library' } },
        { path: 'providers', element: <ProvidersView />, handle: { title: 'Providers' } },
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
      ],
    },
  ])
}
