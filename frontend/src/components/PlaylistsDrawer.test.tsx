import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter, useLocation } from 'react-router-dom'
import PlaylistsDrawer from './PlaylistsDrawer'
import { resetRuleFieldsCatalog } from '../lib/catalog'
import { stubFetch } from '../test/fetch-stub'
import type { FetchCall, StubResponse } from '../test/fetch-stub'
import { cloneRuleFieldsFixture } from '../test/rule-fields.fixture'
import { playlistsList } from '../test/fixtures'
import type { PlaylistOut, SmartRules } from '../lib/types'

// Unit-05 step 3 (criterion 5, vitest half): the drawer's Smart/Static
// sections — one GET /playlists split by is_smart, name + track_count per
// entry, create/rename/delete round trips with refetch-after-mutation, the
// blank-name client gate (NO request), the failed-POST snackbar (no
// refetch), and the `sonduit:playlists-changed` refresh seam.
// Unit-06 step 3 (criteria 9-12, vitest half of the wiring): the smart New
// opens the RuleEditorDialog (create mode — the U5 disabled placeholder is
// gone), the smart entry's overflow gains 'Edit rules' (smart entries ONLY)
// which preloads via ONE GET /playlists/{id} and a fetch failure surfaces
// through the shared Snackbar — with exactly ONE list refetch after the
// dialog's own save (the dialog is the seam's third publisher; the drawer
// never double-dispatches).

const NOW = '2026-10-27T14:13:37.261359Z'

// The stored D1 rules on the smart fixture entry (id 7) — the edit preload
// source, in the frozen grammar's exact shape.
const SMART_RULES: SmartRules = {
  logic: 'ALL',
  conditions: [{ field: 'rating', op: '>=', value: 60 }],
  limit: 10,
  sort: { field: 'rating', direction: 'desc' },
}

// The shared fixture (one static "Road Trip") extended LOCALLY to the two
// static + one smart shape this file needs — src/test/fixtures.ts is frozen.
const PLAYLISTS_FIXTURE: PlaylistOut[] = [
  ...playlistsList,
  { id: 2, name: 'Chill', is_smart: false, track_count: 3, created_at: NOW, updated_at: NOW },
  { id: 7, name: 'High Energy', is_smart: true, track_count: 12, created_at: NOW, updated_at: NOW },
]

interface StubState {
  // The list the GET serves — mutated by the simulated server in respond()
  // so a post-mutation refetch reflects the server state (track_count is
  // refetch truth, never component bookkeeping).
  list: PlaylistOut[]
  create: StubResponse | null // null → 201 with a freshly built PlaylistOut
  rename: StubResponse
  remove: StubResponse
  // GET /playlists/{id} (the Edit-rules preload): null → built from the
  // list entry (smart entries carry SMART_RULES), override for failures.
  detail: StubResponse | null
  // GET /playlists/rule-fields (the dialog's catalog, module-cached —
  // resetRuleFieldsCatalog() in beforeEach keeps tests independent).
  ruleFields: StubResponse
  // PATCH /playlists/{id} with a {rules} body (the dialog's edit save).
  patchRules: StubResponse
}

