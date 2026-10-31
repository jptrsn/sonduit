// Unit-06 step 1 (criteria 1-4, 6): the pure rule model — serialize to the
// frozen D1 JSON, the client-side mirror of the backend grammar bounds
// (backend/app/playlists/rules.py validate_rules / SmartRules), the 422
// `input`-node mapping (D5; captured shape:
// backend/tests/test_playlists_api.py::test_create_invalid_rules_422_naming_condition),
// datetime-local -> ISO-8601 UTC, and the immutable tree ops.
// Guards: intent 4 D5 (editor model), intent 3 D1-D3 (frozen grammar).

import { describe, expect, it } from 'vitest'
import { ruleFieldsFixture } from '../test/rule-fields.fixture'
import {
  addCondition,
  clientValidate,
  createGroup,
  createLeaf,
  depthOf,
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
} from './rules'
import type { LeafRule, RootRules, RuleGroup, RuleNode } from './rules'
import type { SmartRules } from './types'

const catalog = ruleFieldsFixture

// ---------------------------------------------------------------- builders

const leaf = (id: string, field: string, op: string, value: string | number): LeafRule => ({
  id,
  field,
  op,
  value,
})

const group = (id: string, logic: 'ALL' | 'ANY', conditions: RuleNode[]): RuleGroup => ({
  id,
  logic,
  conditions,
})

const root = (conditions: RuleNode[], extra: Partial<RootRules> = {}): RootRules => ({
  logic: 'ALL',
  conditions,
  limit: null,
  sort: null,
  ...extra,
})

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === 'object') {
    for (const child of Object.values(value as Record<string, unknown>)) deepFreeze(child)
    Object.freeze(value)
  }
  return value
}

// The criterion-1 tree verbatim: root ALL -> [group ANY -> [leaf, leaf], leaf].
function criterionTree(): RootRules {
  return root([
    group('g-any', 'ANY', [
      leaf('l-title', 'title', 'contains', 'a'),
      leaf('l-rating', 'rating', '>', 50),
    ]),
    leaf('l-playcount', 'play_count', '>=', 3),
  ])
}

// ------------------------------------------------------- criterion 1: serialize

describe('serialize (criterion 1 — the frozen D1 JSON)', () => {
  it('serializes root ALL -> [group ANY -> [leaf, leaf], leaf] to exactly the D1 shape', () => {
    const out = serialize(criterionTree())
    expect(out).toEqual({
      logic: 'ALL',
      conditions: [
        {
          logic: 'ANY',
          conditions: [
            { field: 'title', op: 'contains', value: 'a' },
            { field: 'rating', op: '>', value: 50 },
          ],
        },
        { field: 'play_count', op: '>=', value: 3 },
      ],
    })
  })

  it('carries no id keys anywhere and asserts the exact key sets', () => {
    const out = serialize(criterionTree()) as Record<string, unknown>
    expect(Object.keys(out)).toEqual(['logic', 'conditions'])
    const conditions = out['conditions'] as Record<string, unknown>[]
    const g = conditions[0]!
    expect(Object.keys(g)).toEqual(['logic', 'conditions'])
    const inner = g['conditions'] as Record<string, unknown>[]
    expect(Object.keys(inner[0]!)).toEqual(['field', 'op', 'value'])
    expect(Object.keys(conditions[1]!)).toEqual(['field', 'op', 'value'])
    expect(JSON.stringify(out)).not.toContain('id')
  })

  it('emits limit and sort at the root only when set, and copies sort', () => {
    const tree = criterionTree()
    tree.sort = { field: 'rating', direction: 'desc' }
    tree.limit = 10
    const out = serialize(tree) as Record<string, unknown>
    expect(Object.keys(out)).toEqual(['logic', 'conditions', 'limit', 'sort'])
    expect(out['limit']).toBe(10)
    expect(out['sort']).toEqual({ field: 'rating', direction: 'desc' })
  })

  it('omits the limit/sort keys entirely when null (canonical D1 form)', () => {
    const out = serialize(criterionTree()) as Record<string, unknown>
    expect('limit' in out).toBe(false)
    expect('sort' in out).toBe(false)
  })

  it('does not share references with its input (mutating the output leaves the tree intact)', () => {
    const tree = criterionTree()
    const snapshot = structuredClone(tree)
    const out = serialize(tree) as {
      conditions: { conditions?: { value: string }[] }[]
    }
    out.conditions[0]!.conditions![0]!.value = 'MUTATED'
    expect(tree).toEqual(snapshot)
  })

  it('accepts a frozen input tree without mutating it', () => {
    const tree = deepFreeze(criterionTree())
    expect(() => serialize(tree)).not.toThrow()
  })
})

