import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  IconArrowLeft,
  IconArrowRight,
  IconArrowUp,
  IconArrowDown,
  IconArrowsSort,
  IconDatabase,
  IconDeviceFloppy,
  IconUpload,
  IconX,
} from '@tabler/icons-react'
import { api, time, type Library } from './api'
import { useQueryClient } from '@tanstack/react-query'
import { Modal } from './components'
import { Select, SelectOption } from './Select'
import { CompareReviewNotes } from './CompareReviewNotes'
import { CompareReviewExport } from './CompareReviewExport'
import { reviewNotesKey, type ReviewNote } from './compareReviewsModel'
import {
  compareRecordSets,
  type CompareInterval,
  type CompareRecord,
  type VideoComparison,
} from './compareModel'
import styles from './Compare.module.css'
import {
  CompareHistory,
  type SavedComparison,
  type SavedSlot,
} from './CompareHistory'

type AgreementSort = 'default' | 'ascending' | 'descending'

function sortByAgreement(records: VideoComparison[], order: AgreementSort) {
  if (order === 'default') return records
  return [...records].sort((a, b) => {
    if (a.agreement === null) return b.agreement === null ? 0 : 1
    if (b.agreement === null) return -1
    return (a.agreement - b.agreement) * (order === 'ascending' ? 1 : -1)
  })
}

interface SlotState {
  name: string
  sourceLabel: string
  records: CompareRecord[]
  selectedRecordKey: string
  busy: boolean
  error: string
}

const emptySlot = (name: string): SlotState => ({
  name,
  sourceLabel: '',
  records: [],
  selectedRecordKey: '',
  busy: false,
  error: '',
})

function recordKey(record: CompareRecord): string {
  return `${record.source_hash}:${record.video_id}:${record.run_id || ''}`
}

function recordLabel(record: CompareRecord): string {
  const parts = record.video_id.split(/[/\\]/)
  const base = parts[parts.length - 1] || record.video_id
  if (record.source_kind === 'vlm') {
    const meta = [record.model, record.prompt_id, record.run_id?.slice(0, 8)]
      .filter(Boolean)
      .join(' · ')
    return meta ? `${base} (${meta})` : base
  }
  return base
}

function activeRecords(slot: SlotState): CompareRecord[] {
  if (!slot.selectedRecordKey) return slot.records
  return slot.records.filter((r) => recordKey(r) === slot.selectedRecordKey)
}

function fmtPct(value: number | null): string {
  return value === null ? '—' : `${(value * 100).toFixed(1)}%`
}

function fmtKappa(value: number | null): string {
  return value === null ? '—' : value.toFixed(3)
}

function fmtSec(ms: number): string {
  return `${(ms / 1000).toFixed(1)}s`
}

function stripExt(filename: string): string {
  return filename.replace(/\.(json|csv|zip)$/i, '')
}

function phaseAt(intervals: CompareInterval[], ms: number): string | null {
  for (const item of intervals) {
    if (ms >= item.start_ms && ms < item.end_ms) return item.phase
  }
  return null
}

const savedSlot = ({
  name,
  sourceLabel,
  records,
  selectedRecordKey,
}: SlotState): SavedSlot => ({
  name,
  sourceLabel,
  records,
  selectedRecordKey,
})

