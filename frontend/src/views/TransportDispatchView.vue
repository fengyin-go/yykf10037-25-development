<template>
  <section class="page dispatch-page" data-testid="transport-dispatch">
    <header class="page-head">
      <div>
        <h2>交通调度 · 时段用车联</h2>
        <p class="page-desc">
          救援队按人数与出动/返程时段筛选实际可开走的车辆，选中后签发绑定车牌与可坐人数的时段用车联，
          凭联确认出动；两队占用时间有交集时同一辆车不能都出动。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="seed-scenario" type="button" @click="fillScenario">
          填入题述时段（甲8:00-9:00 / 乙8:50-10:00）
        </button>
      </div>
    </header>

    <div class="dispatch-grid">
      <!-- 左栏：发车申请与筛选条件（切页/断线后条件保留在此） -->
      <div class="dispatch-col">
        <article class="panel">
          <h3>① 发车申请与时段筛选</h3>
          <form class="request-form" @submit.prevent="submitRequest">
            <label class="create-field">
              <span>救援队名称</span>
              <input v-model="form.team" data-testid="form-team" placeholder="如：甲救援队" required />
            </label>
            <label class="create-field">
              <span>出动人数</span>
              <input v-model.number="form.people" data-testid="form-people" type="number" min="1" required />
            </label>
            <div class="window-head">
              <span>出动/返程时段（可登记多个窗口）</span>
              <button class="btn ghost" type="button" @click="addWindow">增加窗口</button>
            </div>
            <div
              v-for="(win, index) in form.windows"
              :key="index"
              class="window-row"
              :data-testid="`form-window-${index}`"
            >
              <input v-model="win.start" type="time" :data-testid="`window-start-${index}`" required />
              <span>至</span>
              <input v-model="win.end" type="time" :data-testid="`window-end-${index}`" required />
              <button
                v-if="form.windows.length > 1"
                class="link danger"
                type="button"
                @click="removeWindow(index)"
              >
                移除
              </button>
            </div>
            <button class="btn primary" data-testid="submit-request" type="submit">
              登记发车申请并检索可用车
            </button>
          </form>
        </article>

        <article v-if="activeRequest" class="panel" data-testid="request-panel">
          <h3>② 当前申请（筛选条件保留中）</h3>
          <dl class="request-meta">
            <dt>申请编号</dt><dd>{{ activeRequest.id }}</dd>
            <dt>队伍</dt><dd>{{ activeRequest.team }}</dd>
            <dt>出动人数</dt><dd>{{ activeRequest.people }} 人</dd>
            <dt>申请状态</dt>
            <dd>
              <span class="badge" :data-testid="`request-status-${activeRequest.id}`">{{ activeRequest.status }}</span>
            </dd>
          </dl>

          <table class="data-table mini">
            <thead>
              <tr><th>序号</th><th>出发</th><th>归还</th><th>窗口操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="(win, index) in activeRequest.windows" :key="index">
                <td>{{ index + 1 }}</td>
                <td>{{ hhmm(win.start) }}</td>
                <td>{{ hhmm(win.end) }}</td>
                <td>
                  <button
                    class="link danger"
                    :data-testid="`cancel-window-${activeRequest.id}-${index}`"
                    type="button"
                    @click="onCancelWindow(index)"
                  >
                    取消该窗口
                  </button>
                </td>
              </tr>
            </tbody>
          </table>

          <div class="panel-actions">
            <button class="btn" data-testid="restore-request" type="button" @click="onRestore">
              断线恢复（带回已取得用车联）
            </button>
            <button
              v-if="activeRequest.status !== '已出动' && !activeRequest.cancelled"
              class="btn ghost danger-btn"
              data-testid="cancel-request"
              type="button"
              @click="onCancelRequest"
            >
              队伍取消申请
            </button>
          </div>
        </article>

        <article v-if="activeRequest?.vouchers?.length" class="panel" data-testid="voucher-panel">
          <h3>③ 时段用车联（占用资格凭证）</h3>
          <table class="data-table mini">
            <thead>
              <tr><th>联号</th><th>车牌</th><th>锁定座位</th><th>占用时段</th><th>联状态</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="voucher in activeRequest.vouchers" :key="voucher.id">
                <td>{{ voucher.id }}</td>
                <td>{{ voucher.plate }}</td>
                <td>{{ voucher.seats_locked }} 座</td>
                <td>{{ hhmm(voucher.window.start) }}–{{ hhmm(voucher.window.end) }}</td>
                <td>
                  <span class="badge" :class="voucherBadge(voucher.status)"
                        :data-testid="`voucher-status-${voucher.id}`">
                    {{ voucher.status }}
                  </span>
                  <p v-if="voucher.void_reason" class="void-reason">{{ voucher.void_reason }}</p>
                </td>
                <td>
                  <button
                    v-if="voucher.status === '持有中'"
                    class="btn primary small"
                    :data-testid="`confirm-${voucher.id}`"
                    type="button"
                    @click="onConfirm(voucher.id)"
                  >
                    消费联·确认出动
                  </button>
                  <button
                    v-else
                    class="btn ghost small"
                    type="button"
                    disabled
                  >
                    不可用
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </article>
      </div>

      <!-- 右栏：车队台账与筛选结果 -->
      <div class="dispatch-col">
        <article class="panel">
          <h3>车队台账（车牌 / 实际可坐人数）</h3>
          <table class="data-table mini" data-testid="vehicle-table">
            <thead>
              <tr><th>车牌</th><th>类型</th><th>实际可坐</th><th>调度状态</th><th>备注</th></tr>
            </thead>
            <tbody>
              <tr v-for="vehicle in vehicles" :key="vehicle.id" :data-testid="`vehicle-row-${vehicle.id}`">
                <td>{{ vehicle.plate }}</td>
                <td>{{ vehicle.vehicle_type }}</td>
                <td>{{ vehicle.seats }} 人</td>
                <td>
                  <span class="badge" :class="vehicle.available ? 'ok' : 'muted'">
                    {{ vehicle.available ? '可调度' : '不可调度' }}
                  </span>
                </td>
                <td>{{ vehicle.note }}</td>
              </tr>
            </tbody>
          </table>
        </article>

        <article v-if="searchResult" class="panel" data-testid="search-panel">
          <h3>
            筛选结果 · {{ searchResult.team }}
            <small>（{{ searchResult.people }}人，
              <template v-for="(win, i) in searchResult.windows" :key="i">
                {{ hhmm(win.start) }}–{{ hhmm(win.end) }}<template v-if="i < searchResult.windows.length - 1">、</template>
              </template>
              ）
            </small>
          </h3>

          <h4 class="result-title ok-text">实际能开走的车（{{ searchResult.candidates.length }}）</h4>
          <table v-if="searchResult.candidates.length" class="data-table mini">
            <thead>
              <tr><th>车牌</th><th>类型</th><th>可坐</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="vehicle in searchResult.candidates" :key="vehicle.id">
                <td>{{ vehicle.plate }}</td>
                <td>{{ vehicle.vehicle_type }}</td>
                <td>{{ vehicle.seats }} 人</td>
                <td>
                  <button
                    class="btn primary small"
                    :data-testid="`issue-${vehicle.id}`"
                    type="button"
                    @click="onIssue(vehicle.id)"
                  >
                    选中并签发用车联
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">当前时段没有可开走的车，请查看落选原因或调整出发时刻。</p>

          <h4 class="result-title">失去资格/落选车辆（{{ searchResult.rejected.length }}）</h4>
          <table v-if="searchResult.rejected.length" class="data-table mini">
            <thead>
              <tr><th>车牌</th><th>可坐</th><th>落选原因与实际冲突时段</th></tr>
            </thead>
            <tbody>
              <tr v-for="vehicle in searchResult.rejected" :key="vehicle.id"
                  :data-testid="`rejected-row-${vehicle.id}`">
                <td>{{ vehicle.plate }}</td>
                <td>{{ vehicle.seats }} 人</td>
                <td>
                  <p class="reject-reason">{{ vehicle.reason }}</p>
                  <ul v-if="vehicle.conflicts?.length" class="conflict-list">
                    <li v-for="(c, ci) in vehicle.conflicts" :key="ci"
                        :data-testid="`conflict-${vehicle.id}-${ci}`">
                      与「{{ c.owner_team }}」的用车联冲突，实际交集：
                      <strong>{{ hhmm(c.conflict_window.start) }}–{{ hhmm(c.conflict_window.end) }}</strong>
                      （对方占用 {{ hhmm(c.occupied_window.start) }}–{{ hhmm(c.occupied_window.end) }}）
                    </li>
                  </ul>
                  <div v-if="!searchResult.candidates.length" class="adjust-box">
                    <label>
                      把出发改到前队归还时刻：
                      <input v-model="adjustStartValue" type="time"
                             :data-testid="`adjust-input-${vehicle.id}`" />
                    </label>
                    <button class="btn small" :data-testid="`adjust-btn-${vehicle.id}`"
                            type="button" @click="onAdjustStart(vehicle.id)">
                      调整并重新签联
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </article>
      </div>
    </div>

    <footer class="page-foot">
      <span>半开区间 [出发, 归还)：端点相接不算冲突，有一分钟重叠即冲突</span>
      <span v-if="message" class="ok-text" data-testid="dispatch-message">{{ message }}</span>
      <span v-if="errorMessage" class="error-text" data-testid="dispatch-error">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  adjustStart,
  cancelRequest,
  cancelWindow,
  confirmDispatch,
  createDispatchRequest,
  hhmm,
  issueVoucher,
  listVehicles,
  restoreRequest,
  searchVehicles,
} from '@/api/transport-dispatch'
import type { DispatchRequest, SearchResult, TimeWindow, Vehicle, Voucher } from '@/api/transport-dispatch'

