/**
 * Compile src/utils/invoiceRefunds.ts and refundDestination.ts and check them.
 *
 *   cd frontend && node tests/run-invoiceRefunds.mjs
 */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const outDir = join(here, '.build')
mkdirSync(outDir, { recursive: true })
for (const name of ['invoiceRefunds', 'refundDestination']) {
  execFileSync(process.execPath, [
    join(here, '..', 'node_modules', 'esbuild', 'bin', 'esbuild'),
    join(here, '..', 'src', 'utils', `${name}.ts`), '--format=esm', `--outfile=${join(outDir, `${name}.mjs`)}`,
  ], { stdio: 'inherit' })
}
const { invoiceStatus, netPaid, refundLines } = await import(pathToFileURL(join(outDir, 'invoiceRefunds.mjs')).href)
const { refundGoesToCard } = await import(pathToFileURL(join(outDir, 'refundDestination.mjs')).href)

const money = value => `$${value.toFixed(2)}`
const paid = { amount_paid: '3081.07', status: 'paid' }
const partly = { ...paid, refunded_amount: '226.88', refund_status: 'partially_refunded' }

// Without a refund nothing changes.
assert.deepEqual(refundLines({ ...paid, refunded_amount: '0', refund_status: 'none', refunds: [] }, money), [])
assert.equal(invoiceStatus(paid), 'paid')
assert.equal(netPaid(paid), 3081.07)

assert.equal(netPaid(partly), 2854.19)
assert.equal(invoiceStatus(partly), 'partially_refunded')
assert.equal(invoiceStatus({ ...partly, refund_status: 'refunded' }), 'refunded')
assert.equal(invoiceStatus({ ...partly, status: 'cancelled' }), 'cancelled')
assert.deepEqual(refundLines(partly, money), [['Refunded', '-$226.88'], ['Net paid', '$2854.19']])
assert.deepEqual(
  refundLines({ ...partly, refunds: [{ refunded_at: '2026-12-07T15:00:00', amount: '226.88', method: 'card' }] }, money),
  [['Refunded 12/07/2026 (card)', '-$226.88'], ['Net paid', '$2854.19']],
)

// Where a refund goes: the card, unless the invoice was also paid offline and that is what is picked.
const entry = (amount, is_square, transaction_type = 'payment') => ({ amount, is_square, transaction_type })
assert.equal(refundGoesToCard([entry(100, false)], ''), false)
assert.equal(refundGoesToCard([entry(100, true)], 'cheque'), true)
assert.equal(refundGoesToCard([entry(60, true), entry(40, false)], 'cheque'), false)
assert.equal(refundGoesToCard([entry(60, true), entry(40, false)], ''), true)
assert.equal(refundGoesToCard([entry(60, true), entry(40, false), entry(60, true, 'refund')], ''), false)
console.log('All invoice refund checks passed')
