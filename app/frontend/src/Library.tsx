import { Select, SelectOption } from './Select'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import * as Menu from '@radix-ui/react-dropdown-menu'
import {
  IconChevronRight,
  IconDots,
  IconFolder,
  IconFolderOff,
  IconFolderPlus,
  IconPlus,
  IconRefresh,
} from '@tabler/icons-react'
import {
  api,
  time,
  type Asset,
  type Deletion,
  type Folder,
  type Library,
  type VrsFile,
} from './api'
import { Modal } from './components'
import { AnnotationExport } from './AnnotationExport'
import { AnnotationImport } from './AnnotationImport'
import { filterAssets, filterVrsFiles } from './libraryFilters'
import {
  VrsConvertModal,
  megabytes,
  vrsConvertible,
  vrsKey,
  vrsRunning,
  vrsStatus,
} from './VrsConvert'
import styles from './Library.module.css'

const LAST_FOLDER_KEY = 'devworkspace.last-folder-path'

export function LibraryPage({
  library,
  scan,
}: {
  library: Library
  scan: () => Promise<void>
}) {
  const [params, setParams] = useSearchParams()
  const update = (key: string, value: string) =>
    setParams((previous) => {
      if (value) previous.set(key, value)
      else previous.delete(key)
      return previous
    })
  const [busy, setBusy] = useState(false)
  const [picking, setPicking] = useState(false)
  const [error, setError] = useState('')
  const [dialog, setDialog] = useState<
    | { kind: 'add' }
    | { kind: 'rename'; folder: Folder }
    | { kind: 'remove'; folder: Folder }
    | null
  >(null)
  const [folderPath, setFolderPath] = useState('')
  const [folderName, setFolderName] = useState('')
  const [vrsTargets, setVrsTargets] = useState<VrsFile[] | null>(null)
  const [selectedVrs, setSelectedVrs] = useState<string[]>([])
  const [removeRecord, setRemoveRecord] = useState<
    (Deletion & { asset: Asset }) | null
  >(null)
  const navigate = useNavigate()
  const client = useQueryClient()
  const firstScan = useRef(false)
  useEffect(() => {
    if (!firstScan.current) {
      firstScan.current = true
      void scan()
    }
  }, [scan])

  const vrs = useQuery({
    queryKey: ['vrs'],
    queryFn: () => api<VrsFile[]>('/vrs'),
    staleTime: 5000,
    refetchInterval: (q) =>
      q.state.data?.some((f) => vrsRunning(f.job)) ? 1500 : false,
  })
  const converting = vrs.data?.filter((f) => vrsRunning(f.job)).length || 0
  useEffect(() => {
    if (!converting) void client.invalidateQueries({ queryKey: ['library'] })
  }, [converting, client])

  const folders = library.folders ?? []
  const folderById = Object.fromEntries(folders.map((f) => [f.id, f]))
  const selectedFolderId = params.get('folder') || ''
  const selectedFolder = selectedFolderId
    ? folderById[selectedFolderId]
    : undefined
  const vrsFiles = vrs.data ?? []

  const visibleMp4 = filterAssets(library.assets, params)
  const visibleVrs = filterVrsFiles(vrsFiles, params)
  const convertibleVrs = visibleVrs.filter(vrsConvertible)
  const selectedVrsFiles = convertibleVrs.filter((f) =>
    selectedVrs.includes(vrsKey(f)),
  )
  const allVrsSelected =
    convertibleVrs.length > 0 &&
    selectedVrsFiles.length === convertibleVrs.length
  const showVrsCheckboxes = convertibleVrs.length > 0
  const totalVisible = visibleMp4.length + visibleVrs.length
  const totalAll = library.assets.length + vrsFiles.length
  const formatFilter = params.get('format') || ''

  const countInFolder = (folderId: string) =>
    library.assets.filter((a) => a.folder_id === folderId).length +
    vrsFiles.filter((v) => v.folder_id === folderId).length

  const run = async (action: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const pickLocalFolder = async () => {
    setPicking(true)
    setError('')
    try {
      const picked = await api<{ path: string | null }>('/folders/pick', 'POST')
      if (picked.path) {
        setFolderPath(picked.path)
        if (!folderName.trim()) {
          const leaf = picked.path.split(/[\\/]/).filter(Boolean).at(-1) || ''
          setFolderName(leaf)
        }
      }
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPicking(false)
    }
  }

  const openAddDialog = () => {
    setFolderPath(localStorage.getItem(LAST_FOLDER_KEY) ?? '')
    setFolderName('')
    setError('')
    setDialog({ kind: 'add' })
  }

  const openRenameDialog = (folder: Folder) => {
    setFolderName(folder.name)
    setError('')
    setDialog({ kind: 'rename', folder })
  }

  const openRemoveDialog = (folder: Folder) => {
    setError('')
    setDialog({ kind: 'remove', folder })
  }

  const previewRemoveMissing = (asset: Asset) =>
    run(async () => {
      const preview = await api<Deletion>('/deletion-preview', 'POST', {
        ids: [asset.id],
      })
      setRemoveRecord({ ...preview, asset })
    })

  const mp4Subtitle = (asset: Asset) => {
    const fileName = asset.path.split('/').at(-1) || asset.path
    const rel = asset.display_path || fileName
    const owner = asset.folder_id ? folderById[asset.folder_id] : undefined
    if (!selectedFolderId && owner) {
      return `${owner.name}/${rel}`
    }
    if (rel !== fileName) return rel
    return ''
  }

  const vrsSubtitle = (file: VrsFile) => {
    const rel = file.relative_path || file.name
    const owner = file.folder_id ? folderById[file.folder_id] : undefined
    if (!selectedFolderId && owner) {
      return `${owner.name}/${rel}`
    }
    if (rel !== file.name) return rel
    return ''
  }

  return (
    <>
      <div className="pageHead">
        <h1>Data Library</h1>
        <div className="actions">
          <AnnotationImport />
          <AnnotationExport />
          <button
            disabled={busy}
            onClick={() =>
              run(async () => {
                await scan()
                await vrs.refetch()
              })
            }
          >
            <IconRefresh size={16} />
            Rescan
          </button>
          <button className="primary" onClick={openAddDialog}>
            <IconFolderPlus size={16} />
            Add folder
          </button>
        </div>
      </div>
      {error && !dialog && !removeRecord && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className={styles.layout}>
        <aside className="card">
          <div className={`cardHead ${styles.folderHeader}`}>
            <h2>Folders</h2>
            <button
              className="iconButton"
              aria-label="Add folder"
              title="Add custom folder path"
              onClick={openAddDialog}
            >
              <IconPlus size={17} />
            </button>
          </div>
          <div className={styles.folderList}>
            <div className={styles.folder}>
              <button
                className={!selectedFolderId ? styles.chosen : ''}
                onClick={() => update('folder', '')}
                title="All mounted folders"
              >
                <span className={styles.folderLabel}>
                  <span className={styles.folderName}>All folders</span>
                </span>
                <small>{totalAll}</small>
              </button>
            </div>
            {folders.length > 0 && <div className={styles.folderDivider} />}
            {folders.map((folder) => (
              <div key={folder.id} className={styles.folder}>
                <button
                  className={
                    folder.id === selectedFolderId ? styles.chosen : ''
                  }
                  onClick={() => update('folder', folder.id)}
                  title={
                    folder.exists
                      ? folder.path
                      : `${folder.path} (folder not found on disk)`
                  }
                >
                  <span className={styles.folderLabel}>
                    {folder.exists ? (
                      <IconFolder size={14} className={styles.folderIcon} />
                    ) : (
                      <IconFolderOff
                        size={14}
                        className={styles.folderIconOffline}
                      />
                    )}
                    <span className={styles.folderName}>{folder.name}</span>
                  </span>
                  <small>{countInFolder(folder.id)}</small>
                </button>
                <Menu.Root>
                  <Menu.Trigger
                    className="iconButton"
                    data-dropdown-trigger=""
                    aria-label={'Manage ' + folder.name}
                  >
                    <IconDots size={16} />
                  </Menu.Trigger>
                  <Menu.Portal>
                    <Menu.Content
                      className="dropdown"
                      sideOffset={6}
                      data-dropdown-content=""
                    >
                      <Menu.Item onSelect={() => openRenameDialog(folder)}>
                        Rename label
                      </Menu.Item>
                      <Menu.Item onSelect={() => openRemoveDialog(folder)}>
                        Remove from library
                      </Menu.Item>
                    </Menu.Content>
                  </Menu.Portal>
                </Menu.Root>
              </div>
            ))}
          </div>
        </aside>

        <section className="card">
          <div className="cardHead">
            <div className={styles.headTitle}>
              <h2>
                Recordings <span className="muted">/ {totalVisible}</span>
              </h2>
              {selectedFolder && (
                <span
                  className={`${styles.headPath} mono`}
                  title={selectedFolder.path}
                >
                  {selectedFolder.path}
                  {!selectedFolder.exists && ' (offline)'}
                </span>
              )}
            </div>
            {convertibleVrs.length > 0 && (
              <button
                className="primary"
                onClick={() => {
                  setError('')
                  setVrsTargets(
                    selectedVrsFiles.length > 0
                      ? selectedVrsFiles
                      : convertibleVrs,
                  )
                }}
              >
                {selectedVrsFiles.length > 0
                  ? `Convert selected (${selectedVrsFiles.length})`
                  : `Convert all (${convertibleVrs.length})`}
              </button>
            )}
          </div>

          <div className={styles.filters}>
            <input
              aria-label="Search recordings"
              placeholder="Search recordings"
              value={params.get('q') || ''}
              onChange={(e) => update('q', e.target.value)}
            />
            <Select
              aria-label="Format"
              value={formatFilter}
              onValueChange={(value) => update('format', value)}
            >
              <SelectOption value="">All formats</SelectOption>
              <SelectOption value=".mp4">MP4</SelectOption>
              <SelectOption value=".vrs">VRS</SelectOption>
            </Select>
            {formatFilter !== '.vrs' && (
              <>
                <Select
                  aria-label="Media status"
                  value={params.get('media') || ''}
                  onValueChange={(value) => update('media', value)}
                >
                  <SelectOption value="">All media states</SelectOption>
                  {['ready', 'error', 'missing'].map((s) => (
                    <SelectOption key={s}>{s}</SelectOption>
                  ))}
                </Select>
                <Select
                  aria-label="Annotation status"
                  value={params.get('annotation') || ''}
                  onValueChange={(value) => update('annotation', value)}
                >
                  <SelectOption value="">All annotations</SelectOption>
                  {['not_started', 'saved', 'source_changed'].map((s) => (
                    <SelectOption key={s}>{s}</SelectOption>
                  ))}
                </Select>
                <Select
                  aria-label="Sort"
                  value={params.get('sort') || ''}
                  onValueChange={(value) => update('sort', value)}
                >
                  <SelectOption value="">Name</SelectOption>
                  <SelectOption value="duration">Duration ↓</SelectOption>
                </Select>
              </>
            )}
          </div>

          <div className="tableScroll">
            <table>
              <thead>
                <tr>
                  {showVrsCheckboxes && (
                    <th style={{ width: 28 }}>
                      <input
                        type="checkbox"
                        aria-label="Select all unconverted VRS files"
                        checked={allVrsSelected}
                        onChange={(e) =>
                          setSelectedVrs(
                            e.target.checked ? convertibleVrs.map(vrsKey) : [],
                          )
                        }
                      />
                    </th>
                  )}
                  <th>Recording</th>
                  <th>Format</th>
                  <th>Duration / Size</th>
                  <th>Status</th>
                  <th>Annotation</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {visibleMp4.map((asset) => {
                  const url = '/data/' + asset.id + '?' + params.toString()
                  const navigation = {
                    order: visibleMp4.map((a) => a.id),
                    returnTo: '/data?' + params.toString(),
                  }
                  const sub = mp4Subtitle(asset)
                  return (
                    <tr
                      key={asset.id}
                      style={{ cursor: 'pointer' }}
                      onClick={(event) => {
                        if (
                          !(event.target as HTMLElement).closest(
                            'a,input,button',
                          )
                        )
                          void navigate(url, { state: navigation })
                      }}
                    >
                      {showVrsCheckboxes && <td />}
                      <td>
                        <Link
                          className={styles.assetLink}
                          to={url}
                          state={navigation}
                        >
                          {asset.path.split('/').at(-1)}
                          {sub && <small className="muted">{sub}</small>}
                        </Link>
                      </td>
                      <td>
                        <span className="badge">MP4</span>
                      </td>
                      <td className="mono">
                        {asset.info.duration_ms
                          ? time(asset.info.duration_ms)
                          : '—'}
                      </td>
                      <td>
                        <span
                          className={[
                            'badge',
                            asset.info.status === 'missing' &&
                              styles.badgeMissing,
                            asset.info.status === 'error' && styles.badgeError,
                          ]
                            .filter(Boolean)
                            .join(' ')}
                          title={asset.info.error || undefined}
                        >
                          {asset.info.status.replaceAll('_', ' ')}
                        </span>
                        {library.assets.some(
                          (a) =>
                            a.id !== asset.id &&
                            a.hash === asset.hash &&
                            !a.missing,
                        ) && <span className="badge">Duplicate content</span>}
                      </td>
                      <td>
                        <span className="badge">
                          {(asset.annotation || 'not_started').replaceAll(
                            '_',
                            ' ',
                          )}
                        </span>
                      </td>
                      <td className={styles.assetAction}>
                        {asset.missing ? (
                          <button
                            className={styles.rowButton}
                            disabled={busy}
                            onClick={() => void previewRemoveMissing(asset)}
                          >
                            Remove record
                          </button>
                        ) : (
                          <Link
                            className={styles.openAsset}
                            aria-label={'Open ' + asset.path}
                            to={url}
                            state={navigation}
                          >
                            <IconChevronRight size={18} />
                          </Link>
                        )}
                      </td>
                    </tr>
                  )
                })}

                {visibleVrs.map((file) => {
                  const key = vrsKey(file)
                  const canConvert = vrsConvertible(file)
                  const sub = vrsSubtitle(file)
                  const isRunning = vrsRunning(file.job)
                  const isFailed =
                    !isRunning &&
                    !file.mp4_exists &&
                    (file.job?.status === 'failed' ||
                      file.job?.status === 'interrupted')
                  return (
                    <tr key={'vrs:' + key}>
                      {showVrsCheckboxes && (
                        <td>
                          <input
                            type="checkbox"
                            aria-label={'Select ' + file.name}
                            disabled={!canConvert}
                            checked={canConvert && selectedVrs.includes(key)}
                            onChange={(e) =>
                              setSelectedVrs((prev) =>
                                e.target.checked
                                  ? [...new Set([...prev, key])]
                                  : prev.filter((k) => k !== key),
                              )
                            }
                          />
                        </td>
                      )}
                      <td>
                        <div className={styles.vrsName}>
                          {file.name}
                          {sub && <small className="muted">{sub}</small>}
                        </div>
                      </td>
                      <td>
                        <span className={`badge ${styles.badgeVrs}`}>VRS</span>
                      </td>
                      <td className="mono">{megabytes(file.size)}</td>
                      <td>
                        <span
                          className={[
                            'badge',
                            file.mp4_exists && styles.badgeConverted,
                            isFailed && styles.badgeError,
                          ]
                            .filter(Boolean)
                            .join(' ')}
                          title={file.job?.error || undefined}
                        >
                          {vrsStatus(file)}
                        </span>
                      </td>
                      <td className="muted">—</td>
                      <td className={styles.assetAction}>
                        {file.mp4_asset_id && (
                          <Link
                            className={styles.rowButton}
                            to={'/data/' + file.mp4_asset_id}
                          >
                            Open MP4 →
                          </Link>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {!totalVisible && (
            <div className="empty">
              <div>
                {totalAll
                  ? 'No recordings match these filters.'
                  : 'No MP4 or VRS recordings found. Add a local folder to get started.'}
              </div>
            </div>
          )}
        </section>
      </div>

      {dialog?.kind === 'add' && (
        <Modal
          title="Add folder"
          onClose={() => {
            if (!busy && !picking) setDialog(null)
          }}
        >
          <form
            className={styles.modalForm}
            onSubmit={(e) => {
              e.preventDefault()
              void run(async () => {
                const updated = await api<Library>('/folders', 'POST', {
                  path: folderPath,
                  name: folderName.trim() || undefined,
                })
                client.setQueryData(['library'], updated)
                localStorage.setItem(LAST_FOLDER_KEY, folderPath)
                await vrs.refetch()
                setDialog(null)
              })
            }}
          >
            <label>
              Folder path
              <div className={styles.pathInputRow}>
                <input
                  required
                  placeholder="D:\recordings or /path/to/recordings"
                  value={folderPath}
                  disabled={busy}
                  onChange={(e) => setFolderPath(e.target.value)}
                />
                <button
                  type="button"
                  disabled={busy || picking}
                  onClick={() => void pickLocalFolder()}
                >
                  <IconFolder size={14} />
                  {picking ? 'Opening…' : 'Browse…'}
                </button>
              </div>
            </label>
            <label>
              Display label (optional)
              <input
                placeholder="Defaults to folder name"
                value={folderName}
                disabled={busy}
                onChange={(e) => setFolderName(e.target.value)}
              />
            </label>
            <p className="small muted" style={{ margin: 0 }}>
              Reads <code>.mp4</code> and <code>.vrs</code> files in place
              without copying or deleting files on disk.
            </p>
            {error && (
              <p className="error" role="alert" style={{ margin: 0 }}>
                {error}
              </p>
            )}
            <div className={styles.modalActions}>
              <button
                type="button"
                disabled={busy}
                onClick={() => setDialog(null)}
              >
                Cancel
              </button>
              <button className="primary" type="submit" disabled={busy}>
                {busy ? 'Adding…' : 'Add folder'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {dialog?.kind === 'rename' && (
        <Modal
          title="Rename folder label"
          onClose={() => {
            if (!busy) setDialog(null)
          }}
        >
          <form
            className={styles.modalForm}
            onSubmit={(e) => {
              e.preventDefault()
              void run(async () => {
                const updated = await api<Library>(
                  '/folders/' + encodeURIComponent(dialog.folder.id),
                  'PATCH',
                  { name: folderName },
                )
                client.setQueryData(['library'], updated)
                setDialog(null)
              })
            }}
          >
            <label>
              Display label
              <input
                required
                value={folderName}
                disabled={busy}
                onChange={(e) => setFolderName(e.target.value)}
              />
            </label>
            <p className="small muted" style={{ margin: 0 }}>
              Only changes the label shown in Data Library; the folder on disk
              is not renamed.
            </p>
            {error && (
              <p className="error" role="alert" style={{ margin: 0 }}>
                {error}
              </p>
            )}
            <div className={styles.modalActions}>
              <button
                type="button"
                disabled={busy}
                onClick={() => setDialog(null)}
              >
                Cancel
              </button>
              <button className="primary" type="submit" disabled={busy}>
                Save
              </button>
            </div>
          </form>
        </Modal>
      )}

      {dialog?.kind === 'remove' && (
        <Modal
          title={`Remove “${dialog.folder.name}” from library?`}
          onClose={() => {
            if (!busy) setDialog(null)
          }}
        >
          <div className={styles.modalForm}>
            <div className={`${styles.folderPathBox} mono`}>
              {dialog.folder.path}
            </div>
            <p className="small" style={{ margin: 0 }}>
              This only removes the folder from Data Library.{' '}
              <strong>No files on disk will be deleted.</strong>
            </p>
            <p className="small muted" style={{ margin: 0 }}>
              Any recordings with saved annotations or VLM runs are kept as
              missing records until you mount the folder again.
            </p>
            {error && (
              <p className="error" role="alert" style={{ margin: 0 }}>
                {error}
              </p>
            )}
            <div className={styles.modalActions}>
              <button
                type="button"
                disabled={busy}
                onClick={() => setDialog(null)}
              >
                Cancel
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    const updated = await api<Library>(
                      '/folders/' + encodeURIComponent(dialog.folder.id),
                      'DELETE',
                    )
                    client.setQueryData(['library'], updated)
                    if (selectedFolderId === dialog.folder.id) {
                      update('folder', '')
                    }
                    await vrs.refetch()
                    setDialog(null)
                  })
                }
              >
                {busy ? 'Removing…' : 'Remove from library'}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {removeRecord && (
        <Modal
          title="Remove missing record?"
          onClose={() => {
            if (!busy) setRemoveRecord(null)
          }}
        >
          <div className={styles.modalForm}>
            <div className={`${styles.folderPathBox} mono`}>
              {removeRecord.asset.path}
            </div>
            <p className="small muted" style={{ margin: 0 }}>
              The source file is missing. Removing this library record
              permanently deletes {removeRecord.annotations} saved
              annotation(s), {removeRecord.vlm_runs} VLM run(s), and{' '}
              {removeRecord.frame_groups} frame group(s).
            </p>
            {error && (
              <p className="error" role="alert" style={{ margin: 0 }}>
                {error}
              </p>
            )}
            <div className={styles.modalActions}>
              <button
                type="button"
                disabled={busy}
                onClick={() => setRemoveRecord(null)}
              >
                Cancel
              </button>
              <button
                className="danger"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    const updated = await api<Library>('/delete', 'POST', {
                      ids: [removeRecord.asset.id],
                      token: removeRecord.token,
                    })
                    client.setQueryData(['library'], updated)
                    setRemoveRecord(null)
                  })
                }
              >
                Remove record
              </button>
            </div>
          </div>
        </Modal>
      )}

      {vrsTargets && (
        <VrsConvertModal
          targets={vrsTargets}
          folders={folders}
          onClose={() => setVrsTargets(null)}
          onStarted={async (warnings) => {
            setSelectedVrs([])
            if (warnings.length) {
              setError(`Skipped ${warnings.length}: ${warnings.join(' · ')}`)
            }
            await vrs.refetch()
          }}
        />
      )}
    </>
  )
}
