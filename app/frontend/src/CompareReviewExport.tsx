import { useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { IconChevronDown, IconDownload } from '@tabler/icons-react'
import { downloadFile } from './api'
import type { ComparisonInput } from './CompareHistory'
import styles from './VlmExport.module.css'

export function CompareReviewExport({
  snapshot,
  comparisonId,
  disabled,
}: {
  snapshot: ComparisonInput
  comparisonId: string
  disabled: boolean
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const download = async (format: 'json' | 'csv') => {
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
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className={styles.wrap}>
      <Menu.Root>
        <Menu.Trigger asChild>
          <button disabled={disabled || busy} data-dropdown-trigger="">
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
              All current notes · includes unsaved edits
            </Menu.Label>
            {(['csv', 'json'] as const).map((format) => (
              <Menu.Item
                className={styles.menuItem}
                key={format}
                onSelect={() => void download(format)}
              >
                Download {format.toUpperCase()}
              </Menu.Item>
            ))}
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
      {error && (
        <span className={styles.error} role="alert">
          {error}
        </span>
      )}
    </span>
  )
}
