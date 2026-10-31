// Unit-06 step 1: the pure rule model (no React) — editor-local id-carrying
// tree, immutable tree ops, serialize to the frozen D1 JSON, clientValidate
// as the fast-feedback mirror of the backend grammar bounds, and the D5
// 422 `input`-node mapping.
//
// Normative sources: intent 4 D5 (editor model), intent 3 D1-D3 (frozen
// grammar in backend/app/playlists/rules.py). The backend 422 stays the
// authority (D5) — clientValidate is preflight only and mirrors
// validate_rules / SmartRules semantics: root children and nested groups
// ≤ max_group_children, total leaves ≤ max_leaves, node depth ≤ max_depth
// counting the ROOT as depth 1 (the backend parses root's children at
// depth 2 in _parse_node), limit ∈ [min_limit, max_limit] and only with a
// sort. Editor ids are identity for 422 highlighting and are STRIPPED
// before serialization.

import type { RuleFieldsCatalog, RuleLogic, RuleSort, SmartRules } from './types'
import type { RuleGroup as WireRuleGroup, RuleLeaf as WireRuleLeaf } from './types'

// ------------------------------------------------------------- editor types

export interface LeafRule {
  id: string
  field: string
  op: string
  value: string | number
}

export interface RuleGroup {
  id: string
  logic: RuleLogic
  conditions: RuleNode[]
}

export type RuleNode = LeafRule | RuleGroup

/** limit/sort are root-only (D1) — the types have no place for them elsewhere. */
export interface RootRules {
  logic: RuleLogic
  conditions: RuleNode[]
  limit: number | null
  sort: RuleSort | null
}

export interface RuleIssue {
  nodeId: string
  message: string
}

/** RootRules carries no id (it is not a RuleNode); bound issues on the
 * root (limit/sort/total-leaves/root-children) attribute to this token. */
export const ROOT_NODE_ID = 'root'

const ISO_8601_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/

let idSeq = 0
function nextId(kind: 'leaf' | 'group'): string {
  idSeq += 1
  return `${kind}-${idSeq}`
}

function isGroup(node: RuleNode): node is RuleGroup {
  return (node as RuleGroup).conditions !== undefined
}

// ------------------------------------------------------------- tree ops

export function createLeaf(catalog: RuleFieldsCatalog): LeafRule {
  const entry = catalog.fields[0]
  return {
    id: nextId('leaf'),
    field: entry.field,
    op: entry.operators[0] as string,
    value: defaultValueFor(entry.value_kind),
  }
}

function defaultValueFor(valueKind: string): string | number {
  // Numeric kinds seed at the smallest legal value; text/date seed empty so
  // the value input starts blank and clientValidate flags it until filled.
  if (valueKind === 'text' || valueKind === 'date') return ''
  return 0
}

export function createGroup(logic: RuleLogic): RuleGroup {
  return { id: nextId('group'), logic, conditions: [] }
}

export function addCondition(
  nodes: readonly RuleNode[],
  index: number,
  node: RuleNode,
  catalog: RuleFieldsCatalog,
): RuleNode[] {
  // The catalog parameter is part of the frozen unit-06 contract; bound
  // gating (max_group_children / max_leaves) is exercised at the dialog
  // level (step 2) and flagged by clientValidate — insertion is pure.
  void catalog
  const at = Math.max(0, Math.min(index, nodes.length))
  return [...nodes.slice(0, at), node, ...nodes.slice(at)]
}

export function removeCondition(nodes: readonly RuleNode[], id: string): RuleNode[] {
  const out: RuleNode[] = []
  for (const node of nodes) {
    if (node.id === id) continue
    out.push(isGroup(node) ? { ...node, conditions: removeCondition(node.conditions, id) } : node)
  }
  return out
}

export function setLeafValue(node: LeafRule, value: string | number): LeafRule {
  return { ...node, value }
}

