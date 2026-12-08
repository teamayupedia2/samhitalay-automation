import assert from 'node:assert/strict'
import {placeMarks, relocate, devNum} from './lib/footnotes.js'

const text = 'हतो हन्ति बद्धः खेचरतां धत्ते'
const notes = [
  {_key: 'a', target: 'mula', offset: 'हतो हन्ति बद्धः'.length, anchor: 'हतो हन्ति बद्धः', mark: 1, text: 'दत्ते'},
  {_key: 'b', target: 'tika', offset: 3, anchor: 'abc', mark: 2, text: 'other field'},
  {_key: 'c', target: 'mula', offset: text.length, anchor: 'खेचरतां धत्ते', mark: 3, text: 'end'},
]
const parts = placeMarks(text, notes, 'mula')
assert.deepEqual(parts.map((p) => (typeof p === 'string' ? p : '#' + p.mark)), ['हतो हन्ति बद्धः', '#1', ' खेचरतां धत्ते', '#3'])
assert.equal(parts.filter((p) => typeof p === 'string').join(''), text)               // nothing lost or doubled
assert.deepEqual(placeMarks('', notes, 'mula').filter((p) => typeof p !== 'string').length, 2)
// edit: text before the mark grows, the mark stays after "बद्धः"
const edited = 'अथ हतो हन्ति बद्धः खेचरतां धत्ते'
const r = relocate(edited, notes, 'mula')
assert.equal(r.length, 2)
assert.equal(edited.slice(0, r[0].offset).endsWith('बद्धः'), true)
assert.equal(r[1].offset, edited.length)
// anchor gone -> the mark is kept inside the text, never beyond its end
assert.ok(relocate('x', notes, 'mula').every((x) => x.offset <= 1))
assert.equal(devNum(12), '१२')
console.log('footnotes tests passed')
