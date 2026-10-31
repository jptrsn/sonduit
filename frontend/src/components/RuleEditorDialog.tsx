import { useEffect, useRef, useState } from 'react'
import type { JSX } from 'react'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  MenuItem,
  Select,
  Skeleton,
  Snackbar,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from '@mui/material'
import type { SelectChangeEvent } from '@mui/material'
import { ApiError, ValidationErrors, apiFetch } from '../lib/api'
import { getRuleFieldsCatalog } from '../lib/catalog'
import type { PlaylistOut, RuleFieldsCatalog, RuleLogic, RuleSort, SmartRules } from '../lib/types'
import {
  addCondition,
  clientValidate,
  createGroup,
  createLeaf,
  deserializeRules,
  findNodeByPayload,
  hasNonFiniteNumbers,
  isRuleNodeInput,
  localDateTimeToUtcIso,
  removeCondition,
  serialize,
  setLeafValue,
  setLimit,
  setSort,
  toggleLogic,
  ROOT_NODE_ID,
} from '../lib/rules'
import type { LeafRule, RootRules, RuleGroup, RuleNode } from '../lib/rules'
import { PLAYLISTS_CHANGED_EVENT } from './PlaylistsDrawer'

// Unit-06 step 2 (criteria 7-8): the catalog-driven Material modal rule
// editor (FR-1.5, intent 4 D5). EVERY control renders from the one
// GET /playlists/rule-fields fetch (module cache): fields, per-field
// operators, value input kind, sort fields, logics, bounds — no hardcoded
// lists. Tree state is mutated only through the step-1 pure ops (structural
// re-splicing and the field/op leaf patch are the only in-component
// transforms; no step-1 op exists for them). clientValidate issues render
// inline under their node + a summary bar; a save 422 highlights exactly the
// `input`-matching node via findNodeByPayload (the msg under the node,
// role=alert), non-node entries go to one Snackbar, and the modal stays
// open. Save: create = ONE POST /playlists {name, is_smart: true, rules};
// edit = ONE PATCH /playlists/{id} {rules}; success dispatches the frozen
// PLAYLISTS_CHANGED_EVENT seam and reports via onSaved.

export interface RuleEditorDialogProps {
  open: boolean
  mode: 'create' | 'edit'
  playlistId?: number
  initialRules?: SmartRules | null
  initialName?: string
  onClose: () => void
  onSaved: (playlistId: number) => void
}

// The frozen server-side name rule (backend/app/db/playlists.py
// _validate_name, 1-200 chars) mirrored as the client-side create gate.
const NAME_MIN = 1
const NAME_MAX = 200

const EMPTY_ROOT: RootRules = { logic: 'ALL', conditions: [], limit: null, sort: null }

function isGroupLike(node: RuleNode): node is RuleGroup {
  return (node as RuleGroup).conditions !== undefined
}

function mapNodes(nodes: readonly RuleNode[], id: string, fn: (node: RuleNode) => RuleNode): RuleNode[] {
  return nodes.map((node) => {
    if (node.id === id) return fn(node)
    return isGroupLike(node) ? { ...node, conditions: mapNodes(node.conditions, id, fn) } : node
  })
}

function countLeaves(nodes: readonly RuleNode[]): number {
  return nodes.reduce(
    (sum, node) => sum + (isGroupLike(node) ? countLeaves(node.conditions) : 1),
    0,
  )
}

function seedValueFor(valueKind: string): string | number {
  // Mirrors createLeaf's seeding: numeric kinds start at 0, text/date blank.
  return valueKind === 'text' || valueKind === 'date' ? '' : 0
}

function localInputValueFromIso(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number): string => String(n).padStart(2, '0')
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  )
}

function catalogFailureMessage(err: unknown): string {
  if (err instanceof ApiError) return err.detail !== '' ? err.detail : err.type
  if (err instanceof ValidationErrors) return 'The rule catalog request was rejected.'
  return err instanceof Error ? err.message : String(err)
}