const vehicles = ref<Vehicle[]>([])
const activeRequest = ref<DispatchRequest | null>(null)
const searchResult = ref<SearchResult | null>(null)
const message = ref('')
const errorMessage = ref('')
const adjustStartValue = ref('09:00')

// 表单条件在组件状态里保留：切页回来、确认失败打回时起止时刻不丢
const form = ref<{ team: string; people: number; windows: TimeWindow[] }>({
  team: '',
  people: 15,
  windows: [{ start: '08:00', end: '09:00' }],
})

function flashOk(text: string) {
  message.value = text
  errorMessage.value = ''
}

function flashError(text: string) {
  errorMessage.value = text
  message.value = ''
}

function addWindow() {
  form.value.windows.push({ start: '09:00', end: '10:00' })
}

function removeWindow(index: number) {
  form.value.windows.splice(index, 1)
}

function fillScenario() {
  form.value.team = form.value.team || '甲救援队'
  form.value.people = 15
  form.value.windows = [{ start: '08:00', end: '09:00' }]
  flashOk('已填入甲队 8:00–9:00；乙队可把队伍名改为乙救援队、时段改为 8:50–10:00 再检索')
}

async function submitRequest() {
  errorMessage.value = ''
  try {
    const created = await createDispatchRequest(
      form.value.team,
      Number(form.value.people),
      form.value.windows,
    )
    activeRequest.value = created.request
    // 登记后立刻按当前人数与起止时刻检索，条件原样带入
    searchResult.value = await searchVehicles(
      created.request.id,
      Number(form.value.people),
      form.value.windows,
    )
    flashOk(created.message)
  } catch (error) {
    flashError(error instanceof Error ? error.message : '发车申请登记失败')
  }
}