function makeStub(overrides: Partial<StubState> = {}) {
  const state: StubState = {
    list: [...PLAYLISTS_FIXTURE],
    create: null,
    rename: { status: 200, body: {} },
    remove: { status: 204, body: undefined },
    detail: null,
    ruleFields: { status: 200, body: cloneRuleFieldsFixture() },
    patchRules: { status: 200, body: {} },
    ...overrides,
  }
  let nextId = 100
  const { calls } = stubFetch((url, callIndex) => {
    const call = calls[callIndex]
    const method = call?.init.method ?? 'GET'
    if (url === '/api/playlists/rule-fields' && method === 'GET') {
      return state.ruleFields
    }
    if (url === '/api/playlists') {
      if (method === 'POST') {
        if (state.create !== null) {
          return state.create
        }
        const body = JSON.parse(String(call?.init.body)) as {
          name: string
          is_smart: boolean
        }
        const created: PlaylistOut = {
          id: nextId++,
          name: body.name,
          is_smart: body.is_smart,
          track_count: 0,
          created_at: NOW,
          updated_at: NOW,
        }
        state.list = [...state.list, created]
        return { status: 201, body: created }
      }
      return { status: 200, body: state.list }
    }
    const match = /^\/api\/playlists\/(\d+)$/.exec(url)
    if (match !== null && call !== undefined) {
      const id = Number(match[1])
      if (method === 'GET') {
        if (state.detail !== null) {
          return state.detail
        }
        const entry = state.list.find((p) => p.id === id)
        if (entry === undefined) {
          return { status: 404, body: { error: { type: 'not_found', detail: url } } }
        }
        return {
          status: 200,
          body: { ...entry, ...(entry.is_smart ? { rules: SMART_RULES } : {}) },
        }
      }
      if (method === 'PATCH') {
        const body = JSON.parse(String(call.init.body)) as { name?: string; rules?: unknown }
        if (body.rules !== undefined) {
          return state.patchRules
        }
        state.list = state.list.map((p) => (p.id === id ? { ...p, name: body.name ?? p.name } : p))
        return state.rename
      }
      if (method === 'DELETE') {
        state.list = state.list.filter((p) => p.id !== id)
        return state.remove
      }
    }
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  return { calls, state }
}

const getCalls = (calls: FetchCall[]) =>
  calls.filter((call) => call.url === '/api/playlists' && (call.init.method ?? 'GET') === 'GET')
const postCalls = (calls: FetchCall[]) =>
  calls.filter((call) => call.url === '/api/playlists' && call.init.method === 'POST')
const methodCalls = (calls: FetchCall[], method: string) =>
  calls.filter((call) => call.init.method === method)

function LocationDisplay() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname}</div>
}

function renderDrawer() {
  return render(
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter>
        <PlaylistsDrawer />
        <LocationDisplay />
      </MemoryRouter>
    </ThemeProvider>,
  )
}

// The rule-fields catalog is a module singleton (lib/catalog.ts) — reset it
// per test so each dialog open is observed as its own fetch.
beforeEach(() => {
  resetRuleFieldsCatalog()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.location.hash = ''
})

// Criterion 5 (sections half) + the entry row: one GET, split by is_smart,
// name + track_count each, smart's New is the unit-06 placeholder.
describe('PlaylistsDrawer — sections + entries (one GET, client-side split)', () => {
  it('issues one GET /playlists and renders both sections with name + track_count', async () => {
    const { calls } = makeStub()
    renderDrawer()

    expect(await screen.findByText('Road Trip')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Static Playlists' })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Smart Playlists' })).toBeInTheDocument()
    expect(getCalls(calls)).toHaveLength(1)

    const staticList = screen.getByRole('list', { name: 'static playlists' })
    const smartList = screen.getByRole('list', { name: 'smart playlists' })
    expect(within(staticList).getByText('Road Trip')).toBeInTheDocument()
    expect(within(staticList).getByText('Chill')).toBeInTheDocument()
    expect(within(staticList).queryByText('High Energy')).toBeNull()
    expect(within(smartList).getByText('High Energy')).toBeInTheDocument()
    expect(within(smartList).queryByText('Chill')).toBeNull()

    // name + track_count on every entry row.
    expect(within(staticList).getByText('0 tracks')).toBeInTheDocument()
    expect(within(staticList).getByText('3 tracks')).toBeInTheDocument()
    expect(within(smartList).getByText('12 tracks')).toBeInTheDocument()

    // Unit-06 step 3 (the U5 placeholder is gone): smart's New is a live
    // affordance — enabled, and closed (no dialog until clicked).
    const smartNew = screen.getByRole('button', { name: 'new smart playlist' })
    expect(smartNew).toBeEnabled()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('entry click navigates to /playlists/{id}', async () => {
    makeStub()
    renderDrawer()
    const entry = await screen.findByTestId('playlist-entry-1')
    // The ListItem is a wrapper — the click target is the ListItemButton
    // (exact name: the row's overflow IconButton is also a button here).
    await userEvent.click(within(entry).getByRole('button', { name: 'Road Trip 0 tracks' }))
    expect(screen.getByTestId('location').textContent).toBe('/playlists/1')
  })

  it('highlights the entry whose id matches the current #/playlists/{id}', async () => {
    makeStub()
    window.location.hash = '#/playlists/2'
    renderDrawer()
    await screen.findByText('Chill')
    expect(
      within(screen.getByTestId('playlist-entry-2')).getByRole('button', {
        name: 'Chill 3 tracks',
      }),
    ).toHaveClass('Mui-selected')
    expect(
      within(screen.getByTestId('playlist-entry-1')).getByRole('button', {
        name: 'Road Trip 0 tracks',
      }),
    ).not.toHaveClass('Mui-selected')
  })
})