// ------------------------------------------- deserializeRules (step-2 addition)

describe('deserializeRules (additive — wire D1 object -> editor tree)', () => {
  it('serialize(deserializeRules(x)) deep-equals x for a captured nested object incl. limit+sort', () => {
    // The stored-D1 shape GET /playlists/{id} returns (unit-06 spec: the
    // parsed D1 object maps 1:1 onto the editor tree).
    const wire: SmartRules = {
      logic: 'ALL',
      conditions: [
        {
          logic: 'ANY',
          conditions: [
            { field: 'title', op: 'contains', value: 'a' },
            { field: 'rating', op: '>', value: 50 },
          ],
        },
        { field: 'play_count', op: '>=', value: 3 },
      ],
      limit: 10,
      sort: { field: 'rating', direction: 'desc' },
    }
    expect(serialize(deserializeRules(wire))).toEqual(wire)
  })

  it('assigns fresh ids and null-fills absent limit/sort', () => {
    const wire: SmartRules = {
      logic: 'ANY',
      conditions: [
        { field: 'provider', op: '=', value: 'local' },
        { logic: 'ALL', conditions: [{ field: 'duration', op: '<', value: 300 }] },
      ],
    }
    const tree = deserializeRules(wire)
    expect(tree.limit).toBeNull()
    expect(tree.sort).toBeNull()
    const ids = [tree.conditions[0]!.id, (tree.conditions[1] as RuleGroup).conditions[0]!.id]
    expect(ids[0]).toMatch(/^leaf-/)
    expect(ids[1]).toMatch(/^leaf-/)
    expect(ids[0]).not.toBe(ids[1])
    expect(serialize(tree)).toEqual(wire)
  })
})

// --------------------------------------------------- criterion 2: clientValidate

