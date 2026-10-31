import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { RuleEditorDialog } from './RuleEditorDialog'
import type { RuleEditorDialogProps } from './RuleEditorDialog'
import { PLAYLISTS_CHANGED_EVENT } from './PlaylistsDrawer'
import { resetRuleFieldsCatalog } from '../lib/catalog'
import { stubFetch } from '../test/fetch-stub'
import type { FetchCall, StubResponse } from '../test/fetch-stub'
import { cloneRuleFieldsFixture, ruleFieldsFixture } from '../test/rule-fields.fixture'
import type { PlaylistOut, SmartRules } from '../lib/types'

// Unit-06 step 2 (criteria 7-8, vitest half): the catalog-driven rule editor
// — every control renders from the fixture catalog (fields, per-field
// operators, value kinds, sort_fields, logics, bounds); bound-gated
// affordances disable at max_depth / max_group_children / max_leaves; the
// limit-without-sort clientValidate issue renders inline and clears with a
// sort; the root logic toggle preserves children; a captured grammar 422
// highlights exactly the `input`-matching node (role=alert, modal stays
// open) and non-node entries land in one Snackbar; save is ONE POST
// {name, is_smart: true, rules} / PATCH {rules} with the
// PLAYLISTS_CHANGED_EVENT dispatch; Cancel writes nothing.
// Guards: intent 4 D5 (editor model, 422-by-input addressing).

const NOW = '2026-10-27T14:13:37.261359Z'

interface StubState {
  catalog: () => StubResponse
  create: StubResponse
  patch: StubResponse
}

function makeStub(overrides: Partial<StubState> = {}) {
  const state: StubState = {
    catalog: () => ({ status: 200, body: cloneRuleFieldsFixture() }),
    create: {
      status: 201,
      body: {
        id: 9,
        name: 'Top Rated',
        is_smart: true,
        track_count: 0,
        created_at: NOW,
        updated_at: NOW,
      } satisfies PlaylistOut,
    },
    patch: { status: 200, body: {} },
    ...overrides,
  }
  const { calls } = stubFetch((url, callIndex) => {
    const call = calls[callIndex]
    const method = call?.init.method ?? 'GET'
    if (url === '/api/playlists/rule-fields' && method === 'GET') return state.catalog()
    if (url === '/api/playlists' && method === 'POST') return state.create
    if (/^\/api\/playlists\/\d+$/.test(url) && method === 'PATCH') return state.patch
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  return { calls }
}

const catalogCalls = (calls: FetchCall[]) =>
  calls.filter((c) => c.url === '/api/playlists/rule-fields')
const postCalls = (calls: FetchCall[]) =>
  calls.filter((c) => c.url === '/api/playlists' && c.init.method === 'POST')
const patchCalls = (calls: FetchCall[]) =>
  calls.filter((c) => /^\/api\/playlists\/\d+$/.test(c.url) && c.init.method === 'PATCH')

function renderEditor(
  props: Partial<RuleEditorDialogProps> & Pick<RuleEditorDialogProps, 'mode'>,
) {
  const onClose = vi.fn()
  const onSaved = vi.fn()
  const utils = render(
    <ThemeProvider theme={createTheme()}>
      <RuleEditorDialog open onClose={onClose} onSaved={onSaved} {...props} />
    </ThemeProvider>,
  )
  return { ...utils, onClose, onSaved }
}

async function openEditor(
  props: Partial<RuleEditorDialogProps> & Pick<RuleEditorDialogProps, 'mode'>,
) {
  const utils = renderEditor(props)
  // Catalog loaded + tree seeded: at least one field Select is on screen
  // (getAllByRole — preloaded trees hold several same-named comboboxes).
  await waitFor(() =>
    expect(screen.getAllByRole('combobox', { name: 'rule field' }).length).toBeGreaterThan(0),
  )
  return utils
}

async function optionNamesOn(combobox: HTMLElement): Promise<string[]> {
  await userEvent.click(combobox)
  const listbox = await screen.findByRole('listbox')
  const names = within(listbox).getAllByRole('option').map((o) => o.textContent ?? '')
  await userEvent.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('listbox')).toBeNull())
  return names
}