// Criterion 5 (vitest half): the create dialog + the blank-name gate — a
// blank (or typing-then-clearing) name NEVER issues a request; a valid name
// issues exactly one POST with the frozen body, then the list refetches.
describe('PlaylistsDrawer — create (client gate + one POST + refetch)', () => {
  it('blank name keeps Create disabled and issues no POST; valid name POSTs once then refetches', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('Road Trip')

    await userEvent.click(screen.getByRole('button', { name: 'new static playlist' }))
    const dialog = await screen.findByRole('dialog')
    const nameField = within(dialog).getByRole('textbox', { name: 'playlist name' })
    const create = within(dialog).getByRole('button', { name: 'Create' })

    expect(create).toBeDisabled()
    await userEvent.type(nameField, '   ')
    expect(create).toBeDisabled()
    await userEvent.clear(nameField)
    await userEvent.type(nameField, 'Road Trip')
    expect(create).toBeEnabled()
    await userEvent.clear(nameField) // typing-then-clearing…
    expect(create).toBeDisabled()
    expect(postCalls(calls)).toHaveLength(0) // …issued NO request

    await userEvent.type(nameField, 'Road Trip')
    await userEvent.click(create)
    await waitFor(() => expect(postCalls(calls)).toHaveLength(1))
    const post = postCalls(calls)[0]
    expect(post?.url).toBe('/api/playlists')
    expect(post?.init.body).toBe('{"name":"Road Trip","is_smart":false}')
    // Refetch after the mutation (no local bookkeeping).
    await waitFor(() => expect(getCalls(calls)).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(postCalls(calls)).toHaveLength(1)
  })
})

// Criterion 5 (rename/delete halves): PATCH {name} / confirm-then-DELETE,
// each followed by a refetch.
describe('PlaylistsDrawer — overflow menu (rename + delete)', () => {
  it('rename PATCHes {"name":"Road Trip 2"} and refetches', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('Road Trip')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions Road Trip' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }))
    const dialog = await screen.findByRole('dialog')
    const nameField = within(dialog).getByRole('textbox', { name: 'playlist name' })
    expect(nameField).toHaveValue('Road Trip') // prefilled
    await userEvent.clear(nameField)
    await userEvent.type(nameField, 'Road Trip 2')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(methodCalls(calls, 'PATCH')).toHaveLength(1))
    const patch = methodCalls(calls, 'PATCH')[0]
    expect(patch?.url).toBe('/api/playlists/1')
    expect(patch?.init.body).toBe('{"name":"Road Trip 2"}')
    await waitFor(() => expect(getCalls(calls)).toHaveLength(2))
    expect(await screen.findByText('Road Trip 2')).toBeInTheDocument()
  })

  it('delete goes through the confirm dialog, DELETEs, and refetches (entry gone)', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('Chill')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions Chill' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toBeInTheDocument() // the confirm dialog gates the DELETE
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(methodCalls(calls, 'DELETE')).toHaveLength(1))
    expect(methodCalls(calls, 'DELETE')[0]?.url).toBe('/api/playlists/2')
    await waitFor(() => expect(getCalls(calls)).toHaveLength(2))
    await waitFor(() => expect(screen.queryByText('Chill')).toBeNull())
  })

  it('smart entries carry the same overflow menu (Rename + Delete — backend allows both kinds)', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('High Energy')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions High Energy' }))
    expect(await screen.findByRole('menuitem', { name: 'Rename' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Delete' })).toBeInTheDocument()
    // Opening the menu mutates nothing.
    expect(methodCalls(calls, 'PATCH')).toHaveLength(0)
    expect(methodCalls(calls, 'DELETE')).toHaveLength(0)
  })
})

