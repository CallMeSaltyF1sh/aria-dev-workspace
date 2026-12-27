import { duration } from './duration'
import { Select, SelectOption } from './Select'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { IconArrowLeft, IconPlus, IconTrash } from '@tabler/icons-react'
import {
  api,
  GARMENTS,
  inferenceGarment,
  type Library,
  type VlmBatch,
  type VlmConfig,
  type PromptSummary,
  type VlmSettings,
} from './api'
import { Modal } from './components'
import { VlmExport } from './VlmExport'
import { ModelPicker, providerName } from './ModelPicker'
import styles from './VlmBatch.module.css'

export const batchActive = (batch: VlmBatch) =>
  ['queued', 'running'].includes(batch.status)
const statusText = (value: string) => value.replaceAll('_', ' ')

export function BatchProgress({
  completed,
  total,
}: {
  completed: number
  total: number
}) {
  return (
    <div
      className={styles.progress}
      role="progressbar"
      aria-label="Recordings finished"
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={completed}
    >
      <div style={{ width: `${total ? (completed / total) * 100 : 0}%` }} />
    </div>
  )
}

export function BatchList() {
  const [open, setOpen] = useState(false)
  const [deleting, setDeleting] = useState<VlmBatch | null>(null)
  const batches = useQuery({
    queryKey: ['vlm-batches'],
    queryFn: () => api<VlmBatch[]>('/vlm/batches'),
    refetchInterval: 3000,
  })
  return (
    <>
      <div
        className="cardHead"
        style={{ padding: 0, border: 0, marginBottom: 20 }}
      >
        <h1>VLM Tasks</h1>
        <button className="primary" onClick={() => setOpen(true)}>
          <IconPlus size={16} /> New batch task
        </button>
      </div>
      {batches.isError && (
        <p className="error" role="alert">
          {batches.error.message}
        </p>
      )}
      {!!batches.data?.length && (
        <section className="card" style={{ marginBottom: 20 }}>
          <div className="cardHead">
            <h2>Batch tasks</h2>
          </div>
          <div className="tableScroll">
            <table>
              <thead>
                <tr>
                  <th>Task</th>
                  <th>Created</th>
                  <th>Model / prompt</th>
                  <th>Status</th>
                  <th>Elapsed</th>
                  <th>Progress</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {batches.data.map((batch) => (
                  <tr key={batch.id}>
                    <td>
                      <Link to={`/tasks/${batch.id}`}>{batch.name}</Link>
                    </td>
                    <td className="small">
                      {new Date(batch.created_at).toLocaleString()}
                    </td>
                    <td className="small">
                      {providerName(batch.provider)} · {batch.model} ·{' '}
                      {String(batch.settings.prompt_id)}
                    </td>
                    <td>
                      <span className="badge">{statusText(batch.status)}</span>
                    </td>
                    <td className="small">{duration(batch.seconds)}</td>
                    <td className={styles.progressCell}>
                      <span className="small">
                        {batch.completed}/{batch.total} finished
                      </span>
                      <BatchProgress
                        completed={batch.completed}
                        total={batch.total}
                      />
                    </td>
                    <td>
                      <button
                        type="button"
                        className="iconButton"
                        aria-label={`Delete ${batch.name}`}
                        title={
                          batchActive(batch)
                            ? 'Wait for the batch task to finish before deleting.'
                            : 'Delete batch task'
                        }
                        disabled={batchActive(batch)}
                        onClick={() => setDeleting(batch)}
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
      {open && <NewBatch onClose={() => setOpen(false)} />}
      {deleting && (
        <DeleteBatchModal
          batch={deleting}
          onClose={() => setDeleting(null)}
          onDeleted={() => setDeleting(null)}
        />
      )}
    </>
  )
}

function DeleteBatchModal({
  batch,
  onClose,
  onDeleted,
}: {
  batch: VlmBatch
  onClose: () => void
  onDeleted: () => void
}) {
  const client = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const confirm = () => {
    setBusy(true)
    setError('')
    api('/vlm/batches/' + batch.id, 'DELETE')
      .then(() => {
        void client.invalidateQueries({ queryKey: ['vlm-batches'] })
        void client.invalidateQueries({ queryKey: ['vlm-all-runs'] })
        onDeleted()
      })
      .catch((e: Error) => {
        setError(e.message)
        setBusy(false)
      })
  }
  return (
    <Modal title="Delete batch task?" onClose={onClose}>
      <p>
        Delete batch task <b>{batch.name}</b>?
      </p>
      <p className="small muted">
        Only the batch task entry is removed. Individual VLM runs created by
        this batch will be kept.
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="actions modalActions">
        <button type="button" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button
          type="button"
          className="danger"
          onClick={confirm}
          disabled={busy}
        >
          {busy ? 'Deleting…' : 'Delete batch'}
        </button>
      </div>
    </Modal>
  )
}

function NewBatch({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const client = useQueryClient()
  const library = useQuery({
    queryKey: ['library'],
    queryFn: () => api<Library>('/library'),
  })
  const config = useQuery({
    queryKey: ['vlm-config'],
    queryFn: () => api<VlmConfig>('/vlm/config'),
  })
  const prompts = useQuery({
    queryKey: ['prompts'],
    queryFn: () => api<PromptSummary[]>('/prompts'),
  })
  const [name, setName] = useState('')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<Record<string, string>>({})
  const [settings, setSettings] = useState<VlmSettings>({
    model: '',
    mode: 'two_stage',
    garment: '',
    step_ms: 500,
    context_ms: 2000,
    width: 640,
    workers: 4,
    prompt_id: null,
    reasoning: 'off',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const model = settings.model || config.data?.model_options[0]?.id || ''
  const chosenModel = config.data?.model_options.find(
    (option) => option.id === model,
  )
  const prompt = settings.prompt_id || prompts.data?.[0]?.id || ''
  const count = Object.keys(selected).length
  const assets = (library.data?.assets || []).filter((asset) =>
    asset.path.toLowerCase().includes(search.toLowerCase()),
  )
  const eligible = (asset: Library['assets'][number]) =>
    !asset.missing &&
    asset.path.toLowerCase().endsWith('.mp4') &&
    asset.info.status !== 'error'
  const visibleEligible = assets.filter(eligible)
  const visibleSelected = visibleEligible.filter(
    (asset) => asset.id in selected,
  ).length
  const allVisibleSelected =
    visibleEligible.length > 0 && visibleSelected === visibleEligible.length
  const partlySelected = visibleSelected > 0 && !allVisibleSelected
  const field = <K extends keyof VlmSettings>(key: K, value: VlmSettings[K]) =>
    setSettings((current) => ({ ...current, [key]: value }))
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const batch = await api<VlmBatch>('/vlm/batches', 'POST', {
        name,
        settings: {
          ...settings,
          model,
          prompt_id: prompt,
          reasoning: chosenModel?.reasoning ? settings.reasoning : 'off',
        },
        assets: Object.entries(selected).map(([asset_id, garment]) => ({
          asset_id,
          garment,
        })),
      })
      await client.invalidateQueries({ queryKey: ['vlm-batches'] })
      onClose()
      navigate(`/tasks/${batch.id}`)
    } catch (failure) {
      setError((failure as Error).message)
      setBusy(false)
    }
  }
  return (
    <Modal
      title="New batch task"
      onClose={() => {
        if (!busy) onClose()
      }}
    >
      <form className="stack" onSubmit={submit}>
        <label>
          Task name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={120}
            placeholder="Batch VLM run"
            disabled={busy}
          />
        </label>
        <div className={styles.fields}>
          <label>
            Model
            <ModelPicker
              value={model}
              options={config.data?.model_options || []}
              onChange={(value) => field('model', value)}
            />
          </label>
          <label>
            Prompt
            <Select
              value={prompt}
              onValueChange={(value) => field('prompt_id', value)}
              disabled={busy}
            >
              <SelectOption value="" disabled>
                Choose prompt
              </SelectOption>
              {prompts.data?.map((item) => (
                <SelectOption key={item.id} value={item.id}>
                  {item.id} · {item.name}
                </SelectOption>
              ))}
            </Select>
          </label>
          <label>
            Mode
            <Select
              value={settings.mode}
              onValueChange={(value) =>
                field('mode', value as VlmSettings['mode'])
              }
              disabled={busy}
            >
              <SelectOption value="two_stage">Two-stage (0.1 s)</SelectOption>
              <SelectOption value="coarse_p1">
                Stage 1 + P1 search (coarse_p1)
              </SelectOption>
              <SelectOption value="coarse_tiles">
                Stage 1 + tile re-segmentation (coarse_tiles)
              </SelectOption>
              <SelectOption value="slide">Sliding window</SelectOption>
            </Select>
          </label>
          <label>
            Image width (px)
            <input
              type="number"
              min={128}
              max={1280}
              required
              value={settings.width}
              onChange={(e) => field('width', Number(e.target.value))}
              disabled={busy}
            />
          </label>
          {settings.mode === 'slide' && (
            <>
              <label>
                Prediction step
                <Select
                  value={settings.step_ms}
                  onValueChange={(value) =>
                    field('step_ms', Number(value) as VlmSettings['step_ms'])
                  }
                  disabled={busy}
                >
                  {[500, 1000, 2000].map((value) => (
                    <SelectOption value={value} key={value}>
                      {value / 1000} s
                    </SelectOption>
                  ))}
                </Select>
              </label>
              <label>
                Context ±
                <Select
                  value={settings.context_ms}
                  onValueChange={(value) =>
                    field(
                      'context_ms',
                      Number(value) as VlmSettings['context_ms'],
                    )
                  }
                  disabled={busy}
                >
                  {[0, 1000, 2000, 4000].map((value) => (
                    <SelectOption value={value} key={value}>
                      {value / 1000} s
                    </SelectOption>
                  ))}
                </Select>
              </label>
            </>
          )}
          <label>
            Request concurrency
            <input
              type="number"
              min={1}
              max={16}
              required
              value={settings.workers}
              onChange={(e) => field('workers', Number(e.target.value))}
              disabled={busy}
            />
          </label>
          {chosenModel?.reasoning && (
            <label>
              Reasoning
              <Select
                value={settings.reasoning}
                onValueChange={(value) =>
                  field('reasoning', value as VlmSettings['reasoning'])
                }
                disabled={busy}
              >
                <SelectOption value="off">Off</SelectOption>
                <SelectOption value="low">Low (≤8k)</SelectOption>
                <SelectOption value="medium">Medium (≤16k)</SelectOption>
              </Select>
            </label>
          )}
        </div>
        <div className={styles.selectionHeader}>
          <strong>Recordings · {count} selected</strong>
          <input
            aria-label="Search batch recordings"
            placeholder="Search recordings"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className={styles.assets}>
          <div className={styles.asset}>
            <label className="check">
              <input
                type="checkbox"
                aria-label="Select all recordings"
                aria-checked={partlySelected ? 'mixed' : allVisibleSelected}
                ref={(element) => {
                  if (element) element.indeterminate = partlySelected
                }}
                checked={allVisibleSelected}
                disabled={busy || !visibleEligible.length}
                onChange={(event) => {
                  const checked = event.target.checked
                  setSelected((current) => {
                    const next = { ...current }
                    visibleEligible.forEach((asset) => {
                      if (checked)
                        next[asset.id] ??= inferenceGarment(asset.study.garment)
                      else delete next[asset.id]
                    })
                    return next
                  })
                }}
              />
              {search ? 'Select all filtered' : 'Select all'}
            </label>
          </div>
          {assets.map((asset) => (
            <div key={asset.id} className={styles.asset}>
              <label className="check">
                <input
                  type="checkbox"
                  checked={asset.id in selected}
                  disabled={busy || !eligible(asset)}
                  onChange={(e) =>
                    setSelected((current) => {
                      const next = { ...current }
                      if (e.target.checked)
                        next[asset.id] = inferenceGarment(asset.study.garment)
                      else delete next[asset.id]
                      return next
                    })
                  }
                />
                <span>
                  {asset.path}
                  {!eligible(asset) && (
                    <small className="muted">
                      {' '}
                      · MP4 required / unavailable
                    </small>
                  )}
                </span>
              </label>
              {asset.id in selected && (
                <Select
                  aria-label={`Garment for ${asset.path}`}
                  value={selected[asset.id]}
                  required
                  disabled={busy}
                  onValueChange={(value) =>
                    setSelected((current) => ({
                      ...current,
                      [asset.id]: value,
                    }))
                  }
                >
                  <SelectOption value="" disabled>
                    Garment
                  </SelectOption>
                  {GARMENTS.map((g) => (
                    <SelectOption key={g.id} value={g.id}>
                      {g.label}
                    </SelectOption>
                  ))}
                </Select>
              )}
            </div>
          ))}
          {!assets.length && (
            <p className="small muted">No recordings found.</p>
          )}
        </div>
        {[library.error, config.error, prompts.error]
          .filter(Boolean)
          .map((failure, index) => (
            <p role="alert" className="error" key={index}>
              {failure?.message}
            </p>
          ))}
        {chosenModel && !chosenModel.configured && (
          <p className="small error">
            {chosenModel.key_env} missing in .env.local
          </p>
        )}
        <p className="small muted">
          Starting sends selected frames to{' '}
          {chosenModel?.provider_name || 'the API'} and uses your API credits.
          Up to 2 recordings run at once; missing frames are generated
          automatically.
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="actions modalActions">
          <button type="button" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              !count ||
              !chosenModel?.configured ||
              !prompt ||
              Object.values(selected).some((value) => !value)
            }
          >
            {busy
              ? 'Creating…'
              : `Create & run ${count} recording${count === 1 ? '' : 's'}`}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export function BatchDetail({ id }: { id: string }) {
  const navigate = useNavigate()
  const [deleting, setDeleting] = useState(false)
  const batch = useQuery({
    queryKey: ['vlm-batch', id],
    queryFn: () => api<VlmBatch>('/vlm/batches/' + id),
    refetchInterval: (query) =>
      query.state.data && !batchActive(query.state.data) ? false : 1000,
  })
  if (batch.isPending) return <p>Loading task…</p>
  if (batch.isError)
    return (
      <p className="error" role="alert">
        {batch.error.message}
      </p>
    )
  const value = batch.data
  return (
    <div className="stack">
      <Link to="/tasks" className={styles.back}>
        <IconArrowLeft size={16} /> VLM Tasks
      </Link>
      <div>
        <div className="cardHead" style={{ padding: 0, border: 0 }}>
          <h1>{value.name}</h1>
          <button
            type="button"
            className="danger"
            disabled={batchActive(value)}
            title={
              batchActive(value)
                ? 'Wait for the batch task to finish before deleting.'
                : 'Delete batch task'
            }
            onClick={() => setDeleting(true)}
          >
            <IconTrash size={15} /> Delete task
          </button>
        </div>
      </div>
      <section className="card" aria-label="Task configuration">
        <dl className={styles.configuration}>
          <div>
            <dt>Created</dt>
            <dd>
              <time dateTime={value.created_at}>
                {new Date(value.created_at).toLocaleString()}
              </time>
            </dd>
          </div>
          <div>
            <dt>Provider</dt>
            <dd>{providerName(value.provider)}</dd>
          </div>
          <div>
            <dt>Model</dt>
            <dd>{value.model}</dd>
          </div>
          <div>
            <dt>Prompt version</dt>
            <dd>
              {value.settings.prompt_id
                ? String(value.settings.prompt_id)
                : '—'}
            </dd>
          </div>
          <div>
            <dt>Mode</dt>
            <dd>
              {value.settings.mode === 'two_stage'
                ? 'Two-stage (0.1 s)'
                : value.settings.mode === 'slide'
                  ? 'Sliding window'
                  : value.settings.mode
                    ? String(value.settings.mode)
                    : '—'}
            </dd>
          </div>
          <div>
            <dt>Image width</dt>
            <dd>
              {value.settings.width != null
                ? `${value.settings.width} px`
                : '—'}
            </dd>
          </div>
          <div>
            <dt>Request concurrency</dt>
            <dd>
              {value.settings.workers != null
                ? `${value.settings.workers} per recording`
                : '—'}
            </dd>
          </div>
          <div>
            <dt>Reasoning</dt>
            <dd>{statusText(String(value.settings.reasoning || 'off'))}</dd>
          </div>
          {value.settings.mode === 'slide' && (
            <>
              <div>
                <dt>Prediction step</dt>
                <dd>
                  {value.settings.step_ms != null
                    ? `${Number(value.settings.step_ms) / 1000} s`
                    : '—'}
                </dd>
              </div>
              <div>
                <dt>Frame context</dt>
                <dd>
                  {value.settings.context_ms != null
                    ? `±${Number(value.settings.context_ms) / 1000} s`
                    : '—'}
                </dd>
              </div>
            </>
          )}
        </dl>
      </section>
      <section className="card">
        <div className="cardHead">
          <h2>Progress</h2>
          <div className="actions">
            <span className="small muted">
              Elapsed: {duration(value.seconds)}
            </span>
            <span className="badge">{statusText(value.status)}</span>
          </div>
        </div>
        <div className="cardBody stack">
          <span>
            {value.completed}/{value.total} recordings finished
          </span>
          <BatchProgress completed={value.completed} total={value.total} />
          <span className="small muted">
            {
              value.children.filter((child) => child.status === 'completed')
                .length
            }{' '}
            completed ·{' '}
            {
              value.children.filter(
                (child) => child.status === 'partially_completed',
              ).length
            }{' '}
            partial ·{' '}
            {value.children.filter((child) => child.status === 'failed').length}{' '}
            failed ·{' '}
            {
              value.children.filter((child) => child.status === 'interrupted')
                .length
            }{' '}
            interrupted
          </span>
          {value.status === 'interrupted' && (
            <p className="small">
              Service restarted. Unfinished runs were interrupted and will not
              restart automatically.
            </p>
          )}
        </div>
      </section>
      <section className="card">
        <div className="cardHead">
          <h2>Recordings</h2>
          <VlmExport
            batchId={id}
            scope="batch results"
            disabled={
              !value.children.some(
                (child) => child.run_id && (child.counts?.valid || 0) > 0,
              )
            }
          />
        </div>
        <div className="tableScroll">
          <table>
            <thead>
              <tr>
                <th>Recording</th>
                <th>Garment</th>
                <th>Status</th>
                <th>Elapsed</th>
                <th>Progress / error</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {value.children.map((child) => (
                <tr key={child.asset_id}>
                  <td>
                    <Link to={`/data/${child.asset_id}?tab=tasks`}>
                      {child.video_id}
                    </Link>
                  </td>
                  <td>{child.garment}</td>
                  <td>
                    <span className="badge">{statusText(child.status)}</span>
                  </td>
                  <td className="small">{duration(child.seconds)}</td>
                  <td className={styles.errorCell}>
                    {child.progress &&
                      ![
                        'completed',
                        'partially_completed',
                        'failed',
                        'interrupted',
                      ].includes(child.status) && (
                        <span className="small">
                          {String(child.progress.stage)} ·{' '}
                          {String(child.progress.completed)}/
                          {String(child.progress.total)}
                        </span>
                      )}
                    {child.counts && (
                      <span className="small">
                        {child.counts.valid} valid ·{' '}
                        {child.counts.invalid_output} invalid ·{' '}
                        {child.counts.request_failed} failed
                      </span>
                    )}
                    {child.error && (
                      <p className="error small">{child.error}</p>
                    )}
                  </td>
                  <td>
                    {child.run_id ? (
                      <Link
                        to={`/data/${child.asset_id}?tab=tasks&run=${encodeURIComponent(child.run_id)}`}
                      >
                        View result
                      </Link>
                    ) : (
                      '—'
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {deleting && (
        <DeleteBatchModal
          batch={value}
          onClose={() => setDeleting(false)}
          onDeleted={() => navigate('/tasks')}
        />
      )}
    </div>
  )
}

export function AssetBatches({ assetId }: { assetId: string }) {
  const batches = useQuery({
    queryKey: ['vlm-batches', assetId],
    queryFn: () =>
      api<VlmBatch[]>('/vlm/batches?asset_id=' + encodeURIComponent(assetId)),
    refetchInterval: 3000,
  })
  if (batches.isError)
    return <p className="error small">{batches.error.message}</p>
  if (!batches.data?.length) return null
  return (
    <section className="card">
      <div className="cardHead">
        <h2>Batch tasks</h2>
      </div>
      <div className="cardBody stack">
        {batches.data.map((batch) => {
          const child = batch.children.find(
            (item) => item.asset_id === assetId,
          )!
          return (
            <div key={batch.id} className={styles.assetBatch}>
              <Link to={`/tasks/${batch.id}`}>{batch.name}</Link>
              <span className="badge">{statusText(child.status)}</span>
              {child.progress && batchActive(batch) && (
                <span className="small muted">
                  {String(child.progress.stage)} ·{' '}
                  {String(child.progress.completed)}/
                  {String(child.progress.total)}
                </span>
              )}
              {child.run_id && (
                <Link to={`?tab=tasks&run=${encodeURIComponent(child.run_id)}`}>
                  View result
                </Link>
              )}
              {child.error && (
                <span className="small error">{child.error}</span>
              )}
            </div>
          )
        })}
      </div>
    </section>
  )
}
