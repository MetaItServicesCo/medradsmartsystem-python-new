/**
 * Compile src/utils/quotationTotals.ts and check it prices a quotation as the server does.
 *
 *   cd frontend && node tests/run-quotationTotals.mjs [cases.json]
 *
 * With a file, also writes what it computed for each case beside it, for the
 * server's own function to compare (backend: app/utils/service_tax.quotation_tax).
 */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const outDir = join(here, '.build')
mkdirSync(outDir, { recursive: true })
execFileSync(process.execPath, [
  join(here, '..', 'node_modules', 'esbuild', 'bin', 'esbuild'),
  join(here, '..', 'src', 'utils', 'quotationTotals.ts'), '--format=esm', `--outfile=${join(outDir, 'quotationTotals.mjs')}`,
], { stdio: 'inherit' })
const { quotationTotals } = await import(pathToFileURL(join(outDir, 'quotationTotals.mjs')).href)

const part = (quantity, unit_price) => ({ item_type: 'part', quantity, unit_price })
const labor = (quantity, unit_price) => ({ item_type: 'labor', quantity, unit_price })
// The server's test: part 2 x $100 taxed ($16.50), labor $50 not.
assert.deepEqual(quotationTotals([part(2, '100.00'), labor(1, '50')], false), { subtotal: 25000, tax: 1650, total: 26650 })
assert.deepEqual(quotationTotals([part(2, '100.00'), labor(1, '50')], true), { subtotal: 25000, tax: 0, total: 25000 })
assert.equal(quotationTotals([part('1.5', '33.33')], true).subtotal, 5000) // 49.995 rounds half up
assert.equal(quotationTotals([part(1, '6.06')], false).tax, 50) // 0.49995 rounds half up
assert.equal(quotationTotals([part(1, '0.06')], false).tax, 0) // 0.00495
assert.equal(quotationTotals([{ item_type: 'other', quantity: 1, unit_price: '450' }], false).tax, 3713) // $37.13, as service_tax says
// A type of its own is taxed as "other" is; "LABOR" in any case is labor (the server's test).
assert.deepEqual(quotationTotals([
  { item_type: 'PM', quantity: 1, unit_price: '100' },
  { item_type: 'Test', quantity: 1, unit_price: '100' },
  { item_type: ' LABOR', quantity: 1, unit_price: '100' },
], false), { subtotal: 30000, tax: 1650, total: 31650 })
// A line staff marked no tax is not taxed; labor never is, marked or not (the server's test).
assert.deepEqual(quotationTotals([
  { item_type: 'part', quantity: 1, unit_price: '100' },
  { item_type: 'other', quantity: 1, unit_price: '100', no_tax: true },
  { item_type: 'labor', quantity: 1, unit_price: '100', no_tax: true },
], false), { subtotal: 30000, tax: 825, total: 30825 })

const file = process.argv[2]
if (file) {
  const cases = JSON.parse(readFileSync(file, 'utf8'))
  writeFileSync(`${file}.screen.json`, JSON.stringify(cases.map(lines => quotationTotals(lines, false))))
}
console.log('quotationTotals: all passed')