// The error model: a failed POST surfaces the structured `detail` in an
// error Snackbar — and does NOT refetch (the seam fires on success only).
describe('PlaylistsDrawer — error surfacing', () => {
  it('a 500 structured POST failure shows the detail in the Snackbar and does not refetch', async () => {
    const { calls } = makeStub({
      create: {
        status: 500,
        body: { error: { type: 'db_error', detail: 'disk exploded' } },
      },
    })
    renderDrawer()
    await screen.findByText('Road Trip')

    await userEvent.click(screen.getByRole('button', { name: 'new static playlist' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'playlist name' }), 'Broken One')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create' }))

    // Observation note: on failure the create dialog stays open (the typed
    // name is preserved for retry) — the open Modal aria-hides the sibling
    // drawer, so the Snackbar is observed by text + the severity class
    // rather than byRole('alert').
    const message = await screen.findByText('disk exploded')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(postCalls(calls)).toHaveLength(1)
    expect(getCalls(calls)).toHaveLength(1) // list NOT refetched on failure
  })

  it('a standard pydantic 422 (ValidationErrors) shows the generic line', async () => {
    const { calls } = makeStub({
      create: {
        status: 422,
        body: {
          detail: [
            { type: 'string_too_short', loc: ['body', 'name'], msg: 'String should have at least 1 character', input: '' },
          ],
        },
      },
    })
    renderDrawer()
    await screen.findByText('Road Trip')

    await userEvent.click(screen.getByRole('button', { name: 'new static playlist' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'playlist name' }), 'x')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create' }))

    const message = await screen.findByText('Playlist action failed')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(getCalls(calls)).toHaveLength(1) // still no refetch
  })
})

