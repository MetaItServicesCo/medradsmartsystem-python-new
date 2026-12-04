/**
 * Checks for the inspection batch asset search.
 *
 *   cd frontend && node tests/run-batchAssetSearch.mjs
 */
import { BATCH_ASSET_SEARCH_FIELDS, batchAssetMatches } from './.build/batchAssetSearch.mjs'

let failures = 0
const ok = (label, condition, detail = '') => {
  console.log(`${condition ? 'PASS' : 'FAIL'}  ${label}${detail ? `  ${detail}` : ''}`)
  if (!condition) failures += 1
}

// The rows of a real batch (DM Clinical Research).
const bp = { asset_tag: 'DCR 01', part_number: null, make: 'Welch Allyn', model: 'Probp 3400 Series', modality_name: 'PATIENT MONITORING', sub_modality_name: 'MAGM', equipment_description: 'BP Monitor', serial_number: '100089983819' }
const scale = { asset_tag: 'DCR 06.', make: 'Bridge power', model: 'BPM040S12F07', modality_name: 'LAB', sub_modality_name: 'Small scale', equipment_description: 'Patient Scale', serial_number: 'F92005894' }
const fridge = { asset_tag: null, part_number: 'PN-08', make: 'PHCBI', model: 'PR-L5181GW-PA', modality_name: 'PATIENT SUPPORT', sub_modality_name: 'Refrigerator', equipment_description: 'Refrigerator', serial_number: '231000019' }
const all = [bp, scale, fridge]
const find = (field, query) => all.filter(asset => batchAssetMatches(asset, field, query))

ok('the field list is the one asked for', BATCH_ASSET_SEARCH_FIELDS.map(f => f.label).join('|') === 'All fields|Asset #|Make|Model|Modality|Sub-modality|Description|Serial number')
ok('an empty search shows every asset', find('all', '').length === 3 && find('serial', '   ').length === 3)
ok('all fields: one word, any case', find('all', 'welch').length === 1 && find('all', 'REFRIGERATOR')[0] === fridge)
ok('all fields: words across fields, in any order', find('all', '3400 welch')[0] === bp && find('all', 'lab scale').length === 1)
ok('all fields: every word must match', find('all', 'welch refrigerator').length === 0)
ok('asset #: by tag, with or without its space', find('asset', 'dcr 01')[0] === bp && find('asset', 'DCR01')[0] === bp && find('asset', 'dcr').length === 2)
ok('asset #: by part number when there is no tag', find('asset', 'pn-08')[0] === fridge && find('asset', 'pn08')[0] === fridge)
ok('make', find('make', 'phcbi')[0] === fridge && find('make', 'allyn')[0] === bp && find('make', 'scale').length === 0)
ok('model', find('model', 'bpm040')[0] === scale && find('model', 'pr-l5181gw')[0] === fridge && find('model', 'welch').length === 0)
ok('modality', find('modality', 'patient').length === 2 && find('modality', 'lab')[0] === scale && find('modality', 'magm').length === 0)
ok('sub-modality', find('sub_modality', 'magm')[0] === bp && find('sub_modality', 'small')[0] === scale && find('sub_modality', 'lab').length === 0)
ok('description', find('description', 'bp monitor')[0] === bp && find('description', 'patient scale')[0] === scale && find('description', 'phcbi').length === 0)
ok('serial number: whole or part', find('serial', '100089983819')[0] === bp && find('serial', '231000')[0] === fridge && find('serial', 'f9200')[0] === scale)
ok('a field search does not match other fields', find('serial', 'welch').length === 0 && find('asset', '231000019').length === 0)
ok('missing values never match', !batchAssetMatches({ make: null }, 'make', 'null') && !batchAssetMatches({}, 'serial', 'undefined'))
ok('punctuation alone filters nothing', find('all', ' - ').length === 3)

console.log(failures ? `${failures} failed` : 'All batch asset search checks passed')
process.exit(failures ? 1 : 0)
