<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div v-if="isAnnual" class="statement-panel" data-testid="annual-statement">
      <div class="page-head">
        <div>
          <h3>年度对账单</h3>
          <p class="page-desc">按统计年度核对：本轮采用多少公斤，未采信的更正和迟报如何继续办理。</p>
        </div>
        <div class="page-actions">
          <input v-model="statementYear" data-testid="statement-year" placeholder="统计年度" />
          <button class="btn" data-testid="statement-load" type="button" @click="loadStatementPanel">对账</button>
        </div>
      </div>
      <p v-if="statementMessage" class="page-desc" data-testid="statement-message">{{ statementMessage }}</p>
      <div v-if="statementPanel" class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>采收编号</th><th>采收日期</th><th>地块</th><th>原称重</th><th>已核准更正</th><th>本轮采用</th><th>是否采信</th><th>后续办理</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in statementBatches" :key="item.采收编号">
            <td>{{ item.采收编号 }}</td>
            <td>{{ item.采收日期 }}</td>
            <td>{{ item.地块编号 }}</td>
            <td>{{ item.原称重公斤 }}</td>
            <td>{{ item.已核准更正公斤 }}</td>
            <td>{{ item.本轮采用公斤 }}</td>
            <td>{{ item.是否采信 }}</td>
            <td>{{ item.未采信原因 || item.后续办理 || '—' }}</td>
          </tr>
        </tbody>
      </table></div>
    </div>

    <div v-if="isHarvest" class="statement-panel" data-testid="harvest-correction-panel">
      <div class="page-head">
        <div>
          <h3>按核对表提交更正</h3>
          <p class="page-desc">填入采收编号（如 HARV-004）、更正公斤和申请人，提交后生成独立更正单。</p>
        </div>
      </div>
      <form class="filter-bar" @submit.prevent="submitQuickCorrection">
        <label class="filter-item"><span>采收编号</span><input v-model="quickCorrection.采收编号" data-testid="quick-harvest" required /></label>
        <label class="filter-item"><span>原称重公斤</span><input v-model="quickCorrection.原称重公斤" data-testid="quick-original" /></label>
        <label class="filter-item"><span>更正公斤</span><input v-model="quickCorrection.更正公斤" data-testid="quick-delta" required /></label>
        <label class="filter-item"><span>申请人</span><input v-model="quickCorrection.申请人" data-testid="quick-applicant" /></label>
        <button class="btn primary" data-testid="quick-submit" type="submit">提交更正</button>
      </form>
      <p v-if="quickMessage" class="page-desc" data-testid="quick-message">{{ quickMessage }}</p>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadStatement,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { postJson } from '@/api/client'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isAnnual = props.moduleKey === 'annual_output'
const isHarvest = props.moduleKey === 'harvest'
const statementYear = ref('2026')
const statementPanel = ref<Record<string, unknown> | null>(null)
const statementMessage = ref('')
const quickCorrection = ref<Record<string, string>>({ 采收编号: '', 原称重公斤: '', 更正公斤: '', 申请人: '' })
const quickMessage = ref('')
const statementBatches = computed(() =>
  ((statementPanel.value?.批次 as Record<string, unknown>[]) || []) as Array<Record<string, string>>,
)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function loadStatementPanel() {
  statementMessage.value = ''
  try {
    statementPanel.value = await loadStatement(statementYear.value)
    statementMessage.value = `已取得 ${statementYear.value} 年度对账口径`
  } catch (error) {
    statementMessage.value = error instanceof Error ? error.message : '对账读取失败'
  }
}

async function submitQuickCorrection() {
  quickMessage.value = ''
  try {
    const result = await postJson<{ ok: boolean; message: string }>(
      `/api/harvest/${encodeURIComponent(quickCorrection.value.采收编号)}/correction`,
      { values: { ...quickCorrection.value } },
    )
    quickMessage.value = result.message
    if (result.ok) await reload()
  } catch (error) {
    quickMessage.value = error instanceof Error ? error.message : '更正提交失败'
  }
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
