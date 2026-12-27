import type {
  DisagreementSpan,
  VideoComparison,
  CompareRecord,
} from './compareModel'

export const ISSUE_TYPES = {
  boundary_timing: 'Boundary timing',
  phase_confusion: 'Phase confusion',
  missed_action: 'Missed action',
  extra_action: 'Extra action',
  annotation_issue: 'Annotation issue',
  insufficient_evidence: 'Insufficient evidence',
  other: 'Other',
} as const
export const ASSESSMENTS = {
  a_more_plausible: 'A more plausible',
  b_more_plausible: 'B more plausible',
  both_problematic: 'Both problematic',
  uncertain: 'Uncertain',
  ignorable: 'Ignorable',
} as const
export interface ReviewSource {
  name: string
  source_label: string
  video_id: string
  source_kind: 'human' | 'vlm' | null
  run_id: string | null
  model: string | null
  prompt_id: string | null
  labels_version: string
}
export interface ReviewNote {
  id: string
  source_hash: string
  start_ms: number
  end_ms: number
  phase_a: string | null
  phase_b: string | null
  side_a: ReviewSource
  side_b: ReviewSource
  issue_type: keyof typeof ISSUE_TYPES
  assessment: keyof typeof ASSESSMENTS
  comment: string
  reviewer: string
  created_at: string
  updated_at: string
}
export function reviewSource(
  record: CompareRecord,
  name: string,
  source_label: string,
): ReviewSource {
  return {
    name,
    source_label,
    video_id: record.video_id,
    source_kind: record.source_kind ?? null,
    run_id: record.run_id ?? null,
    model: record.model ?? null,
    prompt_id: record.prompt_id ?? null,
    labels_version: record.labels_version,
  }
}
export function samePair(note: ReviewNote, pair: VideoComparison) {
  return (
    note.source_hash === pair.source_hash &&
    note.side_a.video_id === pair.a.video_id &&
    note.side_b.video_id === pair.b.video_id &&
    note.side_a.run_id === (pair.a.run_id ?? null) &&
    note.side_b.run_id === (pair.b.run_id ?? null)
  )
}
export function sameDiff(
  note: ReviewNote,
  pair: VideoComparison,
  span: DisagreementSpan,
) {
  return (
    samePair(note, pair) &&
    note.start_ms === span.start_ms &&
    note.end_ms === span.end_ms &&
    note.phase_a === span.phaseA &&
    note.phase_b === span.phaseB
  )
}
export function currentPair(note: ReviewNote, pairs: VideoComparison[]) {
  return pairs.find((pair) =>
    pair.disagreements.some((span) => sameDiff(note, pair, span)),
  )
}

export function reviewNotesKey(notes: ReviewNote[]) {
  const stable = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(stable)
    if (value && typeof value === 'object')
      return Object.fromEntries(
        Object.entries(value)
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([key, item]) => [key, stable(item)]),
      )
    return value
  }
  return JSON.stringify(
    stable([...notes].sort((a, b) => a.id.localeCompare(b.id))),
  )
}