// Unit-06 step 3 (criteria 9–12 vitest half): the smart wiring — the Smart
// section's New opens the catalog-driven dialog (create mode); 'Edit rules'
// is in the overflow menu of SMART entries ONLY; the preload is ONE
// GET /playlists/{id}; a preload failure is a Snackbar, not a dialog; and
// after the dialog's own edit-save success the list refetches EXACTLY once
// (the dialog dispatches PLAYLISTS_CHANGED_EVENT itself — invariant 28's
// seam, never double-dispatched here).
describe('PlaylistsDrawer — smart wiring: New / Edit rules (unit-06)', () => {
  const ruleFieldBox = () => screen.getByRole('combobox', { name: 'rule field' })

  it('smart New opens the rule editor (create mode) — catalog fetched, no list mutation', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('High Energy')

    await userEvent.click(screen.getByRole('button', { name: 'new smart playlist' }))
    const dialog = await screen.findByRole('dialog')
    expect(await screen.findByText('New Smart Playlist')).toBeInTheDocument()
    // Create mode: the name field + the catalog-driven controls.
    expect(within(dialog).getByRole('textbox', { name: 'playlist name' })).toBeInTheDocument()
    await waitFor(() => expect(ruleFieldBox()).toBeInTheDocument())
    const ruleFields = calls.filter((call) => call.url === '/api/playlists/rule-fields')
    expect(ruleFields).toHaveLength(1)
    // Opening the editor mutates nothing.
    expect(postCalls(calls)).toHaveLength(0)
    expect(methodCalls(calls, 'PATCH')).toHaveLength(0)
    expect(getCalls(calls)).toHaveLength(1) // no seam dispatch either
  })

  it("'Edit rules' is on smart entries ONLY (static keeps Rename/Delete)", async () => {
    makeStub()
    renderDrawer()
    await screen.findByText('Road Trip')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions Road Trip' }))
    expect(await screen.findByRole('menuitem', { name: 'Rename' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Delete' })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'Edit rules' })).toBeNull()

    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions High Energy' }))
    expect(await screen.findByRole('menuitem', { name: 'Edit rules' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Rename' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Delete' })).toBeInTheDocument()
  })

  it('Edit rules preloads from ONE GET /playlists/{id} — the stored rules in the controls', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('High Energy')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions High Energy' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Edit rules' }))

    const dialog = await screen.findByRole('dialog')
    expect(await screen.findByText('Edit Rules')).toBeInTheDocument()
    const detailCalls = calls.filter(
      (call) => /^\/api\/playlists\/7$/.test(call.url) && (call.init.method ?? 'GET') === 'GET',
    )
    expect(detailCalls).toHaveLength(1) // ONE detail GET for the preload

    // Preloaded leaf + root section, verbatim from SMART_RULES.
    await waitFor(() => expect(ruleFieldBox()).toBeInTheDocument())
    expect(within(dialog).getByRole('combobox', { name: 'rule operator' })).toHaveTextContent('>=')
    expect(within(dialog).getByRole('spinbutton', { name: 'rule value' })).toHaveValue(60)
    expect(within(dialog).getByRole('spinbutton', { name: 'rule limit' })).toHaveValue(10)
    expect(
      within(dialog).getByRole('combobox', { name: 'rule sort field' }),
    ).toHaveTextContent('rating')
    expect(
      within(dialog).getByRole('combobox', { name: 'rule sort direction' }),
    ).toHaveTextContent('desc')
    // Edit mode writes nothing until Save.
    expect(methodCalls(calls, 'PATCH')).toHaveLength(0)
  })

  it('a failed Edit-rules preload shows the Snackbar and never opens the dialog', async () => {
    const { calls } = makeStub({
      detail: {
        status: 500,
        body: { error: { type: 'db_error', detail: 'detail exploded' } },
      },
    })
    renderDrawer()
    await screen.findByText('High Energy')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions High Energy' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Edit rules' }))

    const message = await screen.findByText('detail exploded')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(calls.filter((call) => call.url === '/api/playlists/rule-fields')).toHaveLength(0)
  })

  it('the dialog dispatches the seam itself — the list refetches EXACTLY once after an edit save', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('High Energy')

    await userEvent.click(screen.getByRole('button', { name: 'playlist actions High Energy' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Edit rules' }))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(ruleFieldBox()).toBeInTheDocument())

    await userEvent.click(within(dialog).getByRole('button', { name: 'save rules' }))
    await waitFor(() => expect(methodCalls(calls, 'PATCH')).toHaveLength(1))
    const patch = methodCalls(calls, 'PATCH')[0]
    expect(patch?.url).toBe('/api/playlists/7')
    // The dialog's own serialize → the frozen D1 body (ids stripped).
    expect(patch?.init.body).toBe(
      '{"rules":{"logic":"ALL","conditions":[{"field":"rating","op":">=","value":60}],"limit":10,"sort":{"field":"rating","direction":"desc"}}}',
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull()) // onSaved closed it
    // The dialog dispatched PLAYLISTS_CHANGED_EVENT; the drawer's listener
    // refetched — exactly ONE extra list GET (no second dispatch here).
    await waitFor(() => expect(getCalls(calls)).toHaveLength(2))
    expect(postCalls(calls)).toHaveLength(0)
  })
})

// The frozen cross-component seam: `sonduit:playlists-changed` triggers a
// refetch (step 5's context menu dispatches the same event).
describe('PlaylistsDrawer — sonduit:playlists-changed seam', () => {
  it('the external event refetches the list', async () => {
    const { calls } = makeStub()
    renderDrawer()
    await screen.findByText('Road Trip')
    expect(getCalls(calls)).toHaveLength(1)

    await act(async () => {
      window.dispatchEvent(new CustomEvent('sonduit:playlists-changed'))
    })
    await waitFor(() => expect(getCalls(calls)).toHaveLength(2))
  })
})
