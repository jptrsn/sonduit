import { useState } from 'react'
import Cloud from '@mui/icons-material/Cloud'
import LibraryMusic from '@mui/icons-material/LibraryMusic'
import MenuIcon from '@mui/icons-material/Menu'
import QueueMusic from '@mui/icons-material/QueueMusic'
import Tune from '@mui/icons-material/Tune'
import {
  AppBar,
  Box,
  Drawer,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Toolbar,
  Typography,
} from '@mui/material'
import { Link, Outlet, useLocation, useMatches } from 'react-router-dom'

const DRAWER_WIDTH = 240

const SECTIONS = [
  { title: 'Library', path: '/library', icon: <LibraryMusic /> },
  { title: 'Providers', path: '/providers', icon: <Cloud /> },
  { title: 'Smart Playlists', path: '/playlists/smart', icon: <Tune /> },
  { title: 'Static Playlists', path: '/playlists/static', icon: <QueueMusic /> },
]

// D3 (FR-1.1): permanent Drawer >= md / temporary below, AppBar with the
// current view's title, central <main> with the routed view.
export default function App() {
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const matches = useMatches()
  const handle = matches[matches.length - 1]?.handle as { title?: string } | undefined
  const title = handle?.title ?? 'Sonduit'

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
          <Typography variant="h6" noWrap component="h1">
            {title}
          </Typography>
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
        sx={{ flexGrow: 1, p: 3, width: { md: `calc(100% - ${DRAWER_WIDTH}px)` } }}
      >
        <Toolbar />
        <Outlet />
      </Box>
    </Box>
  )
}
