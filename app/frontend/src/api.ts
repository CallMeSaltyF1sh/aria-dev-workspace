import type { components } from './generated/api'

export type Interval = components['schemas']['Interval']
export type FrameSettings = components['schemas']['FrameInput']
export type Study = components['schemas']['StudyInput']
export type Asset = components['schemas']['AssetOutput']
export type Folder = components['schemas']['FolderOutput']
export type Draft = components['schemas']['DraftOutput']
export type Frame = components['schemas']['FrameOutput']
export type Group = components['schemas']['FrameSetOutput']
export type FramePage = components['schemas']['FramePageOutput']
export type Job = components['schemas']['JobOutput']
export type Library = components['schemas']['LibraryOutput']
export type Deletion = components['schemas']['DeletionOutput']
export type ExportSummary = components['schemas']['AnnotationExportSummary']
export type ExportItem = components['schemas']['AnnotationExportItem']
export type ImportPreview = components['schemas']['AnnotationImportPreview']
export type ImportResult = components['schemas']['AnnotationImportResult']
export type VlmModelOption = components['schemas']['VlmModelOption']
export type VlmBatch = components['schemas']['VlmBatchOutput']
export type VlmConfig = components['schemas']['VlmConfigOutput']
export type PromptPreview = components['schemas']['PromptPreview'] & {
  example_coarse: string
  example_boundary: string
}
export type Prompt = components['schemas']['PromptOutput'] & {
  example_coarse: string
  example_boundary: string
}
export type PromptSummary = components['schemas']['PromptSummary']
export interface VlmPromptPreview {
  mode: 'slide' | 'two_stage'
  prompt_id: string
  prompt_name: string
  prompt_hash: string
  garment: string
  stages: {
    key: string
    title: string
    meta: string
    text: string
  }[]
}
export type PromptInput = components['schemas']['PromptInput']
export type VlmSettings = components['schemas']['VlmInput']
export type VlmRunSummary = components['schemas']['VlmRunSummary']
export type VlmRunListItem = components['schemas']['VlmRunListItem']
export type VlmRun = components['schemas']['VlmRunOutput']
export type VrsFile = components['schemas']['VrsFileOutput']
export type VrsSettings = components['schemas']['VrsConvertInput']

export async function api<T>(
  path: string,
  method = 'GET',
  body?: unknown,
): Promise<T> {
  const response = await fetch('/api' + path, {
    method,
    headers:
      body === undefined || body instanceof FormData
        ? undefined
        : { 'Content-Type': 'application/json' },
    body:
      body instanceof FormData
        ? body
        : body === undefined
          ? undefined
          : JSON.stringify(body),
  })
  if (!response.ok) {
    const value = await response
      .json()
      .catch(() => ({ detail: response.statusText }))
    throw new Error(
      typeof value.detail === 'string'
        ? value.detail
        : JSON.stringify(value.detail),
    )
  }
  return response.json()
}
/** Save an attachment response under its Content-Disposition name. */
export async function downloadFile(
  url: string,
  fallbackName: string,
  init?: RequestInit,
  preferredName?: string,
) {
  const response = await fetch(url, init)
  if (!response.ok) {
    const value = await response.json()
    throw new Error(value.detail || 'Export failed.')
  }
  const blob = await response.blob()
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  const disposition = response.headers.get('Content-Disposition') || ''
  const utf8Name = disposition.match(/filename\*=UTF-8''([^;]+)/)?.[1]
  link.download =
    preferredName ||
    (utf8Name
      ? decodeURIComponent(utf8Name)
      : disposition.match(/filename="([^"]+)"/)?.[1] || fallbackName)
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 10000)
}
export const time = (ms: number, precision = 1) =>
  `${Math.floor(ms / 60000)
    .toString()
    .padStart(
      2,
      '0',
    )}:${((ms % 60000) / 1000).toFixed(precision).padStart(precision ? 3 + precision : 2, '0')}`

export const GARMENTS = [
  { id: 'G1', label: 'G1 · Shirt (7 buttons)', prompt: 'button-up shirt' },
  { id: 'G2', label: 'G2 · Jacket (zipper)', prompt: 'zip-up jacket' },
  { id: 'G3', label: 'G3 · T-shirt', prompt: 'short-sleeve T-shirt' },
  {
    id: 'G4',
    label: 'G4 · Cardigan (tie-front)',
    prompt: 'tie-front cardigan',
  },
  { id: 'G5', label: 'G5 · Coat (belted)', prompt: 'belted coat' },
] as const

export type GarmentId = (typeof GARMENTS)[number]['id']

export function garmentBadge(value: string) {
  const match = GARMENTS.find((g) => g.id === value)
  return match ? `${match.id} (${match.prompt})` : value
}

/** Return a supported VLM garment ID (G1-G5) from study metadata, or empty if unset/legacy. */
export function inferenceGarment(value: unknown): VlmSettings['garment'] {
  return GARMENTS.some((g) => g.id === value) ? (value as GarmentId) : ''
}
