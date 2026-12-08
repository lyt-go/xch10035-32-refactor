<template>
  <section class="page handover-page" data-module="soil-handover">
    <header class="page-head">
      <div>
        <h2>土检取样交接</h2>
        <p class="page-desc">
          同根区样本合成一份交接 CSV 发两班；有机质更正须由土检员签收才成为有效结论；
          领用严格核对交接范围，同一样本现场只产生一个有效领用回执；施肥方案“确认效果”按实际采用样本标记各自有效结论。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="handover-refresh" type="button" @click="reloadAll">刷新交接</button>
      </div>
    </header>

    <p v-if="feedback" class="feedback" :class="feedbackKind" role="status">{{ feedback }}</p>
    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>

    <div class="handover-layout">
      <aside class="panel handover-list">
        <h3>交接单（{{ handovers.length }}）</h3>
        <button
          v-for="item in handovers"
          :key="item.id"
          type="button"
          class="handover-item"
          :class="{ active: currentId === item.id }"
          :data-testid="`handover-item-${item.id}`"
          @click="selectHandover(item.id)"
        >
          <strong>{{ item.id }}</strong>
          <span>{{ item.title }}</span>
          <small>余项 {{ item.remaining_count }} · 已采用 {{ item.adopted_sample_codes.length }} 个样本</small>
        </button>

        <div class="create-box">
          <h4>新建交接 CSV</h4>
          <input
            v-model="newCodes"
            data-testid="new-handover-codes"
            placeholder="样本编号，如 S44,S45"
            @keyup.enter="createHandover"
          />
          <button class="btn" data-testid="create-handover" type="button" @click="createHandover">生成交接单</button>
        </div>
      </aside>

      <div v-if="ho" class="handover-detail">
        <div class="panel">
          <div class="detail-head">
            <div>
              <h3>{{ ho.title }}</h3>
              <p class="muted">
                {{ ho.id }} ｜ 根区 {{ ho.root_zone }} ｜ {{ ho.tree_code }} ｜ 土检员 {{ ho.created_by }}
                ｜ {{ ho.created_at }} ｜ 发班：{{ ho.shifts.join('、') }}
              </p>
            </div>
            <button class="btn primary" data-testid="download-handover-csv" type="button" @click="downloadCsv">
              下载交接 CSV（旧表头冻结）
            </button>
          </div>
          <p class="csv-hint">
            CSV 是发班时的冻结摘要；S45 更正签收后 CSV 不会同步改写，当前有效结论以本页和土壤检测原登记为准。
          </p>
        </div>

        <div class="panel">
          <h3>交接范围与各自有效结论</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>样本</th><th>根区</th><th>CSV 冻结结论</th><th>当前有效结论</th>
                  <th>有机质更正</th><th>交接状态</th><th>回执</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="sample in ho.samples" :key="sample.sample_code" :data-testid="`sample-row-${sample.sample_code}`">
                  <td><strong>{{ sample.sample_code }}</strong></td>
                  <td>{{ sample.root_zone }}</td>
                  <td>{{ sample.frozen_conclusion }}</td>
                  <td>
                    <strong :class="{ 'conclusion-changed': sample.current_conclusion !== sample.frozen_conclusion }">
                      {{ sample.current_conclusion }}
                    </strong>
                  </td>
                  <td>
                    <span
                      v-if="sample.correction"
                      class="correction-tag"
                      :class="sample.correction.sign_status === '已签收' ? 'signed' : 'pending'"
                    >
                      {{ sample.correction.correction_id }}：{{ sample.correction.old_value }} →
                      {{ sample.correction.new_value }}（{{ sample.correction.sign_status }}）
                    </span>
                    <span v-else class="muted">无更正</span>
                  </td>
                  <td>{{ sample.state }}</td>
                  <td class="mono">{{ sample.receipt_ids.join('、') || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="panel">
          <h3>有机质更正与土检签收</h3>
          <form class="inline-form" @submit.prevent="submitCorrection">
            <label class="field">
              <span>样本</span>
              <select v-model="correctionForm.code" data-testid="correction-sample">
                <option v-for="sample in ho.samples" :key="sample.sample_code" :value="sample.sample_code">
                  {{ sample.sample_code }}（当前 {{ sample.current_conclusion }}）
                </option>
              </select>
            </label>
            <label class="field">
              <span>更正后有机质含量</span>
              <input v-model="correctionForm.value" data-testid="correction-value" placeholder="如 2.4%" />
            </label>
            <label class="field grow">
              <span>更正原因</span>
              <input v-model="correctionForm.reason" placeholder="实验室复核说明" />
            </label>
            <button class="btn" data-testid="submit-correction" type="submit">实验室提交更正</button>
          </form>

          <div v-if="ho.corrections.length" class="table-scroll correction-table">
            <table class="data-table">
              <thead>
                <tr><th>更正编号</th><th>样本</th><th>旧含量</th><th>新含量</th><th>原因</th><th>提交人/时间</th><th>签收状态</th><th>签收</th></tr>
              </thead>
              <tbody>
                <tr v-for="correction in ho.corrections" :key="correction.correction_id" :data-testid="`correction-${correction.correction_id}`">
                  <td class="mono">{{ correction.correction_id }}</td>
                  <td>{{ correction.sample_code }}</td>
                  <td>{{ correction.old_value }}</td>
                  <td><strong>{{ correction.new_value }}</strong></td>
                  <td>{{ correction.reason || '—' }}</td>
                  <td>{{ correction.corrected_by || '—' }}<br /><span class="muted">{{ correction.created_at }}</span></td>
                  <td>
                    <span class="correction-tag" :class="correction.sign_status === '已签收' ? 'signed' : 'pending'">
                      {{ correction.sign_status }}
                    </span>
                    <span v-if="correction.signed_by" class="muted">
                      {{ correction.signed_by }}<br />{{ correction.signed_at }}
                    </span>
                  </td>
                  <td>
                    <button
                      v-if="correction.sign_status !== '已签收'"
                      class="link"
                      :data-testid="`sign-${correction.correction_id}`"
                      type="button"
                      @click="signCorrection(correction.correction_id)"
                    >
                      土检签收（{{ signer }}）
                    </button>
                    <span v-else class="muted">已签收</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <label class="signer-line">签收人：<input v-model="signer" data-testid="signer-name" /></label>
        </div>

        <div class="panel">
          <h3>两班领用提交（同一样本仅一个有效领用结果）</h3>
          <form class="inline-form" @submit.prevent="submitClaim">
            <label class="field">
              <span>班次</span>
              <input v-model="claimForm.shift" list="shift-options" data-testid="claim-shift" placeholder="一班 / 二班" />
              <datalist id="shift-options">
                <option v-for="shift in ho.shifts" :key="shift" :value="shift" />
              </datalist>
            </label>
            <label class="field">
              <span>领用人</span>
              <input v-model="claimForm.operator" data-testid="claim-operator" placeholder="值班领用人员" />
            </label>
            <label class="field">
              <span>用量</span>
              <input v-model="claimForm.quantity" data-testid="claim-quantity" placeholder="如 25kg" />
            </label>
            <label class="field">
              <span>剩余样本</span>
              <select v-model="claimForm.code" data-testid="claim-sample">
                <option value="" disabled>选择尚未签领样本</option>
                <option v-for="sample in ho.remaining_samples" :key="sample.sample_code" :value="sample.sample_code">
                  {{ sample.sample_code }}（有效结论 {{ sample.current_conclusion }}）
                </option>
              </select>
            </label>
            <label class="field">
              <span>所持旧浓度（留痕）</span>
              <input v-model="claimForm.staleOm" data-testid="claim-stale-om" placeholder="如 1.6%" />
            </label>
            <button class="btn primary" data-testid="submit-claim" type="submit">提交领用回执</button>
          </form>

          <form class="inline-form plan-form" @submit.prevent="submitPlanAdoption">
            <label class="field">
              <span>施肥方案（确认效果动作）</span>
              <select v-model="adoptPlanId" data-testid="adopt-plan">
                <option value="" disabled>选择施肥记录</option>
                <option v-for="plan in plans" :key="plan.id" :value="plan.id">
                  {{ plan['施肥编号'] }} · {{ plan['古树编号'] }} · {{ plan.status }}
                </option>
              </select>
            </label>
            <span class="muted plan-hint">
              复用施肥方案原“确认效果”动作（状态 → 效果良好），同时核对本交接范围并登记实际采用样本与有效结论。
            </span>
            <button class="btn" data-testid="submit-plan-adoption" type="submit">确认效果并核对采用</button>
          </form>

          <p v-if="lastMessage" class="claim-result" :class="lastOk ? 'ok' : 'fail'" data-testid="claim-result">
            {{ lastMessage }}
          </p>
        </div>

        <div class="panel">
          <h3>领用回执（土检员核对哪个班可继续、查看哪次更正）</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>回执编号</th><th>样本</th><th>班次</th><th>领用人</th><th>用量</th>
                  <th>实际有效结论</th><th>更正依据</th><th>旧浓度留痕</th><th>来源 / 方案</th><th>时间</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="receipt in ho.receipts" :key="receipt.receipt_id" :data-testid="`receipt-row-${receipt.sample_code}`">
                  <td class="mono">{{ receipt.receipt_id }}</td>
                  <td><strong>{{ receipt.sample_code }}</strong></td>
                  <td>{{ receipt.shift }}</td>
                  <td>{{ receipt.operator || '—' }}</td>
                  <td>{{ receipt.quantity || '—' }}</td>
                  <td><strong>{{ receipt.conclusion }}</strong></td>
                  <td class="mono">{{ receipt.correction_id || '—' }}</td>
                  <td>{{ receipt.stale_basis || '—' }}</td>
                  <td>{{ receipt.source }}<span v-if="receipt.plan_code"> / {{ receipt.plan_code }}</span></td>
                  <td class="nowrap">{{ receipt.created_at }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-if="eventsDesc.length" class="panel">
          <h3>交接动态（中断接手轨迹）</h3>
          <ul class="event-list">
            <li v-for="(event, index) in eventsDesc" :key="index">
              <span class="muted nowrap">{{ event.at }}</span>
              <span class="event-actor">{{ event.actor || '' }}</span>
              {{ event.message }}
            </li>
          </ul>
        </div>
      </div>

      <div v-else class="panel empty-detail">
        <p>选择左侧交接单，查看范围、更正、回执与剩余样本。</p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  confirmEffectWithAdoption,
  createHandover as apiCreateHandover,
  correctSample,
  downloadHandoverCsv,
  getHandover,
  listFertilizerPlans,
  listHandovers,
  signCorrection as apiSignCorrection,
  submitClaim as apiSubmitClaim,
  type Handover,
  type ClaimResult,
} from '@/api/handover'
import type { EntryRow } from '@/data/types'

const handovers = ref<Handover[]>([])
const currentId = ref('')
const ho = ref<Handover | null>(null)
const plans = ref<EntryRow[]>([])
const errorMessage = ref('')
const feedback = ref('')
const feedbackKind = ref<'ok' | 'fail'>('ok')
const newCodes = ref('')
const signer = ref('赵养护')

const correctionForm = ref({ code: 'S45', value: '', reason: '实验室复核更正' })
const claimForm = ref({ shift: '', operator: '', quantity: '', code: '', staleOm: '' })
const adoptPlanId = ref<number | ''>('')
const lastMessage = ref('')
const lastOk = ref(false)

const eventsDesc = computed(() => (ho.value?.events ? [...ho.value.events].reverse() : []))

function showFeedback(text: string, ok = true) {
  feedback.value = text
  feedbackKind.value = ok ? 'ok' : 'fail'
}

async function loadHandovers(selectId?: string) {
  handovers.value = await listHandovers()
  const target = selectId || currentId.value || handovers.value[0]?.id || ''
  if (target) await selectHandover(target)
}

async function selectHandover(id: string) {
  currentId.value = id
  errorMessage.value = ''
  try {
    ho.value = await getHandover(id)
    if (!correctionForm.value.code && ho.value.samples.length) {
      correctionForm.value.code = ho.value.samples.find((s) => s.sample_code === 'S45')?.sample_code
        || ho.value.samples[ho.value.samples.length - 1].sample_code
    }
    if (!claimForm.value.code && ho.value.remaining_samples.length) {
      claimForm.value.code = ho.value.remaining_samples[0].sample_code
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交接单读取失败'
  }
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    await loadHandovers()
    plans.value = await listFertilizerPlans()
    showFeedback('交接数据已刷新')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '刷新失败'
  }
}

async function createHandover() {
  errorMessage.value = ''
  try {
    const codes = newCodes.value.split(/[,，、;；\s]+/).filter(Boolean)
    if (!codes.length) throw new Error('请填写至少一个样本编号')
    const result = await apiCreateHandover({ sample_codes: codes })
    if (!result.ok) throw new Error(result.message)
    newCodes.value = ''
    showFeedback(result.message, true)
    await loadHandovers(result.handover?.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '生成交接单失败'
  }
}

async function downloadCsv() {
  if (!ho.value) return
  try {
    await downloadHandoverCsv(ho.value.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'CSV 下载失败'
  }
}

async function submitCorrection() {
  if (!ho.value) return
  errorMessage.value = ''
  try {
    if (!correctionForm.value.value.trim()) throw new Error('请填写更正后的有机质含量')
    const result = await correctSample(correctionForm.value.code, {
      有机质含量: correctionForm.value.value.trim(),
      reason: correctionForm.value.reason,
      corrected_by: '实验室',
    })
    showFeedback(result.message, true)
    correctionForm.value.value = ''
    await selectHandover(ho.value.id)
    await loadHandovers()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '更正提交失败'
  }
}

async function signCorrection(cid: string) {
  if (!ho.value) return
  errorMessage.value = ''
  try {
    const result = await apiSignCorrection(cid, { 签收人: signer.value || '赵养护' })
    showFeedback(result.message, true)
    await selectHandover(ho.value.id)
    await loadHandovers()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签收失败'
  }
}

function claimPayload() {
  return {
    shift: claimForm.value.shift.trim(),
    operator: claimForm.value.operator.trim(),
    quantity: claimForm.value.quantity.trim(),
    sample_code: claimForm.value.code,
    '有机质含量': claimForm.value.staleOm.trim() || undefined,
  }
}

function applyClaimResult(result: ClaimResult) {
  lastMessage.value = result.message
  lastOk.value = result.ok
  if (!result.ok) {
    feedback.value = result.message
    feedbackKind.value = 'fail'
  } else {
    showFeedback(result.message, true)
  }
}

async function submitClaim() {
  if (!ho.value) return
  errorMessage.value = ''
  try {
    if (!claimForm.value.code) throw new Error('请选择要领用的剩余样本')
    const result = await apiSubmitClaim(ho.value.id, claimPayload())
    applyClaimResult(result)
    if (result.ok) {
      claimForm.value.code = ''
      claimForm.value.staleOm = ''
      await selectHandover(ho.value.id)
      await loadHandovers()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领用提交失败'
  }
}

async function submitPlanAdoption() {
  if (!ho.value) return
  errorMessage.value = ''
  try {
    if (adoptPlanId.value === '') throw new Error('请选择施肥方案记录')
    if (!claimForm.value.code) throw new Error('请选择实际采用的剩余样本')
    const result = await confirmEffectWithAdoption(Number(adoptPlanId.value), {
      action: '确认效果',
      handover_id: ho.value.id,
      ...claimPayload(),
    })
    applyClaimResult(result)
    if (result.ok) {
      claimForm.value.code = ''
      claimForm.value.staleOm = ''
      await selectHandover(ho.value.id)
      plans.value = await listFertilizerPlans()
      await loadHandovers()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '施肥方案确认失败'
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.handover-layout {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin-bottom: 16px;
}
.panel h3 {
  margin: 0 0 12px;
  font-size: 16px;
}
.handover-list {
  position: sticky;
  top: 16px;
  margin-bottom: 0;
}
.handover-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  text-align: left;
  border: 1px solid var(--border);
  background: #fafdfb;
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 8px;
  cursor: pointer;
  font: inherit;
  color: inherit;
}
.handover-item.active {
  border-color: var(--brand);
  box-shadow: 0 0 0 2px rgb(31 111 235 / 12%);
  background: #f0f7ff;
}
.handover-item span {
  font-size: 12px;
  color: #374151;
  line-height: 1.5;
}
.handover-item small {
  color: var(--muted);
  font-size: 12px;
}
.create-box {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.create-box h4 {
  margin: 0;
  font-size: 13px;
}
.create-box input,
.inline-form input,
.inline-form select,
.signer-line input {
  font: inherit;
  padding: 7px 10px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  min-width: 0;
}
.detail-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
}
.detail-head h3 {
  margin-bottom: 6px;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
.csv-hint {
  margin: 10px 0 0;
  font-size: 12px;
  color: #8a5a00;
  background: #fff7e6;
  border: 1px solid #f0d9a8;
  border-radius: 6px;
  padding: 8px 10px;
}
.inline-form {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-bottom: 12px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.field.grow {
  flex: 1;
  min-width: 180px;
}
.field input,
.field select {
  min-width: 150px;
}
.plan-form {
  border-top: 1px dashed var(--border);
  padding-top: 12px;
}
.plan-hint {
  flex: 1;
  min-width: 220px;
  line-height: 1.6;
}
.correction-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  white-space: nowrap;
}
.correction-tag.pending {
  background: #fff4e5;
  color: #9a5b00;
  border: 1px solid #f0d2a0;
}
.correction-tag.signed {
  background: #e8f5ec;
  color: #176b3a;
  border: 1px solid #b7dfc4;
}
.conclusion-changed {
  color: #b42318;
}
.mono {
  font-family: 'IBM Plex Mono', ui-monospace, monospace;
  font-size: 12px;
  white-space: nowrap;
}
.nowrap {
  white-space: nowrap;
}
.correction-table {
  margin-top: 8px;
}
.signer-line {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  font-size: 13px;
}
.signer-line input {
  width: 180px;
}
.feedback {
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  margin: 0 0 12px;
}
.feedback.ok {
  background: #e8f5ec;
  color: #176b3a;
  border: 1px solid #b7dfc4;
}
.feedback.fail {
  background: #fdecea;
  color: #b42318;
  border: 1px solid #f3b8b2;
}
.claim-result {
  margin: 6px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.7;
}
.claim-result.ok {
  background: #e8f5ec;
  color: #176b3a;
}
.claim-result.fail {
  background: #fdecea;
  color: #b42318;
}
.event-list {
  margin: 0;
  padding-left: 0;
  list-style: none;
}
.event-list li {
  padding: 8px 0;
  border-bottom: 1px solid #f0f2f5;
  font-size: 13px;
  line-height: 1.7;
}
.event-list li:last-child {
  border-bottom: none;
}
.event-actor {
  display: inline-block;
  margin: 0 6px;
  font-weight: 700;
}
.empty-detail {
  color: var(--muted);
  text-align: center;
  padding: 48px 16px;
}
@media (max-width: 960px) {
  .handover-layout {
    grid-template-columns: 1fr;
  }
  .handover-list {
    position: static;
  }
}
</style>
