import { describe, expect, it } from 'vitest'
import { groupForTab, navForPersona, navGroupsForPersona } from './deskNav'
import type { DeskTab } from './types'

const ALL_TABS: DeskTab[] = [
  'command',
  'orbit',
  'today',
  'ops',
  'screens',
  'rules',
  'flow',
  'charts',
  'book',
  'journal',
  'flows',
  'agents',
  'guide',
]

describe('desk nav groups', () => {
  it('places every module in exactly one group', () => {
    const groups = navGroupsForPersona(null)
    const ids = groups.flatMap((group) => group.items.map((item) => item.id))
    expect(new Set(ids).size).toBe(ids.length)
    expect(ids.sort()).toEqual([...ALL_TABS].sort())
    expect(groups.map((group) => group.label)).toEqual([
      'Start',
      'Scan',
      'Market',
      'Record',
      'Reference',
    ])
  })

  it('keeps persona filters and drops empty groups', () => {
    const observer = navGroupsForPersona('observer').flatMap((group) => group.items.map((item) => item.id))
    const spaceman = navGroupsForPersona('spaceman').flatMap((group) => group.items.map((item) => item.id))
    expect(observer).not.toContain('ops')
    expect(observer).not.toContain('rules')
    expect(observer).toContain('today')
    expect(spaceman).not.toContain('today')
    expect(spaceman).toContain('ops')
    expect(navForPersona('observer').map((item) => item.id)).toEqual(observer)
  })

  it('names the operator loop apart from the guide', () => {
    const reference = navGroupsForPersona(null).find((group) => group.id === 'reference')
    const labels = reference?.items.map((item) => item.label)
    expect(labels).toEqual(['Guide', 'Agents', 'Loop'])
    expect(groupForTab('flows')?.label).toBe('Reference')
    expect(groupForTab('ops')?.label).toBe('Scan')
  })
})