export function toggleLogic(node: RuleGroup): RuleGroup
export function toggleLogic(node: RootRules): RootRules
export function toggleLogic(node: RuleGroup | RootRules): RuleGroup | RootRules {
  return { ...node, logic: node.logic === 'ALL' ? 'ANY' : 'ALL' }
}

export function setLimit(root: RootRules, limit: number | null): RootRules {
  return { ...root, limit }
}

export function setSort(root: RootRules, sort: RuleSort | null): RootRules {
  return { ...root, sort }
}

/** Deepest node depth counting the root as depth 1 — the backend's
 * convention: validate_rules parses root's children at depth 2 and
 * _parse_node raises for depth > max_depth. */
export function depthOf(tree: RootRules): number {
  return tree.conditions.length === 0 ? 1 : 1 + Math.max(...tree.conditions.map(nodeDepth))
}

function nodeDepth(node: RuleNode): number {
  if (!isGroup(node)) return 1
  return node.conditions.length === 0 ? 1 : 1 + Math.max(...node.conditions.map(nodeDepth))
}

// -------------------------------------------------------------- serialize

function serializeNode(node: RuleNode): Record<string, unknown> {
  if (!isGroup(node)) return { field: node.field, op: node.op, value: node.value }
  return { logic: node.logic, conditions: node.conditions.map(serializeNode) }
}

/** The frozen D1 JSON: {logic, conditions, limit?, sort?} — no ids, and
 * limit/sort keys OMITTED when null (the canonical stored form, D1). */
export function serialize(tree: RootRules): object {
  const out: Record<string, unknown> = {
    logic: tree.logic,
    conditions: tree.conditions.map(serializeNode),
  }
  if (tree.limit !== null) out['limit'] = tree.limit
  if (tree.sort !== null) out['sort'] = { field: tree.sort.field, direction: tree.sort.direction }
  return out
}

// ----------------------------------------------------------- deserialize

function deserializeNode(node: WireRuleLeaf | WireRuleGroup): RuleNode {
  if ('conditions' in node) {
    return { id: nextId('group'), logic: node.logic, conditions: node.conditions.map(deserializeNode) }
  }
  return { id: nextId('leaf'), field: node.field, op: node.op, value: node.value }
}

/**
 * The wire D1 object (GET /playlists/{id}'s parsed `rules`) -> the editor
 * tree with fresh ids (unit-06 step 2: the edit preload). Exact inverse of
 * serialize for any grammar-valid x: serialize(deserializeRules(x))
 * deep-equals x (limit/sort absent -> null -> omitted again).
 */
export function deserializeRules(rules: SmartRules): RootRules {
  return {
    logic: rules.logic,
    conditions: rules.conditions.map(deserializeNode),
    limit: rules.limit ?? null,
    sort: rules.sort ? { field: rules.sort.field, direction: rules.sort.direction } : null,
  }
}

// ---------------------------------------------------------- clientValidate

function countLeaves(nodes: readonly RuleNode[]): number {
  return nodes.reduce((sum, node) => sum + (isGroup(node) ? countLeaves(node.conditions) : 1), 0)
}

/**
 * Fast-feedback mirror of the frozen bounds (D5) — the backend 422 remains
 * the authority. Each issue names the node that breaks its bound: the
 * too-deep node, the overloaded group, the bad leaf; whole-rule bounds
 * (root children, total leaves, limit/sort) name ROOT_NODE_ID.
 */
/** True when the tree holds a numeric value JSON cannot carry (Infinity/
 * -Infinity — reachable via <input type="number"> "1e999"): serialize would
 * emit `null` and the backend would read the field as ABSENT — a silent
 * mutation of what the user typed. The dialog disables Save while this
 * holds; clientValidate names the offender for the inline issue. */
export function hasNonFiniteNumbers(tree: RootRules): boolean {
  if (tree.limit !== null && !Number.isFinite(tree.limit)) {
    return true
  }
  return anyNonFinite(tree.conditions)
}

