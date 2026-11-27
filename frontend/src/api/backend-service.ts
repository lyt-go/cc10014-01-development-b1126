import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'
import type { Checklist, ReleaseReview } from '@/domain/startWorkObstacle'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
  size = 200,
): Promise<PageResult> {
  const query = new URLSearchParams({ ...filters, size: String(size) }).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export type DependentStatus = {
  module: string
  entry_id: number
  entry: Record<string, unknown>
  upstream: { module: string; id: number; name: string; status: string }[]
  downstream: { module: string; id: number; name: string; status: string }[]
}

export async function fetchDependentStatus(
  moduleKey: string,
  entryId: number,
): Promise<DependentStatus> {
  const response = await request(`/api/cross-module/dependent-status/${moduleKey}/${entryId}`)
  if (!response.ok) throw new Error('跨模块状态查询失败')
  return await response.json()
}

export async function fetchDependencyGraph(): Promise<{ nodes: unknown[]; edges: unknown[] }> {
  const response = await request('/api/cross-module/dependency-graph')
  if (!response.ok) throw new Error('依赖图加载失败')
  return await response.json()
}

export async function fetchStartWorkChecklist(
  process: string,
  region?: string,
): Promise<Checklist> {
  const query = new URLSearchParams({ 工序名称: process })
  if (region) query.set('施工区域', region)
  const response = await request(`/api/start-work/checklist?${query.toString()}`)
  if (!response.ok) throw new Error('开工清单读取失败')
  return await response.json()
}

export async function fetchStartWorkChecklistByEntry(entryId: number): Promise<Checklist> {
  const response = await request(`/api/start-work/checklist/${entryId}`)
  if (!response.ok) throw new Error('开工清单读取失败')
  return await response.json()
}

export async function dispatchStartWorkTask(values: {
  '工序名称': string
  '施工区域': string
  '缺项类型': string
  '缺项标识'?: string
  '责任人'?: string
  '备注说明'?: string
}): Promise<ActionResult> {
  const response = await request('/api/start-work/dispatch', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function fetchReleaseReview(scheduleId: number): Promise<ReleaseReview> {
  const response = await request(`/api/start-work/release/${scheduleId}`)
  if (!response.ok) throw new Error('发布核验依据读取失败')
  return await response.json()
}
