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

    <section v-if="meta.key === 'threshold'" class="threshold-panel" data-testid="effective-config-panel">
      <div class="panel-head">
        <h3>当前有效参数核对</h3>
        <button class="btn ghost" type="button" data-testid="refresh-effective-config" @click="loadEffectiveConfig">
          刷新有效配置
        </button>
      </div>
      <p class="panel-hint">
        已确认项来自管理员确认过的阈值记录；缺省项只是模型判停用的默认值，不是确认记录；
        显式设为 0 的参数仍在已确认项中。读取时间：{{ effectiveConfig?.captured_at ?? '—' }}
      </p>
      <p v-if="configLoading" class="panel-hint">读取中…</p>
      <p v-if="configError" class="error-text">{{ configError }}</p>
      <div v-if="effectiveConfig" class="config-groups">
        <article class="config-group" data-testid="config-confirmed">
          <h4>已确认有效项（{{ effectiveConfig.confirmed.length }}）</h4>
          <table v-if="effectiveConfig.confirmed.length" class="data-table config-table">
            <thead><tr><th>参数名称</th><th>当前值</th><th>出处记录</th><th>说明</th></tr></thead>
            <tbody>
              <tr v-for="param in effectiveConfig.confirmed" :key="`c-${param.name}`">
                <td>{{ param.name }}</td>
                <td>{{ param.value }}</td>
                <td>{{ provenanceText(param) }}</td>
                <td>{{ param.note }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-inline">暂无管理员确认的参数，预测将使用模型缺省值。</p>
        </article>
        <article class="config-group" data-testid="config-defaults">
          <h4>模型缺省项（{{ effectiveConfig.defaults.length }}，未确认）</h4>
          <table v-if="effectiveConfig.defaults.length" class="data-table config-table">
            <thead><tr><th>参数名称</th><th>缺省值</th><th>出处记录</th><th>说明</th></tr></thead>
            <tbody>
              <tr v-for="param in effectiveConfig.defaults" :key="`d-${param.name}`">
                <td>{{ param.name }}</td>
                <td>{{ param.value }}</td>
                <td>{{ provenanceText(param) }}</td>
                <td>{{ param.note }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-inline">无缺省项。</p>
        </article>
        <article class="config-group" data-testid="config-unconfigured">
          <h4>未配置且无缺省值（{{ effectiveConfig.unconfigured.length }}）</h4>
          <table v-if="effectiveConfig.unconfigured.length" class="data-table config-table">
            <thead><tr><th>参数名称</th><th>当前值</th><th>出处记录</th><th>说明</th></tr></thead>
            <tbody>
              <tr v-for="param in effectiveConfig.unconfigured" :key="`u-${param.name}`">
                <td>{{ param.name }}</td>
                <td>{{ param.value }}</td>
                <td>{{ provenanceText(param) }}</td>
                <td>{{ param.note }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-inline">无未配置项。</p>
        </article>
      </div>
    </section>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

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
              v-if="meta.key === 'intent_predict'"
              class="link"
              type="button"
              :data-testid="`receipt-${row.id}`"
              @click="openReceipt(Number(row.id))"
            >
              分流判例回执
            </button>
            <button
              v-if="meta.key === 'human_review' && row['关联预测ID']"
              class="link"
              type="button"
              :data-testid="`receipt-${row.id}`"
              @click="openReceipt(Number(row['关联预测ID']))"
            >
              分流判例回执
            </button>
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

    <div v-if="receipt || receiptLoading || receiptError" class="modal-backdrop" data-testid="receipt-modal" @click.self="closeReceipt">
      <div class="modal receipt-modal">
        <h3>分流判例回执</h3>
        <p v-if="receiptLoading" class="panel-hint">读取中…</p>
        <p v-else-if="receiptError" class="error-text">{{ receiptError }}</p>
        <template v-else-if="receipt">
          <dl class="receipt-summary">
            <dt>预测记录</dt><dd>INTE-{{ String(receipt.prediction.id).padStart(4, '0') }}</dd>
            <dt>原始咨询</dt><dd>{{ receipt.prediction['原始咨询'] }}</dd>
            <dt>预测分类</dt><dd>{{ receipt.prediction['预测分类'] }}</dd>
            <dt>置信度分数</dt><dd>{{ receipt.prediction['置信度分数'] }}</dd>
            <dt>关联复核</dt>
            <dd>{{ receipt.linked_review ? `HUMA-${String(receipt.linked_review.id).padStart(4, '0')}` : '无自动复核记录' }}</dd>
          </dl>

          <h4>本次实际使用的判停参数（冻结快照）</h4>
          <p class="panel-hint">参数快照时间：{{ receipt.basis?.captured_at ?? '—' }}，配置页之后刷新不改变这里的依据。</p>
          <div v-if="receipt.basis_legacy" class="receipt-legacy" data-testid="receipt-legacy">
            该预测产生于参数留痕上线前，未保存快照，可参考下方当前有效配置，但两者不保证一致。
          </div>
          <table v-else class="data-table config-table" data-testid="receipt-basis-table">
            <thead><tr><th>参数名称</th><th>实际值</th><th>来源</th><th>出处记录</th><th>说明</th></tr></thead>
            <tbody>
              <tr v-for="param in basisParams" :key="`b-${param.name}`">
                <td>{{ param.name }}</td>
                <td>{{ param.value }}</td>
                <td><span :class="['source-badge', `source-${param.source}`]">{{ sourceLabel(param.source) }}</span></td>
                <td>{{ provenanceText(param) }}</td>
                <td>{{ param.note }}</td>
              </tr>
            </tbody>
          </table>

          <h4>当前最新有效配置（独立查看，不回写历史依据）</h4>
          <p class="panel-hint">读取时间：{{ receipt.current_config.captured_at }}</p>
          <table class="data-table config-table" data-testid="receipt-current-table">
            <thead><tr><th>参数名称</th><th>当前值</th><th>来源</th><th>出处记录</th></tr></thead>
            <tbody>
              <tr v-for="param in currentConfigParams" :key="`n-${param.name}`">
                <td>{{ param.name }}</td>
                <td>{{ param.value }}</td>
                <td><span :class="['source-badge', `source-${param.source}`]">{{ sourceLabel(param.source) }}</span></td>
                <td>{{ provenanceText(param) }}</td>
              </tr>
            </tbody>
          </table>
        </template>

        <div class="page-actions">
          <button class="btn primary" type="button" @click="closeReceipt">关闭</button>
        </div>
      </div>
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
  loadEffectiveThresholdConfig,
  loadTriageReceipt,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type {
  EffectiveThresholdConfig,
  EntryRow,
  ResolvedParam,
  TriageReceipt,
} from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 阈值配置页：已确认项与缺省处理分开读取，缺省值不会被当成确认记录。
const effectiveConfig = ref<EffectiveThresholdConfig | null>(null)
const configLoading = ref(false)
const configError = ref('')

// 分流判例回执：历史冻结依据与当前最新有效配置各自独立。
const receipt = ref<TriageReceipt | null>(null)
const receiptLoading = ref(false)
const receiptError = ref('')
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

const basisParams = computed<ResolvedParam[]>(() =>
  receipt.value?.basis ? Object.values(receipt.value.basis.params) : [],
)

const currentConfigParams = computed<ResolvedParam[]>(() => {
  if (!receipt.value) return []
  const config = receipt.value.current_config
  return [...config.confirmed, ...config.defaults, ...config.unconfigured]
})

function sourceLabel(source: ResolvedParam['source']): string {
  if (source === 'confirmed') return '已确认'
  if (source === 'default') return '模型缺省'
  return '未配置'
}

function provenanceText(param: ResolvedParam): string {
  if (param.record_id === null) {
    return param.source === 'confirmed' ? '—' : '无确认记录'
  }
  const code = param.登记编号 ?? `记录#${param.record_id}`
  return param.生效时间 ? `${code}｜生效 ${param.生效时间}` : code
}

async function loadEffectiveConfig() {
  configLoading.value = true
  configError.value = ''
  try {
    effectiveConfig.value = await loadEffectiveThresholdConfig()
  } catch (error) {
    configError.value = error instanceof Error ? error.message : '有效配置读取失败'
  } finally {
    configLoading.value = false
  }
}

async function openReceipt(predictionId: number) {
  receipt.value = null
  receiptError.value = ''
  receiptLoading.value = true
  try {
    receipt.value = await loadTriageReceipt(predictionId)
  } catch (error) {
    receiptError.value = error instanceof Error ? error.message : '分流判例回执读取失败'
  } finally {
    receiptLoading.value = false
  }
}

function closeReceipt() {
  receipt.value = null
  receiptError.value = ''
}

function resetFilters() {
  filters.value = {}
  void reload()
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
    if (meta.key === 'threshold') await loadEffectiveConfig()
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
    // 阈值发布后同步刷新有效配置面板，列表记录与有效项读法同源。
    if (meta.key === 'threshold') await loadEffectiveConfig()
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

onMounted(() => {
  void reload()
  if (props.moduleKey === 'threshold') void loadEffectiveConfig()
})
</script>
