<template>
  <section class="page" data-module="start_work_obstacle">
    <header class="page-head">
      <div>
        <h2>开工障碍</h2>
        <p class="page-desc">
          选中工序后汇总前置工序、签认交底和当班工匠；缺项可当场派发补交底或补到岗，
          结果同步到施工排期的开工待办。
        </p>
      </div>
      <div class="page-actions">
        <label class="selector">
          <span>工序</span>
          <select v-model="selected" data-testid="checklist-select" @change="reloadChecklist">
            <option value="">请选择工序</option>
            <option v-for="item in workOptions" :key="item.key" :value="item.key">
              {{ item.label }}
            </option>
          </select>
        </label>
        <button class="btn" data-testid="checklist-refresh" type="button" @click="reloadChecklist">
          刷新清单
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="checklist-error">{{ errorMessage }}</p>

    <template v-if="checklist">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">开工结论</span>
          <strong class="stat-value" data-testid="checklist-verdict">{{ checklist.结论 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">缺项数量</span>
          <strong class="stat-value" data-testid="checklist-missing-count">{{ checklist.缺项数量 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">在途补办</span>
          <strong class="stat-value">{{ checklist.在途补办事项.length }}</strong>
        </article>
      </div>

      <p class="status-legend" data-testid="checklist-scope">
        核验范围：{{ checklist.工序名称 }}<template v-if="checklist.施工区域"> / {{ checklist.施工区域 }}</template>
        <span v-if="checklist.已知施工区域.length > 1" class="warn-text">
          （该工序分布在 {{ checklist.已知施工区域.join('、') }}，补办结果按区域分开核验）
        </span>
      </p>

      <table class="data-table" data-testid="checklist-table">
        <thead>
          <tr>
            <th>类别</th>
            <th>对象</th>
            <th>核验状态</th>
            <th>说明</th>
            <th>补办事项</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in checklist.清单"
            :key="item.标识"
            :data-testid="`checklist-item-${item.标识}`"
            :data-state="item.状态"
          >
            <td>{{ item.类型 }}</td>
            <td>{{ item.名称 }}</td>
            <td><span :class="stateClass(item.状态)">{{ item.状态 }}</span></td>
            <td>{{ item.说明 }}</td>
            <td>
              <template v-if="item.补办事项">
                #{{ item.补办事项.id }} {{ item.补办事项.status }}
                <br />
                <small v-if="item.补办事项.结果说明">{{ item.补办事项.结果说明 }}</small>
              </template>
              <span v-else>—</span>
            </td>
            <td>
              <button
                v-if="item.状态 === '缺项'"
                class="link"
                type="button"
                :data-testid="`dispatch-${item.标识}`"
                @click="dispatch(item)"
              >
                {{ item.类型 === '当班工匠' ? '安排补到岗' : '安排补齐' }}
              </button>
              <span v-else>—</span>
            </td>
          </tr>
        </tbody>
      </table>

      <div v-if="checklist.缺项.length" class="obstacle-hint" data-testid="checklist-missing-list">
        <strong>主管待办：</strong>
        <ul>
          <li v-for="item in checklist.缺项" :key="`missing-${item.标识}`">
            {{ item.类型 }} · {{ item.名称 }} —— {{ item.说明 }}
          </li>
        </ul>
      </div>

      <p v-if="dispatchMessage" class="ok-text" data-testid="dispatch-message">{{ dispatchMessage }}</p>
    </template>

    <p v-else-if="!selected" class="empty-state">请选择要核验开工条件的工序。</p>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import {
  dispatchStartWorkTask,
  fetchStartWorkChecklist,
  fetchStartWorkChecklistByEntry,
  listEntries,
} from '@/api/backend-service'
import type { Checklist, ObstacleItem } from '@/domain/startWorkObstacle'

type WorkOption = { key: string; label: string; process: string; region: string }

const route = useRoute()
const workOptions = ref<WorkOption[]>([])
const selected = ref('')
const checklist = ref<Checklist | null>(null)
const errorMessage = ref('')
const dispatchMessage = ref('')

function stateClass(state: string): string {
  if (state === '已满足') return 'state-ok'
  if (state === '缺项') return 'state-missing'
  return 'state-na'
}

async function loadOptions() {
  try {
    const payload = await listEntries('work_sequence', {}, 200)
    const seen = new Set<string>()
    workOptions.value = []
    for (const row of payload.items) {
      const process = String(row['工序名称'] ?? '').trim()
      const region = String(row['施工区域'] ?? '').trim()
      const key = `${row.id}`
      const label = region ? `${process}（${region}）` : process
      if (!process || seen.has(key)) continue
      seen.add(key)
      workOptions.value.push({ key, label, process, region })
    }
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '工序列表读取失败'
  }
}

async function loadChecklist(process: string, region: string) {
  errorMessage.value = ''
  dispatchMessage.value = ''
  try {
    checklist.value = await fetchStartWorkChecklist(process, region || undefined)
  } catch (e) {
    checklist.value = null
    errorMessage.value = e instanceof Error ? e.message : '开工清单读取失败'
  }
}

function reloadChecklist() {
  const option = workOptions.value.find((item) => item.key === selected.value)
  if (!option) {
    checklist.value = null
    return
  }
  void loadChecklist(option.process, option.region)
}

async function dispatch(item: ObstacleItem) {
  if (!checklist.value) return
  errorMessage.value = ''
  dispatchMessage.value = ''
  try {
    const result = await dispatchStartWorkTask({
      '工序名称': checklist.value.工序名称,
      '施工区域': checklist.value.施工区域,
      '缺项类型': item.类型,
      '缺项标识': item.标识,
    })
    if (!result.ok) throw new Error(result.message)
    dispatchMessage.value = result.message
    await loadChecklist(checklist.value.工序名称, checklist.value.施工区域)
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '派发失败'
  }
}

onMounted(async () => {
  await loadOptions()
  const deepLink = String(route.query.id ?? '')
  if (deepLink && workOptions.value.some((item) => item.key === deepLink)) {
    selected.value = deepLink
    await loadChecklistByEntry(Number(deepLink))
  }
})

async function loadChecklistByEntry(entryId: number) {
  errorMessage.value = ''
  dispatchMessage.value = ''
  try {
    checklist.value = await fetchStartWorkChecklistByEntry(entryId)
  } catch (e) {
    checklist.value = null
    errorMessage.value = e instanceof Error ? e.message : '开工清单读取失败'
  }
}
</script>

<style scoped>
.selector { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.selector select { padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; min-width: 220px; }
.state-ok { color: #15803d; }
.state-missing { color: #b42318; font-weight: 600; }
.state-na { color: var(--muted); }
.warn-text { color: #b45309; }
.ok-text { color: #15803d; font-size: 13px; }
.obstacle-hint { margin-top: 12px; padding: 12px; background: #fff7ed; border: 1px solid #fed7aa; border-radius: 8px; font-size: 13px; }
.obstacle-hint ul { margin: 6px 0 0; padding-left: 18px; }
</style>
