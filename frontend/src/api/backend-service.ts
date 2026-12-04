import { fetchJson, postJson, request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult, CrossModuleResult } from '@/data/types'

export { moduleMeta, request }
export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const result: PageResult = await fetchJson(`/api/${key}?${query}`)
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  return await postJson(`/api/${key}`, { values })
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  return await postJson(`/api/${key}/${id}/actions`, { action })
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<{ snapshot: string; content: string }> {
  const query = new URLSearchParams(filters)
  query.set('download', 'false')
  const result = await fetchJson<{ snapshot: string; content: string; module: string }>(
    `/api/${key}/export?${query.toString()}`,
  )
  const blob = new Blob([result.content], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}-${result.snapshot}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
  return result
}

/** 按导出快照重新取得同一次导出内容，用于核对已下载文件。 */
export async function fetchExportSnapshot(
  key: string,
  snapshot: string,
): Promise<{ snapshot: string; content: string }> {
  return await fetchJson(`/api/${key}/export?snapshot=${encodeURIComponent(snapshot)}&download=false`)
}

/** 年报对账单：本轮采用多少公斤、差额去哪张补刊结算。 */
export async function loadStatement(year: string): Promise<Record<string, unknown>> {
  return await fetchJson(`/api/annual_output/statement?year=${encodeURIComponent(year)}`)
}

/** 采收编号 → 原称重、更正单与补刊轨迹。 */
export async function loadHarvestWeights(year: string): Promise<Record<string, unknown>> {
  return await fetchJson(`/api/harvest/weights?year=${encodeURIComponent(year)}`)
}

/** 经办人按核对表指认原称重，从采收记录提交更正请求。 */
export async function submitHarvestCorrection(
  harvestId: number,
  values: Record<string, string>,
): Promise<ActionResult> {
  return await postJson(`/api/harvest/${harvestId}/correction`, { values })
}

export async function loadOverview(): Promise<OverviewResult> {
  return await fetchJson('/api/overview')
}

/** 跨模块关联查询：查询 target 模块中引用 source 模块中 sourceId 的记录 */
export async function crossModuleQuery(
  sourceModule: string,
  sourceId: number,
  targetModule: string,
  linkField?: string,
): Promise<CrossModuleResult> {
  const params = new URLSearchParams()
  if (linkField) params.set('link_field', linkField)
  const query = params.toString()
  return await fetchJson(`/api/cross/${sourceModule}/${sourceId}/${targetModule}${query ? '?' + query : ''}`)
}

/** 查看模块的跨模块引用关系 */
export async function moduleReferences(module: string): Promise<{
  module: string
  entity: string
  references_out: Record<string, string>
  referenced_by: { module: string; via_field: string }[]
}> {
  return await fetchJson(`/api/refs/${module}`)
}

/** 全程链路追踪：从任意模块的记录出发，获取完整上下游链路 */
export async function traceEntryChain(
  module: string,
  entryId: number,
): Promise<{
  entry: { module: string; id: number; data: Record<string, unknown> }
  upstream: { module: string; field: string; value: string; data: Record<string, unknown> }[]
  downstream: { module: string; field: string; value: string; data: Record<string, unknown> }[]
  upstream_count: number
  downstream_count: number
}> {
  return await fetchJson(`/api/trace/${module}/${entryId}`)
}

/** 全链路完整性校验：检查所有三条业务链路的跨模块引用是否都有效 */
export async function checkChains(): Promise<{
  [variety: string]: { entries: number; errors: string[]; status: string } | { total_chains: number; total_errors: number; all_valid: boolean }
}> {
  return await fetchJson('/api/chains/check')
}