describe('clientValidate (criterion 2 — mirror of the frozen bounds)', () => {
  it('accepts a valid deep tree (root -> group -> group -> leaves)', () => {
    const tree = root([
      group('g1', 'ANY', [
        group('g1a', 'ALL', [
          leaf('l1', 'rating', '>=', 60),
          leaf('l2', 'duration', '<', 300),
        ]),
        leaf('l3', 'title', 'contains', 'song'),
      ]),
      leaf('l4', 'date_added', '>', '2026-01-01T00:00:00Z'),
    ])
    expect(clientValidate(tree, catalog)).toEqual([])
  })

  it('accepts a tree at exactly max depth (deepest node at depth 5)', () => {
    // root(1) -> g2(2) -> g3(3) -> g4(4) -> leaf(5): the backend parses
    // root's children at depth 2, so depth == 1 + group levels above root.
    const tree = root([
      group('d2', 'ALL', [
        group('d3', 'ALL', [group('d4', 'ALL', [leaf('d5-leaf', 'play_count', '>', 1)])]),
      ]),
    ])
    expect(clientValidate(tree, catalog)).toEqual([])
  })

  it('names the offending node when a tree is 6 deep (and stays silent on its subtree)', () => {
    // root(1) -> g2 -> g3 -> g4 -> g5 -> too-deep leaf(6): the backend
    // raises while parsing the node AT depth 6, so the issue is attributed
    // to that node.
    const tree = root([
      group('d2', 'ALL', [
        group('d3', 'ALL', [
          group('d4', 'ALL', [group('d5', 'ALL', [leaf('too-deep', 'rating', '>=', 90)])]),
        ]),
      ]),
    ])
    const issues = clientValidate(tree, catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('too-deep')
    expect(issues[0]!.message).toMatch(/depth/i)
  })

  it('reports an overloaded group (21 children) on the group itself', () => {
    const children = Array.from({ length: 21 }, (_, i) =>
      leaf(`r-${i}`, 'play_count', '>', i),
    )
    const issues = clientValidate(root([group('big-group', 'ANY', children)]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('big-group')
    expect(issues[0]!.message).toMatch(/20/)
  })

  it('reports more than max_group_children conditions at the root on the root', () => {
    const children = Array.from({ length: 21 }, (_, i) => leaf(`r-${i}`, 'play_count', '>', i))
    const issues = clientValidate(root(children), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe(ROOT_NODE_ID)
    expect(issues[0]!.message).toMatch(/20/)
  })

  it('reports 51 total leaves across the whole tree on the root', () => {
    // 3 groups x 17 leaves = 51 > max_leaves, each group within its own bound.
    const groups = ['ga', 'gb', 'gc'].map((id) =>
      group(
        id,
        'ALL',
        Array.from({ length: 17 }, (_, i) => leaf(`${id}-${i}`, 'skip_count', '>=', i)),
      ),
    )
    const issues = clientValidate(root(groups), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe(ROOT_NODE_ID)
    expect(issues[0]!.message).toMatch(/50/)
  })

  it.each([
    [0, /1 and 10000/],
    [10001, /1 and 10000/],
    [10.5, /limit/i],
  ])('flags an out-of-range limit %s on the root', (limit, pattern) => {
    const tree = root([leaf('l1', 'rating', '>', 1)], {
      limit,
      sort: { field: 'rating', direction: 'asc' },
    })
    const issues = clientValidate(tree, catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe(ROOT_NODE_ID)
    expect(issues[0]!.message).toMatch(pattern)
  })

  it('accepts limit at the inclusive bounds (1 and 10000) with a sort', () => {
    for (const limit of [1, 10000]) {
      const tree = root([leaf('l1', 'rating', '>', 1)], {
        limit,
        sort: { field: 'rating', direction: 'asc' },
      })
      expect(clientValidate(tree, catalog)).toEqual([])
    }
  })

  it('names a non-finite leaf value explicitly (count Infinity — JSON would carry it as null)', () => {
    const issues = clientValidate(root([leaf('inf-count', 'play_count', '>', Infinity)]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('inf-count')
    expect(issues[0]!.message).toMatch(/got Infinity/)
  })

  it('hasNonFiniteNumbers flags what serialize CANNOT carry (the Save gate)', () => {
    expect(
      hasNonFiniteNumbers(root([leaf('l1', 'rating', '>', 1)], { limit: 10 })),
    ).toBe(false)
    expect(
      hasNonFiniteNumbers(
        root([leaf('l1', 'rating', '>', 1)], {
          limit: Infinity,
          sort: { field: 'rating', direction: 'asc' },
        }),
      ),
    ).toBe(true)
    expect(hasNonFiniteNumbers(root([leaf('l1', 'play_count', '>', -Infinity)]))).toBe(true)
    // Text kinds store strings — an Infinity never appears there; a deep
    // numeric leaf is found through nesting.
    expect(
      hasNonFiniteNumbers(
        root([group('g1', 'ANY', [leaf('deep', 'duration', '>=', Infinity)])]),
      ),
    ).toBe(true)
  })

  it("reports limit set without sort with a message naming 'sort' (the D3 rule)", () => {
    const tree = root([leaf('l1', 'rating', '>', 1)], { limit: 10 })
    const issues = clientValidate(tree, catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe(ROOT_NODE_ID)
    expect(issues[0]!.message).toMatch(/limit requires sort/i)
  })

  it('accepts sort without limit', () => {
    const tree = root([leaf('l1', 'rating', '>', 1)], {
      sort: { field: 'rating', direction: 'desc' },
    })
    expect(clientValidate(tree, catalog)).toEqual([])
  })

  it.each([
    [101, /100/],
    [-1, /0/],
    ['90', /int/i],
    [true, /int/i],
  ])('flags a rating leaf value %s on the leaf', (value, pattern) => {
    const issues = clientValidate(root([leaf('bad-rating', 'rating', '>=', value as never)]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('bad-rating')
    expect(issues[0]!.message).toMatch(pattern)
  })

  it('flags a count leaf value of -1 on the leaf', () => {
    const issues = clientValidate(root([leaf('bad-count', 'play_count', '>=', -1)]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('bad-count')
    expect(issues[0]!.message).toMatch(/>= 0/)
  })

  it('flags an operator not in the catalog operators for the field', () => {
    const issues = clientValidate(root([leaf('bad-op', 'title', '>', 'x')]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('bad-op')
    expect(issues[0]!.message).toMatch(/not allowed for field/)
  })

  it('flags an unknown field on the leaf', () => {
    const issues = clientValidate(root([leaf('bad-field', 'mb_track_id', '=', 'x')]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('bad-field')
    expect(issues[0]!.message).toMatch(/unknown field/i)
  })

  it('flags a whitespace-only text value on the leaf', () => {
    const issues = clientValidate(root([leaf('blank', 'title', 'contains', '   ')]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('blank')
    expect(issues[0]!.message).toMatch(/non-empty/i)
  })

  it.each([
    ['yesterday', /ISO-8601/],
    ['2026-01-01', /ISO-8601/],
    ['2026-01-01T12:00:00+07:00', /ISO-8601/],
  ])('flags a non-ISO date value %s on the leaf', (value, pattern) => {
    const issues = clientValidate(root([leaf('bad-date', 'date_added', '>', value)]), catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe('bad-date')
    expect(issues[0]!.message).toMatch(pattern)
  })

  it('accepts the ISO-8601 UTC forms the grammar accepts (with and without fraction)', () => {
    for (const value of ['2026-01-01T00:00:00Z', '2026-01-01T00:00:00.123456Z']) {
      const issues = clientValidate(root([leaf('ok-date', 'last_played', '<', value)]), catalog)
      expect(issues).toEqual([])
    }
  })

  it('flags a sort field outside the catalog sort_fields on the root', () => {
    const tree = root([leaf('l1', 'rating', '>', 1)], {
      sort: { field: 'mb_track_id', direction: 'asc' },
    })
    const issues = clientValidate(tree, catalog)
    expect(issues).toHaveLength(1)
    expect(issues[0]!.nodeId).toBe(ROOT_NODE_ID)
    expect(issues[0]!.message).toMatch(/unknown field/i)
  })

  it('attributes multiple bound violations to their own nodes', () => {
    const tree = root([
      leaf('bad-rating', 'rating', '>', 101),
      group('deep', 'ALL', [
        group('d3', 'ALL', [
          group('d4', 'ALL', [group('d5', 'ALL', [leaf('deep-leaf', 'title', '=', '')])]),
        ]),
      ]),
    ])
    const issues = clientValidate(tree, catalog)
    // The too-deep leaf carries only the depth issue (its value is not
    // re-checked once the node is out of bounds); d5 is at depth 5, allowed.
    const ids = issues.map((i) => i.nodeId).sort()
    expect(ids).toEqual(['bad-rating', 'deep-leaf'])
  })
})

// -------------------------------------------------- criterion 3: 422 mapping

describe('isRuleNodeInput (criterion 3 — captured 422 input shapes)', () => {
  it.each([
    // The exact input of test_create_invalid_rules_422_naming_condition.
    [{ field: 'title', op: 'badop', value: 'x' }, true],
    [{ logic: 'ANY', conditions: [] }, true],
    [{ logic: 'ALL', conditions: [{ field: 'rating', op: '>', value: 5 }], limit: 10 }, true],
    [{ field: 'title' }, false],
    [{ op: 'badop', value: 'x' }, false],
    [{ logic: 'ALL' }, false],
    [{ loc: ['body'], msg: 'a smart playlist requires rules', type: 'value_error' }, false],
    ['x', false],
    [42, false],
    [null, false],
    [undefined, false],
    [['conditions'], false],
    [{}, false],
  ] as [unknown, boolean][])('isRuleNodeInput(%s) === %s', (input, expected) => {
    expect(isRuleNodeInput(input)).toBe(expected)
  })
})

describe('findNodeByPayload (criterion 3 — deep equality on the SERIALIZED form)', () => {
  it('matches the captured badop leaf input to the right leaf in a multi-node tree', () => {
    const tree = root([
      group('g1', 'ANY', [leaf('l-a', 'title', 'contains', 'a'), leaf('l-b', 'rating', '>', 5)]),
      leaf('l-badop', 'title', 'badop', 'x'),
    ])
    expect(findNodeByPayload(tree, { field: 'title', op: 'badop', value: 'x' })).toBe('l-badop')
  })

  it('matches a group-shaped input to its group', () => {
    const tree = criterionTree()
    const input = {
      logic: 'ANY',
      conditions: [
        { field: 'title', op: 'contains', value: 'a' },
        { field: 'rating', op: '>', value: 50 },
      ],
    }
    expect(findNodeByPayload(tree, input)).toBe('g-any')
  })

  it('ignores ids: an input equal to a serialized leaf matches despite no id key', () => {
    const tree = criterionTree()
    expect(findNodeByPayload(tree, { field: 'play_count', op: '>=', value: 3 })).toBe(
      'l-playcount',
    )
  })

  it('first match wins on duplicate payloads', () => {
    const tree = root([leaf('first', 'title', '=', 'same'), leaf('second', 'title', '=', 'same')])
    expect(findNodeByPayload(tree, { field: 'title', op: '=', value: 'same' })).toBe('first')
  })

  it.each([
    ['a string', 'title'],
    ['the loc:["body"] entry input', undefined],
    ['a non-matching leaf', { field: 'title', op: '=', value: 'nope' }],
    ['an array', [{ field: 'title', op: '=', value: 'same' }]],
  ] as [string, unknown][])('returns null for %s', (_name, input) => {
    const tree = root([leaf('l1', 'title', '=', 'same')])
    expect(findNodeByPayload(tree, input)).toBeNull()
  })

  it('does not match the root itself (rootRules carry no id)', () => {
    const tree = root([leaf('l1', 'rating', '>', 1)])
    expect(findNodeByPayload(tree, { logic: 'ALL', conditions: [{ field: 'rating', op: '>', value: 1 }] })).toBeNull()
  })
})

// ------------------------------------------------ criterion 4: date conversion

describe('localDateTimeToUtcIso (criterion 4 — datetime-local -> ISO-8601 UTC)', () => {
  const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$/

  // Environment-tz convention: `new Date(value)` interprets a datetime-local
  // value (no offset) as LOCAL time, so results depend on the test host's
  // timezone. Asserting the regex + the getTime roundtrip pins the contract
  // (same instant, UTC rendering) without hardcoding an offset.
  const cases = [
    ['local midnight', '2026-06-21T00:00'],
    ['local noon', '2026-06-21T12:00'],
    ['with seconds', '2026-06-21T09:15:45'],
    ['DST-adjacent spring', '2026-03-08T02:30'],
    ['DST-adjacent autumn', '2026-11-01T01:30'],
  ] as const

  it.each(cases)('converts %s to a grammar-accepted UTC string', (_name, local) => {
    const iso = localDateTimeToUtcIso(local)
    expect(iso).toMatch(ISO_UTC)
    expect(new Date(iso).getTime()).toBe(new Date(local).getTime())
  })

  it('round-trips the local wall-clock components through Intl in the environment tz', () => {
    const local = '2026-06-21T12:00'
    const iso = localDateTimeToUtcIso(local)
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }).formatToParts(new Date(iso))
    const get = (type: string) => parts.find((p) => p.type === type)!.value
    expect(`${get('year')}-${get('month')}-${get('day')}T${get('hour')}:${get('minute')}`).toBe(
      local,
    )
  })
})

// ------------------------------------------------- criterion 6: tree ops

describe('tree ops (criterion 6 — pure and immutable)', () => {
  it('createLeaf seeds the first catalog field, its first operator, and a unique id', () => {
    const a = createLeaf(catalog)
    const b = createLeaf(catalog)
    expect(a.field).toBe(catalog.fields[0]!.field)
    expect(a.op).toBe(catalog.fields[0]!.operators[0])
    expect(typeof a.value).toBe('number')
    expect(a.id).not.toBe(b.id)
  })

  it('createGroup yields an empty group with the requested logic and an id', () => {
    const g = createGroup('ANY')
    expect(g).toEqual({ id: expect.any(String), logic: 'ANY', conditions: [] })
  })

  it('addCondition inserts at the index and never mutates the input', () => {
    const nodes = deepFreeze([
      leaf('a', 'rating', '>', 1),
      leaf('b', 'rating', '>', 2),
    ] satisfies RuleNode[])
    const snapshot = structuredClone(nodes)
    const node = leaf('new', 'rating', '>', 9)
    const out = addCondition(nodes, 1, node, catalog)
    expect(out.map((n) => n.id)).toEqual(['a', 'new', 'b'])
    expect(nodes).toEqual(snapshot)
    expect(out).not.toBe(nodes)
  })

  it('addCondition clamps the index into range', () => {
    const nodes = [leaf('a', 'rating', '>', 1)]
    expect(addCondition(nodes, 99, leaf('x', 'rating', '>', 2), catalog).map((n) => n.id)).toEqual([
      'a',
      'x',
    ])
    expect(addCondition(nodes, -3, leaf('x', 'rating', '>', 2), catalog).map((n) => n.id)).toEqual([
      'x',
      'a',
    ])
  })

  it('removeCondition removes by id across nesting and removes whole subtrees', () => {
    const tree = criterionTree()
    const withoutLeaf = removeCondition(tree.conditions, 'l-rating')
    expect(withoutLeaf[0]).toEqual({
      id: 'g-any',
      logic: 'ANY',
      conditions: [leaf('l-title', 'title', 'contains', 'a')],
    })
    const withoutGroup = removeCondition(tree.conditions, 'g-any')
    expect(withoutGroup.map((n) => n.id)).toEqual(['l-playcount'])
    // input untouched
    expect(tree).toEqual(criterionTree())
  })

  it('setLeafValue returns a new leaf with the same id and the new value', () => {
    const l = leaf('l1', 'rating', '>', 50)
    expect(setLeafValue(l, 90)).toEqual({ id: 'l1', field: 'rating', op: '>', value: 90 })
    expect(l.value).toBe(50)
  })

  it('toggleLogic flips a group and preserves its children', () => {
    const g = group('g1', 'ALL', [leaf('l1', 'rating', '>', 1)])
    const flipped = toggleLogic(g)
    expect(flipped.logic).toBe('ANY')
    expect(flipped.conditions).toEqual(g.conditions)
    expect(g.logic).toBe('ALL')
    expect(toggleLogic(flipped).logic).toBe('ALL')
  })

  it('toggleLogic flips the root logic too', () => {
    const tree = criterionTree()
    const flipped = toggleLogic(tree)
    expect(flipped.logic).toBe('ANY')
    expect(flipped.conditions).toEqual(tree.conditions)
    expect(tree.logic).toBe('ALL')
  })

  it('setLimit and setSort return new roots; the input is untouched', () => {
    const tree = criterionTree()
    const withLimit = setLimit(tree, 10)
    expect(withLimit.limit).toBe(10)
    expect(tree.limit).toBeNull()
    const withSort = setSort(tree, { field: 'rating', direction: 'desc' })
    expect(withSort.sort).toEqual({ field: 'rating', direction: 'desc' })
    expect(tree.sort).toBeNull()
    expect(setLimit(tree, null).limit).toBeNull()
    expect(setSort(tree, null).sort).toBeNull()
  })

  it('every op leaves a frozen input tree intact', () => {
    const tree = deepFreeze(criterionTree())
    expect(() => {
      addCondition(tree.conditions, 0, leaf('x', 'rating', '>', 1), catalog)
      removeCondition(tree.conditions, 'l-title')
      toggleLogic(tree)
      toggleLogic(tree.conditions[0] as RuleGroup)
      setLeafValue(tree.conditions[1] as LeafRule, 7)
      setLimit(tree, 5)
      setSort(tree, { field: 'title', direction: 'asc' })
      serialize(tree)
      depthOf(tree)
      clientValidate(tree, catalog)
    }).not.toThrow()
    expect(tree).toEqual(criterionTree())
  })

  it('depthOf counts the root as depth 1 (backend _parse_node convention)', () => {
    expect(depthOf(root([]))).toBe(1)
    expect(depthOf(root([leaf('l', 'rating', '>', 1)]))).toBe(2)
    expect(depthOf(criterionTree())).toBe(3)
    expect(
      depthOf(
        root([
          group('d2', 'ALL', [
            group('d3', 'ALL', [group('d4', 'ALL', [leaf('d5', 'rating', '>', 1)])]),
          ]),
        ]),
      ),
    ).toBe(5)
  })
})