function anyNonFinite(nodes: readonly RuleNode[]): boolean {
  return nodes.some((node) =>
    'conditions' in node
      ? anyNonFinite(node.conditions)
      : typeof node.value === 'number' && !Number.isFinite(node.value),
  )
}

export function clientValidate(tree: RootRules, catalog: RuleFieldsCatalog): RuleIssue[] {
  const issues: RuleIssue[] = []
  const b = catalog.bounds

  if (!catalog.logics.includes(tree.logic)) {
    issues.push({
      nodeId: ROOT_NODE_ID,
      message: `unknown logic: ${JSON.stringify(tree.logic)} (allowed: ${catalog.logics.join(', ')})`,
    })
  }
  if (tree.conditions.length > b.max_group_children) {
    issues.push({
      nodeId: ROOT_NODE_ID,
      message: `a group may have at most ${b.max_group_children} conditions`,
    })
  }
  const totalLeaves = countLeaves(tree.conditions)
  if (totalLeaves > b.max_leaves) {
    issues.push({
      nodeId: ROOT_NODE_ID,
      message: `a rule may have at most ${b.max_leaves} leaves`,
    })
  }
  if (tree.limit !== null) {
    if (!Number.isInteger(tree.limit) || tree.limit < b.min_limit || tree.limit > b.max_limit) {
      issues.push({
        nodeId: ROOT_NODE_ID,
        message: `limit must be between ${b.min_limit} and ${b.max_limit}, got ${tree.limit}`,
      })
    }
    if (tree.sort === null) {
      issues.push({
        nodeId: ROOT_NODE_ID,
        message: 'limit requires sort (a LIMIT without ORDER BY is non-deterministic)',
      })
    }
  }
  if (tree.sort !== null && !catalog.sort_fields.includes(tree.sort.field)) {
    issues.push({
      nodeId: ROOT_NODE_ID,
      message: `unknown field: ${JSON.stringify(tree.sort.field)}`,
    })
  }

  for (const node of tree.conditions) walkForIssues(node, 2, catalog, issues)
  return issues
}

function walkForIssues(
  node: RuleNode,
  depth: number,
  catalog: RuleFieldsCatalog,
  issues: RuleIssue[],
): void {
  const b = catalog.bounds
  if (depth > b.max_depth) {
    // The backend raises while parsing the node AT the offending depth, so
    // the issue is attributed to this node; its subtree is not re-checked.
    issues.push({ nodeId: node.id, message: `nesting depth exceeds ${b.max_depth}` })
    return
  }
  if (!isGroup(node)) {
    validateLeaf(node, catalog, issues)
    return
  }
  if (node.conditions.length > b.max_group_children) {
    issues.push({
      nodeId: node.id,
      message: `a group may have at most ${b.max_group_children} conditions`,
    })
  }
  for (const child of node.conditions) walkForIssues(child, depth + 1, catalog, issues)
}

function validateLeaf(node: LeafRule, catalog: RuleFieldsCatalog, issues: RuleIssue[]): void {
  const b = catalog.bounds
  const entry = catalog.fields.find((f) => f.field === node.field)
  if (!entry) {
    issues.push({ nodeId: node.id, message: `unknown field: ${JSON.stringify(node.field)}` })
    return
  }
  if (!entry.operators.includes(node.op)) {
    issues.push({
      nodeId: node.id,
      message:
        `operator ${JSON.stringify(node.op)} is not allowed for field ` +
        `${JSON.stringify(node.field)} (allowed: ${entry.operators.join(', ')})`,
    })
  }
  switch (entry.value_kind) {
    case 'rating':
      checkInt(node, b.rating_min, b.rating_max, issues)
      break
    case 'count':
    case 'duration':
      checkInt(node, 0, null, issues)
      break
    case 'date':
      if (typeof node.value !== 'string' || !ISO_8601_UTC.test(node.value)) {
        issues.push({
          nodeId: node.id,
          message: `value must be an ISO-8601 date string, got ${JSON.stringify(node.value)}`,
        })
      }
      break
    default:
      if (typeof node.value !== 'string' || node.value.trim().length === 0) {
        issues.push({
          nodeId: node.id,
          message: `value must be a non-empty string, got ${JSON.stringify(node.value)}`,
        })
      }
  }
}

