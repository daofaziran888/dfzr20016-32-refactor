/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 单个参数的解析结果：数值与出处成对出现。 */
export type ResolvedParam = {
  name: string
  value: number
  source: 'confirmed' | 'default' | 'missing'
  default_value: number | null
  record_id: number | null
  登记编号: string | null
  生效时间: string | null
  生效版本: string | null
  note: string
}

/** 配置页核对视图：已确认项与模型缺省项分开，缺省值不冒充确认记录。 */
export type EffectiveThresholdConfig = {
  captured_at: string
  confirmed: ResolvedParam[]
  defaults: ResolvedParam[]
  unconfigured: ResolvedParam[]
}

export type ThresholdBasis = {
  captured_at: string
  params: Record<string, ResolvedParam>
}

/** 分流判例回执：历史冻结依据与当前最新有效配置相互独立。 */
export type TriageReceipt = {
  prediction: EntryRow
  basis: ThresholdBasis | null
  basis_legacy: boolean
  linked_review: EntryRow | null
  current_config: EffectiveThresholdConfig
}