async function chooseOption(combobox: HTMLElement, optionName: string): Promise<void> {
  await userEvent.click(combobox)
  const listbox = await screen.findByRole('listbox')
  await userEvent.click(within(listbox).getByRole('option', { name: optionName }))
  await waitFor(() => expect(screen.queryByRole('listbox')).toBeNull())
}

const fieldBox = () => screen.getByRole('combobox', { name: 'rule field' })
const opBox = () => screen.getByRole('combobox', { name: 'rule operator' })

const playCountLeaf = { field: 'play_count', op: '>', value: 1 }

beforeEach(() => {
  resetRuleFieldsCatalog()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// ------------------------------------------------- criterion 7: catalog-driven

describe('RuleEditorDialog — catalog-driven rendering (criterion 7)', () => {
  it('fetches the catalog on open and renders every control from it', async () => {
    const { calls } = makeStub()
    await openEditor({ mode: 'create' })
    expect(catalogCalls(calls)).toHaveLength(1)
    // The root logic toggle's accessible names derive from catalog.logics.
    expect(screen.getByRole('button', { name: 'Match ALL' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Match ANY' })).toBeInTheDocument()
    // Sort controls exist with the frozen accessible names.
    expect(screen.getByRole('combobox', { name: 'rule sort field' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'rule sort direction' })).toBeInTheDocument()
    // Limit input carries the catalog bounds as min/max.
    const limit = screen.getByRole('spinbutton', { name: 'rule limit' })
    expect(limit).toHaveAttribute('min', String(ruleFieldsFixture.bounds.min_limit))
    expect(limit).toHaveAttribute('max', String(ruleFieldsFixture.bounds.max_limit))
  })

  it('field Select lists exactly the 11 fixture fields; op Select lists exactly THAT field operators', async () => {
    makeStub()
    await openEditor({ mode: 'create' })

    expect(await optionNamesOn(fieldBox())).toEqual(
      ruleFieldsFixture.fields.map((f) => f.field),
    )

    await chooseOption(fieldBox(), 'rating')
    expect(await optionNamesOn(opBox())).toEqual(['=', '!=', '<', '<=', '>', '>='])

    await chooseOption(fieldBox(), 'provider')
    expect(await optionNamesOn(opBox())).toEqual(['='])

    await chooseOption(fieldBox(), 'date_added')
    expect(await optionNamesOn(opBox())).toEqual(['<', '<=', '>', '>='])
  })

  it('value input kind follows the catalog value_kind (date -> datetime-local, rating -> number)', async () => {
    makeStub()
    await openEditor({ mode: 'create' })

    await chooseOption(fieldBox(), 'rating')
    expect(screen.getByRole('spinbutton', { name: 'rule value' })).toBeInTheDocument()

    await chooseOption(fieldBox(), 'title')
    const text = screen.getByRole('textbox', { name: 'rule value' })
    expect(text).toHaveAttribute('type', 'text')

    await chooseOption(fieldBox(), 'date_added')
    // jsdom assigns no ARIA role to input[type=datetime-local] — the label
    // (the frozen aria-label) is the stable handle.
    const date = screen.getByLabelText('rule value')
    expect(date).toHaveAttribute('type', 'datetime-local')
  })

  it('sort field Select lists exactly catalog.sort_fields and direction lists asc/desc', async () => {
    makeStub()
    await openEditor({ mode: 'create' })
    expect(await optionNamesOn(screen.getByRole('combobox', { name: 'rule sort field' }))).toEqual(
      ruleFieldsFixture.sort_fields,
    )
    expect(
      await optionNamesOn(screen.getByRole('combobox', { name: 'rule sort direction' })),
    ).toEqual(['asc', 'desc'])
  })
})

// ------------------------------------------------------ criterion 7: gating

describe('RuleEditorDialog — bound-gated affordances (criterion 7)', () => {
  it('add group is enabled while nesting below max_depth and disabled at depth 5', async () => {
    makeStub()
    await openEditor({ mode: 'create' })
    const addGroup = () => screen.getAllByRole('button', { name: 'add group' })

    // root(1) -> g(2) -> g(3): each deepest container still enabled; the
    // fourth click lands the deepest group at depth 5.
    for (let i = 0; i < 3; i += 1) {
      expect(addGroup().at(-1)).toBeEnabled()
      await userEvent.click(addGroup().at(-1)!)
    }
    expect(addGroup().at(-1)).toBeEnabled() // depth 4: its group would land at 5
    await userEvent.click(addGroup().at(-1)!)
    // Deepest container now at depth 5 === max_depth: disabled; its parent
    // (depth 4) remains enabled.
    expect(addGroup().at(-1)).toBeDisabled()
    expect(addGroup().at(-2)).toBeEnabled()
  })

  it('a group at 20 children disables its add condition (its own bound only)', async () => {
    makeStub()
    const initialRules: SmartRules = {
      logic: 'ALL',
      conditions: [
        {
          logic: 'ANY',
          conditions: Array.from({ length: 19 }, () => ({ ...playCountLeaf })),
        },
      ],
    }
    await openEditor({ mode: 'edit', playlistId: 7, initialRules })
    // DFS button order: root's add condition, then the group's.
    expect(screen.getAllByRole('button', { name: 'add condition' })[1]).toBeEnabled()
    await userEvent.click(screen.getAllByRole('button', { name: 'add condition' })[1]!)
    expect(screen.getAllByRole('button', { name: 'add condition' })[1]).toBeDisabled()
    expect(screen.getAllByRole('button', { name: 'add condition' })[0]).toBeEnabled()
  })

  it('50 total leaves disables every add condition', async () => {
    makeStub()
    // 20 + 20 + 9 = 49 leaves, each group within its own child bound.
    const group = (n: number): SmartRules['conditions'][0] => ({
      logic: 'ALL',
      conditions: Array.from({ length: n }, () => ({ ...playCountLeaf })),
    })
    const initialRules: SmartRules = {
      logic: 'ALL',
      conditions: [group(20), group(20), group(9)],
    }
    await openEditor({ mode: 'edit', playlistId: 7, initialRules })
    const addCond = () => screen.getAllByRole('button', { name: 'add condition' })
    // [root, g20, g20, g9] — root and g9 enabled at 49 total leaves.
    expect(addCond()[0]).toBeEnabled()
    expect(addCond()[1]).toBeDisabled() // g20: max_group_children
    expect(addCond()[3]).toBeEnabled()
    await userEvent.click(addCond()[3]!)
    // 50 total leaves now: every add condition disabled.
    for (const button of addCond()) expect(button).toBeDisabled()
  })
})

// --------------------------------------------- criterion 7: limit requires sort

describe('RuleEditorDialog — clientValidate issues (criterion 7)', () => {
  it('a limit without sort renders the inline issue (naming sort) + summary bar; setting the sort clears it', async () => {
    makeStub()
    await openEditor({ mode: 'create' })
    expect(screen.queryByText(/limit requires sort/i)).toBeNull()

    await userEvent.type(screen.getByRole('spinbutton', { name: 'rule limit' }), '10')
    expect(await screen.findByText(/limit requires sort/i)).toBeInTheDocument()
    expect(screen.getByText(/1 validation issue/)).toBeInTheDocument()

    await chooseOption(screen.getByRole('combobox', { name: 'rule sort field' }), 'rating')
    await waitFor(() => expect(screen.queryByText(/limit requires sort/i)).toBeNull())
    expect(screen.queryByText(/1 validation issue/)).toBeNull()
  })

  it('ALL -> ANY -> ALL round-trips the children (serialize equality via the save body)', async () => {
    // 422 keeps the modal open across all three saves; the entry is non-node
    // so nothing is highlighted (criterion 8 owns that half).
    const { calls } = makeStub({
      create: {
        status: 422,
        body: {
          detail: [
            { type: 'value_error', loc: ['body'], msg: 'keep open', input: { name: 'x' } },
          ],
        },
      },
    })
    await openEditor({ mode: 'create' })
    // The create name gate keeps Save disabled until a valid name is in.
    await userEvent.type(screen.getByRole('textbox', { name: 'playlist name' }), 'Round Trip')

    const save = async () => {
      await userEvent.click(screen.getByRole('button', { name: 'save rules' }))
      // The Save button is disabled while the request is in flight
      // (disabled MUI buttons are pointer-events: none) — wait it out.
      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'save rules' })).toBeEnabled(),
      )
    }
    const rulesBodies = () =>
      postCalls(calls).map((c) => JSON.parse(String(c.init.body)) as { rules: unknown })

    await save()
    await waitFor(() => expect(postCalls(calls)).toHaveLength(1))
    await userEvent.click(screen.getByRole('button', { name: 'Match ANY' }))
    await save()
    await waitFor(() => expect(postCalls(calls)).toHaveLength(2))
    await userEvent.click(screen.getByRole('button', { name: 'Match ALL' }))
    await save()
    await waitFor(() => expect(postCalls(calls)).toHaveLength(3))

    const bodies = rulesBodies()
    expect(bodies[1]).not.toEqual(bodies[0]) // logic actually changed
    expect(bodies[2]).toEqual(bodies[0]) // ...and the children survived the round trip
    expect(screen.getByRole('dialog')).toBeInTheDocument() // modal stayed open
  })
})

// ---------------------------------------------------- criterion 8: 422 surface

describe('RuleEditorDialog — 422 by input node (criterion 8)', () => {
  it('a node-matching 422 entry highlights exactly that node (role=alert) and keeps the modal open', async () => {
    const { calls } = makeStub({
      patch: {
        status: 422,
        body: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'rules', 'conditions', '0'],
              msg: "operator 'badop' is not allowed for field 'title'",
              input: { field: 'title', op: 'badop', value: 'x' },
            },
          ],
        },
      },
    })
    const initialRules: SmartRules = {
      logic: 'ALL',
      conditions: [
        { field: 'title', op: 'badop', value: 'x' },
        { field: 'play_count', op: '>', value: 5 },
      ],
    }
    const { onSaved } = await openEditor({ mode: 'edit', playlistId: 7, initialRules })

    await userEvent.click(screen.getByRole('button', { name: 'save rules' }))

    const dialog = await screen.findByRole('dialog') // modal STAYS open
    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent("operator 'badop' is not allowed for field 'title'")
    // Exactly one node highlighted, its msg shown exactly once (no other
    // node — e.g. the play_count leaf — carries it).
    expect(within(dialog).queryAllByRole('alert')).toHaveLength(1)
    expect(screen.queryAllByText("operator 'badop' is not allowed for field 'title'")).toHaveLength(
      1,
    )
    await waitFor(() => expect(patchCalls(calls)).toHaveLength(1))
    expect(patchCalls(calls)[0]?.url).toBe('/api/playlists/7')
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('a body with only a non-node entry shows the Snackbar and highlights no node', async () => {
    const { calls } = makeStub({
      patch: {
        status: 422,
        body: {
          detail: [
            {
              type: 'value_error',
              loc: ['body'],
              msg: 'smart playlist requires rules',
              input: { name: 'x' },
            },
          ],
        },
      },
    })
    const initialRules: SmartRules = {
      logic: 'ALL',
      conditions: [{ field: 'rating', op: '>=', value: 60 }],
    }
    await openEditor({ mode: 'edit', playlistId: 7, initialRules })

    await userEvent.click(screen.getByRole('button', { name: 'save rules' }))

    // The open Modal aria-hides the Snackbar sibling, so — the drawer's
    // documented pattern — it is observed by text + severity class, not role.
    const message = await screen.findByText('smart playlist requires rules')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(within(screen.getByRole('dialog')).queryAllByRole('alert')).toHaveLength(0)
    await waitFor(() => expect(patchCalls(calls)).toHaveLength(1))
  })
  it('a node-shaped input matching NO editor node (root-shaped limit error) still reaches the Snackbar', async () => {
    // The live limit-requires-sort 422 carries the ROOT object as `input`
    // (logic+conditions → isRuleNodeInput true) but the root has no id →
    // findNodeByPayload null. Silently swallowing it was review round 1's
    // finding: the msg must reach the user like any non-node entry.
    const { calls } = makeStub({
      patch: {
        status: 422,
        body: {
          detail: [
            {
              type: 'value_error',
              loc: [],
              msg: 'Value error, limit requires sort',
              input: {
                logic: 'ALL',
                conditions: [{ field: 'rating', op: '>=', value: 60 }],
                limit: 10,
              },
            },
          ],
        },
      },
    })
    const initialRules: SmartRules = {
      logic: 'ALL',
      conditions: [{ field: 'rating', op: '>=', value: 60 }],
      limit: 10,
    }
    await openEditor({ mode: 'edit', playlistId: 7, initialRules })

    await userEvent.click(screen.getByRole('button', { name: 'save rules' }))

    const message = await screen.findByText('Value error, limit requires sort')
    expect(message.closest('.MuiAlert-root')).toHaveClass('MuiAlert-standardError')
    expect(within(screen.getByRole('dialog')).queryAllByRole('alert')).toHaveLength(0)
    await waitFor(() => expect(patchCalls(calls)).toHaveLength(1))
  })
})