async function refreshRequest(requestId: number, preserveSearch = true) {
  const restored = await restoreRequest(requestId)
  activeRequest.value = restored.request
  if (preserveSearch && restored.request.last_search) {
    // 重新查询时沿用队伍当前的起止时刻与人数条件
    searchResult.value = await searchVehicles(
      requestId,
      restored.request.last_search.people,
      restored.request.last_search.windows,
    )
    // 表单条件同步回保留值，页面回到原筛选列表状态
    form.value.people = restored.request.last_search.people
    form.value.windows = restored.request.last_search.windows.map((w) => ({ ...w }))
    form.value.team = restored.request.team
  }
}

async function onIssue(vehicleId: number) {
  if (!activeRequest.value) return
  try {
    const result = await issueVoucher(activeRequest.value.id, vehicleId)
    flashOk(result.message)
    await refreshRequest(activeRequest.value.id)
  } catch (error) {
    // 候选在签联瞬间被别队抢走：提示实际冲突时段并刷新筛选列表
    flashError(error instanceof Error ? error.message : '签发用车联失败')
    await refreshRequest(activeRequest.value.id)
  }
}

async function onConfirm(voucherId: number) {
  if (!activeRequest.value) return
  const requestId = activeRequest.value.id
  try {
    const result = await confirmDispatch(requestId, voucherId)
    flashOk(result.message)
    await refreshRequest(requestId, false)
  } catch (error) {
    // 失去用车资格：从确认结果返回原筛选列表页，保留时间条件找下一辆车
    flashError(error instanceof Error ? error.message : '确认出动失败')
    await refreshRequest(requestId, true)
  }
}

