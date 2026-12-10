import { useCallback, useEffect, useRef, useState, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  IconHistory,
  IconDeviceFloppy,
  IconPlus,
  IconTrash,
} from '@tabler/icons-react'
import { api } from './api'
import { Modal } from './components'
import { Select, SelectOption } from './Select'
import type { CompareRecord } from './compareModel'

export interface SavedSlot {
  name: string
  sourceLabel: string
  records: CompareRecord[]
  selectedRecordKey: string
}
export interface ComparisonInput {
  name: string
  slot_a: SavedSlot
  slot_b: SavedSlot
  selected_key: string
  page: number
  page_size: 5 | 10 | 15 | 20
}
interface Summary {
  id: string
  name: string
  created_at: string
  updated_at?: string | null
  name_a: string
  name_b: string
  count_a: number
  count_b: number
}
export interface SavedComparison extends ComparisonInput {
  id: string
  created_at: string
}

// Navigation state does not change the comparison; normalize optional metadata
// so a saved snapshot and the same imported data have the same baseline.
function contentKey(snapshot: Pick<ComparisonInput, 'slot_a' | 'slot_b'>) {
  const slot = (value: SavedSlot) => ({
    name: value.name,
    sourceLabel: value.sourceLabel,
    selectedRecordKey: value.selectedRecordKey,
    records: value.records.map((record) => ({
      video_id: record.video_id,
      source_hash: record.source_hash,
      duration_ms: record.duration_ms,
      labels_version: record.labels_version,
      source_kind: record.source_kind ?? null,
      run_id: record.run_id ?? null,
      model: record.model ?? null,
      prompt_id: record.prompt_id ?? null,
      intervals: record.intervals.map(({ start_ms, end_ms, phase }) => ({
        start_ms,
        end_ms,
        phase,
      })),
    })),
  })
  return JSON.stringify([slot(snapshot.slot_a), slot(snapshot.slot_b)])
}