describe('RuleEditorDialog — save (criterion 8)', () => {
  it('create: one POST {name, is_smart, rules}, then the event dispatch + onSaved(9)', async () => {
    const { calls } = makeStub()
    const listener = vi.fn()
    window.addEventListener(PLAYLISTS_CHANGED_EVENT, listener)
    try {
      const { onSaved } = await openEditor({ mode: 'create' })
      await userEvent.type(
        screen.getByRole('textbox', { name: 'playlist name' }),
        'Top Rated',
      )
      await userEvent.click(screen.getByRole('button', { name: 'save rules' }))

      await waitFor(() => expect(onSaved).toHaveBeenCalledWith(9))
      expect(listener).toHaveBeenCalledTimes(1)
      expect(postCalls(calls)).toHaveLength(1)
      expect(postCalls(calls)[0]?.url).toBe('/api/playlists')
      expect(JSON.parse(String(postCalls(calls)[0]?.init.body))).toEqual({
        name: 'Top Rated',
        is_smart: true,
        rules: {
          logic: 'ALL',
          conditions: [{ field: 'rating', op: '=', value: 0 }],
        },
      })
    } finally {
      window.removeEventListener(PLAYLISTS_CHANGED_EVENT, listener)
    }
  })

  it('a non-finite limit in the tree disables Save — JSON would carry Infinity as null and the backend would silently drop the limit', async () => {
    // Review round 1 F2. NOTE: the number input itself cannot CARRY
    // '1e999' — per the HTML spec a valid floating-point number must be
    // finite, so jsdom and browsers sanitize it to '' (verified:
    // jsdom input.value='1e999' → ''). The guard is defense-in-depth for
    // any path that sets tree.limit to a non-finite number — the
    // preload/decode path is the observable one (a stored/decoded rules
    // object must never be Save-able in a state whose JSON request body
    // would SILENTLY DELETE the limit).
    const { calls } = makeStub()
    const poisoned = {
      logic: 'ALL',
      conditions: [{ field: 'rating', op: '>=', value: 60 }],
      limit: Infinity,
      sort: { field: 'rating', direction: 'desc' },
    } as unknown as SmartRules
    await openEditor({ mode: 'edit', playlistId: 7, initialRules: poisoned })
    await waitFor(() => expect(screen.getByRole('button', { name: 'save rules' })).toBeDisabled())
    expect(screen.getByText(/limit must be between/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'save rules' })).catch(() => undefined)
    expect(patchCalls(calls)).toHaveLength(0)
  })

  it('the group delete button is "remove group" — distinct from the leaf "remove condition"', async () => {
    makeStub()
    await openEditor({ mode: 'create' })
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('button', { name: 'remove condition' })).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: 'remove group' })).toBeNull()
    await userEvent.click(within(dialog).getByRole('button', { name: 'add group' }))
    expect(within(dialog).getByRole('button', { name: 'remove group' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'remove condition' })).toBeInTheDocument()
  })

  it('edit: one PATCH {"rules": ...} only, then the event dispatch + onSaved(playlistId)', async () => {
    const { calls } = makeStub()
    const listener = vi.fn()
    window.addEventListener(PLAYLISTS_CHANGED_EVENT, listener)
    try {
      const initialRules: SmartRules = {
        logic: 'ALL',
        conditions: [{ field: 'rating', op: '>=', value: 60 }],
        limit: 10,
        sort: { field: 'rating', direction: 'desc' },
      }
      const { onSaved } = await openEditor({ mode: 'edit', playlistId: 7, initialRules })
      await userEvent.click(screen.getByRole('button', { name: 'save rules' }))

      await waitFor(() => expect(onSaved).toHaveBeenCalledWith(7))
      expect(listener).toHaveBeenCalledTimes(1)
      expect(patchCalls(calls)).toHaveLength(1)
      expect(patchCalls(calls)[0]?.url).toBe('/api/playlists/7')
      const body = JSON.parse(String(patchCalls(calls)[0]?.init.body)) as Record<string, unknown>
      expect(Object.keys(body)).toEqual(['rules'])
      expect(body['rules']).toEqual({
        logic: 'ALL',
        conditions: [{ field: 'rating', op: '>=', value: 60 }],
        limit: 10,
        sort: { field: 'rating', direction: 'desc' },
      })
    } finally {
      window.removeEventListener(PLAYLISTS_CHANGED_EVENT, listener)
    }
  })

  it('create: blank/whitespace/over-long names keep Save disabled and issue zero requests', async () => {
    const { calls } = makeStub()
    const { onSaved } = await openEditor({ mode: 'create' })
    const nameField = screen.getByRole('textbox', { name: 'playlist name' })
    const save = screen.getByRole('button', { name: 'save rules' })

    expect(save).toBeDisabled()
    await userEvent.type(nameField, '   ')
    expect(save).toBeDisabled()
    await userEvent.clear(nameField)
    await userEvent.type(nameField, 'x'.repeat(201))
    expect(save).toBeDisabled()
    expect(postCalls(calls)).toHaveLength(0)
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('Cancel closes without writing', async () => {
    const { calls } = makeStub()
    const { onClose } = await openEditor({ mode: 'create', initialName: 'Draft' })
    await userEvent.click(screen.getByRole('button', { name: 'cancel rules' }))
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(postCalls(calls)).toHaveLength(0)
    expect(patchCalls(calls)).toHaveLength(0)
  })
})

