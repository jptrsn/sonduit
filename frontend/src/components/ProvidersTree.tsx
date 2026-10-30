import { useCallback, useEffect, useRef, useState } from 'react'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Alert,
  Box,
  Button,
  IconButton,
  List,
  ListItem,
  ListItemButton,
  ListItemText,
  Switch,
  Typography,
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { ApiError, apiFetch } from '../lib/api'
import { parentBrowsePath } from '../lib/browse'
import type { ReactNode } from 'react'
import type { BrowseRow, ProviderInfo } from '../lib/types'

// D3: levels with more than this many children render the first CHILD_CAP
// rows plus a pointer to the central table (keeps the drawer DOM bounded,
// NFR-2 — the table is where full levels live).
const CHILD_CAP = 300

// Which fetch produced the current Alert; Retry re-issues exactly this one.
type RetryTarget =
  | { kind: 'providers' }
  | { kind: 'refresh' }
  | { kind: 'level'; providerId: string; path: string | null }

interface TreeFailure {
  message: string
  retry: RetryTarget
}

function isMaDown(err: unknown): boolean {
  return err instanceof ApiError && (err.type === 'ma_unavailable' || err.type === 'ma_error')
}

function failureMessage(err: unknown): string {
  if (isMaDown(err)) {
    const apiErr = err as ApiError
    return `${apiErr.type}: ${apiErr.detail}`
  }
  return err instanceof Error ? err.message : String(err)
}

// Cache key for one fetched level, per (providerId, path|null).
function levelKey(providerId: string, path: string | null): string {
  return `${providerId}\u0000${path ?? ''}`
}

