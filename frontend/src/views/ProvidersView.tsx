import { useEffect, useState } from 'react'
import { Alert, List, ListItem, ListItemButton, ListItemText, Typography } from '@mui/material'
import { apiFetch } from '../lib/api'
import type { ProviderInfo } from '../lib/types'

export default function ProvidersView() {
  const [providers, setProviders] = useState<ProviderInfo[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    apiFetch<ProviderInfo[]>('/providers')
      .then((items) => {
        if (!cancelled) setProviders(items)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error !== null) {
    return <Alert severity="error">{error}</Alert>
  }
  if (providers === null) {
    return <Typography variant="body2">Loading providers…</Typography>
  }
  return (
    <List aria-label="music providers">
      {providers.map((provider) => (
        <ListItem key={provider.provider_id} divider>
          <ListItemButton disabled={!provider.active} sx={{ pl: 1 }}>
            <ListItemText
              primary={provider.name}
              secondary={
                provider.active
                  ? `${provider.domain} · ${provider.provider_id}`
                  : `${provider.domain} · inactive`
              }
            />
          </ListItemButton>
        </ListItem>
      ))}
    </List>
  )
}
