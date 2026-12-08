/** 土检取样交接接口封装：交接单、冻结 CSV、更正签收、领用回执与施肥采用。 */
import { request } from './client'
import { listEntries } from './backend-service'
import type { EntryRow } from '@/data/types'

export interface HandoverCorrection {
  correction_id: string
  sample_code: string
  old_value: string
  new_value: string
  reason?: string
  corrected_by?: string
  status: string
  sign_status: string
  created_at: string
  signed_by?: string | null
  signed_at?: string | null
}

export interface HandoverReceipt {
  receipt_id: string
  handover_id: string
  sample_code: string
  soil_entry_id?: number
  shift: string
  operator?: string
  quantity?: string
  status: string
  conclusion: string
  correction_id?: string | null
  stale_basis?: string | null
  source?: string
  plan_id?: number | null
  plan_code?: string | null
  created_at: string
  remark?: string
}

export interface HandoverSample {
  sample_code: string
  soil_entry_id?: number
  root_zone: string
  frozen_conclusion: string
  current_conclusion: string
  state: string
  receipt_ids: string[]
  correction_ids: string[]
  correction?: HandoverCorrection | null
  csv_row?: unknown[]
}

export interface RemainingSample {
  sample_code: string
  soil_entry_id?: number
  tree_code: string
  root_zone: string
  frozen_conclusion: string
  current_conclusion: string
  state: string
  correction_id?: string
  correction_signed: boolean
}

export interface Handover {
  id: string
  handover_no: string
  code?: string
  title: string
  tree_code: string
  root_zone: string
  created_by: string
  created_at: string
  shifts: string[]
  csv_header: string[]
  csv_filename?: string
  csv_synced?: boolean
  samples: HandoverSample[]
  receipts: HandoverReceipt[]
  corrections: HandoverCorrection[]
  attempts?: Record<string, unknown>[]
  events?: { at: string; type: string; actor?: string; message: string }[]
  remaining_samples: RemainingSample[]
  remaining_count: number
  corrected_entries: HandoverCorrection[]
  adopted_sample_codes: string[]
  ok?: boolean
}

export interface ClaimPayload {
  shift?: string
  operator?: string
  quantity?: string
  sample_code?: string
  samples?: { code: string; quantity?: string; conclusion?: string }[]
  '有机质含量'?: string
  handover_id?: string
  plan_id?: number
}

export interface ClaimResult {
  ok: boolean
  message: string
  receipt?: HandoverReceipt | null
  receipts?: HandoverReceipt[]
  handover?: Handover
  fert?: EntryRow | null
  entry?: EntryRow | null
}

async function jsonRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export async function listHandovers(): Promise<Handover[]> {
  const data = await jsonRequest<{ items: Handover[] }>('/api/soil-handovers')
  return data.items
}

export async function getHandover(id: string): Promise<Handover> {
  return jsonRequest<Handover>(`/api/soil-handovers/${encodeURIComponent(id)}`)
}

export async function listCorrections(): Promise<HandoverCorrection[]> {
  const data = await jsonRequest<{ corrections: HandoverCorrection[] }>('/api/soil-corrections')
  return data.corrections
}

export async function createHandover(payload: {
  sample_codes: string[]
  handover_id?: string
  created_by?: string
}): Promise<{ ok: boolean; message: string; handover?: Handover }> {
  return jsonRequest('/api/soil-handovers', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function correctSample(
  entryRef: string | number,
  payload: { 有机质含量: string; reason?: string; corrected_by?: string },
): Promise<{ ok: boolean; message: string; correction: HandoverCorrection }> {
  return jsonRequest(`/api/soil_test/${encodeURIComponent(String(entryRef))}/correction`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function signCorrection(
  correctionId: string,
  payload: { 签收人?: string; sign_remark?: string } = {},
): Promise<{ ok: boolean; message: string; correction: HandoverCorrection }> {
  return jsonRequest(`/api/soil-corrections/${encodeURIComponent(correctionId)}/sign`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function submitClaim(handoverId: string, payload: ClaimPayload): Promise<ClaimResult> {
  return jsonRequest(`/api/soil-handovers/${encodeURIComponent(handoverId)}/claim`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function confirmEffectWithAdoption(
  planId: number,
  payload: ClaimPayload & { action: string },
): Promise<ClaimResult> {
  return jsonRequest(`/api/fertilizer_plan/${planId}/actions`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function listFertilizerPlans(): Promise<EntryRow[]> {
  const page = await listEntries('fertilizer_plan', {})
  return page.items
}

export async function downloadHandoverCsv(handoverId: string): Promise<void> {
  const response = await request(`/api/soil_test/handovers/${encodeURIComponent(handoverId)}/csv`)
  if (!response.ok) throw new Error('交接 CSV 下载失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${handoverId}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
