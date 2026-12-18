import { duration } from './duration'
import { Select, SelectOption } from './Select'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  IconCheck,
  IconChevronDown,
  IconChevronUp,
  IconPlayerPause,
  IconPlayerPlay,
} from '@tabler/icons-react'
import {
  api,
  GARMENTS,
  garmentBadge,
  inferenceGarment,
  time,
  type Asset,
  type Draft,
  type Job,
  type Library,
  type PromptSummary,
  type VlmConfig,
  type VlmPromptPreview,
  type VlmRun,
  type VlmRunSummary,
  type VlmSettings,
} from './api'
import { VlmExport } from './VlmExport'
import styles from './Detail.module.css'
import pickerStyles from './ModelPicker.module.css'
import { AssetBatches } from './VlmBatch'
import { ModelPicker, providerName } from './ModelPicker'

type VlmProgressEvent = {
  at: string
  label: string
  kind: 'start' | 'retry' | 'valid' | 'invalid_output' | 'request_failed'
  attempt?: number
  elapsed_s?: number
  raw?: string
  reasoning?: string
  usage?: {
    prompt_tokens?: number
    completion_tokens?: number
    total_tokens?: number
    reasoning_tokens?: number
  }
  finish_reason?: string
  error?: string
}

function reasoningLabel(value: unknown) {
  if (value === 'low' || value === 'medium') return value
  if (value === true) return 'on'
  return null
}

