import { useState } from 'react'
import { IconNote, IconTrash } from '@tabler/icons-react'
import { Modal } from './components'
import { Select, SelectOption } from './Select'
import { time } from './api'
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

export function CompareReviewNotes({
  pair,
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
      issue_type: 'other',
      assessment: 'uncertain',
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
      </div>
      {pair &&
        (!pair.disagreements.length ? (
          <p className="small muted">No disagreements on this recording.</p>
        ) : (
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
                {pair.disagreements.map((span, index) => {
                  const note = notes.find((n) => sameDiff(n, pair, span))
                  return (
                    <tr key={index}>
                      <td>
                        <button
                          className="textButton mono small"
                          title="Jump to diff start"
                          onClick={() => onSeek(span.start_ms)}
                        >
                          {time(span.start_ms)}
                        </button>
                      </td>
                      <td className="mono small">{time(span.end_ms)}</td>
                      <td>{span.phaseA ?? 'Unlabeled'}</td>
                      <td>{span.phaseB ?? 'Unlabeled'}</td>
                      <td className={styles.noteCell}>
                        {note && (
                          <>
                            <div className="small muted">
                              {ISSUE_TYPES[note.issue_type]} ·{' '}
                              {ASSESSMENTS[note.assessment]}
                            </div>
                            <p className={styles.comment}>{note.comment}</p>
                          </>
                        )}
                        <button
                          onClick={() =>
                            note ? setEditing({ ...note }) : add(span)
                          }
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
                      <td className={styles.comment}>{note.comment}</td>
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
        <Modal title="Review diff" onClose={() => setEditing(null)}>
          <form
            className="stack"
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
            <p className="small mono">
              {time(editing.start_ms)}–{time(editing.end_ms)} · A:{' '}
              {editing.phase_a ?? 'Unlabeled'} · B:{' '}
              {editing.phase_b ?? 'Unlabeled'}
            </p>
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
            <p className="small muted">
              A/B refers to the two sources shown above. This is a review
              opinion, not a change to the annotations.
            </p>
            <label>
              Comment
              <textarea
                className={styles.textarea}
                value={editing.comment}
                maxLength={8000}
                required
                autoFocus
                onChange={(e) =>
                  setEditing({ ...editing, comment: e.target.value })
                }
              />
            </label>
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
            <div className="actions">
              <button type="button" onClick={() => setEditing(null)}>
                Cancel
              </button>
              <button className="primary" disabled={!editing.comment.trim()}>
                Apply note
              </button>
            </div>
            <p className="small muted">
              Use Save in the page header to keep this note locally.
            </p>
          </form>
        </Modal>
      )}
      {deleting && (
        <Modal title="Delete review note?" onClose={() => setDeleting(null)}>
          <p>
            Remove the note at {time(deleting.start_ms)}–{time(deleting.end_ms)}
            ?
          </p>
          <div className="actions">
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
