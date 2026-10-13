"""Music Assistant provider client (unit 03, invariant 8)."""

from .client import (
    MAAPIError,
    MAAuthenticationError,
    MAConnectionError,
    MAError,
    MusicAssistantClient,
)
from .config import MAConfig
from .models import BrowseItem, ProviderInfo, SearchResult, StreamUrl, TrackCandidate

__all__ = [
    "BrowseItem",
    "MAAPIError",
    "MAAuthenticationError",
    "MAConfig",
    "MAConnectionError",
    "MAError",
    "MusicAssistantClient",
    "ProviderInfo",
    "SearchResult",
    "StreamUrl",
    "TrackCandidate",
]
