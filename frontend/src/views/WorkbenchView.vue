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

    <div v-if="meta.key === 'work_sequence'" class="obstacle-banner">
      <span>安排补交底或补到岗前，先在开工障碍视图核验选中工序的前置、交底和工匠。</span>
      <RouterLink class="link" to="/start-work-obstacle" data-testid="goto-obstacle">
        打开开工障碍视图
      </RouterLink>
    </div>

    <div v-if="meta.key === 'construction_schedule'" class="obstacle-banner">
      <span>排期发布时用开工清单核验资格；发布后可按原核验依据复查现场条件。</span>
    </div>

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

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th v-if="meta.key === 'construction_schedule'">开工待办</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
        >
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td v-if="meta.key === 'construction_schedule'" data-testid="schedule-todo">
            <template v-if="scheduleTodo(row).length">
              <span class="todo-tag">{{ row.开工资格 || '缺项待补' }}</span>
              <ul class="todo-list">
                <li v-for="todo in scheduleTodo(row)" :key="todo">{{ todo }}</li>
              </ul>
            </template>
            <span v-else>{{ row.开工资格 || '—' }}</span>
          </td>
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
            <button
              v-if="meta.key === 'construction_schedule' && row.核验依据id"
              class="link"
              type="button"
              :data-testid="`review-${row.id}`"
              @click="openReleaseReview(row)"
            >
              查看核验依据
            </button>
            <button
              v-if="meta.key === 'work_sequence'"
              class="link"
              type="button"
              :data-testid="`obstacle-${row.id}`"
              @click="openObstacle(row)"
            >
              开工清单
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + (meta.key === 'construction_schedule' ? 3 : 2)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="releaseReview" class="modal-backdrop" data-testid="release-review-modal">
      <section class="modal">
        <h3>发布单核验依据复查</h3>
        <p class="page-desc">
          排期 #{{ releaseReview.排期id }} 于 {{ releaseReview.核验依据.核验时间 }} 发布；
          {{ releaseReview.复查说明 }}
        </p>
        <p><strong>发布结论：</strong>{{ releaseReview.核验依据.结论 }}</p>
        <template v-if="releaseReview.核验依据.迟到补签.length">
          <h4>迟到补签</h4>
          <ul class="review-list">
            <li v-for="item in releaseReview.核验依据.迟到补签" :key="`late-${item.交底id}`">
              交底#{{ item.交底id }}：{{ item.是否采纳 ? '已采纳' : '未采纳' }} —— {{ item.说明 }}
            </li>
          </ul>
        </template>
        <h4>发布时核验清单</h4>
        <table class="data-table">
          <thead>
            <tr><th>类别</th><th>对象</th><th>核验状态</th><th>依据说明</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in releaseReview.核验依据.核验依据.清单" :key="`basis-${item.标识}`">
              <td>{{ item.类型 }}</td>
              <td>{{ item.名称 }}</td>
              <td>{{ item.状态 }}</td>
              <td>{{ item.说明 }}</td>
            </tr>
          </tbody>
        </table>
        <h4>与当前状态差异</h4>
        <p v-if="!releaseReview.差异.length" class="ok-text">当前状态与发布时依据一致。</p>
        <ul v-else class="review-list">
          <li v-for="item in releaseReview.差异" :key="`drift-${item.标识}`">
            {{ item.名称 }}：{{ item.原核验状态 }} → {{ item.当前状态 }}
          </li>
        </ul>
        <div class="page-actions">
          <button class="btn" type="button" @click="releaseReview = null">关闭</button>
        </div>
      </section>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  createEntry,
  downloadEntries,
  fetchReleaseReview,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import type { ReleaseReview } from '@/domain/startWorkObstacle'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const router = useRouter()
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const releaseReview = ref<ReleaseReview | null>(null)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((r) => r.status === meta.statuses[1]).length },
  { label: meta.metrics[2], value: rows.value.filter((r) => r.status === meta.statuses[meta.statuses.length - 1]).length },
])

const statusSummary = computed(() =>
  meta.statuses.map((s) => ({ status: s, count: rows.value.filter((r) => String(r.status) === s).length })),
)

function resetFilters() { filters.value = {}; void reload() }

async function exportRows() {
  errorMessage.value = ''
  try { await downloadEntries(meta.key, filters.value) }
  catch (e) { errorMessage.value = e instanceof Error ? e.message : '导出失败' }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((f) => [f, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true; errorMessage.value = ''
  try {
    const r = await createEntry(meta.key, createValues.value)
    if (!r.ok) throw new Error(r.message)
    showCreate.value = false; await reload()
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '登记失败' }
  finally { creating.value = false }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const r = await applyAction(meta.key, Number(row.id), action)
    if (!r.ok) throw new Error(r.message)
    await reload()
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '操作失败' }
}

function openObstacle(row: EntryRow) {
  void router.push({ path: '/start-work-obstacle', query: { id: String(row.id) } })
}

function scheduleTodo(row: EntryRow): string[] {
  const raw = row.开工待办
  if (Array.isArray(raw)) return raw.map((item) => String(item))
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const parsed = JSON.parse(raw)
      return Array.isArray(parsed) ? parsed.map((item) => String(item)) : [raw]
    } catch {
      return [raw]
    }
  }
  return []
}

async function openReleaseReview(row: EntryRow) {
  errorMessage.value = ''
  try {
    releaseReview.value = await fetchReleaseReview(Number(row.id))
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '核验依据读取失败' }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items; total.value = payload.total
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '业务列表读取失败' }
}

onMounted(reload)
</script>

<style scoped>
.modal-backdrop { position:fixed; inset:0; background:rgba(0,0,0,.35); display:flex; align-items:center; justify-content:center; z-index:100; }
.modal { background:#fff; border-radius:8px; padding:24px; width:480px; max-height:80vh; overflow-y:auto; }
.create-field { display:flex; flex-direction:column; gap:4px; margin-bottom:12px; }
.create-field span { font-size:13px; color:var(--text-secondary,#4a5568); }
.create-field input { padding:6px 8px; border:1px solid var(--border-color,#e2e8f0); border-radius:4px; font-size:13px; }
.obstacle-banner { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:12px; padding:10px 12px; background:#eff6ff; border:1px solid #bfdbfe; border-radius:8px; font-size:13px; }
.review-list { margin:6px 0 12px; padding-left:18px; font-size:13px; }
.ok-text { color:#15803d; font-size:13px; }
.todo-tag { display:inline-block; padding:2px 6px; border-radius:4px; background:#fef3c7; color:#92400e; font-size:12px; }
.todo-list { margin:6px 0 0; padding-left:16px; font-size:12px; color:#b45309; }
</style>