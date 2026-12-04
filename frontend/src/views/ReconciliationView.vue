<template>
  <section class="page" data-module="yield_reconciliation">
    <header class="page-head">
      <div>
        <h2>产量差异核对表</h2>
        <p class="page-desc">
          按统计年度列出逐批称重依据；合作社按表上的采收编号指认原称重发起更正，年报员核到本次更正的公斤数。
        </p>
      </div>
      <div class="page-actions">
        <label class="filter-item">
          <span>统计年度</span>
          <input v-model="year" data-testid="recon-year" placeholder="如 2026" @change="reload" />
        </label>
        <button class="btn primary" data-testid="recon-export" type="button" @click="download">
          导出核对表
        </button>
        <button class="btn" data-testid="recon-resnapshot" type="button" :disabled="!snapshot" @click="resnapshot">
          按快照重新取得
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">统计年度</span>
        <strong class="stat-value">{{ year || '—' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">本轮采用合计公斤</span>
        <strong class="stat-value">{{ statement?.currentTotal ?? '—' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已导出快照</span>
        <strong class="stat-value">{{ snapshot || '—' }}</strong>
      </article>
    </div>

    <p v-if="message" class="page-desc" data-testid="recon-message">{{ message }}</p>
    <p v-if="errorMessage" class="error-text" data-testid="recon-error">{{ errorMessage }}</p>

    <div class="table-scroll"><table class="data-table" data-testid="recon-batches">
      <thead>
        <tr>
          <th>采收编号</th><th>采收日期</th><th>地块编号</th>
          <th>原称重公斤</th><th>已核准更正公斤</th><th>本轮采用公斤</th>
          <th>是否采信</th><th>迟报标记</th><th>后续办理</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in batches" :key="item.采收编号" :data-testid="`recon-${item.采收编号}`">
          <td>{{ item.采收编号 }}</td>
          <td>{{ item.采收日期 }}</td>
          <td>{{ item.地块编号 }}</td>
          <td>{{ item.原称重公斤 }}</td>
          <td>{{ item.已核准更正公斤 }}</td>
          <td>{{ item.本轮采用公斤 }}</td>
          <td>{{ item.是否采信 }}</td>
          <td>{{ item.迟报标记 }}</td>
          <td>{{ item.未采信原因 || item.后续办理 || '—' }}</td>
          <td>
            <button
              class="link"
              type="button"
              :data-testid="`recon-correct-${item.采收编号}`"
              @click="startCorrection(item)"
            >
              发起更正
            </button>
          </td>
        </tr>
        <tr v-if="!batches.length">
          <td colspan="10" class="empty-state">该年度暂无可核对批次</td>
        </tr>
      </tbody>
    </table></div>

    <h3 class="section-title">正式轮对账</h3>
    <div class="table-scroll"><table class="data-table" data-testid="recon-statement">
      <thead>
        <tr><th>正式轮</th><th>生效版本</th><th>本轮采用合计公斤</th><th>采集批次</th></tr>
      </thead>
      <tbody>
        <tr>
          <td>{{ statement?.official?.登记编号 || '—' }}</td>
          <td>{{ statement?.official?.生效版本 || '—' }}</td>
          <td data-testid="recon-current-total">{{ statement?.currentTotal ?? '—' }}</td>
          <td>{{ batches.filter((item) => item.是否采信 === '是').length }} 批</td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="statement?.supplements?.length" class="table-scroll"><table class="data-table" data-testid="recon-supplements">
      <thead>
        <tr><th>补刊编号</th><th>关联更正单</th><th>原单号</th><th>结算公斤</th><th>状态</th></tr>
      </thead>
      <tbody>
        <tr v-for="row in statement.supplements" :key="row.补刊编号">
          <td>{{ row.补刊编号 }}</td>
          <td>{{ row.关联更正单 }}</td>
          <td>{{ row.原单号 }}</td>
          <td>{{ row.结算公斤 }}</td>
          <td>{{ row.状态 }}</td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCorrection" class="modal-backdrop" data-testid="correction-modal">
      <form class="modal" @submit.prevent="submitCorrection">
        <h3>按核对表发起称重更正</h3>
        <p class="page-desc">
          采收编号 {{ correcting?.采收编号 }}（{{ correcting?.采收日期 }} · {{ correcting?.地块编号 }}），
          原称重 {{ correcting?.原称重公斤 }} 公斤。
        </p>
        <label class="create-field">
          <span>关联核对表</span>
          <input v-model="correctionForm.关联核对表" data-testid="correction-sheet" readonly />
        </label>
        <label class="create-field">
          <span>原称重公斤</span>
          <input v-model="correctionForm.原称重公斤" data-testid="correction-original" readonly />
        </label>
        <label class="create-field">
          <span>更正公斤（+/-）</span>
          <input v-model="correctionForm.更正公斤" data-testid="correction-delta" placeholder="如 +2" required />
        </label>
        <label class="create-field">
          <span>申请人</span>
          <input v-model="correctionForm.申请人" data-testid="correction-applicant" placeholder="合作社经办人" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCorrection = false">取消</button>
          <button class="btn primary" data-testid="correction-submit" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '提交更正' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  downloadEntries,
  fetchExportSnapshot,
  loadHarvestWeights,
  loadStatement,
} from '@/api/backend-service'
import { postJson } from '@/api/client'

type Batch = {
  采收编号: string
  采收日期: string
  地块编号: string
  原称重公斤: number
  已核准更正公斤: number
  本轮采用公斤: number
  是否采信: string
  迟报标记: string
  未采信原因?: string
  后续办理?: string
}

type Statement = {
  currentTotal?: number
  official?: { 登记编号: string; 生效版本: string } | null
  supplements?: { 补刊编号: string; 关联更正单: string; 原单号: string; 结算公斤: string; 状态: string }[]
  batches?: Batch[]
}

const year = ref('2026')
const batches = ref<Batch[]>([])
const statement = ref<Statement | null>(null)
const snapshot = ref('')
const message = ref('')
const errorMessage = ref('')
const showCorrection = ref(false)
const submitting = ref(false)
const correcting = ref<Batch | null>(null)
const correctionForm = ref<Record<string, string>>({})

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await loadHarvestWeights(year.value)
    batches.value = (payload.批次 as Batch[]) || []
    const raw = await loadStatement(year.value)
    const official = raw.正式轮 as Statement['official']
    statement.value = {
      currentTotal: Number(raw.本轮采用合计公斤 ?? 0),
      official,
      supplements: (raw.补刊 as Statement['supplements']) || [],
      batches: (payload.批次 as Batch[]) || [],
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核对表读取失败'
  }
}

async function download() {
  errorMessage.value = ''
  message.value = ''
  try {
    const result = await downloadEntries('yield_reconciliation', { 统计年度: year.value })
    snapshot.value = result.snapshot
    message.value = `已下载 ${result.snapshot}，可用快照重新取得同一次内容`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

async function resnapshot() {
  errorMessage.value = ''
  try {
    const result = await fetchExportSnapshot('yield_reconciliation', snapshot.value)
    message.value = `快照 ${result.snapshot} 内容长度 ${result.content.length}，与已下载文件一致`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '快照读取失败'
  }
}

function startCorrection(item: Batch) {
  correcting.value = item
  correctionForm.value = {
    关联核对表: `RECON-${year.value}-01`,
    原称重公斤: String(item.原称重公斤),
    更正公斤: '',
    申请人: '',
  }
  message.value = ''
  showCorrection.value = true
}

async function submitCorrection() {
  if (!correcting.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    const delta = correctionForm.value.更正公斤
    const result = await postJson<{ ok: boolean; message: string; entry?: { 更正单号?: string } }>(
      `/api/harvest/${encodeURIComponent(correcting.value.采收编号)}/correction`,
      { values: { ...correctionForm.value, 更正公斤: delta } },
    )
    if (!result.ok) throw new Error(result.message)
    message.value = result.message
    showCorrection.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '更正提交失败'
  } finally {
    submitting.value = false
  }
}

onMounted(reload)
</script>
