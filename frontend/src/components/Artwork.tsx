import { useState } from 'react'
import ImageOutlined from '@mui/icons-material/ImageOutlined'
import { Avatar, Box } from '@mui/material'

export interface ArtworkProps {
  src: string | null
  alt?: string
  size?: number
}

// D8: render the stored `artwork_url` verbatim inside an MUI Avatar; a null
// src (or an image that fails to load — the mock MA's imageproxy URLs never
// resolve) shows the neutral placeholder instead, never a broken-image icon.
// The onError branch sets state only: no console output (D8 "swallow").
export function Artwork({ src, alt, size }: ArtworkProps) {
  const [failed, setFailed] = useState(false)
  const dimension = size ?? 40
  const avatarSx = { width: dimension, height: dimension }

  if (src === null || src === '' || failed) {
    return (
      <Box data-testid="artwork-placeholder">
        <Avatar variant="rounded" sx={avatarSx}>
          <ImageOutlined />
        </Avatar>
      </Box>
    )
  }

  return (
    <Avatar variant="rounded" sx={avatarSx}>
      <img
        src={src}
        alt={alt ?? ''}
        data-testid="artwork-img"
        style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
        onError={() => setFailed(true)}
      />
    </Avatar>
  )
}

export default Artwork
