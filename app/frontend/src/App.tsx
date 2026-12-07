import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  IconFolders,
  IconFileText,
  IconChecklist,
  IconChartBar,
  IconVideo,
  IconTransform,
} from '@tabler/icons-react'
import { api, type Library, type VrsFile } from './api'
import { LibraryPage } from './Library'
import { DetailPage } from './Detail'
import { PromptPage } from './PromptLibrary'
import { BatchDetail } from './VlmBatch'
import { TasksPage } from './VlmTasks'
import { VrsPage } from './VrsConvert'
import styles from './App.module.css'

export function App() {
  useEffect(() => {
    const pointer = () => {
      document.documentElement.dataset.inputModality = 'pointer'
    }
    const keyboard = (event: KeyboardEvent) => {
      if (!['Shift', 'Control', 'Alt', 'Meta'].includes(event.key))
        document.documentElement.dataset.inputModality = 'keyboard'
    }
    document.addEventListener('pointerdown', pointer, true)
    document.addEventListener('keydown', keyboard, true)
    return () => {
      document.removeEventListener('pointerdown', pointer, true)
      document.removeEventListener('keydown', keyboard, true)
      delete document.documentElement.dataset.inputModality
    }
  }, [])
  const location = useLocation()
  const client = useQueryClient()
  const [scanError, setScanError] = useState('')
  const library = useQuery({
    queryKey: ['library'],
    queryFn: () => api<Library>('/library'),
  })
  const vrs = useQuery({
    queryKey: ['vrs'],
    queryFn: () => api<VrsFile[]>('/vrs'),
    staleTime: 5000,
  })
  const vrsWaiting = vrs.data?.filter((file) => !file.mp4_exists).length ?? 0
  const vrsBusy =
    vrs.data?.some((file) =>
      ['queued', 'running'].includes(file.job?.status || ''),
    ) ?? false
  const scan = async () => {
    setScanError('')
    try {
      client.setQueryData(['library'], await api<Library>('/scan', 'POST'))
      void client.invalidateQueries({ queryKey: ['vrs'] })
    } catch (error) {
      setScanError((error as Error).message)
    }
  }
  const assetId = location.pathname.match(/^\/data\/([^/]+)/)?.[1]
  const navigation = [
    ['/data', 'Data Library', IconFolders],
    ['/vrs', 'VRS → MP4', IconTransform],
    ['/prompts', 'Prompt Library', IconFileText],
    ['/tasks', 'VLM Tasks', IconChecklist],
    ['/evaluation', 'Evaluation', IconChartBar],
  ] as const
  return (
    <div className={styles.shell}>
      <aside className={styles.sidebar}>
        <Link to="/data" className={styles.brand}>
          <IconVideo size={20} />
          Dev Workspace
        </Link>
        <nav>
          {navigation.map(([path, label, Icon]) => (
            <Link
              key={path}
              to={path}
              className={
                location.pathname.startsWith(path) ||
                (path === '/data' && location.pathname === '/')
                  ? styles.active
                  : ''
              }
            >
              <Icon size={18} />
              <span>{label}</span>
              {path === '/vrs' && (vrsBusy || vrsWaiting > 0) && (
                <small className={styles.navBadge}>
                  {vrsBusy ? '…' : vrsWaiting}
                </small>
              )}
            </Link>
          ))}
        </nav>
        <span className={styles.local}>Local workspace</span>
      </aside>
      <main>
        <header className={styles.topbar}>
          <span>
            Workspace /{' '}
            {assetId
              ? 'Video detail'
              : navigation.find(([path]) =>
                  location.pathname.startsWith(path),
                )?.[1] || 'Data Library'}
          </span>
          <span className="badge">Local files</span>
        </header>
        <div className={styles.page}>
          {scanError && (
            <p role="alert" className="error">
              {scanError}
            </p>
          )}
          {library.isPending ? (
            <p>Loading recordings…</p>
          ) : library.isError ? (
            <p role="alert">{library.error.message}</p>
          ) : assetId ? (
            <DetailPage
              key={assetId}
              assetId={assetId}
              library={library.data}
            />
          ) : location.pathname === '/data' || location.pathname === '/' ? (
            <LibraryPage library={library.data} scan={scan} />
          ) : location.pathname.startsWith('/vrs') ? (
            <VrsPage />
          ) : location.pathname.startsWith('/prompts') ? (
            <PromptPage />
          ) : location.pathname.startsWith('/tasks/') ? (
            <BatchDetail id={location.pathname.split('/')[2]} />
          ) : location.pathname.startsWith('/tasks') ? (
            <TasksPage />
          ) : (
            <>
              <h1>
                {
                  navigation.find(([path]) =>
                    location.pathname.startsWith(path),
                  )?.[1]
                }
              </h1>
              <div className="card empty">
                This module is planned for the next development phase.
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  )
}