function dateDisplayMap(
  tree: RootRules,
  catalog: RuleFieldsCatalog,
): Record<string, string> {
  const out: Record<string, string> = {}
  const kindOf = (field: string): string =>
    catalog.fields.find((f) => f.field === field)?.value_kind ?? 'text'
  const walk = (nodes: readonly RuleNode[]): void => {
    for (const node of nodes) {
      if (isGroupLike(node)) {
        walk(node.conditions)
      } else if (kindOf(node.field) === 'date' && typeof node.value === 'string') {
        out[node.id] = localInputValueFromIso(node.value)
      }
    }
  }
  walk(tree.conditions)
  return out
}

export function RuleEditorDialog(props: RuleEditorDialogProps): JSX.Element {
  const { open, mode, playlistId, initialRules, initialName, onClose, onSaved } = props
  const [catalog, setCatalog] = useState<RuleFieldsCatalog | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [retryNonce, setRetryNonce] = useState(0)
  const [tree, setTree] = useState<RootRules>(EMPTY_ROOT)
  const [name, setName] = useState('')
  const [dateDisplays, setDateDisplays] = useState<Record<string, string>>({})
  const [nodeErrors, setNodeErrors] = useState<Record<string, string>>({})
  const [snackbar, setSnackbar] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  // The open-transition snapshot of the preload props (identity-stable
  // re-initialization: a parent re-render must not reset an in-flight edit).
  const preloadRef = useRef({ mode, initialRules, initialName })
  preloadRef.current = { mode, initialRules, initialName }

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setCatalog(null)
    setLoadError(null)
    setNodeErrors({})
    setSnackbar(null)
    setTree(EMPTY_ROOT)
    setDateDisplays({})
    setName(preloadRef.current.initialName ?? '')
    void getRuleFieldsCatalog()
      .then((loaded: RuleFieldsCatalog) => {
        if (cancelled) return
        setCatalog(loaded)
        const { mode: openMode, initialRules: preload } = preloadRef.current
        if (openMode === 'edit' && preload !== null && preload !== undefined) {
          const initial = deserializeRules(preload)
          setTree(initial)
          setDateDisplays(dateDisplayMap(initial, loaded))
        } else {
          setTree({
            logic: loaded.logics[0] as RuleLogic,
            conditions: [createLeaf(loaded)],
            limit: null,
            sort: null,
          })
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(catalogFailureMessage(err))
      })
    return () => {
      cancelled = true
    }
  }, [open, retryNonce])

  const issues = catalog !== null ? clientValidate(tree, catalog) : []
  const totalLeaves = countLeaves(tree.conditions)
  const trimmedName = name.trim()
  const nameValid = trimmedName.length >= NAME_MIN && trimmedName.length <= NAME_MAX

  // ------------------------------------------------------------ tree edits

  const insertInto = (containerId: string, node: RuleNode): void => {
    setTree((t) =>
      containerId === ROOT_NODE_ID
        ? { ...t, conditions: addCondition(t.conditions, t.conditions.length, node, catalog!) }
        : {
            ...t,
            conditions: mapNodes(t.conditions, containerId, (n) =>
              isGroupLike(n)
                ? {
                    ...n,
                    conditions: addCondition(n.conditions, n.conditions.length, node, catalog!),
                  }
                : n,
            ),
          },
    )
  }

  const addConditionTo = (containerId: string): void => {
    if (catalog === null) return
    insertInto(containerId, createLeaf(catalog))
  }

  const addGroupTo = (containerId: string): void => {
    if (catalog === null) return
    insertInto(containerId, createGroup(catalog.logics[0] as RuleLogic))
  }

  const removeNode = (id: string): void => {
    setTree((t) => ({ ...t, conditions: removeCondition(t.conditions, id) }))
    setDateDisplays((d) => {
      const next = { ...d }
      delete next[id]
      return next
    })
  }

  const patchLeaf = (id: string, patch: Partial<Omit<LeafRule, 'id'>>): void => {
    setTree((t) => ({
      ...t,
      conditions: mapNodes(t.conditions, id, (n) => ({ ...(n as LeafRule), ...patch })),
    }))
  }

  const changeLeafField = (id: string, field: string): void => {
    if (catalog === null) return
    const entry = catalog.fields.find((f) => f.field === field)
    if (entry === undefined) return
    patchLeaf(id, {
      field,
      op: entry.operators[0] as string,
      value: seedValueFor(entry.value_kind),
    })
    setDateDisplays((d) => {
      const next = { ...d }
      if (entry.value_kind === 'date') next[id] = ''
      else delete next[id]
      return next
    })
  }

  const changeLeafOp = (id: string, op: string): void => {
    patchLeaf(id, { op })
  }

  const changeLeafValue = (id: string, value: string | number): void => {
    setTree((t) => ({
      ...t,
      conditions: mapNodes(t.conditions, id, (n) => setLeafValue(n as LeafRule, value)),
    }))
  }

  const changeLeafNumber = (id: string, raw: string): void => {
    if (raw === '') {
      changeLeafValue(id, '')
      return
    }
    const n = Number(raw)
    changeLeafValue(id, Number.isNaN(n) ? raw : n)
  }

  const changeLeafDate = (id: string, raw: string): void => {
    setDateDisplays((d) => ({ ...d, [id]: raw }))
    // The leaf stores the canonical ISO the grammar accepts; an empty or
    // unparseable value falls through raw so clientValidate flags it.
    if (raw === '') {
      changeLeafValue(id, '')
      return
    }
    try {
      changeLeafValue(id, localDateTimeToUtcIso(raw))
    } catch {
      changeLeafValue(id, raw)
    }
  }

  const setNodeLogic = (id: string, logic: RuleLogic): void => {
    setTree((t) => ({
      ...t,
      conditions: mapNodes(t.conditions, id, (n) => {
        if (!isGroupLike(n) || n.logic === logic) return n
        let flipped = toggleLogic(n)
        for (let i = 0; flipped.logic !== logic && i < (catalog?.logics.length ?? 2); i += 1) {
          flipped = toggleLogic(flipped)
        }
        return flipped.logic === logic ? flipped : n
      }),
    }))
  }

  const setRootLogic = (logic: RuleLogic): void => {
    setTree((t) => {
      if (t.logic === logic) return t
      let flipped = toggleLogic(t)
      for (let i = 0; flipped.logic !== logic && i < (catalog?.logics.length ?? 2); i += 1) {
        flipped = toggleLogic(flipped)
      }
      return flipped.logic === logic ? flipped : t
    })
  }

  const changeLimit = (raw: string): void => {
    setTree((t) => setLimit(t, raw === '' ? null : Number(raw)))
  }

  const changeSortField = (field: string): void => {
    setTree((t) =>
      setSort(t, { field, direction: t.sort?.direction ?? ('asc' as RuleSort['direction']) }),
    )
  }

  const changeSortDirection = (direction: string): void => {
    setTree((t) =>
      setSort(t, {
        field: t.sort?.field ?? (catalog?.sort_fields[0] ?? ''),
        direction: direction as RuleSort['direction'],
      }),
    )
  }

  // ------------------------------------------------------------------ save

  const handleSave = async (): Promise<void> => {
    if (catalog === null || saving) return
    if (mode === 'create' && !nameValid) return
    setSaving(true)
    setNodeErrors({})
    setSnackbar(null)
    const rules = serialize(tree)
    try {
      if (mode === 'create') {
        const created = await apiFetch<PlaylistOut>('/playlists', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ name: trimmedName, is_smart: true, rules }),
        })
        window.dispatchEvent(new CustomEvent(PLAYLISTS_CHANGED_EVENT))
        onSaved(created.id)
      } else {
        if (playlistId === undefined) return
        await apiFetch(`/playlists/${playlistId}`, {
          method: 'PATCH',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ rules }),
        })
        window.dispatchEvent(new CustomEvent(PLAYLISTS_CHANGED_EVENT))
        onSaved(playlistId)
      }
    } catch (err) {
      if (err instanceof ValidationErrors) {
        // D5: node-shaped inputs highlight their node; everything else
        // lands in one Snackbar. The modal stays open (fixable in place).
        const errors: Record<string, string> = {}
        const others: string[] = []
        for (const entry of err.detail) {
          if (isRuleNodeInput(entry.input)) {
            const nodeId = findNodeByPayload(tree, entry.input)
            if (nodeId !== null && errors[nodeId] === undefined) {
              errors[nodeId] = entry.msg
            } else {
              // Node-shaped but unmatched (e.g. the root-shaped
              // limit-requires-sort input — the root has no id): its msg
              // must still reach the user.
              others.push(entry.msg)
            }
          } else {
            others.push(entry.msg)
          }
        }
        setNodeErrors(errors)
        if (others.length > 0) setSnackbar(others.join('\n'))
      } else {
        setSnackbar(catalogFailureMessage(err))
      }
    } finally {
      setSaving(false)
    }
  }

  // -------------------------------------------------------------- rendering

  const renderLeaf = (leaf: LeafRule, depth: number): JSX.Element => {
    const entry = catalog?.fields.find((f) => f.field === leaf.field)
    const operators = entry?.operators ?? []
    const kind = entry?.value_kind ?? 'text'
    const error = nodeErrors[leaf.id]
    const nodeIssues = issues.filter((i) => i.nodeId === leaf.id)
    return (
      <Box
        data-testid="rule-leaf-row"
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          ml: (depth - 2) * 3,
          my: 0.5,
          p: 0.5,
          ...(error !== undefined && {
            border: '1px solid',
            borderColor: 'error.main',
            borderRadius: 1,
          }),
        }}
      >
        <Select
          size="small"
          displayEmpty
          SelectDisplayProps={{ 'aria-label': 'rule field' }}
          value={leaf.field}
          onChange={(e: SelectChangeEvent<string>) => changeLeafField(leaf.id, e.target.value)}
        >
          {(catalog?.fields ?? []).map((f) => (
            <MenuItem key={f.field} value={f.field}>
              {f.field}
            </MenuItem>
          ))}
        </Select>
        <Select
          size="small"
          displayEmpty
          SelectDisplayProps={{ 'aria-label': 'rule operator' }}
          value={leaf.op}
          onChange={(e: SelectChangeEvent<string>) => changeLeafOp(leaf.id, e.target.value)}
        >
          {operators.map((op) => (
            <MenuItem key={op} value={op}>
              {op}
            </MenuItem>
          ))}
        </Select>
        {kind === 'date' ? (
          <TextField
            size="small"
            type="datetime-local"
            value={dateDisplays[leaf.id] ?? ''}
            onChange={(e) => changeLeafDate(leaf.id, e.target.value)}
            inputProps={{ 'aria-label': 'rule value' }}
          />
        ) : kind === 'rating' || kind === 'count' || kind === 'duration' ? (
          <TextField
            size="small"
            type="number"
            value={typeof leaf.value === 'number' ? String(leaf.value) : ''}
            onChange={(e) => changeLeafNumber(leaf.id, e.target.value)}
            inputProps={{
              'aria-label': 'rule value',
              min: kind === 'rating' ? catalog?.bounds.rating_min : 0,
              max: kind === 'rating' ? catalog?.bounds.rating_max : undefined,
              step: 1,
            }}
          />
        ) : (
          <TextField
            size="small"
            type="text"
            value={typeof leaf.value === 'string' ? leaf.value : String(leaf.value)}
            onChange={(e) => changeLeafValue(leaf.id, e.target.value)}
            inputProps={{ 'aria-label': 'rule value' }}
          />
        )}
        <IconButton size="small" aria-label="remove condition" onClick={() => removeNode(leaf.id)}>
          <DeleteOutlineIcon fontSize="small" />
        </IconButton>
        <Box sx={{ flex: 1 }}>
          {nodeIssues.map((issue, i) => (
            <Typography key={i} variant="caption" color="error" display="block">
              {issue.message}
            </Typography>
          ))}
          {error !== undefined && <Alert severity="error">{error}</Alert>}
        </Box>
      </Box>
    )
  }

  const renderGroup = (group: RuleGroup, depth: number): JSX.Element => {
    const error = nodeErrors[group.id]
    const nodeIssues = issues.filter((i) => i.nodeId === group.id)
    const addConditionDisabled =
      group.conditions.length >= (catalog?.bounds.max_group_children ?? Infinity) ||
      totalLeaves >= (catalog?.bounds.max_leaves ?? Infinity)
    const addGroupDisabled = depth >= (catalog?.bounds.max_depth ?? Infinity)
    return (
      <Box
        data-testid="rule-group-row"
        sx={{
          ml: (depth - 2) * 3,
          my: 0.5,
          p: 0.5,
          borderLeft: '3px solid',
          borderColor: 'divider',
          ...(error !== undefined && {
            border: '1px solid',
            borderColor: 'error.main',
            borderRadius: 1,
          }),
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <ToggleButtonGroup exclusive size="small" value={group.logic}>
            {(catalog?.logics ?? []).map((logic) => (
              <ToggleButton
                key={logic}
                value={logic}
                aria-label={`group logic ${logic}`}
                onClick={() => setNodeLogic(group.id, logic as RuleLogic)}
              >
                {logic}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          <Button
            size="small"
            aria-label="add condition"
            disabled={addConditionDisabled}
            onClick={() => addConditionTo(group.id)}
          >
            Add condition
          </Button>
          <Button
            size="small"
            aria-label="add group"
            disabled={addGroupDisabled}
            onClick={() => addGroupTo(group.id)}
          >
            Add group
          </Button>
          <IconButton
            size="small"
            aria-label="remove group"
            onClick={() => removeNode(group.id)}
          >
            <DeleteOutlineIcon fontSize="small" />
          </IconButton>
        </Box>
        {nodeIssues.map((issue, i) => (
          <Typography key={i} variant="caption" color="error" display="block">
            {issue.message}
          </Typography>
        ))}
        {error !== undefined && <Alert severity="error">{error}</Alert>}
        {group.conditions.map((child) =>
          isGroupLike(child) ? renderGroup(child, depth + 1) : renderLeaf(child, depth + 1),
        )}
      </Box>
    )
  }

  const rootIssues = issues.filter((i) => i.nodeId === ROOT_NODE_ID)
  const rootAddConditionDisabled =
    tree.conditions.length >= (catalog?.bounds.max_group_children ?? Infinity) ||
    totalLeaves >= (catalog?.bounds.max_leaves ?? Infinity)
  const rootAddGroupDisabled = 1 >= (catalog?.bounds.max_depth ?? Infinity)

  return (
    <>
      <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
        <DialogTitle>{mode === 'create' ? 'New Smart Playlist' : 'Edit Rules'}</DialogTitle>
        <DialogContent>
          {loadError !== null ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              <Alert severity="error">{loadError}</Alert>
              <Box>
                <Button
                  variant="outlined"
                  aria-label="retry rule catalog"
                  onClick={() => setRetryNonce((n) => n + 1)}
                >
                  Retry
                </Button>
              </Box>
            </Box>
          ) : catalog === null ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1, py: 2 }}>
              <Typography variant="body2">Loading rule catalog…</Typography>
              <Skeleton variant="rounded" height={40} />
              <Skeleton variant="rounded" height={40} />
            </Box>
          ) : (
            <>
              {mode === 'create' && (
                <TextField
                  fullWidth
                  margin="dense"
                  label="Name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  inputProps={{ 'aria-label': 'playlist name' }}
                  error={name !== '' && !nameValid}
                  helperText={
                    name !== '' && !nameValid ? `Name must be ${NAME_MIN}–${NAME_MAX} characters` : ''
                  }
                />
              )}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 1 }}>
                <Typography variant="subtitle2">Match</Typography>
                <ToggleButtonGroup exclusive size="small" value={tree.logic}>
                  {catalog.logics.map((logic) => (
                    <ToggleButton
                      key={logic}
                      value={logic}
                      onClick={() => setRootLogic(logic as RuleLogic)}
                    >
                      {`Match ${logic}`}
                    </ToggleButton>
                  ))}
                </ToggleButtonGroup>
              </Box>
              {rootIssues.map((issue, i) => (
                <Typography key={i} variant="caption" color="error" display="block">
                  {issue.message}
                </Typography>
              ))}
              {issues.length > 0 && (
                <Typography variant="body2" color="error" data-testid="rules-issue-summary">
                  {issues.length} validation issue{issues.length === 1 ? '' : 's'}
                </Typography>
              )}
              <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
                <Button
                  size="small"
                  aria-label="add condition"
                  disabled={rootAddConditionDisabled}
                  onClick={() => addConditionTo(ROOT_NODE_ID)}
                >
                  Add condition
                </Button>
                <Button
                  size="small"
                  aria-label="add group"
                  disabled={rootAddGroupDisabled}
                  onClick={() => addGroupTo(ROOT_NODE_ID)}
                >
                  Add group
                </Button>
              </Box>
              {tree.conditions.map((node) =>
                isGroupLike(node) ? renderGroup(node, 2) : renderLeaf(node, 2),
              )}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 2 }}>
                <TextField
                  size="small"
                  type="number"
                  label="Limit"
                  value={tree.limit === null ? '' : String(tree.limit)}
                  onChange={(e) => changeLimit(e.target.value)}
                  inputProps={{
                    'aria-label': 'rule limit',
                    min: catalog.bounds.min_limit,
                    max: catalog.bounds.max_limit,
                    step: 1,
                  }}
                />
                <Select
                  size="small"
                  displayEmpty
                  SelectDisplayProps={{ 'aria-label': 'rule sort field' }}
                  value={tree.sort?.field ?? ''}
                  onChange={(e: SelectChangeEvent<string>) => changeSortField(e.target.value)}
                >
                  {catalog.sort_fields.map((field) => (
                    <MenuItem key={field} value={field}>
                      {field}
                    </MenuItem>
                  ))}
                </Select>
                <Select
                  size="small"
                  displayEmpty
                  SelectDisplayProps={{ 'aria-label': 'rule sort direction' }}
                  value={tree.sort?.direction ?? ''}
                  onChange={(e: SelectChangeEvent<string>) => changeSortDirection(e.target.value)}
                >
                  {(['asc', 'desc'] as const).map((direction) => (
                    <MenuItem key={direction} value={direction}>
                      {direction}
                    </MenuItem>
                  ))}
                </Select>
              </Box>
            </>
          )}
        </DialogContent>
        <DialogActions>
          <Button aria-label="cancel rules" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="contained"
            aria-label="save rules"
            disabled={
              catalog === null ||
              loadError !== null ||
              saving ||
              hasNonFiniteNumbers(tree) ||
              (mode === 'create' && !nameValid)
            }
            onClick={() => void handleSave()}
          >
            Save
          </Button>
        </DialogActions>
      </Dialog>
      <Snackbar
        open={snackbar !== null}
        autoHideDuration={6000}
        onClose={() => setSnackbar(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert severity="error">{snackbar ?? ''}</Alert>
      </Snackbar>
    </>
  )
}

export default RuleEditorDialog