async function onCancelWindow(index: number) {
  if (!activeRequest.value) return
  try {
    const result = await cancelWindow(activeRequest.value.id, index)
    flashOk(result.message)
    activeRequest.value = result.request
    if (activeRequest.value.last_search) {
      searchResult.value = await searchVehicles(
        activeRequest.value.id,
        activeRequest.value.last_search.people,
        activeRequest.value.last_search.windows,
      )
    }
  } catch (error) {
    flashError(error instanceof Error ? error.message : '取消窗口失败')
  }
}

async function onCancelRequest() {
  if (!activeRequest.value) return
  try {
    const result = await cancelRequest(activeRequest.value.id)
    activeRequest.value = result.request
    flashOk(result.message)
  } catch (error) {
    flashError(error instanceof Error ? error.message : '取消申请失败')
  }
}

async function onRestore() {
  if (!activeRequest.value) return
  try {
    const restored = await restoreRequest(activeRequest.value.id)
    activeRequest.value = restored.request
    flashOk(restored.message)
  } catch (error) {
    flashError(error instanceof Error ? error.message : '断线恢复失败')
  }
}

async function onAdjustStart(vehicleId: number) {
  if (!activeRequest.value) return
  try {
    const result = await adjustStart(activeRequest.value.id, vehicleId, adjustStartValue.value)
    flashOk(result.message)
    await refreshRequest(activeRequest.value.id)
  } catch (error) {
    flashError(error instanceof Error ? error.message : '调整出发时刻失败')
  }
}

function voucherBadge(status: Voucher['status']): string {
  if (status === '持有中') return 'ok'
  if (status === '已消费') return 'muted'
  return 'danger'
}

onMounted(async () => {
  try {
    const data = await listVehicles()
    vehicles.value = data.items
  } catch (error) {
    flashError(error instanceof Error ? error.message : '车队台账读取失败')
  }
})
</script>

<style scoped>
.dispatch-grid {
  display: grid;
  grid-template-columns: minmax(360px, 1fr) minmax(380px, 1.2fr);
  gap: 14px;
  align-items: start;
}
.dispatch-col { display: flex; flex-direction: column; gap: 14px; }
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.panel h3 { margin: 0 0 10px; font-size: 15px; }
.panel h3 small { color: var(--muted); font-weight: normal; font-size: 12px; }
.window-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 6px;
}
.window-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.window-row input[type='time'] {
  padding: 6px 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.request-meta {
  display: grid;
  grid-template-columns: 90px 1fr;
  gap: 4px 10px;
  margin: 0 0 10px;
  font-size: 13px;
}
.request-meta dt { color: var(--muted); }
.request-meta dd { margin: 0; }
.panel-actions { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.data-table.mini th, .data-table.mini td { padding: 6px 8px; font-size: 12px; }
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  background: #e2e8f0;
  color: #334155;
}
.badge.ok { background: #dcfce7; color: #166534; }
.badge.muted { background: #f1f5f9; color: #64748b; }
.badge.danger { background: #fee2e2; color: #991b1b; }
.btn.small { padding: 4px 8px; font-size: 12px; }
.link.danger, .danger-btn { color: #b42318; }
.void-reason { margin: 4px 0 0; font-size: 11px; color: #b42318; }
.result-title { margin: 14px 0 6px; font-size: 13px; }
.ok-text { color: #166534; }
.reject-reason { margin: 0 0 4px; }
.conflict-list { margin: 4px 0; padding-left: 16px; color: #991b1b; font-size: 12px; }
.adjust-box {
  margin-top: 6px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}
.adjust-box input { padding: 4px 6px; border: 1px solid var(--border); border-radius: 6px; }
@media (max-width: 960px) {
  .dispatch-grid { grid-template-columns: 1fr; }
}
</style>
