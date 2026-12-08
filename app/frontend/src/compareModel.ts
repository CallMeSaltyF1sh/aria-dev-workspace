import type { Asset } from './api'

export interface CompareInterval {
  start_ms: number
  end_ms: number
  phase: string | null
}

export interface CompareRecord {
  video_id: string
  source_hash: string
  duration_ms: number
  labels_version: string
  intervals: CompareInterval[]
  source_kind?: 'human' | 'vlm'
  run_id?: string | null
  model?: string | null
  prompt_id?: string | null
}

export interface DisagreementSpan {
  start_ms: number
  end_ms: number
  duration_ms: number
  phaseA: string | null
  phaseB: string | null
}

export interface VideoComparison {
  key: string
  label: string
  source_hash: string
  assetId: string | null
  duration_ms: number
  a: CompareRecord
  b: CompareRecord
  compared_ms: number
  agreed_ms: number
  agreement: number | null
  kappa: number | null
  disagreements: DisagreementSpan[]
  confusion: Record<string, Record<string, number>>
}

export interface ComparisonSummary {
  matched: VideoComparison[]
  onlyA: CompareRecord[]
  onlyB: CompareRecord[]
  compared_ms: number
  agreed_ms: number
  agreement: number | null
  kappa: number | null
  phaseKeys: string[]
  confusion: Record<string, Record<string, number>>
}

function basename(path: string): string {
  const parts = path.split(/[/\\]/)
  return parts[parts.length - 1] || path
}

function phaseAt(intervals: CompareInterval[], ms: number): string | null {
  for (const item of intervals) {
    if (ms >= item.start_ms && ms < item.end_ms) return item.phase
  }
  return null
}

export function computeKappa(
  confusion: Record<string, Record<string, number>>,
  keys: string[],
  totalMs: number,
  agreedMs: number,
): number | null {
  if (totalMs <= 0) return null
  const po = agreedMs / totalMs
  let pe = 0
  for (const k of keys) {
    let rowSum = 0
    let colSum = 0
    for (const j of keys) {
      rowSum += confusion[k]?.[j] || 0
      colSum += confusion[j]?.[k] || 0
    }
    pe += (rowSum / totalMs) * (colSum / totalMs)
  }
  if (1 - pe < 1e-12) return po >= 1 - 1e-12 ? 1 : 0
  return (po - pe) / (1 - pe)
}

function comparePair(
  a: CompareRecord,
  b: CompareRecord,
  asset: Asset | undefined,
  phaseKeys: string[],
): VideoComparison {
  const duration_ms = Math.max(
    a.duration_ms,
    b.duration_ms,
    asset?.info?.duration_ms || 0,
  )
  const pointSet = new Set<number>([0, duration_ms])
  for (const item of a.intervals) {
    pointSet.add(item.start_ms)
    pointSet.add(item.end_ms)
  }
  for (const item of b.intervals) {
    pointSet.add(item.start_ms)
    pointSet.add(item.end_ms)
  }
  const points = [...pointSet].sort((x, y) => x - y)

  const confusion: Record<string, Record<string, number>> = {}
  let compared_ms = 0
  let agreed_ms = 0
  const disagreements: DisagreementSpan[] = []

  for (let i = 0; i + 1 < points.length; i++) {
    const start_ms = points[i]
    const end_ms = points[i + 1]
    const dt = end_ms - start_ms
    if (dt <= 0) continue
    const mid = start_ms + dt / 2
    const phaseA = phaseAt(a.intervals, mid)
    const phaseB = phaseAt(b.intervals, mid)

    if (phaseA !== null && phaseB !== null) {
      compared_ms += dt
      if (phaseA === phaseB) agreed_ms += dt
      confusion[phaseA] ||= {}
      confusion[phaseA][phaseB] = (confusion[phaseA][phaseB] || 0) + dt
    }

    if (phaseA !== phaseB) {
      const prev = disagreements[disagreements.length - 1]
      if (
        prev &&
        prev.end_ms === start_ms &&
        prev.phaseA === phaseA &&
        prev.phaseB === phaseB
      ) {
        prev.end_ms = end_ms
        prev.duration_ms += dt
      } else {
        disagreements.push({
          start_ms,
          end_ms,
          duration_ms: dt,
          phaseA,
          phaseB,
        })
      }
    }
  }

  const allKeys = [...new Set([...phaseKeys, ...Object.keys(confusion)])]
  const agreement = compared_ms > 0 ? agreed_ms / compared_ms : null
  const kappa = computeKappa(confusion, allKeys, compared_ms, agreed_ms)

  return {
    key: `${a.source_hash}:${a.video_id}:${a.run_id || ''}:${b.run_id || ''}`,
    label: asset?.display_path || basename(a.video_id),
    source_hash: a.source_hash,
    assetId: asset && !asset.missing ? asset.id : null,
    duration_ms,
    a,
    b,
    compared_ms,
    agreed_ms,
    agreement,
    kappa,
    disagreements,
    confusion,
  }
}

export function compareRecordSets(
  aRecords: CompareRecord[],
  bRecords: CompareRecord[],
  assets: Asset[],
  knownPhases: string[],
): ComparisonSummary {
  const bPool = new Map<string, CompareRecord[]>()
  for (const record of bRecords) {
    const list = bPool.get(record.source_hash) || []
    list.push(record)
    bPool.set(record.source_hash, list)
  }

  const assetByHash = new Map<string, Asset[]>()
  for (const asset of assets) {
    if (asset.missing) continue
    const list = assetByHash.get(asset.hash) || []
    list.push(asset)
    assetByHash.set(asset.hash, list)
  }

  const matched: VideoComparison[] = []
  const onlyA: CompareRecord[] = []

  for (const a of aRecords) {
    const candidates = bPool.get(a.source_hash)
    if (!candidates || candidates.length === 0) {
      onlyA.push(a)
      continue
    }
    const exactIdx = candidates.findIndex((c) => c.video_id === a.video_id)
    const [b] = candidates.splice(exactIdx >= 0 ? exactIdx : 0, 1)
    const localCandidates = assetByHash.get(a.source_hash) || []
    const asset =
      localCandidates.find((item) => item.path === a.video_id) ||
      localCandidates[0]
    matched.push(comparePair(a, b, asset, knownPhases))
  }

  const onlyB: CompareRecord[] = []
  for (const remaining of bPool.values()) {
    onlyB.push(...remaining)
  }

  matched.sort((x, y) => x.label.localeCompare(y.label))

  const confusion: Record<string, Record<string, number>> = {}
  let compared_ms = 0
  let agreed_ms = 0
  const seenPhases = new Set<string>()

  for (const item of matched) {
    compared_ms += item.compared_ms
    agreed_ms += item.agreed_ms
    for (const [pa, row] of Object.entries(item.confusion)) {
      seenPhases.add(pa)
      confusion[pa] ||= {}
      for (const [pb, ms] of Object.entries(row)) {
        seenPhases.add(pb)
        confusion[pa][pb] = (confusion[pa][pb] || 0) + ms
      }
    }
  }

  const phaseKeys = [
    ...knownPhases.filter((k) => seenPhases.has(k)),
    ...[...seenPhases].filter((k) => !knownPhases.includes(k)),
  ]
  const agreement = compared_ms > 0 ? agreed_ms / compared_ms : null
  const kappa = computeKappa(confusion, phaseKeys, compared_ms, agreed_ms)

  return {
    matched,
    onlyA,
    onlyB,
    compared_ms,
    agreed_ms,
    agreement,
    kappa,
    phaseKeys,
    confusion,
  }
}