export function CompareHistory({
  snapshot,
  loading = false,
  onRestore,
  onNew,
  onLoadingChange,
}: {
  snapshot: Omit<ComparisonInput, 'name'>
  loading?: boolean
  onRestore: (saved: SavedComparison) => void
  onNew: () => void
  onLoadingChange: (loading: boolean) => void
}) {
  const client = useQueryClient()
  const [deleteCurrent, setDeleteCurrent] = useState(false)
  const [dialog, setDialog] = useState<'save' | 'history' | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [activeId, setActiveId] = useState('')
  const [activeName, setActiveName] = useState('')
  const [baseline, setBaseline] = useState<string | null>(null)
  const [saveMode, setSaveMode] = useState<'current' | 'new'>('new')
  const { slot_a, slot_b } = snapshot
  const key = useMemo(() => contentKey({ slot_a, slot_b }), [slot_a, slot_b])
  const dirty =
    baseline === null
      ? snapshot.slot_a.records.length > 0 || snapshot.slot_b.records.length > 0
      : key !== baseline
  const [opening, setOpening] = useState(false)
  const initialized = useRef(false)
  const requestId = useRef(0)
  const lifecycle = useRef({ mounted: true })
  const history = useQuery({
    queryKey: ['comparisons'],
    queryFn: () => api<Summary[]>('/comparisons'),
    staleTime: 0,
  })
  const openComparison = useCallback(
    async (id: string) => {
      const request = ++requestId.current
      setOpening(true)
      setError('')
      try {
        const saved = await api<SavedComparison>('/comparisons/' + id)
        if (request !== requestId.current || !lifecycle.current.mounted) return
        onRestore(saved)
        setActiveId(saved.id)
        setActiveName(saved.name)
        setBaseline(contentKey(saved))
        setNotice('')
        setDialog(null)
      } catch (e) {
        if (request === requestId.current && lifecycle.current.mounted)
          setError((e as Error).message)
      } finally {
        if (request === requestId.current && lifecycle.current.mounted)
          setOpening(false)
      }
    },
    [onRestore],
  )
  useEffect(() => {
    const state = lifecycle.current
    state.mounted = true
    return () => {
      state.mounted = false
    }
  }, [])
  useEffect(() => {
    onLoadingChange(
      opening ||
        history.isPending ||
        (!initialized.current && history.isFetching),
    )
  }, [opening, history.isPending, history.isFetching, onLoadingChange])
  useEffect(() => {
    if (!history.data || history.isFetching || initialized.current) return
    initialized.current = true
    if (
      !loading &&
      !snapshot.slot_a.records.length &&
      !snapshot.slot_b.records.length &&
      history.data[0]
    ) {
      void openComparison(history.data[0].id)
    }
  }, [
    history.data,
    history.isFetching,
    loading,
    snapshot.slot_a.records.length,
    snapshot.slot_b.records.length,
    openComparison,
  ])
  const perform = async (action: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const startNew = () => {
    initialized.current = true
    requestId.current++
    setActiveId('')
    setActiveName('')
    setBaseline(null)
    setNotice('')
    setError('')
    onNew()
  }
  const removeComparison = async (id: string) => {
    await api('/comparisons/' + id, 'DELETE')
    const remaining = await api<Summary[]>('/comparisons')
    client.setQueryData(['comparisons'], remaining)
    setConfirmDelete(null)
    if (activeId === id) {
      startNew()
      if (remaining[0]) await openComparison(remaining[0].id)
    }
  }
  return (
    <>
      <div className="actions">
        {!!history.data?.length && (
          <>
            <Select
              aria-label="Switch comparison"
              value={activeId}
              disabled={loading || opening || busy}
              style={{ width: 240, maxWidth: '100%' }}
              onValueChange={(id) => {
                if (id) void openComparison(id)
              }}
            >
              <SelectOption value="" disabled>
                Switch comparison
              </SelectOption>
              {history.data.map((item) => (
                <SelectOption key={item.id} value={item.id}>
                  {item.name} ·{' '}
                  {new Date(
                    item.updated_at || item.created_at,
                  ).toLocaleString()}
                </SelectOption>
              ))}
            </Select>
            <button
              className="iconButton"
              aria-label="Manage saved comparisons"
              title="Manage saved comparisons"
              disabled={loading || opening || busy}
              onClick={() => {
                setDialog('history')
                setError('')
                setConfirmDelete(null)
              }}
            >
              <IconHistory size={16} />
            </button>
          </>
        )}
        <button
          disabled={loading || opening || busy || history.isPending}
          onClick={startNew}
        >
          <IconPlus size={16} /> New comparison
        </button>
        <button
          className="primary"
          disabled={
            loading ||
            opening ||
            busy ||
            history.isPending ||
            !dirty ||
            !snapshot.slot_a.records.length ||
            !snapshot.slot_b.records.length
          }
          onClick={() => {
            setName(
              (
                activeName ||
                `${snapshot.slot_a.name} vs ${snapshot.slot_b.name}`
              ).slice(0, 120),
            )
            setSaveMode(activeId ? 'current' : 'new')
            setError('')
            setDialog('save')
          }}
        >
          <IconDeviceFloppy size={16} /> Save comparison
        </button>
        {activeId && (
          <button
            className="danger"
            disabled={loading || opening || busy}
            onClick={() => {
              setError('')
              setDeleteCurrent(true)
            }}
          >
            <IconTrash size={16} /> Delete comparison
          </button>
        )}
        {(dirty || notice) && (
          <span className="small muted" role="status">
            {dirty ? 'Unsaved changes' : notice}
          </span>
        )}
      </div>
      {!dialog && !deleteCurrent && (error || history.error) && (
        <p className="error" role="alert">
          {error || history.error?.message}
        </p>
      )}
      {deleteCurrent && (
        <Modal
          title="Delete comparison?"
          onClose={() => {
            if (!busy && !opening) setDeleteCurrent(false)
          }}
        >
          <p>
            Delete <strong>{activeName}</strong>?
          </p>
          <p className="small muted">
            This removes the saved comparison. Original annotations and videos
            are kept.
          </p>
          {dirty && (
            <p className="small muted">
              Unsaved changes to this comparison will also be discarded.
            </p>
          )}
          <div className="actions">
            <button
              disabled={busy || opening}
              onClick={() => setDeleteCurrent(false)}
            >
              Cancel
            </button>
            <button
              className="danger"
              disabled={busy || opening}
              onClick={() =>
                void perform(async () => {
                  await removeComparison(activeId)
                  setDeleteCurrent(false)
                })
              }
            >
              {busy ? 'Deleting…' : 'Delete'}
            </button>
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </Modal>
      )}
      {dialog && (
        <Modal
          title={dialog === 'save' ? 'Save comparison' : 'Saved comparisons'}
          onClose={() => {
            if (!busy && !opening) setDialog(null)
          }}
        >
          {dialog === 'save' ? (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault()
                void perform(async () => {
                  const created = await api<Summary>(
                    saveMode === 'current' && activeId
                      ? '/comparisons/' + activeId
                      : '/comparisons',
                    saveMode === 'current' && activeId ? 'PUT' : 'POST',
                    { ...snapshot, name: name.trim() },
                  )
                  await client.invalidateQueries({ queryKey: ['comparisons'] })
                  initialized.current = true
                  setActiveId(created.id)
                  setActiveName(created.name)
                  setBaseline(key)
                  setNotice('Comparison saved')
                  setDialog(null)
                })
              }}
            >
              {activeId && (
                <label>
                  Save option
                  <Select
                    aria-label="Save option"
                    value={saveMode}
                    disabled={busy || opening}
                    onValueChange={(value) => {
                      setSaveMode(value as 'current' | 'new')
                      setName(
                        value === 'current'
                          ? activeName
                          : `${activeName} (copy)`.slice(0, 120),
                      )
                    }}
                  >
                    <SelectOption value="current">
                      Save current record
                    </SelectOption>
                    <SelectOption value="new">Save as new record</SelectOption>
                  </Select>
                </label>
              )}
              <label>
                Comparison name
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={120}
                  required
                  disabled={busy || opening}
                  autoFocus
                />
              </label>
              <p className="small muted">
                {saveMode === 'current' && activeId
                  ? 'Updates this saved comparison with the current annotation sets and selections.'
                  : 'Creates a new comparison and keeps existing saved records unchanged.'}{' '}
                Data stays in this local workspace. Video files are not copied.
              </p>
              <div className="actions">
                <button
                  type="button"
                  disabled={busy || opening}
                  onClick={() => setDialog(null)}
                >
                  Cancel
                </button>
                <button className="primary" disabled={busy || !name.trim()}>
                  {busy
                    ? 'Saving…'
                    : saveMode === 'current' && activeId
                      ? 'Save current'
                      : 'Save as new'}
                </button>
              </div>
            </form>
          ) : (
            <>
              <p className="small muted">
                Saved locally in this workspace. Opening replaces the current
                comparison.
              </p>
              {history.isPending ? (
                <p>Loading…</p>
              ) : history.isError ? (
                <p className="error" role="alert">
                  {history.error.message}
                </p>
              ) : !history.data.length ? (
                <p>No saved comparisons.</p>
              ) : (
                <div
                  className="tableScroll"
                  style={{ maxHeight: 400, overflowY: 'auto' }}
                >
                  <table>
                    <thead>
                      <tr>
                        <th>Comparison</th>
                        <th>Saved</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {history.data.map((item) => (
                        <tr key={item.id}>
                          <td>
                            <b>{item.name}</b>
                            <div className="small muted">
                              {item.name_a} ({item.count_a}) · {item.name_b} (
                              {item.count_b})
                            </div>
                          </td>
                          <td className="small">
                            {new Date(
                              item.updated_at || item.created_at,
                            ).toLocaleString()}
                          </td>
                          <td>
                            <div className="actions">
                              {confirmDelete === item.id ? (
                                <>
                                  <span className="small">Delete?</span>
                                  <button
                                    className="danger"
                                    disabled={busy || opening}
                                    onClick={() =>
                                      void perform(async () => {
                                        await removeComparison(item.id)
                                      })
                                    }
                                  >
                                    Confirm delete
                                  </button>
                                  <button
                                    disabled={busy || opening}
                                    onClick={() => setConfirmDelete(null)}
                                  >
                                    Cancel
                                  </button>
                                </>
                              ) : (
                                <>
                                  <button
                                    disabled={busy || opening}
                                    onClick={() => void openComparison(item.id)}
                                  >
                                    Open
                                  </button>
                                  <button
                                    className="danger"
                                    disabled={busy || opening}
                                    onClick={() => setConfirmDelete(item.id)}
                                  >
                                    Delete
                                  </button>
                                </>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </Modal>
      )}
    </>
  )
}
