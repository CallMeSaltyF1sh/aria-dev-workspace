import { duration } from './duration'
import { Select, SelectOption } from './Select'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { IconTrash } from '@tabler/icons-react'
import { api, type VlmBatch, type VlmRunListItem } from './api'
import { Modal } from './components'
import { BatchList } from './VlmBatch'
import { providerName } from './ModelPicker'
import { VlmExport } from './VlmExport'

const setup = (run: VlmRunListItem) =>
  run.mode === 'two_stage'
    ? `${String(run.settings.model)} · two-stage (0.1s)`
    : run.mode !== 'slide'
      ? `${String(run.settings.model)} · ${run.mode}`
      : `${String(run.settings.model)} · step ${Number(run.settings.step_ms) / 1000}s · ±${Number(run.settings.context_ms) / 1000}s`
const answers = ({ counts }: VlmRunListItem) => {
  const total = counts.valid + counts.invalid_output + counts.request_failed
  const problems = [
    counts.request_failed && `${counts.request_failed} failed`,
    counts.invalid_output && `${counts.invalid_output} invalid`,
  ].filter(Boolean)
  return `${counts.valid}/${total} answered${problems.length ? ' · ' + problems.join(' · ') : ''}`
}
const runRef = (run: VlmRunListItem) => `${run.asset_id}/${run.id}`
const runLink = (run: VlmRunListItem) =>
  `/data/${run.asset_id}?tab=tasks&run=${encodeURIComponent(run.id)}`

