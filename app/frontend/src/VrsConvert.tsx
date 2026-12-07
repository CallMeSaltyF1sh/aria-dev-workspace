import { Select, SelectOption } from './Select'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  IconEye,
  IconFileCode,
  IconFolder,
  IconHandStop,
  IconMovie,
  IconRefresh,
  IconVideo,
  IconVolume,
} from '@tabler/icons-react'
import { api, type Folder, type Job, type Library, type VrsFile } from './api'
import { Modal } from './components'
import styles from './VrsConvert.module.css'

const STAGES: Record<string, string> = {
  audio: 'Mixing audio',
  frames: 'Reading frames',
  encoding: 'Encoding MP4',
  validating: 'Checking source',
}

export const vrsRunning = (job?: Job | null) =>
  ['queued', 'running'].includes(job?.status || '')

export const vrsConvertible = (file: VrsFile) =>
  !file.mp4_exists && !vrsRunning(file.job)

export const vrsKey = (file: VrsFile) => file.path || file.name

export const megabytes = (bytes: number) =>
  (bytes / 1024 / 1024).toFixed(0) + ' MB'

// Aria RGB is 4:3 in every profile; null keeps the recorded resolution.
const WIDTHS = [1920, 1280, 960, 640] as const
type Width = (typeof WIDTHS)[number] | null

type Options = {
  audio: boolean
  eye_gaze: boolean
  hands: boolean
  width: Width
  output_dir: string
}

const DEFAULTS: Options = {
  audio: true,
  eye_gaze: true,
  hands: true,
  width: null,
  output_dir: '',
}
const STORAGE_KEY = 'devworkspace.vrs.options'
const SAME_DIR_TOKEN = '__same__'
const CUSTOM_DIR_TOKEN = '__custom__'

function remembered(): Options {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (!value || typeof value !== 'object') return DEFAULTS
    return {
      audio: Boolean(value.audio),
      eye_gaze: Boolean(value.eye_gaze),
      hands: Boolean(value.hands),
      width: WIDTHS.find((w) => w === value.width) ?? null,
      output_dir: typeof value.output_dir === 'string' ? value.output_dir : '',
    }
  } catch {
    return DEFAULTS
  }
}

export function summariseVrsSettings(
  options: Omit<Options, 'width' | 'output_dir'> & { width?: number | null },
) {
  return [
    options.width ? `${options.width} px wide` : 'original size',
    options.audio ? 'audio +30 dB' : 'no audio',
    options.eye_gaze && 'gaze overlay',
    options.hands && 'hand overlay',
  ]
    .filter(Boolean)
    .join(' · ')
}

export function vrsStatus(file: VrsFile) {
  const job = file.job
  if (vrsRunning(job)) {
    const { completed, total, stage } = job?.progress || {}
    const label = STAGES[String(stage)] || 'Starting'
    return total ? `${label} ${completed} / ${total}…` : label + '…'
  }
  if (file.mp4_exists) return 'Converted'
  if (job?.status === 'failed' || job?.status === 'interrupted')
    return 'Failed: ' + (job.error || job.status)
  return 'Not converted'
}

function parentDir(filePath: string) {
  const idx = filePath.lastIndexOf('/')
  return idx > 0 ? filePath.slice(0, idx) : ''
}

