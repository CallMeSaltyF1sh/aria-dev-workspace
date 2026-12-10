import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { IconHistory, IconDeviceFloppy, IconPlus } from '@tabler/icons-react'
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
  name_a: string
  name_b: string
  count_a: number
  count_b: number
}
export interface SavedComparison extends ComparisonInput {
  id: string
  created_at: string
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
  const [dialog, setDialog] = useState<'save' | 'history' | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [activeId, setActiveId] = useState('')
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
  return (
    <>
      <div className="actions">
        {!!history.data?.length && (
          <Select
            aria-label="Saved comparison"
            value={activeId}
            disabled={loading || opening || busy}
            style={{ width: 240, maxWidth: '100%' }}
            onValueChange={(id) => {
              if (id) void openComparison(id)
            }}
          >
            <SelectOption value="" disabled>
              New comparison
            </SelectOption>
            {history.data.map((item) => (
              <SelectOption key={item.id} value={item.id}>
                {item.name} · {new Date(item.created_at).toLocaleString()}
              </SelectOption>
            ))}
          </Select>
        )}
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
        <button
          disabled={loading || opening || busy || history.isPending}
          onClick={() => {
            initialized.current = true
            requestId.current++
            setActiveId('')
            setNotice('')
            setError('')
            onNew()
          }}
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
            !snapshot.slot_a.records.length ||
            !snapshot.slot_b.records.length
          }
          onClick={() => {
            setName(
              `${snapshot.slot_a.name} vs ${snapshot.slot_b.name}`.slice(
                0,
                120,
              ),
            )
            setError('')
            setDialog('save')
          }}
        >
          <IconDeviceFloppy size={16} /> Save comparison
        </button>
        {notice && (
          <span className="small muted" role="status">
            {notice}
          </span>
        )}
      </div>
      {!dialog && (error || history.error) && (
        <p className="error" role="alert">
          {error || history.error?.message}
        </p>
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
                  const created = await api<Summary>('/comparisons', 'POST', {
                    ...snapshot,
                    name: name.trim(),
                  })
                  await client.invalidateQueries({ queryKey: ['comparisons'] })
                  initialized.current = true
                  setActiveId(created.id)
                  setNotice('Comparison saved')
                  setDialog(null)
                })
              }}
            >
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
                Saves a snapshot of both annotation sets and recording
                selections in this local workspace. Reopening uses the saved
                data, even if the original files or local annotations change.
                Video files are not copied.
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
                  {busy ? 'Saving…' : 'Save'}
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
                        <th>Created</th>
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
                            {new Date(item.created_at).toLocaleString()}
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
                                        await api(
                                          '/comparisons/' + item.id,
                                          'DELETE',
                                        )
                                        await client.invalidateQueries({
                                          queryKey: ['comparisons'],
                                        })
                                        if (activeId === item.id)
                                          setActiveId('')
                                        setConfirmDelete(null)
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