export function TasksPage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const runs = useQuery({
    queryKey: ['vlm-all-runs'],
    queryFn: () => api<VlmRunListItem[]>('/vlm/runs'),
    staleTime: 0,
    refetchInterval: 3000,
  })
  const batches = useQuery({
    queryKey: ['vlm-batches'],
    queryFn: () => api<VlmBatch[]>('/vlm/batches'),
    refetchInterval: 3000,
  })
  const [prompt, setPrompt] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [pendingDelete, setPendingDelete] = useState<VlmRunListItem[] | null>(
    null,
  )
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  if (runs.isPending) return <p>Loading runs…</p>
  if (runs.isError) return <p className="error">{runs.error.message}</p>
  const batchIds = new Set(batches.data?.map((b) => b.id))
  const prompts = [...new Set(runs.data.map((r) => r.prompt_id))].sort(
    (a, b) => Number(b.slice(1)) - Number(a.slice(1)),
  )
  const shown = runs.data.filter((r) => !prompt || r.prompt_id === prompt)
  const chosen = shown.filter((r) => selected.has(runRef(r)))
  const toggle = (refs: string[], on: boolean) => {
    const next = new Set(selected)
    refs.forEach((ref) => (on ? next.add(ref) : next.delete(ref)))
    setSelected(next)
  }
  const confirmDelete = () => {
    if (!pendingDelete?.length) return
    const refs = pendingDelete.map(runRef)
    setDeleting(true)
    setDeleteError('')
    api('/vlm/runs/delete', 'POST', { runs: refs })
      .then(() => {
        setSelected((current) => {
          const next = new Set(current)
          refs.forEach((ref) => next.delete(ref))
          return next
        })
        void client.invalidateQueries({ queryKey: ['vlm-all-runs'] })
        void client.invalidateQueries({ queryKey: ['vlm-runs'] })
        void client.invalidateQueries({ queryKey: ['vlm-batches'] })
        setPendingDelete(null)
      })
      .catch((e: Error) => setDeleteError(e.message))
      .finally(() => setDeleting(false))
  }
  return (
    <>
      <BatchList />
      {!runs.data.length ? (
        <div className="card empty">
          No VLM runs yet. Create a batch task or run a recording from Data
          Library.
        </div>
      ) : (
        <section className="card">
          <div className="cardHead">
            <h2>Runs</h2>
            <div className="actions">
              <label className="check" style={{ marginBottom: 0 }}>
                Prompt
                <Select
                  value={prompt}
                  onValueChange={(value) => setPrompt(value)}
                >
                  <SelectOption value="">All versions</SelectOption>
                  {prompts.map((id) => (
                    <SelectOption key={id}>{id}</SelectOption>
                  ))}
                </Select>
              </label>
              <VlmExport
                runs={
                  chosen.length
                    ? chosen.map(runRef)
                    : prompt
                      ? shown.map(runRef)
                      : undefined
                }
                scope={
                  chosen.length
                    ? `${chosen.length} selected`
                    : `${prompt ? '' : 'all '}${shown.length} ${shown.length === 1 ? 'run' : 'runs'}`
                }
                emphasized={chosen.length > 0}
              />
              {chosen.length > 0 && (
                <button
                  type="button"
                  className="danger"
                  onClick={() => {
                    setDeleteError('')
                    setPendingDelete(chosen)
                  }}
                >
                  <IconTrash size={15} /> Delete ({chosen.length})
                </button>
              )}
            </div>
          </div>
          <div className="tableScroll">
            <table>
              <thead>
                <tr>
                  <th>
                    <input
                      type="checkbox"
                      aria-label="Select all shown runs"
                      checked={!!shown.length && chosen.length === shown.length}
                      onChange={(e) =>
                        toggle(shown.map(runRef), e.target.checked)
                      }
                    />
                  </th>
                  <th>Run</th>
                  <th>Recording</th>
                  <th>Prompt</th>
                  <th>Status</th>
                  <th>Model and setup</th>
                  <th>Elapsed</th>
                  <th>Answers</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {shown.map((run) => (
                  <tr
                    key={run.asset_id + run.id}
                    style={{ cursor: 'pointer' }}
                    onClick={() => navigate(runLink(run))}
                  >
                    <td onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        aria-label="Select run"
                        checked={selected.has(runRef(run))}
                        onChange={(e) =>
                          toggle([runRef(run)], e.target.checked)
                        }
                      />
                    </td>
                    <td className="small">
                      <Link to={runLink(run)}>
                        {new Date(run.created_at).toLocaleString()}
                      </Link>
                      {typeof run.settings.batch_id === 'string' &&
                        batchIds.has(run.settings.batch_id) && (
                          <div>
                            <Link
                              className="small muted"
                              to={`/tasks/${run.settings.batch_id}`}
                              onClick={(e) => e.stopPropagation()}
                            >
                              Batch task
                            </Link>
                          </div>
                        )}
                    </td>
                    <td className="mono small">{run.video_id}</td>
                    <td className="mono">{run.prompt_id}</td>
                    <td>
                      <span className="badge">
                        {(run.status || 'completed').replaceAll('_', ' ')}
                      </span>
                    </td>
                    <td className="small">
                      {providerName(run.provider)} · {setup(run)}
                    </td>
                    <td className="small">{duration(run.seconds)}</td>
                    <td className="small">{answers(run)}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className="iconButton"
                        aria-label="Delete run"
                        title="Delete run"
                        onClick={() => {
                          setDeleteError('')
                          setPendingDelete([run])
                        }}
                      >
                        <IconTrash size={15} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {pendingDelete && (
        <Modal
          title={
            pendingDelete.length === 1
              ? 'Delete VLM run?'
              : `Delete ${pendingDelete.length} VLM runs?`
          }
          onClose={() => {
            if (!deleting) setPendingDelete(null)
          }}
        >
          <p>
            {pendingDelete.length === 1 ? (
              <>
                Delete the VLM run for{' '}
                <span className="mono">{pendingDelete[0].video_id}</span>?
              </>
            ) : (
              <>
                Delete {pendingDelete.length} selected VLM runs from VLM Tasks?
              </>
            )}
          </p>
          <p className="small muted">
            Saved VLM results will be permanently removed. Recordings and human
            annotations are not affected.
          </p>
          {deleteError && (
            <p className="error" role="alert">
              {deleteError}
            </p>
          )}
          <div className="actions modalActions">
            <button
              type="button"
              onClick={() => setPendingDelete(null)}
              disabled={deleting}
            >
              Cancel
            </button>
            <button
              type="button"
              className="danger"
              onClick={confirmDelete}
              disabled={deleting}
            >
              {deleting ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        </Modal>
      )}
    </>
  )
}