export function VrsConvertModal({
  targets,
  folders,
  onClose,
  onStarted,
}: {
  targets: VrsFile[]
  folders: Folder[]
  onClose: () => void
  onStarted: (warnings: string[]) => Promise<void> | void
}) {
  const existingFolders = folders.filter((f) => f.exists)
  const initial = remembered()
  const single = targets.length === 1 ? targets[0] : null
  const firstDir = parentDir(targets[0]?.path || '')
  const totalBytes = targets.reduce((sum, f) => sum + f.size, 0)
  const defaultMounted =
    existingFolders.find((f) => f.path === initial.output_dir)?.path ||
    existingFolders.find((f) => f.id === 'data')?.path ||
    existingFolders[0]?.path ||
    firstDir

  const [draft, setDraft] = useState<Options>({
    ...initial,
    output_dir: initial.output_dir || defaultMounted,
  })
  const [destMode, setDestMode] = useState<string>(() => {
    if (initial.output_dir === SAME_DIR_TOKEN) return SAME_DIR_TOKEN
    if (
      initial.output_dir &&
      existingFolders.some((f) => f.path === initial.output_dir)
    )
      return initial.output_dir
    if (initial.output_dir) return CUSTOM_DIR_TOKEN
    return defaultMounted || SAME_DIR_TOKEN
  })
  const [customDir, setCustomDir] = useState(
    destMode === CUSTOM_DIR_TOKEN ? initial.output_dir : '',
  )
  const [busy, setBusy] = useState(false)
  const [picking, setPicking] = useState(false)
  const [error, setError] = useState('')

  const outputDirFor = (file: VrsFile) =>
    destMode === SAME_DIR_TOKEN
      ? parentDir(file.path || '')
      : destMode === CUSTOM_DIR_TOKEN
        ? customDir.trim()
        : destMode

  const previewDir =
    destMode === SAME_DIR_TOKEN
      ? single
        ? firstDir
        : "each file's source folder"
      : destMode === CUSTOM_DIR_TOKEN
        ? customDir.trim()
        : destMode

  const pickOutputFolder = async () => {
    setPicking(true)
    setError('')
    try {
      const picked = await api<{ path: string | null }>('/folders/pick', 'POST')
      if (picked.path) {
        setDestMode(CUSTOM_DIR_TOKEN)
        setCustomDir(picked.path)
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setPicking(false)
    }
  }

  const convert = async () => {
    if (destMode !== SAME_DIR_TOKEN && !previewDir) {
      setError('Choose an output folder for the converted MP4s.')
      return
    }
    setBusy(true)
    setError('')
    const warnings: string[] = []
    let started = 0
    try {
      for (const file of targets) {
        const targetDir = outputDirFor(file)
        if (!targetDir) {
          warnings.push(`${file.name}: missing output folder`)
          continue
        }
        try {
          await api<Job>('/vrs/convert', 'POST', {
            source_path: file.path,
            audio: draft.audio,
            eye_gaze: draft.eye_gaze,
            hands: draft.hands,
            width: draft.width,
            output_dir: targetDir,
          })
          started += 1
        } catch (e) {
          warnings.push(`${file.name}: ${(e as Error).message}`)
        }
      }
      if (started === 0 && warnings.length > 0) {
        setError(warnings[0])
        return
      }
      try {
        localStorage.setItem(
          STORAGE_KEY,
          JSON.stringify({
            audio: draft.audio,
            eye_gaze: draft.eye_gaze,
            hands: draft.hands,
            width: draft.width,
            output_dir:
              destMode === SAME_DIR_TOKEN ? SAME_DIR_TOKEN : previewDir,
          }),
        )
      } catch {
        // Ignore storage quota errors.
      }
      await onStarted(warnings)
      onClose()
    } finally {
      setBusy(false)
    }
  }

  const exportFolder = single ? single.name.slice(0, -'.vrs'.length) : ''
  return (
    <Modal
      title={
        single
          ? 'Convert VRS recording'
          : `Convert ${targets.length} VRS recordings`
      }
      onClose={() => {
        if (!busy) onClose()
      }}
    >
      <form
        className={styles.form}
        onSubmit={(event) => {
          event.preventDefault()
          void convert()
        }}
      >
        <div className={styles.sourceCard}>
          <div className={styles.sourceIcon} aria-hidden="true">
            <IconVideo size={17} />
          </div>
          <div className={styles.sourceMeta}>
            {single ? (
              <>
                <span className={`${styles.sourceName} mono`}>
                  {single.name}
                </span>
                <span className={styles.sourceSub}>
                  {megabytes(single.size)} ·{' '}
                  <span className="mono">{single.path}</span>
                </span>
              </>
            ) : (
              <>
                <span className={styles.sourceName}>
                  {targets.length} VRS files selected
                </span>
                <span className={styles.sourceSub}>
                  {megabytes(totalBytes)} total · queued in background
                </span>
              </>
            )}
          </div>
        </div>

        <div>
          <div className={styles.sectionLabel}>
            <span>Output folder (MP4)</span>
          </div>
          <div className={styles.destBox}>
            <Select
              aria-label="Output folder"
              disabled={busy}
              value={destMode}
              onValueChange={(value) => setDestMode(value)}
            >
              {existingFolders.map((folder) => (
                <SelectOption key={folder.id} value={folder.path}>
                  {folder.name} — {folder.path}
                </SelectOption>
              ))}
              {firstDir && (
                <SelectOption value={SAME_DIR_TOKEN}>
                  {single
                    ? `Same folder as VRS (${firstDir})`
                    : 'Same folder as each VRS file'}
                </SelectOption>
              )}
              <SelectOption value={CUSTOM_DIR_TOKEN}>Custom path…</SelectOption>
            </Select>
            {destMode === CUSTOM_DIR_TOKEN && (
              <div className={styles.pathRow}>
                <input
                  type="text"
                  placeholder="/path/to/output/folder"
                  value={customDir}
                  disabled={busy}
                  onChange={(e) => setCustomDir(e.target.value)}
                />
                <button
                  type="button"
                  disabled={busy || picking}
                  onClick={() => void pickOutputFolder()}
                >
                  <IconFolder size={14} />
                  {picking ? 'Opening…' : 'Browse…'}
                </button>
              </div>
            )}
          </div>
        </div>

        <div>
          <div className={styles.sectionLabel}>
            <span>Streams &amp; sensor exports</span>
          </div>
          <div className={styles.optionList}>
            <div className={styles.optionItem}>
              <div className={`${styles.optionRow} ${styles.optionStatic}`}>
                <input
                  type="checkbox"
                  checked
                  disabled
                  aria-label="RGB video (always included)"
                />
                <div className={styles.optionBody}>
                  <div className={styles.optionHead}>
                    <span className={styles.optionTitle}>
                      <IconMovie size={15} />
                      RGB video
                    </span>
                    <span className="badge">Always included</span>
                  </div>
                  <p className={styles.optionDesc}>
                    Preserves real DEVICE_TIME frame spacing for timeline
                    annotation.
                  </p>
                </div>
              </div>
              <div className={styles.gainBox}>
                <div className={styles.gainLabel}>
                  <span>Resolution</span>
                  <span className={styles.gainHint}>
                    Smaller files convert and load faster; never upscaled
                  </span>
                </div>
                <Select
                  aria-label="Video resolution"
                  disabled={busy}
                  value={draft.width ?? ''}
                  onValueChange={(value) =>
                    setDraft({
                      ...draft,
                      width: value ? (Number(value) as Width) : null,
                    })
                  }
                >
                  <SelectOption value="">Original</SelectOption>
                  {WIDTHS.map((w) => (
                    <SelectOption key={w} value={w}>
                      {w} × {(w * 3) / 4}
                    </SelectOption>
                  ))}
                </Select>
              </div>
            </div>

            <div className={styles.optionItem}>
              <label className={styles.optionRow}>
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={draft.audio}
                  onChange={(e) =>
                    setDraft({ ...draft, audio: e.target.checked })
                  }
                />
                <div className={styles.optionBody}>
                  <span className={styles.optionTitle}>
                    <IconVolume size={15} />
                    Audio track
                  </span>
                  <p className={styles.optionDesc}>
                    All microphones mixed to mono, boosted a fixed 30 dB with a
                    limiter. Contains participants&apos; voices — include only
                    as study consent allows.
                  </p>
                </div>
              </label>
            </div>

            <div className={styles.optionItem}>
              <label className={styles.optionRow}>
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={draft.eye_gaze}
                  onChange={(e) =>
                    setDraft({ ...draft, eye_gaze: e.target.checked })
                  }
                />
                <div className={styles.optionBody}>
                  <span className={styles.optionTitle}>
                    <IconEye size={15} />
                    Eye gaze overlay
                  </span>
                  <p className={styles.optionDesc}>
                    Burns a red circle into the video where the wearer is
                    looking, from the gaze sample nearest each frame.
                  </p>
                </div>
              </label>
            </div>

            <div className={styles.optionItem}>
              <label className={styles.optionRow}>
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={draft.hands}
                  onChange={(e) =>
                    setDraft({ ...draft, hands: e.target.checked })
                  }
                />
                <div className={styles.optionBody}>
                  <span className={styles.optionTitle}>
                    <IconHandStop size={15} />
                    Hand tracking overlay
                  </span>
                  <p className={styles.optionDesc}>
                    Burns each tracked hand&apos;s 21-point skeleton into the
                    video: left hand green, right hand blue.
                  </p>
                </div>
              </label>
            </div>
          </div>
        </div>

        <div className={styles.outputBox}>
          <div className={styles.sectionLabel} style={{ marginBottom: 0 }}>
            <span>Output</span>
            <span className="mono">
              {single ? '2 files' : `${targets.length} MP4 files`}
            </span>
          </div>
          {single ? (
            <ul className={styles.outputList}>
              <li className={styles.outputItem}>
                <IconMovie size={14} />
                <span className={`${styles.outputPath} mono`}>
                  {previewDir ? `${previewDir}/` : ''}
                  <strong>{single.mp4}</strong>
                </span>
              </li>
              <li className={styles.outputItem}>
                <IconFileCode size={14} />
                <span className={`${styles.outputPath} mono`}>
                  workspace/exports/{exportFolder}/
                  <strong>manifest.json</strong>
                </span>
              </li>
            </ul>
          ) : (
            <ul className={styles.outputList}>
              <li className={styles.outputItem}>
                <IconMovie size={14} />
                <span className={`${styles.outputPath} mono`}>
                  Destination: <strong>{previewDir || '—'}</strong>
                </span>
              </li>
            </ul>
          )}
          <p className="muted small" style={{ margin: 0 }}>
            {summariseVrsSettings(draft)}
          </p>
        </div>

        {error && (
          <p className="error" role="alert" style={{ margin: 0 }}>
            {error}
          </p>
        )}

        <div className={styles.footer}>
          <button type="button" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button className="primary" type="submit" disabled={busy}>
            {busy
              ? 'Starting…'
              : single
                ? 'Convert'
                : `Convert ${targets.length} files`}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export function VrsPage() {
  const client = useQueryClient()
  const [targets, setTargets] = useState<VrsFile[] | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [notice, setNotice] = useState('')
  const library = useQuery({
    queryKey: ['library'],
    queryFn: () => api<Library>('/library'),
  })
  const files = useQuery({
    queryKey: ['vrs'],
    queryFn: () => api<VrsFile[]>('/vrs'),
    staleTime: 0,
    refetchInterval: (q) =>
      q.state.data?.some((f) => vrsRunning(f.job)) ? 1000 : false,
  })
  const converting = files.data?.filter((f) => vrsRunning(f.job)).length || 0
  useEffect(() => {
    if (!converting) void client.invalidateQueries({ queryKey: ['library'] })
  }, [converting, client])

  const folders = library.data?.folders ?? []
  const folderById = Object.fromEntries(folders.map((f) => [f.id, f]))
  const list = files.data ?? []
  const convertible = list.filter(vrsConvertible)
  const selectedFiles = convertible.filter((f) => selected.includes(vrsKey(f)))
  const allSelected =
    convertible.length > 0 && selectedFiles.length === convertible.length

  const toggleAll = (checked: boolean) => {
    setSelected(checked ? convertible.map(vrsKey) : [])
  }

  const toggleOne = (key: string, checked: boolean) => {
    setSelected((prev) =>
      checked ? [...new Set([...prev, key])] : prev.filter((k) => k !== key),
    )
  }

  return (
    <>
      <h1>VRS → MP4</h1>
      <p className="small muted">
        Shows <code>.vrs</code> recordings discovered across all mounted folders
        in Data Library. Convert all or selected VRS files into MP4s saved to
        your chosen output folder with real DEVICE_TIME spacing and optional
        audio, gaze, and hand overlays.
      </p>
      {notice && (
        <p className="error" role="alert">
          {notice}
        </p>
      )}
      <section className="card">
        <div className="cardHead">
          <h2>VRS files · {files.data?.length ?? '…'}</h2>
          <div className="actions">
            <button onClick={() => void files.refetch()}>
              <IconRefresh size={15} />
              Rescan
            </button>
            {convertible.length > 0 && (
              <button
                className="primary"
                onClick={() => {
                  setNotice('')
                  setTargets(
                    selectedFiles.length > 0 ? selectedFiles : convertible,
                  )
                }}
              >
                {selectedFiles.length > 0
                  ? `Convert selected (${selectedFiles.length})`
                  : `Convert all (${convertible.length})`}
              </button>
            )}
          </div>
        </div>
        {files.isPending ? (
          <p className="empty">Scanning mounted folders for VRS files…</p>
        ) : files.isError ? (
          <p className="error cardBody">{files.error.message}</p>
        ) : !list.length ? (
          <p className="empty">
            No VRS files found in mounted folders. Add a folder containing{' '}
            <code>.vrs</code> recordings in <Link to="/data">Data Library</Link>
            .
          </p>
        ) : (
          <div className="tableScroll">
            <table>
              <thead>
                <tr>
                  <th style={{ width: 28 }}>
                    {convertible.length > 0 && (
                      <input
                        type="checkbox"
                        aria-label="Select all unconverted VRS files"
                        checked={allSelected}
                        onChange={(e) => toggleAll(e.target.checked)}
                      />
                    )}
                  </th>
                  <th>Recording</th>
                  <th>Size</th>
                  <th>Status</th>
                  <th>Output</th>
                </tr>
              </thead>
              <tbody>
                {list.map((file) => {
                  const key = vrsKey(file)
                  const canConvert = vrsConvertible(file)
                  const owner = file.folder_id
                    ? folderById[file.folder_id]
                    : undefined
                  return (
                    <tr key={key}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={'Select ' + file.name}
                          disabled={!canConvert}
                          checked={canConvert && selected.includes(key)}
                          onChange={(e) => toggleOne(key, e.target.checked)}
                        />
                      </td>
                      <td>
                        <div className="mono small">{file.name}</div>
                        <div className="muted" style={{ fontSize: 10 }}>
                          {owner
                            ? `${owner.name}/${file.relative_path || file.name}`
                            : file.path}
                        </div>
                      </td>
                      <td className="small">{megabytes(file.size)}</td>
                      <td className="small">{vrsStatus(file)}</td>
                      <td className="small">
                        <div className="actions">
                          {file.mp4_asset_id ? (
                            <Link to={'/data/' + file.mp4_asset_id}>
                              {file.mp4} →
                            </Link>
                          ) : file.mp4_exists ? (
                            <span className="mono">{file.mp4}</span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </div>
                        {file.export && (
                          <div className="muted" style={{ marginTop: 4 }}>
                            {summariseVrsSettings(file.export.settings)}
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {targets && (
        <VrsConvertModal
          targets={targets}
          folders={folders}
          onClose={() => setTargets(null)}
          onStarted={async (warnings) => {
            setSelected([])
            if (warnings.length) {
              setNotice(`Skipped ${warnings.length}: ${warnings.join(' · ')}`)
            }
            await files.refetch()
          }}
        />
      )}
    </>
  )
}
