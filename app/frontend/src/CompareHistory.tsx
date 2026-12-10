import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { IconHistory, IconDeviceFloppy } from '@tabler/icons-react'
import { api } from './api'
import { Modal } from './components'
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
}: {
  snapshot: Omit<ComparisonInput, 'name'>
  loading?: boolean
  onRestore: (saved: SavedComparison) => void
}) {
  const client = useQueryClient()
  const [dialog, setDialog] = useState<'save' | 'history' | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const history = useQuery({
    queryKey: ['comparisons'],
    queryFn: () => api<Summary[]>('/comparisons'),
    enabled: dialog === 'history',
    staleTime: 0,
  })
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
        <button
          disabled={loading}
          onClick={() => {
            setDialog('history')
            setError('')
            setConfirmDelete(null)
          }}
        >
          <IconHistory size={16} /> Saved comparisons
        </button>
        <button
          className="primary"
          disabled={
            loading ||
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
      {dialog && (
        <Modal
          title={dialog === 'save' ? 'Save comparison' : 'Saved comparisons'}
          onClose={() => {
            if (!busy) setDialog(null)
          }}
        >
          {dialog === 'save' ? (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault()
                void perform(async () => {
                  await api('/comparisons', 'POST', {
                    ...snapshot,
                    name: name.trim(),
                  })
                  void client.invalidateQueries({ queryKey: ['comparisons'] })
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
                  disabled={busy}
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
                  disabled={busy}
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
                                    disabled={busy}
                                    onClick={() =>
                                      void perform(async () => {
                                        await api(
                                          '/comparisons/' + item.id,
                                          'DELETE',
                                        )
                                        await client.invalidateQueries({
                                          queryKey: ['comparisons'],
                                        })
                                        setConfirmDelete(null)
                                      })
                                    }
                                  >
                                    Confirm delete
                                  </button>
                                  <button
                                    disabled={busy}
                                    onClick={() => setConfirmDelete(null)}
                                  >
                                    Cancel
                                  </button>
                                </>
                              ) : (
                                <>
                                  <button
                                    disabled={busy}
                                    onClick={() =>
                                      void perform(async () => {
                                        const saved =
                                          await api<SavedComparison>(
                                            '/comparisons/' + item.id,
                                          )
                                        onRestore(saved)
                                        setNotice(`Opened: ${saved.name}`)
                                        setDialog(null)
                                      })
                                    }
                                  >
                                    Open
                                  </button>
                                  <button
                                    className="danger"
                                    disabled={busy}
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
