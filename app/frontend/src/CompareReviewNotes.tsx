import { useEffect, useState, type ReactNode } from 'react'
import { IconNote, IconTrash } from '@tabler/icons-react'
import { Modal } from './components'
import { Select, SelectOption } from './Select'
import { time, type Library } from './api'
import type { VideoComparison, DisagreementSpan } from './compareModel'
import {
  ISSUE_TYPES,
  ASSESSMENTS,
  reviewSource,
  sameDiff,
  currentPair,
  type ReviewNote,
} from './compareReviewsModel'
import styles from './CompareReviewNotes.module.css'

const COMMENT_PRESETS = [
  'Negligible boundary difference',
  'Ambiguous onset definition for Position Garment',
  'No contact with the garment',
  'Hand movements are not visible',
  'Adjust Garment during Fasten Garment',
  'The garment is already on the mannequin and is being adjusted',
  'Ambiguous boundary between Position Garment and Adjust Garment',
] as const

export function CompareReviewNotes({
  pair,
  currentMs,
  exportControl,
  phases,
  pairs,
  notes,
  onChange,
  onSeek,
  onOpen,
  nameA,
  nameB,
  sourceA,
  sourceB,
}: {
  pair: VideoComparison | null
  currentMs: number
  exportControl: ReactNode
  phases: Library['phases']
  pairs: VideoComparison[]
  notes: ReviewNote[]
  onChange: (notes: ReviewNote[]) => void
  onSeek: (ms: number) => void
  onOpen: (pair: VideoComparison, ms: number) => void
  nameA: string
  nameB: string
  sourceA: string
  sourceB: string
}) {
  const phaseLabel = (phase: string | null) => (
    <span className={styles.phaseLabel}>
      <span
        className={styles.phaseSwatch}
        style={{ background: (phase && phases[phase]?.color) || '#f4f4f5' }}
        aria-hidden="true"
      />
      <span>
        {phase ? (
          <>
            <strong>{phase}</strong>
            {phases[phase]?.name ? ` ${phases[phase].name}` : ''}
          </>
        ) : (
          'Unlabeled'
        )}
      </span>
    </span>
  )
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(5)
  const activeIndex =
    pair?.disagreements.findIndex(
      (span) => currentMs >= span.start_ms && currentMs < span.end_ms,
    ) ?? -1
  const pairKey = pair?.key
  const pageCount = Math.max(
    1,
    Math.ceil((pair?.disagreements.length ?? 0) / pageSize),
  )
  const currentPage = Math.min(page, pageCount)
  const offset = (currentPage - 1) * pageSize

  // Reconcile on every position update, including seeks within the same diff.
  useEffect(() => {
    setPage(1)
  }, [pairKey])
  useEffect(() => {
    if (activeIndex >= 0) setPage(Math.floor(activeIndex / pageSize) + 1)
  }, [activeIndex, currentMs, pageSize, pairKey])
  const [editing, setEditing] = useState<ReviewNote | null>(null)
  const [deleting, setDeleting] = useState<ReviewNote | null>(null)
  const add = (span: DisagreementSpan) => {
    if (!pair) return
    const at = new Date().toISOString()
    setEditing({
      id: crypto.randomUUID(),
      source_hash: pair.source_hash,
      start_ms: span.start_ms,
      end_ms: span.end_ms,
      phase_a: span.phaseA,
      phase_b: span.phaseB,
      side_a: reviewSource(pair.a, nameA, sourceA),
      side_b: reviewSource(pair.b, nameB, sourceB),
      issue_type: 'boundary_timing',
      assessment: 'ignorable',
      comment: '',
      reviewer: '',
      created_at: at,
      updated_at: at,
    })
  }
  return (
    <div className={styles.root}>
      <div className={styles.heading}>
        <strong>Diff review</strong>
        <span className="small muted">
          Notes are saved with the comparison using Save. Original labels are
          not changed.
        </span>
        <div className={styles.exportControl}>{exportControl}</div>
      </div>
      {pair &&
        (!pair.disagreements.length ? (
          <p className="small muted">No disagreements on this recording.</p>
        ) : (
          <div>
            <div className="tableScroll">
              <table>
                <thead>
                  <tr>
                    <th>Start</th>
                    <th>End</th>
                    <th>{nameA}</th>
                    <th>{nameB}</th>
                    <th>Review note</th>
                  </tr>
                </thead>
                <tbody>
                  {pair.disagreements
                    .slice(offset, offset + pageSize)
                    .map((span, index) => {
                      const note = notes.find((n) => sameDiff(n, pair, span))
                      return (
                        <tr
                          key={span.start_ms}
                          className={`${styles.diffRow} ${index + offset === activeIndex ? styles.activeRow : ''}`}
                          tabIndex={0}
                          title={`Jump to diff at ${time(span.start_ms)}`}
                          onClick={() => onSeek(span.start_ms)}
                          onKeyDown={(event) => {
                            if (event.target !== event.currentTarget) return
                            if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault()
                              onSeek(span.start_ms)
                            }
                          }}
                          aria-current={
                            index + offset === activeIndex ? 'true' : undefined
                          }
                        >
                          <td className="mono small">{time(span.start_ms)}</td>
                          <td className="mono small">{time(span.end_ms)}</td>
                          <td>{phaseLabel(span.phaseA)}</td>
                          <td>{phaseLabel(span.phaseB)}</td>
                          <td className={styles.noteCell}>
                            {note && (
                              <>
                                <div className="small muted">
                                  {ISSUE_TYPES[note.issue_type]} ·{' '}
                                  {ASSESSMENTS[note.assessment]}
                                </div>
                                <p className={styles.comment}>
                                  {note.comment || '-'}
                                </p>
                              </>
                            )}
                            <button
                              onClick={(event) => {
                                event.stopPropagation()
                                if (note) setEditing({ ...note })
                                else add(span)
                              }}
                            >
                              <IconNote size={14} />
                              {note ? 'Edit note' : 'Add note'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                </tbody>
              </table>
            </div>
            <div className={styles.pagination}>
              <label className="check">
                Per page
                <Select
                  aria-label="Diffs per page"
                  value={pageSize}
                  onValueChange={(value) => {
                    setPageSize(Number(value))
                    setPage(1)
                  }}
                >
                  {[5, 10, 15, 20].map((size) => (
                    <SelectOption key={size} value={size}>
                      {size}
                    </SelectOption>
                  ))}
                </Select>
              </label>
              <span className="small muted" aria-live="polite">
                {offset + 1}–
                {Math.min(offset + pageSize, pair.disagreements.length)} of{' '}
                {pair.disagreements.length} · Page {currentPage} of {pageCount}
              </span>
              <div className="actions">
                <button
                  disabled={currentPage === 1}
                  onClick={() => setPage(currentPage - 1)}
                >
                  Previous page
                </button>
                <button
                  disabled={currentPage === pageCount}
                  onClick={() => setPage(currentPage + 1)}
                >
                  Next page
                </button>
              </div>
            </div>
          </div>
        ))}
      {!!notes.length && (
        <details className={styles.allNotes}>
          <summary>All review notes ({notes.length})</summary>
          <p className="small muted">
            Includes all recordings. Stale notes refer to inputs or diff
            boundaries that changed; they are retained and flagged in exports.
          </p>
          <div className="tableScroll">
            <table>
              <thead>
                <tr>
                  <th>Recording / range</th>
                  <th>Anchor</th>
                  <th>Comment</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {notes.map((note) => {
                  const target = currentPair(note, pairs)
                  return (
                    <tr key={note.id}>
                      <td className="small">
                        {note.side_a.video_id.split(/[/\\]/).pop()}
                        <br />
                        {time(note.start_ms)}–{time(note.end_ms)}
                      </td>
                      <td>
                        <span className="badge">
                          {target ? 'current' : 'stale'}
                        </span>
                      </td>
                      <td className={styles.comment}>{note.comment || '-'}</td>
                      <td>
                        <div className="actions">
                          <button
                            disabled={!target}
                            onClick={() => {
                              if (target) onOpen(target, note.start_ms)
                            }}
                          >
                            Jump
                          </button>
                          <button onClick={() => setEditing({ ...note })}>
                            Edit
                          </button>
                          <button
                            className="iconButton"
                            aria-label="Delete review note"
                            onClick={() => setDeleting(note)}
                          >
                            <IconTrash size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {editing && (
        <Modal
          title="Review diff"
          className={styles.reviewModal}
          onClose={() => setEditing(null)}
        >
          <form
            className={styles.reviewForm}
            onSubmit={(e) => {
              e.preventDefault()
              const saved = {
                ...editing,
                comment: editing.comment.trim(),
                reviewer: editing.reviewer.trim(),
                updated_at: new Date().toISOString(),
              }
              const previous = notes.find((n) => n.id === saved.id)
              if (
                previous &&
                previous.comment === saved.comment &&
                previous.reviewer === saved.reviewer &&
                previous.issue_type === saved.issue_type &&
                previous.assessment === saved.assessment
              ) {
                setEditing(null)
                return
              }
              onChange(
                notes.some((n) => n.id === saved.id)
                  ? notes.map((n) => (n.id === saved.id ? saved : n))
                  : [...notes, saved],
              )
              setEditing(null)
            }}
          >
            <dl className={styles.diffDetails}>
              <div>
                <dt>Time range</dt>
                <dd className="mono">
                  {time(editing.start_ms)}–{time(editing.end_ms)}
                </dd>
              </div>
              <div>
                <dt>Source A · phase</dt>
                <dd>
                  {editing.side_a.name} · {phaseLabel(editing.phase_a)}
                </dd>
              </div>
              <div>
                <dt>Source B · phase</dt>
                <dd>
                  {editing.side_b.name} · {phaseLabel(editing.phase_b)}
                </dd>
              </div>
            </dl>
            <label>
              Issue type
              <Select
                aria-label="Issue type"
                value={editing.issue_type}
                onValueChange={(value) =>
                  setEditing({
                    ...editing,
                    issue_type: value as ReviewNote['issue_type'],
                  })
                }
              >
                {Object.entries(ISSUE_TYPES).map(([id, label]) => (
                  <SelectOption key={id} value={id}>
                    {label}
                  </SelectOption>
                ))}
              </Select>
            </label>
            <label>
              Assessment
              <Select
                aria-label="Assessment"
                value={editing.assessment}
                onValueChange={(value) =>
                  setEditing({
                    ...editing,
                    assessment: value as ReviewNote['assessment'],
                  })
                }
              >
                {Object.entries(ASSESSMENTS).map(([id, label]) => (
                  <SelectOption key={id} value={id}>
                    {label}
                  </SelectOption>
                ))}
              </Select>
            </label>
            <div className={styles.commentField}>
              <label>
                Comment (optional)
                <textarea
                  className={styles.textarea}
                  value={editing.comment}
                  maxLength={8000}
                  autoFocus
                  onChange={(e) =>
                    setEditing({ ...editing, comment: e.target.value })
                  }
                />
              </label>
              <div
                className={styles.presets}
                role="group"
                aria-label="Comment presets"
              >
                {COMMENT_PRESETS.map((preset) => {
                  const parts = editing.comment
                    .split(',')
                    .map((part) => part.trim())
                    .filter(Boolean)
                  const selected = parts.includes(preset)
                  const nextComment = (
                    selected
                      ? parts.filter((part) => part !== preset)
                      : [...parts, preset]
                  ).join(', ')
                  return (
                    <button
                      type="button"
                      key={preset}
                      className={styles.preset}
                      aria-pressed={selected}
                      disabled={nextComment.length > 8000}
                      onClick={() =>
                        setEditing({ ...editing, comment: nextComment })
                      }
                    >
                      {preset}
                    </button>
                  )
                })}
              </div>
            </div>
            <label>
              Reviewer (optional)
              <input
                value={editing.reviewer}
                maxLength={120}
                onChange={(e) =>
                  setEditing({ ...editing, reviewer: e.target.value })
                }
              />
            </label>
            <div className="actions modalActions">
              <button type="button" onClick={() => setEditing(null)}>
                Cancel
              </button>
              <button className="primary">Apply note</button>
            </div>
          </form>
        </Modal>
      )}
      {deleting && (
        <Modal title="Delete review note?" onClose={() => setDeleting(null)}>
          <p>
            Remove the note at {time(deleting.start_ms)}–{time(deleting.end_ms)}
            ?
          </p>
          <div className="actions modalActions">
            <button onClick={() => setDeleting(null)}>Cancel</button>
            <button
              className="danger"
              onClick={() => {
                onChange(notes.filter((n) => n.id !== deleting.id))
                setDeleting(null)
              }}
            >
              Delete note
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}
