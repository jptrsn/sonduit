import { useEffect, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import Insights from '@mui/icons-material/Insights'
import LibraryMusic from '@mui/icons-material/LibraryMusic'
import MenuIcon from '@mui/icons-material/Menu'
import MonitorHeart from '@mui/icons-material/MonitorHeart'
import SearchIcon from '@mui/icons-material/Search'
import {
  AppBar,
  Box,
  Breadcrumbs,
  Button,
  Divider,
  Drawer,
  IconButton,
  InputAdornment,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  TextField,
  Toolbar,
  Typography,
} from '@mui/material'
import {
  Link,
  Outlet,
  matchPath,
  useLocation,
  useMatches,
  useNavigate,
  useSearchParams,
} from 'react-router-dom'
import PlaylistsDrawer from './components/PlaylistsDrawer'
import ProvidersTree from './components/ProvidersTree'
import NowPlayingBar from './components/NowPlayingBar'
import WhoamiChip from './components/WhoamiChip'
import { apiFetch } from './lib/api'
import { getPlayerId, subscribePlayerId } from './lib/playbackSession'
import type { ProviderInfo } from './lib/types'
import SearchView from './views/SearchView'

const DRAWER_WIDTH = 240

const SECTIONS = [
  { title: 'Library', path: '/library', icon: <LibraryMusic /> },
  // Intent 9 D6 (U5): "Listening stats" joins the drawer's section family —
  // the same FR-1.1 three-pane surface as Library (project_specification.md,
  // intent-4 D3), routed at #/stats.
  { title: 'Listening stats', path: '/stats', icon: <Insights /> },
  // App-distribution U04: "Status" reports the MA connection truth (token state +
  // the effective base/stream URLs) so a tokenless install is not an opaque
  // ma_error. Same drawer family as the two items above.
  { title: 'Status', path: '/status', icon: <MonitorHeart /> },
]

// D3 app-bar breadcrumb (browse view): one clickable segment per level of
// the `?path=` stack (top = provider name). Each segment navigates to that
// level, so the breadcrumb is the observable path stack (unit spec).
function BrowseBreadcrumb({ providerId }: { providerId: string }) {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const [providers, setProviders] = useState<ProviderInfo[] | null>(null)
  useEffect(() => {
    let cancelled = false
    apiFetch<ProviderInfo[]>('/providers')
      .then((items) => {
        if (!cancelled) setProviders(items)
      })
      .catch(() => {
        if (!cancelled) setProviders([])
      })
    return () => {
      cancelled = true
    }
  }, [])

  const prefix = `${providerId}://`
  const path = searchParams.get('path') ?? prefix
  const rest = path.startsWith(prefix) ? path.slice(prefix.length) : path
  const segments = rest.split('/').filter((segment) => segment.length > 0)
  const name = providers?.find((p) => p.provider_id === providerId)?.name ?? providerId
  const goTo = (target: string) =>
    navigate(`/providers/${providerId}?path=${encodeURIComponent(target)}`)

  return (
    <Breadcrumbs aria-label="browse breadcrumb" sx={{ color: 'inherit', minWidth: 0 }}>
      <Button color="inherit" size="small" onClick={() => goTo(prefix)}>
        {name}
      </Button>
      {segments.map((segment, index) => (
        <Button
          key={`${segment}-${index}`}
          color="inherit"
          size="small"
          onClick={() => goTo(`${prefix}${segments.slice(0, index + 1).join('/')}`)}
        >
          {segment}
        </Button>
      ))}
    </Breadcrumbs>
  )
}

// D3 (FR-1.1): permanent Drawer >= md / temporary below — Library /
// Providers tree (US-01/US-02) / Smart Playlists / Static Playlists;
// AppBar with the view title (browse breadcrumb), the provider search
// field (US-02) and the routed central view.
export default function App() {
  const [mobileOpen, setMobileOpen] = useState(false)
  const [searchText, setSearchText] = useState('')
  const location = useLocation()
  const matches = useMatches()
  const handle = matches[matches.length - 1]?.handle as { title?: string } | undefined
  const title = handle?.title ?? 'Sonduit'

  // U5 unit-05 step 2: the last-started player arrives through the
  // playbackSession singleton (the ONE sanctioned picker→bar coupling,
  // invariant 28 — a module subscribe, NOT a sonduit:* event).
  const [sessionId, setSessionId] = useState<string | null>(() => getPlayerId())
  useEffect(() => subscribePlayerId(setSessionId), [])

  const searchActive = searchText.trim().length > 0
  const browseMatch = matchPath('/providers/:providerId', location.pathname)
  const providerId = browseMatch?.params.providerId ?? null

  const drawerContent = (
    <Box>
      <Toolbar />
      <List component="nav" aria-label="Sonduit sections">
        {SECTIONS.map((section) => (
          <ListItemButton
            key={section.path}
            component={Link}
            to={section.path}
            selected={location.pathname === section.path}
            onClick={() => setMobileOpen(false)}
          >
            <ListItemIcon>{section.icon}</ListItemIcon>
            <ListItemText primary={section.title} />
          </ListItemButton>
        ))}
      </List>
      <Divider />
      {/* D3: the drawer's Providers section *is* the tree (tree =
          navigation); the central table is where row features live. */}
      <ProvidersTree />
      {/* D3/US-07 (unit-05 step 3): the Smart/Static playlist LINK sections
          are replaced by the live PlaylistsDrawer sections (one GET
          /playlists, split by is_smart; entries navigate to
          /playlists/:playlistId). */}
      <Divider />
      <PlaylistsDrawer />
    </Box>
  )

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh' }}>
      <AppBar
        position="fixed"
        sx={{
          width: { md: `calc(100% - ${DRAWER_WIDTH}px)` },
          ml: { md: `${DRAWER_WIDTH}px` },
        }}
      >
        <Toolbar>
          <IconButton
            color="inherit"
            aria-label="open drawer"
            edge="start"
            onClick={() => setMobileOpen(true)}
            sx={{ mr: 2, display: { md: 'none' } }}
          >
            <MenuIcon />
          </IconButton>
          {searchActive ? (
            <Typography variant="h6" noWrap component="h1">
              Search
            </Typography>
          ) : providerId !== null ? (
            <Box sx={{ minWidth: 0 }}>
              <BrowseBreadcrumb providerId={providerId} />
            </Box>
          ) : (
            <Typography variant="h6" noWrap component="h1">
              {title}
            </Typography>
          )}
          {/* US-02 (D3): the provider search field, visible in every view.
              The view switch (search results ↔ previous view) HIDES the
              routed view behind the results without unmounting it (F4,
              review round 1) — an unmounted BrowseView would refetch its
              level when the field clears; hidden-and-mounted returns to it
              without a fetch. */}
          <Box sx={{ flexGrow: 1 }} />
          <TextField
            size="small"
            placeholder="Search"
            inputProps={{ 'aria-label': 'search' }}
            value={searchText}
            onChange={(event) => setSearchText(event.target.value)}
            sx={{
              bgcolor: 'background.paper',
              borderRadius: 1,
              '& .MuiInputBase-root': { color: 'text.primary' },
            }}
            slotProps={{
              input: {
                startAdornment: (
                  <InputAdornment position="start">
                    <SearchIcon fontSize="small" />
                  </InputAdornment>
                ),
                endAdornment:
                  searchText === '' ? null : (
                    <InputAdornment position="end">
                      <IconButton
                        size="small"
                        aria-label="clear search"
                        onClick={() => setSearchText('')}
                      >
                        <CloseIcon fontSize="small" />
                      </IconButton>
                    </InputAdornment>
                  ),
              },
            }}
          />
          {/* Intent 9 D6/U6: the identity the PROXY gave this request, read once
              per load from GET /api/whoami (never from a client-set header —
              invariant 25). It sits at the end of the toolbar rather than
              replacing the title: the view title is the navigation cue, and the
              chip is the account cue. */}
          <Box sx={{ ml: 1, display: 'flex' }}>
            <WhoamiChip />
          </Box>
        </Toolbar>
      </AppBar>
      <Box sx={{ width: { md: DRAWER_WIDTH }, flexShrink: { md: 0 } }}>
        <Drawer
          variant="temporary"
          open={mobileOpen}
          onClose={() => setMobileOpen(false)}
          slotProps={{ root: { keepMounted: true } }}
          sx={{
            display: { xs: 'block', md: 'none' },
            '& .MuiDrawer-paper': { boxSizing: 'border-box', width: DRAWER_WIDTH },
          }}
        >
          {drawerContent}
        </Drawer>
        <Drawer
          variant="permanent"
          open
          sx={{
            display: { xs: 'none', md: 'block' },
            '& .MuiDrawer-paper': { boxSizing: 'border-box', width: DRAWER_WIDTH },
          }}
        >
          {drawerContent}
        </Drawer>
      </Box>
      <Box
        component="main"
        sx={{
          flexGrow: 1,
          p: 3,
          // The fixed NowPlayingBar sits over the viewport bottom; pad the
          // scroll content while a session exists so bottom rows stay
          // clickable (the bar itself is position:fixed and cannot pad
          // itself into the flow).
          pb: sessionId !== null ? 12 : 3,
          width: { md: `calc(100% - ${DRAWER_WIDTH}px)` },
        }}
      >
        <Toolbar />
        {/* F4 (review round 1): the Outlet stays MOUNTED while searching —
            display:none hides it; unmounting would make clearing the field
            remount (and refetch) the browse level. */}
        <Box sx={{ display: searchActive ? 'none' : 'block' }}>
          <Outlet />
        </Box>
        {searchActive && <SearchView query={searchText} />}
      </Box>
      {/* U5: fixed-bottom now-playing bar (positions itself; renders
          nothing without a session/queue — the bar never lies). */}
      <NowPlayingBar playerId={sessionId} />
    </Box>
  )
}