// D3 drawer Providers section (US-01/US-02): one node per music provider
// (the API already filters provider_type="music"), lazy one-level browse on
// expansion cached per (provider, path), scope Switch with optimistic
// PUT + revert, and a Refresh that re-syncs scope and clears the cache.
// MA-down renders an Alert + Retry inside this section, never a blank tree.
export function ProvidersTree() {
  const navigate = useNavigate()
  const [providers, setProviders] = useState<ProviderInfo[] | null>(null)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set<string>())
  const [failure, setFailure] = useState<TreeFailure | null>(null)
  // Level cache lives in a ref: collapse/re-expand reads it without a
  // re-render and without refetching; only the Refresh action clears it.
  const levelCache = useRef(new Map<string, BrowseRow[]>())
  const [, setLevelVersion] = useState(0)

  const loadProviders = useCallback(async () => {
    try {
      const items = await apiFetch<ProviderInfo[]>('/providers')
      setProviders(items)
      setFailure(null)
    } catch (err) {
      setFailure({ message: failureMessage(err), retry: { kind: 'providers' } })
    }
  }, [])

  useEffect(() => {
    void loadProviders()
  }, [loadProviders])

  const loadLevel = useCallback(async (providerId: string, path: string | null) => {
    const key = levelKey(providerId, path)
    if (levelCache.current.has(key)) {
      return
    }
    // Top level carries no path (invariant 18: MA takes the provider root
    // when path is omitted); deeper levels pass the child's full path.
    const query = path === null ? '' : `?path=${encodeURIComponent(path)}`
    try {
      const rows = await apiFetch<BrowseRow[]>(`/providers/${providerId}/browse${query}`)
      levelCache.current.set(key, rows)
      setLevelVersion((version) => version + 1)
      // F3 (review round 1, mirrors loadProviders): a successful level fetch
      // clears the stale Alert left by that same level's failed Retry. A
      // failure for a different target stays visible.
      setFailure((prev) =>
        prev !== null &&
        prev.retry.kind === 'level' &&
        prev.retry.providerId === providerId &&
        prev.retry.path === path
          ? null
          : prev,
      )
    } catch (err) {
      setFailure({
        message: failureMessage(err),
        retry: { kind: 'level', providerId, path },
      })
    }
  }, [])

  const refresh = useCallback(async () => {
    try {
      await apiFetch('/providers/refresh', { method: 'POST' })
    } catch (err) {
      setFailure({ message: failureMessage(err), retry: { kind: 'refresh' } })
      return
    }
    levelCache.current.clear()
    setExpanded(new Set<string>())
    await loadProviders()
  }, [loadProviders])

  const retry = () => {
    if (failure === null) {
      return
    }
    const target = failure.retry
    if (target.kind === 'providers') {
      void loadProviders()
    } else if (target.kind === 'refresh') {
      void refresh()
    } else {
      void loadLevel(target.providerId, target.path)
    }
  }

  const setScope = (provider: ProviderInfo, enabled: boolean) => {
    const write = (value: boolean) =>
      setProviders((list) =>
        list === null
          ? list
          : list.map((p) =>
              p.provider_id === provider.provider_id ? { ...p, in_scope: value } : p,
            ),
      )
    write(enabled)
    void apiFetch(`/providers/${provider.provider_id}/config`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ enabled }),
    }).catch(() => {
      write(provider.in_scope)
    })
  }

  const toggleNode = (nodeKey: string, providerId: string, path: string | null) => {
    if (expanded.has(nodeKey)) {
      setExpanded((prev) => {
        const next = new Set(prev)
        next.delete(nodeKey)
        return next
      })
      return
    }
    setExpanded((prev) => new Set(prev).add(nodeKey))
    if (!levelCache.current.has(levelKey(providerId, path))) {
      void loadLevel(providerId, path)
    }
  }

  // Plain render helpers (not components): all tree state lives above, the
  // rows are stateless and read the cache ref through these closures.
  const renderLevel = (providerId: string, path: string | null, depth: number): ReactNode => {
    const rows = levelCache.current.get(levelKey(providerId, path)) ?? []
    const visible = rows.slice(0, CHILD_CAP)
    return (
      <>
        {visible.map((row) => renderRow(row, depth, providerId, path))}
        {rows.length > CHILD_CAP && (
          <Typography
            key={`${levelKey(providerId, path)}\u0000cap-note`}
            variant="caption"
            component="p"
            sx={{ display: 'block', pl: depth * 2.5 }}
          >
            showing {CHILD_CAP} of {rows.length} — use the table for the full level
          </Typography>
        )}
      </>
    )
  }

  const renderRow = (
    row: BrowseRow,
    depth: number,
    containerProviderId: string,
    containerPath: string | null,
  ): ReactNode => {
    // F1 (review round 1) / invariant 27: the `..` row is NOT an ordinary
    // folder — its own `path`/`provider` are fixture noise (the top-level
    // `..` carries the fake "root"/"library", and fetching them 502s), so it
    // gets NO expand control and its label navigates to the COMPUTED parent
    // of the CONTAINING level (parentBrowsePath of the path renderLevel was
    // called with), null → no-op at the provider top. Media leaves are
    // dimmed, non-expandable and carry no navigation (assumption, unit spec
    // step 2 — see the report's DEVIATIONS for the spec-line-59 rationale).
    const isDotDot = row.name === '..'
    const isFolder = row.is_folder
    const expandable = isFolder && !isDotDot
    const nodeKey = `l:${row.provider}\u0000${row.path ?? ''}\u0000${row.item_id}`
    const isExpanded = expandable && expanded.has(nodeKey)
    const goUp = () => {
      const parent = parentBrowsePath(containerProviderId, containerPath)
      if (parent !== null) {
        navigate(`/providers/${containerProviderId}?path=${encodeURIComponent(parent)}`)
      }
    }
    const navigateInto = () =>
      navigate(`/providers/${row.provider}?path=${encodeURIComponent(row.path ?? '')}`)
    return (
      <ListItem
        key={nodeKey}
        disablePadding
        sx={{ display: 'block', pl: depth * 2.5, opacity: isFolder ? 1 : 0.5 }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center' }}>
          <ListItemButton
            disabled={!isFolder}
            onClick={isFolder ? (isDotDot ? goUp : navigateInto) : undefined}
            sx={{ py: 0.25, minWidth: 0, flex: 1 }}
          >
            <ListItemText
              primary={row.name}
              primaryTypographyProps={{ variant: 'body2', noWrap: true }}
            />
          </ListItemButton>
          {expandable && (
            <IconButton
              size="small"
              aria-label={`expand ${row.name}`}
              onClick={() => toggleNode(nodeKey, row.provider, row.path)}
            >
              {isExpanded ? <ExpandLess fontSize="small" /> : <ExpandMore fontSize="small" />}
            </IconButton>
          )}
        </Box>
        {isExpanded && renderLevel(row.provider, row.path, depth + 1)}
      </ListItem>
    )
  }

  return (
    <Box component="section" aria-label="Providers" sx={{ px: 1, pb: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="subtitle2" component="h2" sx={{ pl: 1 }}>
          Providers
        </Typography>
        <IconButton size="small" aria-label="refresh providers" onClick={() => void refresh()}>
          <RefreshIcon fontSize="small" />
        </IconButton>
      </Box>
      {failure !== null && (
        <Alert
          severity="error"
          sx={{ my: 1 }}
          action={
            <Button color="inherit" size="small" aria-label="retry providers" onClick={retry}>
              Retry
            </Button>
          }
        >
          {failure.message}
        </Alert>
      )}
      {providers === null && failure === null && (
        <Typography variant="body2" sx={{ pl: 1 }}>
          Loading providers…
        </Typography>
      )}
      {providers !== null && (
        <List dense disablePadding aria-label="providers tree">
          {providers.map((provider) => {
            const nodeKey = `p:${provider.provider_id}`
            const isExpanded = expanded.has(nodeKey)
            const browsable = provider.active && provider.in_scope
            const dimmed = !provider.active || !provider.in_scope
            return (
              <ListItem
                key={provider.provider_id}
                disablePadding
                data-testid={`provider-row-${provider.provider_id}`}
                sx={{ display: 'block', opacity: dimmed ? 0.5 : 1 }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center' }}>
                  <ListItemButton
                    disabled={!browsable}
                    onClick={
                      browsable
                        ? () =>
                            navigate(
                              `/providers/${provider.provider_id}?path=${encodeURIComponent(
                                `${provider.provider_id}://`,
                              )}`,
                            )
                        : undefined
                    }
                    sx={{ py: 0.25, minWidth: 0, flex: 1 }}
                  >
                    <ListItemText
                      primary={provider.name}
                      primaryTypographyProps={{ variant: 'body2', noWrap: true }}
                    />
                  </ListItemButton>
                  <Switch
                    size="small"
                    aria-label={`scope ${provider.name}`}
                    slotProps={{ input: { 'aria-label': `scope ${provider.name}` } }}
                    checked={provider.in_scope}
                    onChange={(event) => setScope(provider, event.target.checked)}
                  />
                  {browsable && (
                    <IconButton
                      size="small"
                      aria-label={`expand ${provider.name}`}
                      onClick={() => toggleNode(nodeKey, provider.provider_id, null)}
                    >
                      {isExpanded ? (
                        <ExpandLess fontSize="small" />
                      ) : (
                        <ExpandMore fontSize="small" />
                      )}
                    </IconButton>
                  )}
                </Box>
                {isExpanded && renderLevel(provider.provider_id, null, 1)}
              </ListItem>
            )
          })}
        </List>
      )}
    </Box>
  )
}

export default ProvidersTree
