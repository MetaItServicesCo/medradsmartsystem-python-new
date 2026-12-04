/**
 * Search the assets of an inspection batch, by one field or by all of them.
 *
 * Every word typed must appear in the chosen field(s), in any order and any
 * case (the same rule as the service request pickers): "welch 3400" finds a
 * Welch Allyn Probp 3400. An asset number also matches typed without its
 * spaces or punctuation, so "DCR01" finds "DCR 01".
 */
import { matchesEveryWord } from './pickerSearch'

export type BatchAssetSearchField = 'all' | 'asset' | 'make' | 'model' | 'modality' | 'sub_modality' | 'description' | 'serial'

export const BATCH_ASSET_SEARCH_FIELDS: { value: BatchAssetSearchField; label: string }[] = [
  { value: 'all', label: 'All fields' },
  { value: 'asset', label: 'Asset #' },
  { value: 'make', label: 'Make' },
  { value: 'model', label: 'Model' },
  { value: 'modality', label: 'Modality' },
  { value: 'sub_modality', label: 'Sub-modality' },
  { value: 'description', label: 'Description' },
  { value: 'serial', label: 'Serial number' },
]

export interface SearchableBatchAsset {
  asset_tag?: string | null
  part_number?: string | null
  make?: string | null
  model?: string | null
  modality_name?: string | null
  sub_modality_name?: string | null
  equipment_description?: string | null
  serial_number?: string | null
}

const fieldValues = (asset: SearchableBatchAsset, field: BatchAssetSearchField): Array<string | null | undefined> => {
  const byField: Record<Exclude<BatchAssetSearchField, 'all'>, Array<string | null | undefined>> = {
    // The Asset # column shows the asset tag, or the part number when there is no tag.
    asset: [asset.asset_tag, asset.part_number],
    make: [asset.make],
    model: [asset.model],
    modality: [asset.modality_name],
    sub_modality: [asset.sub_modality_name],
    description: [asset.equipment_description],
    serial: [asset.serial_number],
  }
  return field === 'all' ? Object.values(byField).flat() : (byField[field] ?? [])
}

const compact = (value: unknown) => String(value ?? '').toLowerCase().replace(/[^a-z0-9]/g, '')

export const batchAssetMatches = (asset: SearchableBatchAsset, field: BatchAssetSearchField, query: string): boolean => {
  const values = fieldValues(asset, field)
  if (matchesEveryWord(values, query)) return true
  const needle = compact(query)
  return needle.length > 0 && values.some(value => compact(value).includes(needle))
}
