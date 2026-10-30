// The single parent-path derivation used by BOTH the browse table's `..`
// row (BrowseView) and the providers tree (ProvidersTree) — invariant 27.
// The fixture `..` row's own `path`/`provider` are never trusted (the
// top-level `..` carries a fake "root" with provider "library"), so the
// parent is always COMPUTED from the containing level's path.
//
// Rules (invariant 27, review round 1 F2): null (no-op) at the provider top
// (null / '' / `${providerId}://`); otherwise strip trailing slashes, then
// the last `/` segment. The result never keeps a trailing separator beyond
// `://` — `…/artists/` (with it) matches no MA browse path (the mock 400s →
// 502) where `…/artists` answers 200 — and never falls below the
// `${providerId}://` boundary: a one-segment path returns exactly
// `${providerId}://`, no trailing slash beyond `://`.
export function parentBrowsePath(providerId: string, path: string | null): string | null {
  if (path === null || path === '') {
    return null
  }
  const prefix = `${providerId}://`
  // Strip trailing slashes, but never the `://` pair itself (a bare
  // `${providerId}://` is the provider top, not a slash to trim).
  let trimmed = path
  while (trimmed.endsWith('/') && !trimmed.endsWith('://')) {
    trimmed = trimmed.slice(0, -1)
  }
  if (trimmed === '' || trimmed === prefix) {
    return null
  }
  const cut = trimmed.lastIndexOf('/')
  const parent = cut < 0 ? '' : trimmed.slice(0, cut)
  return parent.startsWith(prefix) ? parent : prefix
}
