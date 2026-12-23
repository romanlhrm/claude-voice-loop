// E5 (review C K4): the shipped extractSpoken of the add-on under test, never a copy of the scrub.
// bun evals/spoken.ts <addon folder> <answers.json> <out.json>: reads a JSON array of answers, writes a JSON array of
// extractSpoken(answer, phrases).text, with the phrases of the phrases.json next to that add-on folder (as the add-on reads it).
import { readFileSync, writeFileSync } from 'fs'
import { join } from 'path'
const [addon, inFile, outFile] = process.argv.slice(2)
const { extractSpoken } = await import(join(addon, 'hooks', 'core.ts'))
const raw = JSON.parse(readFileSync(join(addon, '..', 'phrases.json'), 'utf8'))
const phrases = Object.values(raw).flatMap((v) => (Array.isArray(v) ? v : [])).filter((x) => typeof x === 'string' && x.trim() !== '')
const answers: string[] = JSON.parse(readFileSync(inFile, 'utf8'))
writeFileSync(outFile, JSON.stringify(answers.map((a) => extractSpoken(a, phrases).text)))