export function VlmPanel({
  asset,
  draft,
  phases,
}: {
  asset: Asset
  draft: Draft
  phases: Library['phases']
}) {
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  const config = useQuery({
    queryKey: ['vlm-config'],
    queryFn: () => api<VlmConfig>('/vlm/config'),
  })
  const promptList = useQuery({
    queryKey: ['prompts'],
    queryFn: () => api<PromptSummary[]>('/prompts'),
  })
  const [settings, setSettings] = useState<VlmSettings>({
    mode: 'two_stage',
    model: '',
    garment: inferenceGarment(asset.study.garment),
    step_ms: 500,
    context_ms: 2000,
    width: 640,
    workers: 8,
    prompt_id: null,
    reasoning: 'off',
  })
  const [jobId, setJobId] = useState<string | null>(null)
  // ?run=<id> opens that run, e.g. when coming from VLM Tasks.
  const [showSetup, setShowSetup] = useState<boolean | null>(null)
  const [showPrompt, setShowPrompt] = useState(false)
  const [previewStage, setPreviewStage] = useState('coarse')
  const [stopping, setStopping] = useState(false)
  const [error, setError] = useState('')
  const promptPreview = useQuery({
    queryKey: [
      'vlm-prompt-preview',
      asset.id,
      settings.mode,
      settings.prompt_id,
      settings.garment,
      settings.step_ms,
      settings.context_ms,
    ],
    enabled: showPrompt,
    queryFn: () =>
      api<VlmPromptPreview>(
        '/assets/' + asset.id + '/vlm/preview-prompt',
        'POST',
        {
          // The new modes share the two-stage Stage 1 prompt.
          mode: settings.mode === 'slide' ? 'slide' : 'two_stage',
          prompt_id: settings.prompt_id || null,
          garment: settings.garment || '',
          step_ms: settings.step_ms,
          context_ms: settings.context_ms,
        },
      ),
    placeholderData: (previous) => previous,
  })
  const runs = useQuery({
    queryKey: ['vlm-runs', asset.id],
    queryFn: () => api<VlmRunSummary[]>('/assets/' + asset.id + '/vlm'),
    refetchInterval: 3000,
  })
  const history = useQuery({
    queryKey: ['jobs', asset.id],
    queryFn: () => api<Job[]>('/assets/' + asset.id + '/jobs'),
    refetchInterval: 3000,
  })
  const latest = jobId || history.data?.find((j) => j.kind === 'vlm')?.id
  const job = useQuery({
    queryKey: ['job', latest],
    enabled: !!latest,
    queryFn: () => api<Job>('/jobs/' + latest),
    refetchInterval: (q) =>
      ['queued', 'running'].includes(q.state.data?.status || 'queued')
        ? 1000
        : false,
  })
  useEffect(() => {
    // Show a run when one started here finishes; otherwise keep the run from the URL.
    if (
      jobId &&
      ['completed', 'failed'].includes(job.data?.status || '') &&
      job.data?.result?.id
    ) {
      void client.invalidateQueries({ queryKey: ['vlm-runs', asset.id] })
      void client.invalidateQueries({ queryKey: ['vlm-all-runs'] })
      setParams(
        (current) => {
          current.set('run', String(job.data?.result?.id))
          return current
        },
        { replace: true },
      )
      setJobId(null)
    }
  }, [
    jobId,
    job.data?.status,
    job.data?.result?.id,
    client,
    asset.id,
    setParams,
  ])
  const running = ['queued', 'running'].includes(job.data?.status || '')
  const hasRuns = !!runs.data?.length
  const setupOpen = running || (showSetup ?? !hasRuns)
  // A ?run= left over from another recording falls back to the newest run here.
  const runId =
    (runs.data?.some((r) => r.id === params.get('run'))
      ? params.get('run')
      : null) || runs.data?.[0]?.id
  const progress = job.data?.progress
  const liveEvents = Array.isArray(progress?.events)
    ? (progress.events as VlmProgressEvent[])
    : []
  // Until a model is picked, use the first one listed in VLM_MODELS.
  const model = settings.model || config.data?.model_options[0]?.id || ''
  const selectedModel = config.data?.model_options.find(
    (option) => option.id === model,
  )
  const hasReasoning = !!selectedModel?.reasoning
  const set = <K extends keyof VlmSettings>(key: K, value: VlmSettings[K]) =>
    setSettings({ ...settings, [key]: value })
  const start = () => {
    setError('')
    setStopping(false)
    api<Job>('/assets/' + asset.id + '/vlm', 'POST', {
      ...settings,
      model,
      reasoning: hasReasoning ? (settings.reasoning ?? 'off') : 'off',
    })
      .then((j) => setJobId(j.id))
      .catch((e) => setError(e.message))
  }
  const stop = () => {
    const id = job.data?.id
    if (!id || stopping) return
    setStopping(true)
    setError('')
    api<Job>(`/jobs/${id}/cancel`, 'POST')
      .then((updated) => {
        client.setQueryData(['job', latest], updated)
        void client.invalidateQueries({ queryKey: ['jobs', asset.id] })
      })
      .catch((e) => setError(e.message))
      .finally(() => setStopping(false))
  }
  return (
    <div className="stack">
      <section className="card">
        <div className="cardHead">
          <h2>Run VLM</h2>
          <div className="actions">
            <span className="badge">
              {selectedModel?.configured
                ? `${selectedModel.provider_name} ${selectedModel.provider === 'self_hosted' ? 'URL' : 'key'} configured`
                : selectedModel
                  ? `${selectedModel.key_env} missing in .env.local`
                  : 'Loading model configuration…'}
            </span>
            {hasRuns && !running && (
              <button
                className={styles.navBtn}
                type="button"
                aria-expanded={setupOpen}
                onClick={() => setShowSetup(!setupOpen)}
              >
                {setupOpen ? (
                  <>
                    <IconChevronUp size={14} />
                    Hide
                  </>
                ) : (
                  <>
                    <IconChevronDown size={14} />
                    New run
                  </>
                )}
              </button>
            )}
          </div>
        </div>
        {setupOpen && (
          <div className="cardBody">
            <p className="small muted">
              {settings.mode === 'coarse_p1' ? (
                <>
                  Stage 1 samples the full recording at ~1 fps for global phase
                  order; Stage 2 only searches the time before the garment is
                  placed for missed P1, at ~0.5 s per frame. A Stage 1 P0
                  between two dressing phases takes the phase before it.
                </>
              ) : settings.mode === 'coarse_tiles' ? (
                <>
                  Stage 1 samples the full recording at ~1 fps for global phase
                  order; Stage 2 re-segments the timeline tile by tile at ~0.5 s
                  per frame, with the Stage 1 draft as reference.
                </>
              ) : settings.mode === 'two_stage' ? (
                <>
                  Stage 1 samples the full recording at ~1 fps for global phase
                  order; Stage 2 refines each transition boundary at 0.1 s (10
                  fps) within ±1.2 s from the cached frames (generated
                  automatically if missing).
                </>
              ) : (
                <>
                  One request per target point, with context frames on both
                  sides, taken from the 0.1 s frame cache (generated
                  automatically if missing). Each request sends{' '}
                  {1 + 2 * Math.floor(settings.context_ms / settings.step_ms)}{' '}
                  frames; about{' '}
                  {Math.ceil((asset.info.duration_ms || 0) / settings.step_ms)}{' '}
                  requests for this recording.
                </>
              )}
            </p>
            <div className={styles.fields}>
              <label>
                Mode
                <Select
                  value={settings.mode}
                  onValueChange={(value) =>
                    set('mode', value as VlmSettings['mode'])
                  }
                >
                  <SelectOption value="two_stage">
                    Two-stage (0.1 s)
                  </SelectOption>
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
                Model
                <ModelPicker
                  value={model}
                  options={config.data?.model_options || []}
                  onChange={(value) => set('model', value)}
                />
              </label>
              <label>
                Prompt
                <Select
                  value={settings.prompt_id || ''}
                  onValueChange={(value) => set('prompt_id', value || null)}
                >
                  <SelectOption value="">
                    Newest
                    {promptList.data?.[0] ? ` (${promptList.data[0].id})` : ''}
                  </SelectOption>
                  {promptList.data?.map((p) => (
                    <SelectOption key={p.id} value={p.id}>
                      {p.id} · {p.name}
                    </SelectOption>
                  ))}
                </Select>
              </label>
              <label>
                Garment
                <Select
                  value={settings.garment}
                  onValueChange={(value) =>
                    set('garment', value as VlmSettings['garment'])
                  }
                >
                  <SelectOption value="">Choose</SelectOption>
                  {GARMENTS.map((g) => (
                    <SelectOption key={g.id} value={g.id}>
                      {g.label}
                    </SelectOption>
                  ))}
                </Select>
              </label>
              {hasReasoning && (
                <label>
                  Reasoning
                  <Select
                    value={settings.reasoning ?? 'off'}
                    onValueChange={(value) =>
                      set('reasoning', value as VlmSettings['reasoning'])
                    }
                  >
                    <SelectOption value="off">Off</SelectOption>
                    <SelectOption value="low">Low (≤8k)</SelectOption>
                    <SelectOption value="medium">Medium (≤16k)</SelectOption>
                  </Select>
                </label>
              )}
              {settings.mode === 'slide' && (
                <>
                  <label>
                    Step (label resolution)
                    <Select
                      value={settings.step_ms}
                      onValueChange={(value) =>
                        set('step_ms', Number(value) as VlmSettings['step_ms'])
                      }
                    >
                      {[500, 1000, 2000].map((v) => (
                        <SelectOption key={v} value={v}>
                          {v / 1000} s
                        </SelectOption>
                      ))}
                    </Select>
                  </label>
                  <label>
                    Context each side
                    <Select
                      value={settings.context_ms}
                      onValueChange={(value) =>
                        set(
                          'context_ms',
                          Number(value) as VlmSettings['context_ms'],
                        )
                      }
                    >
                      {[0, 1000, 2000, 4000].map((v) => (
                        <SelectOption key={v} value={v}>
                          {v / 1000} s
                        </SelectOption>
                      ))}
                    </Select>
                  </label>
                </>
              )}
            </div>
            <div className="actions">
              <button
                className="primary"
                disabled={
                  running ||
                  !selectedModel?.configured ||
                  !settings.garment ||
                  !!asset.missing
                }
                onClick={start}
              >
                {running ? 'Running…' : 'Run VLM'}
              </button>
              <button
                type="button"
                onClick={() => setShowPrompt((open) => !open)}
              >
                {showPrompt ? (
                  <>
                    <IconChevronUp size={14} />
                    Hide prompt
                  </>
                ) : (
                  <>
                    <IconChevronDown size={14} />
                    Preview prompt
                  </>
                )}
              </button>
              {running && (
                <button type="button" disabled={stopping} onClick={stop}>
                  {stopping ? 'Stopping…' : 'Stop'}
                </button>
              )}
              <span className="small muted" role="status">
                {running
                  ? progress?.stage === 'requesting'
                    ? `${progress.completed} / ${progress.total} requests`
                    : progress?.stage === 'coarse'
                      ? 'Stage 1: global overview…'
                      : 'Preparing frames…'
                  : job.data?.status === 'cancelled'
                    ? 'Cancelled by user.'
                    : ''}
              </span>
            </div>
            {showPrompt && (
              <div className={styles.promptPreviewBox}>
                {promptPreview.isError ? (
                  <p className="error cardBody" role="alert">
                    {promptPreview.error.message}
                  </p>
                ) : !promptPreview.data ? (
                  <p className="small muted cardBody">Rendering prompt…</p>
                ) : (
                  (() => {
                    const data = promptPreview.data
                    const active =
                      data.stages.find((s) => s.key === previewStage) ||
                      data.stages[0]
                    return (
                      <>
                        <div className={styles.promptPreviewHead}>
                          <div className={styles.promptPreviewTags}>
                            <span className="badge mono">
                              mode: {data.mode}
                            </span>
                            <span className="badge">
                              prompt: {data.prompt_id} · {data.prompt_name}
                            </span>
                            {data.garment ? (
                              <span className="badge">
                                garment: {garmentBadge(data.garment)}
                              </span>
                            ) : (
                              <span className={styles.promptPreviewWarn}>
                                garment not selected (shown as &lt;garment&gt;)
                              </span>
                            )}
                          </div>
                          {data.stages.length > 1 && (
                            <div className="actions">
                              {data.stages.map((stage) => (
                                <button
                                  key={stage.key}
                                  type="button"
                                  className={
                                    active.key === stage.key
                                      ? 'primary'
                                      : undefined
                                  }
                                  onClick={() => setPreviewStage(stage.key)}
                                >
                                  {stage.key === 'coarse'
                                    ? 'Stage 1 (Coarse)'
                                    : 'Stage 2 (Boundary)'}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                        <p className={styles.promptPreviewMeta}>
                          {active.title} — {active.meta}
                        </p>
                        <pre className={styles.promptPreviewText}>
                          {active.text}
                        </pre>
                      </>
                    )
                  })()
                )}
              </div>
            )}
            {running && (
              <progress
                className={styles.generationProgress}
                max={Number(progress?.total) || 1}
                value={
                  progress?.stage === 'requesting'
                    ? Number(progress.completed)
                    : undefined
                }
              />
            )}
            {(error ||
              (['failed', 'interrupted'].includes(job.data?.status || '') &&
                !job.data?.result?.id)) && (
              <p className="error" role="alert">
                {error || job.data?.error}
              </p>
            )}
            {(running || liveEvents.length > 0 || job.data?.kind === 'vlm') && (
              <LiveOutputLog
                events={liveEvents}
                running={running}
                job={job.data}
              />
            )}
          </div>
        )}
      </section>
      <AssetBatches assetId={asset.id} />
      {runs.data && !runs.data.length ? (
        <div className="card empty">No VLM runs for this recording yet.</div>
      ) : (
        runs.data && (
          <section className="card">
            <div className="cardHead">
              <h2>Results</h2>
              <div className={styles.resultActions}>
                <Select
                  aria-label="VLM run"
                  value={runId}
                  onValueChange={(value) => {
                    setParams(
                      (current) => {
                        current.set('run', value)
                        return current
                      },
                      { replace: true },
                    )
                  }}
                >
                  {runs.data.map((r) => (
                    <SelectOption key={r.id} value={r.id}>
                      {new Date(r.created_at).toLocaleString()} ·{' '}
                      {providerName(r.provider)} · {String(r.settings.model)}
                      {reasoningLabel(r.settings.reasoning)
                        ? ` (reasoning: ${reasoningLabel(r.settings.reasoning)})`
                        : ''}{' '}
                      ·{' '}
                      {r.mode === 'two_stage'
                        ? 'two-stage'
                        : r.mode === 'slide'
                          ? 'slide'
                          : r.mode}{' '}
                      · {String(r.settings.prompt_id ?? 'v1')} ·{' '}
                      {r.counts.valid} valid
                    </SelectOption>
                  ))}
                </Select>
                {runId && <VlmExport runs={[asset.id + '/' + runId]} />}
              </div>
            </div>
            {runId && (
              <RunResult
                asset={asset}
                runId={runId}
                runs={runs.data}
                draft={draft}
                phases={phases}
              />
            )}
          </section>
        )
      )}
    </div>
  )
}

function formatUsage(usage?: VlmProgressEvent['usage']) {
  if (!usage) return null
  const parts: string[] = []
  if (usage.prompt_tokens !== undefined) parts.push(`in ${usage.prompt_tokens}`)
  if (usage.completion_tokens !== undefined)
    parts.push(`out ${usage.completion_tokens}`)
  if (usage.reasoning_tokens !== undefined)
    parts.push(`reasoning ${usage.reasoning_tokens}`)
  return parts.length ? parts.join(' · ') : null
}

function LiveOutputLog({
  events,
  running,
  job,
}: {
  events: VlmProgressEvent[]
  running: boolean
  job?: Job
}) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  const seconds =
    job?.seconds ??
    (running && job?.started_at
      ? Math.max(0, (now - Date.parse(job.started_at)) / 1000)
      : typeof job?.result?.seconds === 'number'
        ? job.result.seconds
        : null)
  const status = String(
    job?.result?.status || job?.status || 'unknown',
  ).replaceAll('_', ' ')
  const [open, setOpen] = useState(running)
  const listRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)

  useEffect(() => {
    if (running) setOpen(true)
  }, [running])

  useEffect(() => {
    const el = listRef.current
    if (!el || !open || !stickRef.current) return
    el.scrollTop = el.scrollHeight
  }, [events.length, open])

  const kindMeta = (kind: VlmProgressEvent['kind']) => {
    if (kind === 'valid') return { text: 'valid', cls: styles.liveLogKindValid }
    if (kind === 'retry') return { text: 'retry', cls: styles.liveLogKindWarn }
    if (kind === 'invalid_output')
      return { text: 'invalid', cls: styles.liveLogKindWarn }
    if (kind === 'request_failed')
      return { text: 'failed', cls: styles.liveLogKindError }
    return { text: 'sending', cls: '' }
  }

  return (
    <div className={styles.liveLog}>
      <div className={styles.liveLogHead}>
        <span className="small">
          <strong>Live output</strong>
          {' · '}
          <span className="badge">{status}</span>
          <span className="muted"> · Elapsed: {duration(seconds)}</span>
          <span className="muted">
            {' · '}
            {events.length} {events.length === 1 ? 'event' : 'events'}
            {running ? ' · waiting for responses…' : ''}
          </span>
        </span>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Hide' : 'Show'}
        </button>
      </div>
      {open && (
        <div
          ref={listRef}
          className={styles.liveLogList}
          onScroll={(e) => {
            const el = e.currentTarget
            stickRef.current =
              el.scrollHeight - el.scrollTop - el.clientHeight < 48
          }}
        >
          {!events.length ? (
            <span className="small muted">Waiting for first VLM request…</span>
          ) : (
            events.map((ev, index) => {
              const badge = kindMeta(ev.kind)
              const usage = formatUsage(ev.usage)
              const clock = ev.at
                ? new Date(ev.at).toLocaleTimeString([], {
                    hour12: false,
                    hour: '2-digit',
                    minute: '2-digit',
                    second: '2-digit',
                  })
                : ''
              return (
                <div key={`${ev.at}-${index}`} className={styles.liveLogItem}>
                  <div className={styles.liveLogMeta}>
                    <span className="mono muted">{clock}</span>
                    <span className={`${styles.liveLogKind} ${badge.cls}`}>
                      {badge.text}
                    </span>
                    {ev.finish_reason === 'length' && (
                      <span
                        className={`${styles.liveLogKind} ${styles.liveLogKindWarn}`}
                      >
                        truncated
                      </span>
                    )}
                    <strong>{ev.label}</strong>
                    {ev.attempt && ev.attempt > 1 && (
                      <span className="muted">attempt {ev.attempt}</span>
                    )}
                    {ev.elapsed_s !== undefined && (
                      <span className="mono muted">{ev.elapsed_s}s</span>
                    )}
                    {usage && <span className="mono muted">{usage}</span>}
                  </div>
                  {ev.error && <div className="error">{ev.error}</div>}
                  {ev.reasoning && (
                    <details className={styles.responseDetails}>
                      <summary className="small muted">
                        Reasoning ({ev.reasoning.length} chars)
                      </summary>
                      <pre className={styles.liveLogPre}>{ev.reasoning}</pre>
                    </details>
                  )}
                  {ev.raw && <pre className={styles.liveLogPre}>{ev.raw}</pre>}
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}

function RunResult({
  asset,
  runId,
  runs,
  draft,
  phases,
}: {
  asset: Asset
  runId: string
  runs: VlmRunSummary[]
  draft: Draft
  phases: Library['phases']
}) {
  const [compare, setCompare] = useState(false)
  const [comparisonIds, setComparisonIds] = useState<string[]>([])
  const candidates = runs.filter((item) => item.id !== runId)
  const selectedComparisons = candidates.filter((item) =>
    comparisonIds.includes(item.id),
  )
  const comparisons = useQueries({
    queries: (compare ? selectedComparisons : []).map((item) => ({
      queryKey: ['vlm-run', asset.id, item.id],
      queryFn: () => api<VlmRun>(`/assets/${asset.id}/vlm/${item.id}`),
    })),
  })
  const video = useRef<HTMLVideoElement>(null)
  const tableScroll = useRef<HTMLDivElement>(null)
  const rowRefs = useRef<(HTMLTableRowElement | null)[]>([])
  const [currentMs, setCurrentMs] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [mediaError, setMediaError] = useState(false)
  const run = useQuery({
    queryKey: ['vlm-run', asset.id, runId],
    queryFn: () => api<VlmRun>(`/assets/${asset.id}/vlm/${runId}`),
  })
  const times = useQuery({
    queryKey: ['timestamps', asset.id],
    enabled: !asset.missing && asset.info.status !== 'error',
    queryFn: () => api<number[]>('/assets/' + asset.id + '/timestamps'),
  })
  const total = draft.duration_ms || asset.info.duration_ms || 1
  const canPlay = !asset.missing && asset.path.endsWith('.mp4') && !mediaError

  useEffect(() => {
    setCurrentMs(0)
    setPlaying(false)
    setMediaError(false)
  }, [asset.id])

  useEffect(() => {
    if (!playing) return
    let raf = 0
    const tick = () => {
      if (video.current) {
        setCurrentMs((video.current.currentTime || 0) * 1000)
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing])

  const seek = useCallback(
    (ms: number) => {
      const clamped = Math.max(0, Math.min(total, ms))
      setCurrentMs(clamped)
      if (video.current) video.current.currentTime = clamped / 1000
    },
    [total],
  )

  const stepFrame = useCallback(
    (direction: number) => {
      const timestamps = times.data
      if (!timestamps?.length) return
      const position = (video.current?.currentTime || 0) * 1000
      let nearest = 0
      timestamps.forEach((t, i) => {
        if (Math.abs(t - position) < Math.abs(timestamps[nearest] - position))
          nearest = i
      })
      seek(
        timestamps[
          Math.max(0, Math.min(timestamps.length - 1, nearest + direction))
        ],
      )
    },
    [seek, times.data],
  )

  const togglePlay = useCallback(() => {
    const el = video.current
    if (!el) return
    if (el.paused) void el.play()
    else el.pause()
  }, [])

  const windows = run.data?.windows ?? []
  let activeIndex = windows.findIndex(
    (w) => currentMs >= w.start_ms && currentMs < w.end_ms,
  )
  if (activeIndex < 0 && windows.length > 0) {
    activeIndex = 0
    let best = Math.abs(windows[0].actual_target_ms - currentMs)
    for (let i = 1; i < windows.length; i++) {
      const dist = Math.abs(windows[i].actual_target_ms - currentMs)
      if (dist < best) {
        best = dist
        activeIndex = i
      }
    }
  }

  useEffect(() => {
    if (activeIndex < 0) return
    const container = tableScroll.current
    const row = rowRefs.current[activeIndex]
    if (!container || !row) return
    const containerRect = container.getBoundingClientRect()
    const rowRect = row.getBoundingClientRect()
    const stickyOffset = 38
    const rowTop = rowRect.top - containerRect.top + container.scrollTop
    const targetTop = Math.max(
      0,
      rowTop - stickyOffset - (container.clientHeight - stickyOffset) / 3,
    )
    container.scrollTo({ top: targetTop, behavior: 'smooth' })
  }, [activeIndex, runId])

  if (run.isPending) return <p className="empty">Loading run…</p>
  if (run.isError) return <p className="error cardBody">{run.error.message}</p>
  const value = run.data
  const isSegments = value.mode !== 'slide'
  const human = (ms: number) =>
    draft.intervals.find((i) => ms >= i.start_ms && ms < i.end_ms)?.phase ??
    null
  const humanSpan = (startMs: number, endMs: number) => {
    const labels = [
      ...new Set(
        draft.intervals
          .filter((i) => i.phase && i.start_ms < endMs && i.end_ms > startMs)
          .map((i) => i.phase),
      ),
    ]
    return labels.length ? labels.join('/') : '—'
  }
  const color = (label: string | null) =>
    (label && phases[label as keyof typeof phases]?.color) || '#fff'
  const playheadPct = Math.max(0, Math.min(100, (currentMs / total) * 100))

  const seekFromPointer = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    if (rect.width <= 0) return
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    seek(ratio * total)
  }

  const track = (
    items: { start_ms: number; end_ms: number; label: string | null }[],
    label: string,
  ) => (
    <div
      className={styles.vlmTrack}
      role="slider"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={Math.round(total)}
      aria-valuenow={Math.round(currentMs)}
      tabIndex={0}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId)
        seekFromPointer(e)
      }}
      onPointerMove={(e) => {
        if (e.buttons === 1) seekFromPointer(e)
      }}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft') {
          e.preventDefault()
          stepFrame(-1)
        } else if (e.key === 'ArrowRight') {
          e.preventDefault()
          stepFrame(1)
        }
      }}
    >
      {items.map((s, i) => (
        <span
          key={i}
          className={styles.vlmSegment}
          title={`${s.label ?? 'unlabeled'} ${time(s.start_ms)}–${time(s.end_ms)}`}
          style={{
            left: (s.start_ms / total) * 100 + '%',
            width: ((s.end_ms - s.start_ms) / total) * 100 + '%',
            background: color(s.label),
          }}
        >
          {s.label}
        </span>
      ))}
      <span
        className={styles.vlmPlayhead}
        style={{ left: `${playheadPct}%` }}
        aria-hidden="true"
      />
    </div>
  )
  return (
    <div className="cardBody stack">
      <div className="actions">
        <span className="badge">
          {(value.status || 'completed').replaceAll('_', ' ')}
        </span>
        <span className="small muted">
          {value.counts.valid} valid · {value.counts.invalid_output} invalid
          output · {value.counts.request_failed} failed ·{' '}
          {duration(value.seconds)} · garment {String(value.settings.garment)} ·{' '}
          {value.mode === 'two_stage'
            ? 'two-stage (0.1s)'
            : isSegments
              ? value.mode
              : `step ${Number(value.settings.step_ms) / 1000}s · context ±${Number(value.settings.context_ms) / 1000}s`}
          {' · prompt '}
          {value.prompt_id ?? 'v1'} ({value.prompt_hash})
          {reasoningLabel(value.settings.reasoning)
            ? ` · reasoning ${reasoningLabel(value.settings.reasoning)}`
            : ''}
        </span>
      </div>
      {value.error && (
        <p className="error" role="alert">
          {value.error}
        </p>
      )}
      <div className={styles.vlmPlayer}>
        {canPlay ? (
          <video
            ref={video}
            className={styles.vlmVideo}
            src={'/api/assets/' + asset.id + '/media'}
            onClick={togglePlay}
            onError={() => setMediaError(true)}
            onTimeUpdate={() =>
              setCurrentMs((video.current?.currentTime || 0) * 1000)
            }
            onSeeking={() =>
              setCurrentMs((video.current?.currentTime || 0) * 1000)
            }
            onSeeked={() =>
              setCurrentMs((video.current?.currentTime || 0) * 1000)
            }
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            preload="metadata"
            playsInline
          />
        ) : (
          <div className="empty small">
            {asset.missing
              ? 'Source recording is missing.'
              : 'Preview unavailable here. Prepare a preview in Video & Annotation.'}
          </div>
        )}
        <div className={styles.vlmControls}>
          <div className={styles.transportGroup}>
            <button
              type="button"
              disabled={!canPlay || !times.data}
              onClick={() => stepFrame(-1)}
              title="Previous frame"
            >
              ‹ 1f
            </button>
            <button
              type="button"
              className={`primary ${styles.playBtn}`}
              disabled={!canPlay}
              onClick={togglePlay}
              title="Play / Pause"
            >
              {playing ? (
                <IconPlayerPause size={13} />
              ) : (
                <IconPlayerPlay size={13} />
              )}
              {playing ? 'Pause' : 'Play'}
            </button>
            <button
              type="button"
              disabled={!canPlay || !times.data}
              onClick={() => stepFrame(1)}
              title="Next frame"
            >
              1f ›
            </button>
          </div>
          <div className={styles.transportGroup}>
            <span className={`${styles.timeReadout} mono`}>
              <strong>{time(currentMs)}</strong>
              <span>/ {time(total)}</span>
            </span>
            <Select
              aria-label="Playback speed"
              defaultValue="1"
              disabled={!canPlay}
              onValueChange={(value) => {
                if (video.current) video.current.playbackRate = Number(value)
              }}
            >
              {[0.5, 0.75, 1, 1.25, 1.5, 2].map((s) => (
                <SelectOption key={s} value={s}>
                  {s}×
                </SelectOption>
              ))}
            </Select>
          </div>
        </div>
      </div>
      <div>
        <div className={styles.comparisonHeader}>
          <span className="small muted">Human annotation</span>
          <div className={styles.comparisonControls}>
            <label className="check">
              <input
                type="checkbox"
                checked={compare}
                onChange={(e) => setCompare(e.target.checked)}
              />
              Compare
            </label>
            {compare && (
              <Menu.Root>
                <Menu.Trigger
                  className={styles.comparisonTrigger}
                  aria-label="Comparison results"
                  data-dropdown-trigger=""
                >
                  {selectedComparisons.length
                    ? `${selectedComparisons.length} selected`
                    : 'Select results'}
                  <IconChevronDown
                    size={14}
                    data-dropdown-chevron=""
                    aria-hidden="true"
                  />
                </Menu.Trigger>
                <Menu.Portal>
                  <Menu.Content
                    className={`${pickerStyles.menu} ${styles.comparisonMenu}`}
                    data-dropdown-content=""
                    sideOffset={6}
                    align="end"
                  >
                    {!candidates.length && (
                      <Menu.Label className={pickerStyles.label}>
                        No other results
                      </Menu.Label>
                    )}
                    {candidates.map((item) => (
                      <Menu.CheckboxItem
                        className={pickerStyles.item}
                        key={item.id}
                        checked={comparisonIds.includes(item.id)}
                        onSelect={(e) => e.preventDefault()}
                        onCheckedChange={(checked) =>
                          setComparisonIds((ids) =>
                            checked
                              ? [...ids, item.id]
                              : ids.filter((id) => id !== item.id),
                          )
                        }
                      >
                        <span className={styles.comparisonIndicator}>
                          <Menu.ItemIndicator>
                            <IconCheck size={14} />
                          </Menu.ItemIndicator>
                        </span>
                        <span className={styles.comparisonName}>
                          {comparisonLabel(item)}
                        </span>
                        <span className={`badge ${styles.comparisonStatus}`}>
                          {(item.status || 'completed').replaceAll('_', ' ')}
                        </span>
                      </Menu.CheckboxItem>
                    ))}
                  </Menu.Content>
                </Menu.Portal>
              </Menu.Root>
            )}
          </div>
        </div>
        {track(
          draft.intervals.map((i) => ({
            start_ms: i.start_ms,
            end_ms: i.end_ms,
            label: i.phase ?? null,
          })),
          'Human annotation timeline',
        )}
        <span className="small muted">
          Model ({providerName(value.provider)} · {String(value.settings.model)}
          )
        </span>
        {track(value.phases, 'Model prediction timeline')}
        {compare &&
          selectedComparisons.map((item, index) => {
            const result = comparisons[index]
            return (
              <div key={item.id}>
                <span className="small muted">{comparisonLabel(item)}</span>
                {result.isPending ? (
                  <p className="small muted" role="status">
                    Loading comparison…
                  </p>
                ) : result.isError ? (
                  <p className="small error" role="alert">
                    {result.error.message}
                  </p>
                ) : result.data.phases.length ? (
                  track(
                    result.data.phases,
                    `Comparison ${comparisonLabel(item)}`,
                  )
                ) : (
                  <p className="small muted">
                    No phase predictions · {item.status?.replaceAll('_', ' ')}
                  </p>
                )}
              </div>
            )
          })}
      </div>
      <div ref={tableScroll} className={styles.vlmTableScroll}>
        <table>
          <thead>
            <tr>
              <th>{isSegments ? 'Segment' : 'Target'}</th>
              <th>Human</th>
              <th>Model</th>
              <th>Reason / error</th>
            </tr>
          </thead>
          <tbody>
            {windows.map((w, i) => (
              <tr
                key={w.start_ms}
                ref={(el) => {
                  rowRefs.current[i] = el
                }}
                className={
                  i === activeIndex
                    ? `${styles.vlmRow} ${styles.vlmActiveRow}`
                    : styles.vlmRow
                }
                onClick={(e) => {
                  if ((e.target as HTMLElement).closest('details')) return
                  seek(isSegments ? w.start_ms : w.actual_target_ms)
                }}
              >
                <td className="mono">
                  {isSegments
                    ? `${time(w.start_ms, 1)}–${time(w.end_ms, 1)}`
                    : time(w.actual_target_ms, 2)}
                </td>
                <td>
                  {isSegments
                    ? humanSpan(w.start_ms, w.end_ms)
                    : (human(w.target_ms) ?? '—')}
                </td>
                <td>{w.label}</td>
                <td className="small">
                  {w.reason || w.error}
                  {!!w.attempts?.length && (
                    <details className={styles.responseDetails}>
                      <summary>Response details</summary>
                      {w.attempts.map((attempt, index) => (
                        <div key={index}>
                          <b>
                            Attempt {index + 1} ·{' '}
                            {attempt.status.replaceAll('_', ' ')}
                          </b>
                          {attempt.raw !== null &&
                            attempt.raw !== undefined && (
                              <pre>{attempt.raw}</pre>
                            )}
                          {attempt.error && (
                            <p className="error">{attempt.error}</p>
                          )}
                        </div>
                      ))}
                    </details>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function comparisonLabel(run: VlmRunSummary) {
  const setup =
    run.mode === 'two_stage'
      ? 'two-stage'
      : run.mode === 'slide'
        ? `step ${Number(run.settings.step_ms) / 1000}s · ±${Number(run.settings.context_ms) / 1000}s`
        : run.mode
  return `${providerName(run.provider)} · ${String(run.settings.model)} · ${setup} · ${String(run.settings.prompt_id ?? 'v1')} · ${new Date(run.created_at).toLocaleString()}`
}
