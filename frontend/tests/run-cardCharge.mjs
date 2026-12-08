/**
 * Compile src/utils/cardCharge.ts and check it charges what the server does.
 *
 *   cd frontend && node tests/run-cardCharge.mjs
 */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const outDir = join(here, '.build')
mkdirSync(outDir, { recursive: true })
execFileSync(process.execPath, [
  join(here, '..', 'node_modules', 'esbuild', 'bin', 'esbuild'),
  join(here, '..', 'src', 'utils', 'cardCharge.ts'), '--format=esm', `--outfile=${join(outDir, 'cardCharge.mjs')}`,
], { stdio: 'inherit' })
const { cardChargeFor } = await import(pathToFileURL(join(outDir, 'cardCharge.mjs')).href)

const total = (amount, balance = '1000.00', percent = '3.5') => cardChargeFor(amount, balance, percent, 'Fee').charge
// The same amounts the server's tests use (app/utils/card_fee.card_charge).
assert.deepEqual(total('300.00'), { base_amount: '300.00', card_fee: '10.50', card_fee_percent: '3.5', card_fee_label: 'Fee', charge_amount: '310.50' })
assert.equal(total('200').charge_amount, '207.00')
assert.equal(total('100.50').card_fee, '3.52') // 3.5175 rounds half up
assert.equal(total('125').card_fee, '4.38') // 4.375
assert.equal(total('11.50', '1000', '2.9').card_fee, '0.33') // 0.3335
assert.equal(total('10', '1000', '0').charge_amount, '10.00')
assert.equal(total('999.99').charge_amount, '1034.99')

const check = (amount, balance = '1000.00') => cardChargeFor(amount, balance, '3.5', 'Fee')
assert.equal(check('1000.00').partial, false)
assert.equal(check('1000').partial, false)
assert.equal(check('400').partial, true)
assert.equal(check('400').problem, '')
assert.equal(check('1000.01').problem, 'Up to the balance, $1000.00')
assert.equal(check('0.99').problem, 'At least $1.00')
assert.equal(check('0').problem, 'At least $1.00')
for (const bad of ['', '10.005', 'abc', '-5', '1e3', ' . ']) assert.equal(check(bad).problem, 'Enter the amount in dollars and cents', bad)
assert.equal(check(' 25.5 ').problem, '')
assert.equal(check('0.60', '0.60').problem, '') // a balance under $1 is paid as it is
assert.equal(check('0.50', '0.60').problem, 'At least $0.60')
console.log('All card charge checks passed')
