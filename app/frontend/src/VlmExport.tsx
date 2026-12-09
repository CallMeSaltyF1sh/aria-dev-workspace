import { useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { IconChevronDown, IconDownload } from '@tabler/icons-react'
import { downloadFile } from './api'
import styles from './VlmExport.module.css'

/** CSV/JSON download of VLM phases for comparison with annotations.
 * `runs`: "<asset_id>/<run_id>" refs; omitted exports every saved run.
 * `scope`: optional muted note on what will be exported, e.g. "3 selected".
 * `emphasized`: highlight trigger when exporting an explicit subset. */
export function VlmExport({
  runs,
  batchId,
  disabled = false,
  scope,
  emphasized = false,
}: {
  runs?: string[]
  batchId?: string
  disabled?: boolean
  scope?: string
  emphasized?: boolean
}) {
  const [busy, setBusy] = useState<'csv' | 'json' | null>(null)
  const [error, setError] = useState('')
  const download = async (format: 'csv' | 'json') => {
    setBusy(format)
    setError('')
    try {
      await downloadFile(
        '/api/vlm/export?format=' +
          format +
          (batchId ? '&batch_id=' + encodeURIComponent(batchId) : '') +
          (runs || []).map((r) => '&run=' + encodeURIComponent(r)).join(''),
        'vlm.' + (batchId && format === 'json' ? 'zip' : format),
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }
  return (
    <span className={styles.wrap}>
      <Menu.Root>
        <Menu.Trigger asChild>
          <button
            type="button"
            data-dropdown-trigger=""
            className={`${styles.trigger}${emphasized ? ' primary' : ''}`}
            disabled={disabled || busy !== null}
            aria-label={
              scope ? `Export VLM phases (${scope})` : 'Export VLM phases'
            }
          >
            <IconDownload size={15} stroke={1.75} aria-hidden />
            {busy ? (
              <span>Exporting {busy.toUpperCase()}…</span>
            ) : (
              <>
                <span>Export</span>
                {scope && <span className={styles.scope}>({scope})</span>}
              </>
            )}
            <IconChevronDown
              size={14}
              stroke={1.75}
              className={styles.chevron}
              data-dropdown-chevron=""
              aria-hidden
            />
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
              {scope ? `Export ${scope}` : 'Export current run'}
            </Menu.Label>
            <Menu.Separator className={styles.separator} />
            {(['csv', 'json'] as const).map((format) => (
              <Menu.Item
                key={format}
                className={styles.menuItem}
                disabled={disabled || busy !== null}
                onSelect={() => void download(format)}
              >
                <span>
                  {batchId
                    ? format === 'csv'
                      ? 'Merged CSV'
                      : 'Separate JSON files (ZIP)'
                    : `Download as ${format.toUpperCase()}`}
                </span>
                <span className={styles.ext}>
                  .{batchId && format === 'json' ? 'zip' : format}
                </span>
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