export function ComparePage({ library }: { library: Library }) {
  const [slotA, setSlotA] = useState<SlotState>(() => emptySlot('Annotator A'))
  const [slotB, setSlotB] = useState<SlotState>(() => emptySlot('Annotator B'))
  const [dragging, setDragging] = useState<'A' | 'B' | null>(null)
  const [selectedKey, setSelectedKey] = useState<string>('')
  const [currentMs, setCurrentMs] = useState(0)
  const [reviewNotes, setReviewNotes] = useState<ReviewNote[]>([])
  const [activeComparison, setActiveComparison] = useState({ id: '', name: '' })
  const [savedReviewNotes, setSavedReviewNotes] = useState<{
    id: string
    notes: ReviewNote[]
  }>({ id: '', notes: [] })
  const [inlineSaving, setInlineSaving] = useState(false)
  const [inlineMessage, setInlineMessage] = useState('')
  const [externallySaved, setExternallySaved] =
    useState<SavedComparison | null>(null)
  const client = useQueryClient()
  const pendingSeek = useRef<number | null>(null)
  const [restoring, setRestoring] = useState(true)
  const [page, setPage] = useState(1)
  const [agreementSort, setAgreementSort] = useState<AgreementSort>('default')
  const [pageSize, setPageSize] = useState<5 | 10 | 15 | 20>(10)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const inputARef = useRef<HTMLInputElement | null>(null)
  const inputBRef = useRef<HTMLInputElement | null>(null)

  const knownPhases = useMemo(
    () => Object.keys(library.phases),
    [library.phases],
  )

  const loadFile = async (which: 'A' | 'B', file: File | undefined) => {
    if (!file) return
    const setSlot = which === 'A' ? setSlotA : setSlotB
    setPage(1)
    setSelectedKey('')
    setSlot((prev) => ({ ...prev, busy: true, error: '' }))
    try {
      const form = new FormData()
      form.append('file', file)
      const records = await api<CompareRecord[]>(
        '/annotations/parse',
        'POST',
        form,
      )
      setSlot({
        name: stripExt(file.name),
        sourceLabel: file.name,
        records,
        selectedRecordKey: '',
        busy: false,
        error: '',
      })
    } catch (error) {
      setSlot((prev) => ({
        ...prev,
        busy: false,
        error: (error as Error).message,
      }))
    }
  }

  const loadLocal = async (which: 'A' | 'B') => {
    const setSlot = which === 'A' ? setSlotA : setSlotB
    setPage(1)
    setSelectedKey('')
    setSlot((prev) => ({ ...prev, busy: true, error: '' }))
    try {
      const records = await api<CompareRecord[]>('/annotations/records')
      if (!records.length) {
        throw new Error('No saved local annotations found.')
      }
      setSlot({
        name: 'Local annotations',
        sourceLabel: 'Local workspace drafts',
        records,
        selectedRecordKey: '',
        busy: false,
        error: '',
      })
    } catch (error) {
      setSlot((prev) => ({
        ...prev,
        busy: false,
        error: (error as Error).message,
      }))
    }
  }

  const recordsA = useMemo(() => activeRecords(slotA), [slotA])
  const recordsB = useMemo(() => activeRecords(slotB), [slotB])

  const summary = useMemo(() => {
    if (!recordsA.length || !recordsB.length) return null
    return compareRecordSets(recordsA, recordsB, library.assets, knownPhases)
  }, [recordsA, recordsB, library.assets, knownPhases])

  const sortedRecordings = useMemo(
    () => sortByAgreement(summary?.matched || [], agreementSort),
    [summary, agreementSort],
  )

  const selected: VideoComparison | null = useMemo(() => {
    if (!summary || !summary.matched.length) return null
    return (
      sortedRecordings.find((item) => item.key === selectedKey) ||
      sortedRecordings[0]
    )
  }, [summary, selectedKey, sortedRecordings])

  // Native timeupdate can skip short diffs; track each rendered playback frame.
  const selectedAssetId = selected?.assetId
  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    let frame = 0
    const sync = () => setCurrentMs(video.currentTime * 1000)
    const tick = () => {
      sync()
      if (!video.paused && !video.ended) frame = requestAnimationFrame(tick)
    }
    const start = () => {
      cancelAnimationFrame(frame)
      tick()
    }
    const stop = () => {
      cancelAnimationFrame(frame)
      sync()
    }
    video.addEventListener('play', start)
    video.addEventListener('pause', stop)
    video.addEventListener('ended', stop)
    if (!video.paused) start()
    return () => {
      cancelAnimationFrame(frame)
      video.removeEventListener('play', start)
      video.removeEventListener('pause', stop)
      video.removeEventListener('ended', stop)
    }
  }, [selectedAssetId, restoring])

  const reviewPairs = useMemo(
    () =>
      compareRecordSets(
        slotA.records,
        slotB.records,
        library.assets,
        knownPhases,
      ).matched,
    [slotA.records, slotB.records, library.assets, knownPhases],
  )

  const pageCount = Math.max(
    1,
    Math.ceil((summary?.matched.length || 0) / pageSize),
  )
  const currentPage = Math.min(page, pageCount)
  const visibleRecordings = sortedRecordings.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize,
  )
  const savedA = useMemo(() => savedSlot(slotA), [slotA])
  const savedB = useMemo(() => savedSlot(slotB), [slotB])

  const selectedIndex =
    selected && summary
      ? sortedRecordings.findIndex((item) => item.key === selected.key)
      : -1
  const selectRecording = (item: VideoComparison) => {
    pendingSeek.current = null
    videoRef.current?.pause()
    if (videoRef.current) videoRef.current.currentTime = 0
    setSelectedKey(item.key)
    setCurrentMs(0)
  }
  const moveRecording = (offset: number) => {
    const index = selectedIndex + offset
    const item = sortedRecordings[index]
    if (!item) return
    selectRecording(item)
    setPage(Math.floor(index / pageSize) + 1)
  }

  const bothLoaded = slotA.records.length > 0 && slotB.records.length > 0

  const phaseColor = (phase: string | null) =>
    (phase && library.phases[phase]?.color) || '#f4f4f5'

  const seekFromPointer = (
    e: React.PointerEvent<HTMLDivElement>,
    durationMs: number,
  ) => {
    if (!videoRef.current || durationMs <= 0) return
    const rect = e.currentTarget.getBoundingClientRect()
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    const targetMs = ratio * durationMs
    videoRef.current.currentTime = targetMs / 1000
    setCurrentMs(targetMs)
  }

  const renderSlot = (which: 'A' | 'B', slot: SlotState) => {
    const setSlot = which === 'A' ? setSlotA : setSlotB
    const inputRef = which === 'A' ? inputARef : inputBRef
    const loaded = slot.records.length > 0
    const activeCount = activeRecords(slot).length

    return (
      <section
        className={`card ${styles.slotCard} ${bothLoaded ? styles.slotCompact : ''} ${dragging === which ? styles.slotDragging : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(which)
        }}
        onDragLeave={() => setDragging(null)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(null)
          if (!slot.busy) void loadFile(which, e.dataTransfer.files[0])
        }}
      >
        <input
          ref={inputRef}
          type="file"
          className={styles.hiddenInput}
          accept=".json,.csv,.zip,application/json,text/csv,application/zip"
          disabled={slot.busy}
          onChange={(e) => {
            void loadFile(which, e.target.files?.[0])
            e.target.value = ''
          }}
        />

        <div className={styles.slotHead}>
          <div className={styles.slotIdentity}>
            <span
              className={`${styles.slotTag} ${which === 'A' ? styles.slotTagA : styles.slotTagB}`}
            >
              {which}
            </span>
            <input
              type="text"
              className={styles.nameInput}
              value={slot.name}
              aria-label={`Annotator ${which} name`}
              title="Click to rename"
              onChange={(e) =>
                setSlot((prev) => ({ ...prev, name: e.target.value }))
              }
            />
          </div>
          {loaded && (
            <span className={styles.countPill}>
              {activeCount} recording{activeCount === 1 ? '' : 's'}
            </span>
          )}
        </div>

        {!loaded ? (
          <>
            <div
              role="button"
              tabIndex={0}
              className={styles.dropzone}
              onClick={() => !slot.busy && inputRef.current?.click()}
              onKeyDown={(e) => {
                if ((e.key === 'Enter' || e.key === ' ') && !slot.busy) {
                  e.preventDefault()
                  inputRef.current?.click()
                }
              }}
            >
              <IconUpload size={18} aria-hidden="true" />
              <span className={styles.dropzoneTitle}>
                <strong>Click to upload</strong> or drop file here
              </span>
              <span className={styles.dropzoneSub}>
                Human or VLM exports (JSON, CSV, or ZIP)
              </span>
            </div>
            <div className={styles.altAction}>
              <span className={styles.altDivider}>
                {slot.busy
                  ? 'Reading annotations…'
                  : 'Or load from this workspace'}
              </span>
              <button
                type="button"
                className={styles.ghostBtn}
                disabled={slot.busy}
                onClick={() => void loadLocal(which)}
              >
                <IconDatabase size={14} /> Use local
              </button>
            </div>
          </>
        ) : (
          <>
            <div className={styles.compactBar}>
              <span className={styles.sourceMeta} title={slot.sourceLabel}>
                {slot.busy ? 'Reading annotations…' : slot.sourceLabel}
              </span>
              <div className={styles.compactActions}>
                <button
                  type="button"
                  className={styles.ghostBtn}
                  disabled={slot.busy}
                  onClick={() => inputRef.current?.click()}
                >
                  <IconUpload size={13} /> Replace
                </button>
                <button
                  type="button"
                  className={styles.ghostBtn}
                  disabled={slot.busy}
                  onClick={() => void loadLocal(which)}
                >
                  <IconDatabase size={13} /> Local
                </button>
                <button
                  type="button"
                  className={styles.ghostBtn}
                  onClick={() => setSlot(emptySlot(`Annotator ${which}`))}
                  aria-label={`Clear Annotator ${which}`}
                >
                  <IconX size={13} />
                </button>
              </div>
            </div>

            {slot.records.length > 1 && (
              <div className={styles.recordPicker}>
                <span className={styles.recordPickerLabel}>Recording</span>
                <Select
                  className={styles.recordSelect}
                  value={slot.selectedRecordKey}
                  aria-label={`Select recording for Annotator ${which}`}
                  onValueChange={(value) => {
                    setPage(1)
                    setSelectedKey('')
                    setSlot((prev) => ({ ...prev, selectedRecordKey: value }))
                  }}
                >
                  <SelectOption value="">
                    All recordings ({slot.records.length})
                  </SelectOption>
                  {slot.records.map((record) => {
                    const key = recordKey(record)
                    return (
                      <SelectOption key={key} value={key}>
                        {recordLabel(record)}
                      </SelectOption>
                    )
                  })}
                </Select>
              </div>
            )}
          </>
        )}

        {slot.error && (
          <span role="alert" className="error">
            {slot.error}
          </span>
        )}
      </section>
    )
  }

  const restoreComparison = useCallback((saved: SavedComparison) => {
    videoRef.current?.pause()
    pendingSeek.current = null
    setAgreementSort('default')
    setReviewNotes(saved.review_notes || [])
    setSavedReviewNotes({ id: saved.id, notes: saved.review_notes || [] })
    setSlotA({ ...saved.slot_a, busy: false, error: '' })
    setSlotB({ ...saved.slot_b, busy: false, error: '' })
    setSelectedKey(saved.selected_key)
    setPage(saved.page)
    setPageSize(saved.page_size)
    setCurrentMs(0)
  }, [])
  const newComparison = () => {
    videoRef.current?.pause()
    setDragging(null)
    pendingSeek.current = null
    setAgreementSort('default')
    setReviewNotes([])
    setSavedReviewNotes({ id: '', notes: [] })
    setSlotA(emptySlot('Annotator A'))
    setSlotB(emptySlot('Annotator B'))
    setSelectedKey('')
    setCurrentMs(0)
    setPage(1)
    setPageSize(10)
  }

  const seekReview = (ms: number) => {
    videoRef.current?.pause()
    if (videoRef.current) videoRef.current.currentTime = ms / 1000
    setCurrentMs(ms)
  }
  const openReview = (target: VideoComparison, ms: number) => {
    videoRef.current?.pause()
    setSlotA((prev) => ({ ...prev, selectedRecordKey: '' }))
    setSlotB((prev) => ({ ...prev, selectedRecordKey: '' }))
    const index = sortByAgreement(reviewPairs, agreementSort).findIndex(
      (pair) => pair.key === target.key,
    )
    setPage(Math.floor(Math.max(0, index) / pageSize) + 1)
    if (selected?.assetId === target.assetId && videoRef.current) {
      videoRef.current.currentTime = ms / 1000
      pendingSeek.current = null
    } else pendingSeek.current = ms
    setSelectedKey(target.key)
    setCurrentMs(ms)
  }
  const noteForPair = (note: ReviewNote, pair: VideoComparison) =>
    note.source_hash === pair.source_hash &&
    note.side_a.video_id === pair.a.video_id &&
    note.side_b.video_id === pair.b.video_id &&
    (note.side_a.run_id ?? null) === (pair.a.run_id ?? null) &&
    (note.side_b.run_id ?? null) === (pair.b.run_id ?? null)

  const videoNotesDirty = (pair: VideoComparison | null) =>
    !!pair &&
    reviewNotesKey(reviewNotes.filter((note) => noteForPair(note, pair))) !==
      reviewNotesKey(
        (savedReviewNotes.id === activeComparison.id
          ? savedReviewNotes.notes
          : []
        ).filter((note) => noteForPair(note, pair)),
      )

  const saveVideoNotes = async (pair: VideoComparison) => {
    if (inlineSaving || !videoNotesDirty(pair)) return
    const needsRecord =
      'Save the overall comparison record first. It must include the current video.'
    if (!activeComparison.id) {
      setInlineMessage(needsRecord)
      return
    }
    setInlineSaving(true)
    try {
      let saved: SavedComparison
      try {
        saved = await api<SavedComparison>(
          '/comparisons/' + activeComparison.id,
        )
      } catch {
        setInlineMessage(needsRecord)
        return
      }
      const includes = (records: CompareRecord[], target: CompareRecord) =>
        records.some(
          (record) =>
            record.source_hash === target.source_hash &&
            record.video_id === target.video_id &&
            (record.run_id ?? null) === (target.run_id ?? null),
        )
      if (
        !includes(saved.slot_a.records, pair.a) ||
        !includes(saved.slot_b.records, pair.b)
      ) {
        setInlineMessage(needsRecord)
        return
      }
      const payload = {
        name: saved.name,
        slot_a: saved.slot_a,
        slot_b: saved.slot_b,
        selected_key: saved.selected_key,
        page: saved.page,
        page_size: saved.page_size,
        review_notes: [
          ...(saved.review_notes || []).filter(
            (note) => !noteForPair(note, pair),
          ),
          ...reviewNotes.filter((note) => noteForPair(note, pair)),
        ],
      }
      await api('/comparisons/' + saved.id, 'PUT', payload)
      setSavedReviewNotes({ id: saved.id, notes: payload.review_notes })
      setExternallySaved({
        ...payload,
        id: saved.id,
        created_at: saved.created_at,
      })
      await client.invalidateQueries({ queryKey: ['comparisons'] })
    } catch (error) {
      setInlineMessage((error as Error).message)
    } finally {
      setInlineSaving(false)
    }
  }

  const reviewExport = (pair?: VideoComparison | null) => {
    const notes =
      pair === undefined
        ? reviewNotes
        : reviewNotes.filter(
            (note) =>
              pair &&
              note.source_hash === pair.source_hash &&
              note.side_a.video_id === pair.a.video_id &&
              note.side_b.video_id === pair.b.video_id &&
              (note.side_a.run_id ?? null) === (pair.a.run_id ?? null) &&
              (note.side_b.run_id ?? null) === (pair.b.run_id ?? null),
          )
    const videoName = pair?.a.video_id
      .split(/[/\\]/)
      .pop()
      ?.replace(/\.[^.]+$/, '')
    return (
      <CompareReviewExport
        snapshot={{
          name:
            activeComparison.name ||
            `${slotA.name} vs ${slotB.name}`.slice(0, 120),
          slot_a: savedA,
          slot_b: savedB,
          selected_key: selectedKey,
          page: currentPage,
          page_size: pageSize,
          review_notes: notes,
        }}
        comparisonId={activeComparison.id}
        disabled={!notes.length}
        scope={pair === undefined ? 'all' : 'recording'}
        filenameBase={
          videoName
            ? `${Array.from(videoName, (char) => (char.charCodeAt(0) < 32 || /[<>:"/\\|?*]/.test(char) ? '_' : char)).join('')}-compare_notes`
            : undefined
        }
      />
    )
  }
  const renderReviewNotes = (pair: VideoComparison | null) => (
    <CompareReviewNotes
      pair={pair}
      currentMs={currentMs}
      phases={library.phases}
      exportControl={
        <>
          {reviewExport(pair)}
          <button
            className="primary"
            disabled={!videoNotesDirty(pair) || inlineSaving || restoring}
            onClick={() => {
              if (pair) void saveVideoNotes(pair)
            }}
          >
            <IconDeviceFloppy size={15} />
            {inlineSaving ? 'Saving…' : 'Save'}
          </button>
        </>
      }
      pairs={reviewPairs}
      notes={reviewNotes}
      onChange={setReviewNotes}
      onSeek={seekReview}
      onOpen={openReview}
      nameA={slotA.name}
      nameB={slotB.name}
      sourceA={slotA.sourceLabel}
      sourceB={slotB.sourceLabel}
    />
  )

  const livePhaseA = selected ? phaseAt(selected.a.intervals, currentMs) : null
  const livePhaseB = selected ? phaseAt(selected.b.intervals, currentMs) : null

  return (
    <>
      {inlineMessage && (
        <Modal title="Save notes" onClose={() => setInlineMessage('')}>
          <p>{inlineMessage}</p>
          <div className="actions modalActions">
            <button onClick={() => setInlineMessage('')}>Close</button>
          </div>
        </Modal>
      )}
      <div className={styles.header}>
        <h1>Compare</h1>
        <div className={styles.historyActions}>
          <CompareHistory
            loading={slotA.busy || slotB.busy}
            snapshot={{
              slot_a: savedA,
              slot_b: savedB,
              selected_key: selectedKey,
              page: currentPage,
              page_size: pageSize,
              review_notes: reviewNotes,
            }}
            onRestore={restoreComparison}
            onNew={newComparison}
            onLoadingChange={setRestoring}
            onActiveChange={setActiveComparison}
            externallySaved={externallySaved}
            onSavedNotes={setSavedReviewNotes}
            exportControl={reviewExport()}
          />
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          Instant comparison for human annotations and VLM run exports, matched
          by video content hash. Local annotations are never modified.
        </p>
      </div>
      {restoring ? (
        <div className="card empty" role="status">
          Loading comparison…
        </div>
      ) : (
        <div className={styles.slots}>
          {renderSlot('A', slotA)}
          <div className={styles.vsDivider} aria-hidden="true">
            <span className={styles.vsBadge}>vs</span>
          </div>
          {renderSlot('B', slotB)}
        </div>
      )}

      {!restoring && !summary && (
        <div className={`card ${styles.emptyGuide}`}>
          <p className={styles.emptyGuideTitle}>
            Load two annotation sets to compare
          </p>
          <p className={styles.emptyGuideSub}>
            Upload an exported human annotation or VLM run file (JSON, CSV, or
            ZIP) into each side — or click <strong>Use local</strong> on one
            side to compare your workspace annotations against another export.
            Videos are matched automatically by content hash.
          </p>
        </div>
      )}

      {!restoring && summary && (
        <>
          <div className={styles.metrics}>
            <div className={`card ${styles.metricCard}`}>
              <div className={styles.metricLabel}>Matched recordings</div>
              <div className={styles.metricValue}>{summary.matched.length}</div>
              <div className={styles.metricSub}>
                Only in A: {summary.onlyA.length} · Only in B:{' '}
                {summary.onlyB.length}
              </div>
            </div>
            <div className={`card ${styles.metricCard}`}>
              <div className={styles.metricLabel}>Time agreement</div>
              <div className={styles.metricValue}>
                {fmtPct(summary.agreement)}
              </div>
              <div className={styles.metricSub}>
                {fmtSec(summary.agreed_ms)} / {fmtSec(summary.compared_ms)}{' '}
                labeled
              </div>
            </div>
            <div className={`card ${styles.metricCard}`}>
              <div className={styles.metricLabel}>Cohen&apos;s κ</div>
              <div className={styles.metricValue}>
                {fmtKappa(summary.kappa)}
              </div>
              <div className={styles.metricSub}>
                Time-weighted across labeled overlap
              </div>
            </div>
            <div className={`card ${styles.metricCard}`}>
              <div className={styles.metricLabel}>Disagreement spans</div>
              <div className={styles.metricValue}>
                {summary.matched.reduce(
                  (total, item) => total + item.disagreements.length,
                  0,
                )}
              </div>
              <div className={styles.metricSub}>
                Across {summary.matched.length} matched recording
                {summary.matched.length === 1 ? '' : 's'}
              </div>
            </div>
          </div>

          {!summary.matched.length ? (
            <div className="card empty">
              No matching recordings found between {slotA.name} and {slotB.name}
              . Recordings are paired by video content hash (source_hash).
              <UnmatchedRecords name={slotA.name} records={summary.onlyA} />
              <UnmatchedRecords name={slotB.name} records={summary.onlyB} />
            </div>
          ) : (
            <>
              <section className={`card ${styles.section}`}>
                <div className={styles.sectionHead}>
                  <h2>Recordings ({summary.matched.length})</h2>
                  <span className="small muted">
                    Select a recording to inspect timelines and video
                  </span>
                </div>
                <div className={styles.matrixWrap}>
                  <table>
                    <thead>
                      <tr>
                        <th>Recording</th>
                        <th>Duration</th>
                        <th
                          aria-sort={
                            agreementSort === 'default' ? 'none' : agreementSort
                          }
                        >
                          <button
                            className={styles.sortButton}
                            aria-label={`Sort by agreement (${agreementSort})`}
                            title={
                              agreementSort === 'default'
                                ? 'Sort ascending'
                                : agreementSort === 'ascending'
                                  ? 'Sort descending'
                                  : 'Restore default order'
                            }
                            onClick={() => {
                              if (selected) setSelectedKey(selected.key)
                              setAgreementSort((order) =>
                                order === 'default'
                                  ? 'ascending'
                                  : order === 'ascending'
                                    ? 'descending'
                                    : 'default',
                              )
                              setPage(1)
                            }}
                          >
                            Agreement
                            {agreementSort === 'ascending' ? (
                              <IconArrowUp size={14} />
                            ) : agreementSort === 'descending' ? (
                              <IconArrowDown size={14} />
                            ) : (
                              <IconArrowsSort size={14} />
                            )}
                          </button>
                        </th>
                        <th>Cohen&apos;s κ</th>
                        <th>Disagreements</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleRecordings.map((item) => (
                        <tr
                          key={item.key}
                          className={`${styles.videoRow} ${selected?.key === item.key ? styles.videoRowActive : ''}`}
                          onClick={() => selectRecording(item)}
                        >
                          <td>{item.label}</td>
                          <td>{fmtSec(item.duration_ms)}</td>
                          <td>{fmtPct(item.agreement)}</td>
                          <td>{fmtKappa(item.kappa)}</td>
                          <td>{item.disagreements.length}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className={styles.pagination}>
                  <label className="check">
                    Per page
                    <Select
                      aria-label="Recordings per page"
                      value={pageSize}
                      onValueChange={(value) => {
                        setPageSize(Number(value) as 5 | 10 | 15 | 20)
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
                  <span className="small muted">
                    {(currentPage - 1) * pageSize + 1}–
                    {Math.min(currentPage * pageSize, summary.matched.length)}{' '}
                    of {summary.matched.length} · Page {currentPage} of{' '}
                    {pageCount}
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
                {(summary.onlyA.length > 0 || summary.onlyB.length > 0) && (
                  <div className={styles.sectionBody}>
                    {summary.onlyA.length > 0 && (
                      <UnmatchedRecords
                        name={slotA.name}
                        records={summary.onlyA}
                      />
                    )}
                    {summary.onlyB.length > 0 && (
                      <UnmatchedRecords
                        name={slotB.name}
                        records={summary.onlyB}
                      />
                    )}
                  </div>
                )}
              </section>

              {selected && (
                <section className={`card ${styles.section}`}>
                  <div
                    className={`${styles.sectionHead} ${styles.recordingHeader}`}
                  >
                    <div className={styles.recordingHeading}>
                      <h2>{selected.label}</h2>
                      <span className="small muted">
                        Agreement {fmtPct(selected.agreement)} · κ{' '}
                        {fmtKappa(selected.kappa)}
                      </span>
                    </div>
                    <div className="actions">
                      <span className="small muted">
                        {selectedIndex + 1} / {summary.matched.length}
                      </span>
                      <button
                        disabled={selectedIndex <= 0}
                        onClick={() => moveRecording(-1)}
                      >
                        <IconArrowLeft size={15} /> Previous recording
                      </button>
                      <button
                        disabled={selectedIndex >= summary.matched.length - 1}
                        onClick={() => moveRecording(1)}
                      >
                        Next recording <IconArrowRight size={15} />
                      </button>
                    </div>
                  </div>
                  <div className={styles.sectionBody}>
                    {selected.assetId ? (
                      <video
                        key={selected.assetId}
                        ref={videoRef}
                        className={styles.videoPlayer}
                        src={`/api/assets/${selected.assetId}/media`}
                        controls
                        preload="metadata"
                        playsInline
                        onLoadedMetadata={(event) => {
                          if (pendingSeek.current !== null) {
                            event.currentTarget.currentTime =
                              pendingSeek.current / 1000
                            setCurrentMs(pendingSeek.current)
                            pendingSeek.current = null
                          }
                        }}
                        onTimeUpdate={() =>
                          setCurrentMs(
                            (videoRef.current?.currentTime || 0) * 1000,
                          )
                        }
                        onSeeking={() =>
                          setCurrentMs(
                            (videoRef.current?.currentTime || 0) * 1000,
                          )
                        }
                        onSeeked={() =>
                          setCurrentMs(
                            (videoRef.current?.currentTime || 0) * 1000,
                          )
                        }
                      />
                    ) : (
                      <p className="small muted" style={{ marginTop: 0 }}>
                        Matching video file is not in this local workspace —
                        showing timelines only.
                      </p>
                    )}

                    <div className={styles.liveReadout}>
                      <span className={styles.liveTime}>
                        {time(currentMs)} / {time(selected.duration_ms)}
                      </span>
                      <div className={styles.liveCompare}>
                        <span className={styles.livePair}>
                          <span>{slotA.name}:</span>
                          <span
                            className={styles.phasePill}
                            style={{ background: phaseColor(livePhaseA) }}
                          >
                            {livePhaseA ?? 'Unlabeled'}
                          </span>
                        </span>
                        <span className={styles.livePair}>
                          <span>{slotB.name}:</span>
                          <span
                            className={styles.phasePill}
                            style={{ background: phaseColor(livePhaseB) }}
                          >
                            {livePhaseB ?? 'Unlabeled'}
                          </span>
                        </span>
                        <span
                          className={
                            livePhaseA === livePhaseB
                              ? styles.statusMatch
                              : styles.statusDiff
                          }
                        >
                          {livePhaseA === livePhaseB ? 'Match' : 'Diff'}
                        </span>
                      </div>
                    </div>

                    <div className={styles.tracksWrap}>
                      {[
                        { label: slotA.name, intervals: selected.a.intervals },
                        { label: slotB.name, intervals: selected.b.intervals },
                      ].map((row, idx) => (
                        <div key={idx} className={styles.trackRow}>
                          <span className={styles.trackLabel} title={row.label}>
                            {row.label}
                          </span>
                          <div
                            className={`${styles.trackBar} ${selected.assetId ? styles.trackBarSeekable : ''}`}
                            onPointerDown={(e) => {
                              if (!selected.assetId) return
                              e.currentTarget.setPointerCapture(e.pointerId)
                              seekFromPointer(e, selected.duration_ms)
                            }}
                            onPointerMove={(e) => {
                              if (
                                !selected.assetId ||
                                !e.currentTarget.hasPointerCapture(e.pointerId)
                              )
                                return
                              seekFromPointer(e, selected.duration_ms)
                            }}
                          >
                            {row.intervals.map((seg, segIdx) => {
                              const left =
                                (seg.start_ms / selected.duration_ms) * 100
                              const width =
                                ((seg.end_ms - seg.start_ms) /
                                  selected.duration_ms) *
                                100
                              return (
                                <div
                                  key={segIdx}
                                  className={styles.segment}
                                  style={{
                                    left: `${left}%`,
                                    width: `${width}%`,
                                    background: phaseColor(seg.phase),
                                  }}
                                  title={`${seg.phase ?? 'Unlabeled'} (${time(seg.start_ms)} – ${time(seg.end_ms)})`}
                                >
                                  {width > 4 ? (seg.phase ?? '') : ''}
                                </div>
                              )
                            })}
                            {selected.assetId && selected.duration_ms > 0 && (
                              <div
                                className={styles.playhead}
                                style={{
                                  left: `${Math.min(100, (currentMs / selected.duration_ms) * 100)}%`,
                                }}
                              />
                            )}
                          </div>
                        </div>
                      ))}

                      <div className={styles.trackRow}>
                        <span className={styles.trackLabel}>Disagreements</span>
                        <div
                          className={`${styles.trackBar} ${styles.diffBar} ${selected.assetId ? styles.trackBarSeekable : ''}`}
                          onPointerDown={(e) => {
                            if (!selected.assetId) return
                            e.currentTarget.setPointerCapture(e.pointerId)
                            seekFromPointer(e, selected.duration_ms)
                          }}
                          onPointerMove={(e) => {
                            if (
                              !selected.assetId ||
                              !e.currentTarget.hasPointerCapture(e.pointerId)
                            )
                              return
                            seekFromPointer(e, selected.duration_ms)
                          }}
                        >
                          {selected.disagreements.map((span, idx) => (
                            <div
                              key={idx}
                              className={styles.diffSegment}
                              style={{
                                left: `${(span.start_ms / selected.duration_ms) * 100}%`,
                                width: `${Math.max(0.4, (span.duration_ms / selected.duration_ms) * 100)}%`,
                              }}
                              title={`${span.phaseA ?? 'Unlabeled'} vs ${span.phaseB ?? 'Unlabeled'} (${time(span.start_ms)} – ${time(span.end_ms)})`}
                            />
                          ))}
                          {selected.assetId && selected.duration_ms > 0 && (
                            <div
                              className={styles.playhead}
                              style={{
                                left: `${Math.min(100, (currentMs / selected.duration_ms) * 100)}%`,
                              }}
                            />
                          )}
                        </div>
                      </div>
                    </div>

                    <div className={styles.timeAxis}>
                      <span />
                      <div className={styles.timeTicks}>
                        <span>{time(0)}</span>
                        <span>{time(selected.duration_ms / 2)}</span>
                        <span>{time(selected.duration_ms)}</span>
                      </div>
                    </div>

                    <div className={styles.legend}>
                      {knownPhases.map((key) => (
                        <span key={key} className={styles.legendItem}>
                          <span
                            className={styles.legendSwatch}
                            style={{ background: phaseColor(key) }}
                          />
                          <span>
                            <strong>{key}</strong> {library.phases[key]?.name}
                          </span>
                        </span>
                      ))}
                    </div>

                    {renderReviewNotes(selected)}
                  </div>
                </section>
              )}

              {summary.phaseKeys.length > 0 && (
                <section className={`card ${styles.section}`}>
                  <div className={styles.sectionHead}>
                    <h2>Confusion Matrix (seconds)</h2>
                    <span className="small muted">
                      Rows: {slotA.name} · Columns: {slotB.name}
                    </span>
                  </div>
                  <div className={`${styles.sectionBody} ${styles.matrixWrap}`}>
                    <table className={styles.matrix}>
                      <thead>
                        <tr>
                          <th>
                            {slotA.name} \ {slotB.name}
                          </th>
                          {summary.phaseKeys.map((col) => (
                            <th key={col}>{col}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {summary.phaseKeys.map((row) => (
                          <tr key={row}>
                            <td>{row}</td>
                            {summary.phaseKeys.map((col) => {
                              const ms = summary.confusion[row]?.[col] || 0
                              const cls =
                                ms === 0
                                  ? styles.zeroCell
                                  : row === col
                                    ? styles.diag
                                    : styles.offDiag
                              return (
                                <td key={col} className={cls}>
                                  {ms === 0 ? '—' : (ms / 1000).toFixed(1)}
                                </td>
                              )
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
            </>
          )}
        </>
      )}
      {!restoring && !selected && reviewNotes.length > 0 && (
        <section className="card">
          <div className="cardBody">{renderReviewNotes(null)}</div>
        </section>
      )}
    </>
  )
}

function UnmatchedRecords({
  name,
  records,
}: {
  name: string
  records: CompareRecord[]
}) {
  return (
    <details className={styles.unmatchedNote}>
      <summary>
        Only in {name} · {records.length} recording
        {records.length === 1 ? '' : 's'}
      </summary>
      <ul>
        {records.map((record, index) => (
          <li key={recordKey(record) + index}>{record.video_id}</li>
        ))}
      </ul>
    </details>
  )
}