// ------------------------------------------------- criterion 8: edit preload

describe('RuleEditorDialog — edit preload (criterion 8)', () => {
  it('preloads a nested D1 object onto the controls with no blank leaf', async () => {
    makeStub()
    const initialRules: SmartRules = {
      logic: 'ALL',
      conditions: [
        {
          logic: 'ANY',
          conditions: [
            { field: 'title', op: 'contains', value: 'a' },
            { field: 'rating', op: '>=', value: 50 },
          ],
        },
        { field: 'play_count', op: '>', value: 3 },
      ],
      limit: 10,
      sort: { field: 'rating', direction: 'desc' },
    }
    await openEditor({ mode: 'edit', playlistId: 7, initialRules })
    const dialog = screen.getByRole('dialog')

    // Three leaves rendered, each with its wire field/op/value.
    const leafRows = screen.getAllByTestId('rule-leaf-row')
    expect(leafRows).toHaveLength(3)
    const [titleRow, ratingRow, playRow] = leafRows as [
      HTMLElement,
      HTMLElement,
      HTMLElement,
    ]
    expect(within(titleRow).getByRole('combobox', { name: 'rule field' })).toHaveTextContent(
      'title',
    )
    expect(within(titleRow).getByRole('combobox', { name: 'rule operator' })).toHaveTextContent(
      'contains',
    )
    expect(within(titleRow).getByRole('textbox', { name: 'rule value' })).toHaveValue('a')
    expect(within(ratingRow).getByRole('combobox', { name: 'rule field' })).toHaveTextContent(
      'rating',
    )
    expect(within(ratingRow).getByRole('combobox', { name: 'rule operator' })).toHaveTextContent(
      '>=',
    )
    expect(within(ratingRow).getByRole('spinbutton', { name: 'rule value' })).toHaveValue(50)
    expect(within(playRow).getByRole('combobox', { name: 'rule field' })).toHaveTextContent(
      'play_count',
    )

    // No blank select anywhere in the preloaded tree.
    for (const box of within(dialog).getAllByRole('combobox', { name: 'rule field' })) {
      expect(box.textContent).not.toBe('')
    }
    for (const box of within(dialog).getAllByRole('combobox', { name: 'rule operator' })) {
      expect(box.textContent).not.toBe('')
    }

    // Logic toggles: root ALL selected; the group's ANY selected, ALL not.
    expect(screen.getByRole('button', { name: 'Match ALL' })).toHaveClass('Mui-selected')
    const groupRow = screen.getAllByTestId('rule-group-row')[0]!
    expect(within(groupRow).getByRole('button', { name: 'group logic ANY' })).toHaveClass(
      'Mui-selected',
    )
    expect(within(groupRow).getByRole('button', { name: 'group logic ALL' })).not.toHaveClass(
      'Mui-selected',
    )

    // Root section: limit + sort rendered from the wire object.
    expect(screen.getByRole('spinbutton', { name: 'rule limit' })).toHaveValue(10)
    expect(screen.getByRole('combobox', { name: 'rule sort field' })).toHaveTextContent('rating')
    expect(screen.getByRole('combobox', { name: 'rule sort direction' })).toHaveTextContent('desc')

    // Edit mode carries no name field.
    expect(screen.queryByRole('textbox', { name: 'playlist name' })).toBeNull()
  })
})

// ---------------------------------------------- catalog load failure + retry

describe('RuleEditorDialog — catalog load failure', () => {
  it('a failed catalog fetch names the error with a Retry button that re-invokes and recovers', async () => {
    let fail = true
    const { calls } = makeStub({
      catalog: () =>
        fail
          ? {
              status: 502,
              body: { error: { type: 'ma_unreachable', detail: 'Music Assistant is down' } },
            }
          : { status: 200, body: cloneRuleFieldsFixture() },
    })
    renderEditor({ mode: 'create' })

    expect(await screen.findByText(/Music Assistant is down/)).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'rule field' })).toBeNull()
    expect(catalogCalls(calls)).toHaveLength(1)

    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'retry rule catalog' }))
    await screen.findByRole('combobox', { name: 'rule field' })
    expect(catalogCalls(calls)).toHaveLength(2)
  })
})
