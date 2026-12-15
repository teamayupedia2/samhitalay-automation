// node test_gloss.mjs : tests of the pure helpers of the Glossary screen
import assert from 'node:assert/strict'
import {findRefs, mergeTranslations, meaningsOf, asList, devOnly} from './src/glossLib.js'

const d = {lemma: 'अंगलोड्यम्', entry: {vyakhya: [{text: 'see कलोड्यम् ॥'}]}}
assert.deepEqual(findRefs(d).map((x) => x.target), ['कलोड्यम्'])                              // the screenshot's case
assert.deepEqual(findRefs({lemma: 'क', entry: {vyakhya: [{text: 'देखें अंगलोड्यम् ।'}]}}).map((x) => x.target), ['अंगलोड्यम्'])
assert.deepEqual(findRefs({lemma: 'क', entry: {note: 'See: कलोड्यम्, also सोमः'}}).map((x) => x.target), ['कलोड्यम्'])
assert.deepEqual(findRefs({lemma: 'क', entry: {vyakhya: [{text: 'द्र. पारदः ॥ द्र. पारदः'}]}}).map((x) => x.target), ['पारदः'])   // once
assert.deepEqual(findRefs({lemma: 'कलोड्यम्', entry: {vyakhya: [{text: 'see कलोड्यम्'}]}}), [])          // never itself
assert.deepEqual(findRefs({lemma: 'क', entry: {vyakhya: [{text: 'foresee कलोड्यम्'}]}}), [])             // "see" inside a word is not a pointer
assert.deepEqual(findRefs({lemma: 'क', entry: {vyakhya: [{text: 'a plant, see 12'}]}}), [])
assert.deepEqual(findRefs({}), [])

assert.deepEqual(asList('a, b;c'), ['a', 'b', 'c'])
assert.deepEqual(mergeTranslations({en: 'tree', hi: ''}, {en: ['Tree', 'plant'], hi: ['पेड़'], mr: ['झाड']}), {en: 'tree, plant', hi: 'पेड़', mr: 'झाड'})
assert.deepEqual(mergeTranslations({en: 'x'}, null), {en: 'x'})
assert.deepEqual(meaningsOf({translations: {en: ['a']}, senses: [{translations: {en: ['A', 'b'], hi: ['क']}}]}), {en: ['a', 'b'], hi: ['क']})
assert.deepEqual(meaningsOf({senses: [{translations: {en: 'x, y'}}]}), {en: ['x', 'y']})
assert.equal(devOnly('कलोड्यम् ॥ 12'), 'कलोड्यम्')
console.log('test_gloss ok')