function checkInt(
  node: LeafRule,
  minimum: number,
  maximum: number | null,
  issues: RuleIssue[],
): void {
  // Mirrors the backend _bounded_int: StrictInt (bool and non-integer
  // rejected — Number.isInteger covers the integer-valued float case).
  // Non-finite numbers are named explicitly: JSON.stringify(Infinity) is
  // "null", so an Infinity that reached serialize would silently DELETE
  // the value from the request — clientValidate must flag it and the
  // dialog gates Save on hasNonFiniteNumbers.
  if (typeof node.value === 'number' && !Number.isFinite(node.value)) {
    issues.push({
      nodeId: node.id,
      message: `value must be an int, got ${String(node.value)}`,
    })
    return
  }
  if (typeof node.value !== 'number' || !Number.isInteger(node.value)) {
    issues.push({
      nodeId: node.id,
      message: `value must be an int, got ${JSON.stringify(node.value)}`,
    })
    return
  }
  if (node.value < minimum) {
    issues.push({ nodeId: node.id, message: `value must be >= ${minimum}, got ${node.value}` })
  }
  if (maximum !== null && node.value > maximum) {
    issues.push({ nodeId: node.id, message: `value must be <= ${maximum}, got ${node.value}` })
  }
}

// ------------------------------------------------------- 422 input mapping

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** A 422 entry's `input` is a rule node iff it carries field+op+value
 * (leaf) or logic+conditions (group) — the D5 422-surfacing predicate. */
export function isRuleNodeInput(obj: unknown): boolean {
  if (!isPlainObject(obj)) return false
  const leaf = 'field' in obj && 'op' in obj && 'value' in obj
  const group = 'logic' in obj && 'conditions' in obj
  return leaf || group
}

function jsonDeepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false
    return a.every((item, i) => jsonDeepEqual(item, b[i]))
  }
  if (isPlainObject(a) && isPlainObject(b)) {
    const keysA = Object.keys(a)
    const keysB = Object.keys(b)
    if (keysA.length !== keysB.length || !keysA.every((k) => k in b)) return false
    return keysA.every((k) => jsonDeepEqual(a[k], b[k]))
  }
  return false
}

/** Deep equality between a 422 entry's `input` and the SERIALIZED form of
 * an editor node (ids stripped, first match wins in DFS order). The root
 * itself is not searchable (RootRules carries no id). */
export function findNodeByPayload(tree: RootRules, obj: unknown): string | null {
  for (const node of tree.conditions) {
    const found = findInNode(node, obj)
    if (found !== null) return found
  }
  return null
}

function findInNode(node: RuleNode, obj: unknown): string | null {
  if (jsonDeepEqual(serializeNode(node), obj)) return node.id
  if (isGroup(node)) {
    for (const child of node.conditions) {
      const found = findInNode(child, obj)
      if (found !== null) return found
    }
  }
  return null
}

// ----------------------------------------------------------- date conversion

/**
 * `<input type="datetime-local">` value (`YYYY-MM-DDTHH:MM[:SS]`) → the
 * ISO-8601 UTC string the frozen grammar accepts
 * (`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$`).
 *
 * Environment-tz convention (D5: "relative expressions are client-side
 * computation"): the value carries no offset, so `new Date(value)`
 * interprets it as LOCAL time in the runtime's timezone; the conversion
 * emits the same instant rendered in UTC. Results are therefore tz-
 * dependent BY DESIGN — the user picks wall-clock time in their own zone.
 */
export function localDateTimeToUtcIso(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    throw new Error(`not a datetime-local value: ${JSON.stringify(value)}`)
  }
  return date.toISOString()
}
