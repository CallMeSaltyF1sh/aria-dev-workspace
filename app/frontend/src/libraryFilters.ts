import type { Asset, VrsFile } from './api'

export function filterAssets(
  assets: Asset[],
  params: URLSearchParams,
): Asset[] {
  const folder = params.get('folder') || ''
  const query = (params.get('q') || '').trim().toLowerCase()
  const format = params.get('format') || ''
  const media = params.get('media') || ''
  const annotation = params.get('annotation') || ''
  if (format === '.vrs') return []
  return assets
    .filter((asset) => {
      if (folder && asset.folder_id !== folder) return false
      const searchable =
        `${asset.display_path || ''} ${asset.path}`.toLowerCase()
      if (query && !searchable.includes(query)) return false
      if (format && !asset.path.toLowerCase().endsWith(format)) return false
      if (media && asset.info.status !== media) return false
      if (annotation && asset.annotation !== annotation) return false
      return true
    })
    .sort((a, b) =>
      params.get('sort') === 'duration'
        ? (b.info.duration_ms || 0) - (a.info.duration_ms || 0)
        : (a.display_path || a.path).localeCompare(b.display_path || b.path),
    )
}

export function filterVrsFiles(
  vrsFiles: VrsFile[],
  params: URLSearchParams,
): VrsFile[] {
  const folder = params.get('folder') || ''
  const query = (params.get('q') || '').trim().toLowerCase()
  const format = params.get('format') || ''
  const media = params.get('media') || ''
  const annotation = params.get('annotation') || ''
  if (format === '.mp4') return []
  if (media || annotation) return []
  return vrsFiles
    .filter((file) => {
      if (folder && file.folder_id !== folder) return false
      const searchable =
        `${file.relative_path || ''} ${file.name} ${file.path || ''}`.toLowerCase()
      if (query && !searchable.includes(query)) return false
      return true
    })
    .sort((a, b) =>
      (a.relative_path || a.name).localeCompare(b.relative_path || b.name),
    )
}
