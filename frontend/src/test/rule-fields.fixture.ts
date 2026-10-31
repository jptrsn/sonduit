// The `GET /api/playlists/rule-fields` payload copied VERBATIM from
// `backend/app/playlists/rules.py :: rule_fields_catalog()` — fields from
// `FIELD_NAMES` (order significant) with each field's `value_kind` +
// `operators` from `FIELDS` (`_NUMERIC_OPERATORS`, `_DATE_OPERATORS`,
// `_TEXT_OPERATORS`, provider's `("=",)`), `sort_fields` = FIELD_NAMES,
// `logics` = `_LOGICS`, and the seven bounds (MAX_DEPTH, MAX_GROUP_CHILDREN,
// MAX_LEAVES, MIN_LIMIT, MAX_LIMIT, RATING_MIN, RATING_MAX).
//
// The catalog is the single source of truth (intent 4 D5 / intent 3 D7):
// the editor and the client-side validator render only from this payload.
// The e2e's criterion 9 catches drift against the live endpoint; if a
// backend grammar change breaks this fixture, update it from
// `rule_fields_catalog()`, never the other way around.

import type { RuleFieldsCatalog } from '../lib/types'

export const ruleFieldsFixture: RuleFieldsCatalog = {
  fields: [
    {
      field: 'rating',
      value_kind: 'rating',
      operators: ['=', '!=', '<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'play_count',
      value_kind: 'count',
      operators: ['=', '!=', '<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'skip_count',
      value_kind: 'count',
      operators: ['=', '!=', '<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'duration',
      value_kind: 'duration',
      operators: ['=', '!=', '<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'date_added',
      value_kind: 'date',
      operators: ['<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'last_played',
      value_kind: 'date',
      operators: ['<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'last_skipped',
      value_kind: 'date',
      operators: ['<', '<=', '>', '>='],
      sort: true,
    },
    {
      field: 'title',
      value_kind: 'text',
      operators: ['contains', '='],
      sort: true,
    },
    {
      field: 'artist',
      value_kind: 'text',
      operators: ['contains', '='],
      sort: true,
    },
    {
      field: 'album',
      value_kind: 'text',
      operators: ['contains', '='],
      sort: true,
    },
    {
      field: 'provider',
      value_kind: 'text',
      operators: ['='],
      sort: true,
    },
  ],
  sort_fields: [
    'rating',
    'play_count',
    'skip_count',
    'duration',
    'date_added',
    'last_played',
    'last_skipped',
    'title',
    'artist',
    'album',
    'provider',
  ],
  logics: ['ALL', 'ANY'],
  bounds: {
    max_depth: 5,
    max_group_children: 20,
    max_leaves: 50,
    min_limit: 1,
    max_limit: 10000,
    rating_min: 0,
    rating_max: 100,
  },
}

/** Fresh deep copy for tests that freeze or mutate the payload. */
export function cloneRuleFieldsFixture(): RuleFieldsCatalog {
  return structuredClone(ruleFieldsFixture)
}
