import { useEffect, useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { IconChevronDown, IconDownload } from '@tabler/icons-react'
import { downloadFile } from './api'
import { Modal } from './components'
import type { ComparisonInput } from './CompareHistory'
import styles from './VlmExport.module.css'

export function CompareReviewExport({
  snapshot,
  comparisonId,
  disabled,
  filenameBase,
  scope = 'all',
}: {
  snapshot: ComparisonInput
  comparisonId: string
  disabled: boolean
  filenameBase?: string
  scope?: 'all' | 'recording'
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(false)
  const unavailable = disabled || busy || !snapshot.review_notes?.length
  useEffect(() => {
    if (unavailable) setOpen(false)
  }, [unavailable])
  const download = async (format: 'json' | 'csv') => {
    if (unavailable) return
    setOpen(false)
    setBusy(true)
    setError('')
    try {
      await downloadFile(
        '/api/comparisons/reviews/export?format=' + format,
        'comparison_reviews.' + format,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            snapshot,
            comparison_id: comparisonId || null,
          }),
        },
        filenameBase ? `${filenameBase}.${format}` : undefined,
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className={styles.wrap}>
      <Menu.Root
        open={open && !unavailable}
        onOpenChange={(value) => setOpen(value && !unavailable)}
      >
        <Menu.Trigger asChild disabled={unavailable}>
          <button disabled={unavailable} data-dropdown-trigger="">
            <IconDownload size={15} />
            {busy ? 'Exporting…' : 'Export notes'}
            <IconChevronDown size={14} data-dropdown-chevron="" />
          </button>
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content
            className={`dropdown ${styles.menu}`}
            data-dropdown-content=""
            align="end"
            sideOffset={6}
          >
            <Menu.Label className={styles.menuLabel}>
              {scope === 'recording'
                ? 'Current video notes'
                : 'All video notes'}{' '}
              · includes unsaved edits
            </Menu.Label>
            {(['csv', 'json'] as const).map((format) => (
              <Menu.Item
                className={styles.menuItem}
                key={format}
                disabled={unavailable}
                onSelect={() => void download(format)}
              >
                Download {format.toUpperCase()}
              </Menu.Item>
            ))}
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
      {error && (
        <Modal title="Export failed" onClose={() => setError('')}>
          <p>{error}</p>
          <div className="actions modalActions">
            <button onClick={() => setError('')}>Close</button>
          </div>
        </Modal>
      )}
    </span>
  )
}
