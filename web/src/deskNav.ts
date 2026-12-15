import type { DeskPersona } from './hooks/usePersona'
import type { DeskTab } from './types'

export type NavItem = { id: DeskTab; label: string; hint: string }

export type NavGroup = { id: string; label: string; items: NavItem[] }

const ALL: NavItem[] = [
  { id: 'command', label: 'Command', hint: 'Where to go next' },
  { id: 'orbit', label: 'Orbit', hint: '3D universe' },
  { id: 'today', label: 'Today', hint: 'Swing digest' },
  { id: 'ops', label: 'Ops', hint: 'Radar, scores, exits' },
  { id: 'screens', label: 'Screens', hint: 'One review list' },
  { id: 'rules', label: 'Terminal', hint: 'Rule scanner' },
  { id: 'flow', label: 'Flow', hint: 'OI, CVD, funding' },
  { id: 'charts', label: 'Charts', hint: 'Equity and price' },
  { id: 'book', label: 'Allocation', hint: 'Ranked book' },
  { id: 'journal', label: 'Journal', hint: 'Fills and paper' },
  { id: 'guide', label: 'Guide', hint: 'How the desk trades' },
  { id: 'agents', label: 'Agents', hint: 'Briefing' },
  { id: 'flows', label: 'Loop', hint: 'Operator steps' },
]

/** Sidebar order. Each module appears in one group. */
const GROUP_DEFS: { id: string; label: string; ids: DeskTab[] }[] = [
  { id: 'start', label: 'Start', ids: ['command', 'orbit', 'today'] },
  { id: 'scan', label: 'Scan', ids: ['ops', 'screens', 'rules'] },
  { id: 'market', label: 'Market', ids: ['flow', 'charts'] },
  { id: 'record', label: 'Record', ids: ['book', 'journal'] },
  { id: 'reference', label: 'Reference', ids: ['guide', 'agents', 'flows'] },
]

const OBSERVER_IDS: DeskTab[] = [
  'command',
  'orbit',
  'today',
  'screens',
  'charts',
  'guide',
  'book',
  'journal',
  'flows',
]
const SPACEMAN_IDS: DeskTab[] = [
  'command',
  'orbit',
  'ops',
  'rules',
  'flow',
  'screens',
  'charts',
  'agents',
  'book',
  'journal',
  'flows',
]

function allowedIds(persona: DeskPersona | null): Set<DeskTab> {
  if (persona === 'spaceman') return new Set(SPACEMAN_IDS)
  if (persona === 'observer') return new Set(OBSERVER_IDS)
  return new Set(ALL.map((n) => n.id))
}

export function navForPersona(persona: DeskPersona | null): NavItem[] {
  const set = allowedIds(persona)
  return ALL.filter((n) => set.has(n.id))
}

export function navGroupsForPersona(persona: DeskPersona | null): NavGroup[] {
  const set = allowedIds(persona)
  const byId = new Map(ALL.map((item) => [item.id, item]))
  return GROUP_DEFS.map((group) => ({
    id: group.id,
    label: group.label,
    items: group.ids.flatMap((id) => {
      const item = byId.get(id)
      return item && set.has(id) ? [item] : []
    }),
  })).filter((group) => group.items.length > 0)
}

export function groupForTab(tab: DeskTab): NavGroup | undefined {
  return navGroupsForPersona(null).find((group) => group.items.some((item) => item.id === tab))
}

export function defaultTabForPersona(persona: DeskPersona): DeskTab {
  void persona
  return 'command'
}

export function labelForTab(tab: DeskTab): string {
  const item = ALL.find((n) => n.id === tab)
  const group = groupForTab(tab)
  if (item && group) return `${group.label} · ${item.label}`
  return item?.label ?? tab
}
