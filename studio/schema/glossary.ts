import {defineType, defineField, defineArrayMember} from 'sanity'

/**
 * Glossary schema for Sanity (FREE-plan friendly).
 *
 * One DOCUMENT = one alphabetical PAGE holding up to ~80 terms:  glossary-<hex of letter>-<page>
 * (default 250 terms/page: 20 lakh terms -> ~8,050 documents; the free cap is 10,000 INCLUDING drafts).
 * No dynamic keys anywhere (translations are [{lang, words}]) so the "unique attributes" limit stays tiny.
 *
 * Field names match `python sanskrit_glossary.py to-sanity` / `from-sanity`. Do not rename them.
 */

const LANGS = ['sa', 'en', 'hi', 'mr', 'gu', 'bn', 'ta', 'te', 'kn', 'ml', 'pa', 'or', 'ne', 'ur', 'de', 'fr', 'la', 'ru', 'cs']
const LINGA = ['masculine', 'feminine', 'neuter', 'any']
const POS = ['noun', 'pronoun', 'adjective', 'numeral', 'verb', 'participle', 'indeclinable', 'upasarga', 'nipata', 'dhatu', 'compound', 'prefix', 'suffix', 'other']

export const translationItem = defineType({
  name: 'translationItem',
  title: 'Translation',
  type: 'object',
  fields: [
    defineField({name: 'lang', title: 'Language', type: 'string', options: {list: LANGS}}),
    defineField({name: 'words', title: 'Meaning(s)', type: 'array', of: [{type: 'string'}]}),
  ],
  preview: {
    select: {title: 'lang', words: 'words'},
    prepare: ({title, words}) => ({title, subtitle: (words || []).join('; ')}),
  },
})

export const textBlock = defineType({
  name: 'textBlock',
  title: 'Text block',
  type: 'object',
  fields: [
    defineField({name: 'text', type: 'text', rows: 3}),
    defineField({name: 'type', title: 'Type (yaugika / rudha / yogarudha)', type: 'string'}),
    defineField({name: 'author', type: 'string'}),
    defineField({name: 'source', type: 'string'}),
    defineField({name: 'lang', type: 'string'}),
    defineField({name: 'url', type: 'url'}),
    defineField({name: 'license', type: 'string'}),
    defineField({name: 'ref', title: 'Source reference (CDSL L-number, page, homonym)', type: 'string'}),
  ],
  preview: {select: {title: 'text', subtitle: 'source'}},
})

export const exampleItem = defineType({
  name: 'exampleItem',
  title: 'Example',
  type: 'object',
  fields: [
    defineField({name: 'text', type: 'text', rows: 2}),
    defineField({name: 'source', type: 'string'}),
    defineField({name: 'translations', type: 'array', of: [{type: 'translationItem'}]}),
  ],
  preview: {select: {title: 'text'}},
})

export const dhatuItem = defineType({
  name: 'dhatuItem',
  title: 'Mula dhatu',
  type: 'object',
  fields: [
    defineField({name: 'root', title: 'Root (दिव्)', type: 'string'}),
    defineField({name: 'roman', title: 'IAST', type: 'string'}),
    defineField({name: 'gana', type: 'string'}),
    defineField({name: 'pada', type: 'string'}),
    defineField({name: 'pratyaya', type: 'string'}),
    defineField({name: 'upasarga', type: 'string'}),
    defineField({name: 'artha', title: 'Dhatu artha', type: 'text', rows: 2}),
    defineField({name: 'source', type: 'string'}),
  ],
  preview: {select: {title: 'root', subtitle: 'gana'}},
})

export const glossarySense = defineType({
  name: 'glossarySense',
  title: 'Artha (meaning)',
  type: 'object',
  fields: [
    defineField({name: 'artha', title: 'Artha (Sanskrit)', type: 'string'}),
    defineField({name: 'domain', type: 'string'}),
    defineField({name: 'source', type: 'string'}),
    defineField({name: 'translations', type: 'array', of: [{type: 'translationItem'}]}),
    defineField({name: 'examples', type: 'array', of: [{type: 'exampleItem'}]}),
    defineField({name: 'ref', title: 'Source reference (CDSL L-number, page, homonym)', type: 'string'}),
  ],
  preview: {select: {title: 'artha', subtitle: 'domain'}},
})

export const formItem = defineType({
  name: 'formItem',
  title: 'Form (rupa)',
  type: 'object',
  fields: [
    defineField({name: 'form', title: 'Form (देवाः)', type: 'string'}),
    defineField({name: 'roman', type: 'string'}),
    defineField({name: 'vibhakti', type: 'number', validation: (r) => r.min(1).max(8)}),
    defineField({name: 'vibhaktiName', type: 'string'}),
    defineField({name: 'vachana', type: 'string', options: {list: ['eka', 'dvi', 'bahu']}}),
    defineField({name: 'vachanaName', type: 'string'}),
    defineField({name: 'linga', type: 'string', options: {list: LINGA}}),
    defineField({name: 'pos', type: 'string'}),
    defineField({name: 'category', type: 'string'}),
    defineField({name: 'pratipadika', type: 'string'}),
    defineField({name: 'anta', type: 'string'}),
    defineField({name: 'lakara', type: 'string'}),
    defineField({name: 'purusha', type: 'string'}),
    defineField({name: 'pada', type: 'string'}),
    defineField({name: 'note', type: 'string'}),
    defineField({name: 'source', type: 'string'}),
  ],
  preview: {
    select: {title: 'form', v: 'vibhaktiName', n: 'vachana', l: 'linga'},
    prepare: ({title, v, n, l}) => ({title, subtitle: [v, n, l].filter(Boolean).join(' · ')}),
  },
})

export const referenceItem = defineType({
  name: 'referenceItem',
  title: 'Reference (link to Samhitalaya verse)',
  type: 'object',
  fields: [
    defineField({name: 'work', title: 'Work code (CS, SS, AH ...)', type: 'string'}),
    defineField({name: 'shlokaId', title: 'Shloka ID (CS-1-1-1)', type: 'string'}),
    defineField({name: 'citation', title: 'Citation (Ch. Su. 1/1)', type: 'string'}),
    defineField({name: 'role', title: 'Role (definition / usage / synonym)', type: 'string'}),
    defineField({name: 'url', type: 'url'}),
    defineField({name: 'verse', title: 'Verse text (ONLY if the verse is not in Samhitalaya)', type: 'text', rows: 3}),
    defineField({name: 'note', type: 'text', rows: 2}),
  ],
  preview: {select: {title: 'citation', subtitle: 'shlokaId'}},
})

export const synonymItem = defineType({
  name: 'synonymItem',
  title: 'Synonym (paryaya)',
  type: 'object',
  fields: [
    defineField({name: 'word', title: 'Word', type: 'string'}),
    defineField({name: 'roman', type: 'string'}),
    defineField({name: 'source', type: 'string'}),
    defineField({name: 'shlokaId', title: 'Shloka ID', type: 'string'}),
    defineField({name: 'citation', type: 'string'}),
    defineField({name: 'note', type: 'string'}),
    defineField({name: 'ref', title: 'Source reference (CDSL L-number, page, homonym)', type: 'string'}),
  ],
  preview: {select: {title: 'word', subtitle: 'citation'}},
})

export const glossaryGrammar = defineType({
  name: 'glossaryGrammar',
  title: 'Grammar',
  type: 'object',
  fields: [
    defineField({name: 'linga', type: 'string', options: {list: LINGA}}),
    defineField({name: 'anta', title: 'Anta (akaranta ...)', type: 'string'}),
    defineField({name: 'pratipadika', type: 'string'}),
    defineField({name: 'paradigm', title: 'Paradigm (a-masc ...)', type: 'string'}),
    defineField({name: 'autoForms', title: 'Generate forms from paradigm', type: 'boolean'}),
    defineField({name: 'notes', type: 'string'}),
  ],
})

export const glossaryEntry = defineType({
  name: 'glossaryEntry',
  title: 'Term',
  type: 'object',
  fields: [
    defineField({name: 'entryId', title: 'Entry ID', type: 'string', readOnly: true}),
    defineField({name: 'lemma', title: 'Lemma (देव)', type: 'string', validation: (r) => r.required()}),
    defineField({name: 'lemmaRoman', title: 'IAST', type: 'string'}),
    defineField({name: 'altSpellings', type: 'array', of: [{type: 'string'}]}),
    defineField({name: 'pos', title: 'Part of speech', type: 'string', options: {list: POS}}),
    defineField({name: 'status', type: 'string', options: {list: ['draft', 'reviewed', 'published', 'imported']}}),
    defineField({name: 'grammar', type: 'glossaryGrammar'}),
    defineField({name: 'mulaDhatu', title: 'Mula dhatu', type: 'array', of: [{type: 'dhatuItem'}]}),
    defineField({name: 'vyutpatti', title: 'Vyutpatti', type: 'array', of: [{type: 'textBlock'}]}),
    defineField({name: 'nirukti', title: 'Nirukti', type: 'array', of: [{type: 'textBlock'}]}),
    defineField({name: 'vyakhya', title: 'Vyakhya', type: 'array', of: [{type: 'textBlock'}]}),
    defineField({name: 'senses', title: 'Artha (meanings)', type: 'array', of: [{type: 'glossarySense'}]}),
    defineField({name: 'translations', title: 'Translations', type: 'array', of: [{type: 'translationItem'}]}),
    defineField({name: 'synonyms', title: 'Synonyms (paryaya)', type: 'array', of: [{type: 'synonymItem'}]}),
    defineField({
      name: 'forms',
      title: 'Stored forms (irregular / overrides - regular forms are generated)',
      type: 'array',
      of: [{type: 'formItem'}],
    }),
    defineField({name: 'references', title: 'Verse references', type: 'array', of: [{type: 'referenceItem'}]}),
    defineField({name: 'tags', type: 'array', of: [{type: 'string'}], options: {layout: 'tags'}}),
    defineField({name: 'notes', type: 'text', rows: 2}),
    defineField({name: 'createdAt', type: 'string', readOnly: true}),
    defineField({name: 'updatedAt', type: 'string', readOnly: true}),
  ],
  preview: {
    select: {title: 'lemma', roman: 'lemmaRoman', pos: 'pos', senses: 'senses'},
    prepare: ({title, roman, pos, senses}) => ({
      title: `${title || '(new term)'}${roman ? '  (' + roman + ')' : ''}`,
      subtitle: [pos, senses && senses[0] && senses[0].artha].filter(Boolean).join(' · '),
    }),
  },
})

export const glossaryPage = defineType({
  name: 'glossaryPage',
  title: 'Glossary page',
  type: 'document',
  fields: [
    defineField({name: 'title', type: 'string', readOnly: true}),
    defineField({name: 'letter', type: 'string', readOnly: true}),
    defineField({name: 'page', type: 'number', readOnly: true}),
    defineField({name: 'count', title: 'Terms on this page', type: 'number', readOnly: true}),
    defineField({name: 'firstLemma', type: 'string', readOnly: true}),
    defineField({name: 'lastLemma', type: 'string', readOnly: true}),
    defineField({name: 'entries', title: 'Terms', type: 'array', of: [defineArrayMember({type: 'glossaryEntry'})]}),
  ],
  orderings: [
    {title: 'Letter, page', name: 'letterPage', by: [{field: 'letter', direction: 'asc'}, {field: 'page', direction: 'asc'}]},
  ],
  preview: {
    select: {title: 'title', count: 'count', a: 'firstLemma', b: 'lastLemma'},
    prepare: ({title, count, a, b}) => ({title, subtitle: `${count || 0} terms · ${a || ''} – ${b || ''}`}),
  },
})


/* ------------------------------------------------------------------------------------------
 * VERSE -> WORDS  (written by `python dcs_verse_words.py build`, pushed with `push-sanity --ndjson`)
 * One document per Samhitalaya chapter:  cw-<CODE>-<sthana>-<chapter>   (e.g. cw-CS-1-1)
 * It links only BY STRING (shlokaId, entryId) - never by Sanity reference - because the verses live in
 * the other project and glossary entries live inside paged documents.
 * Read-only on purpose: regenerate with the script instead of editing by hand.
 * ---------------------------------------------------------------------------------------- */
export const wordRef = defineType({
  name: 'wordRef',
  title: 'Word in verse',
  type: 'object',
  readOnly: true,
  fields: [
    defineField({name: 'form', title: 'Word (unsandhied)', type: 'string'}),
    defineField({name: 'lemma', title: 'Lemma', type: 'string'}),
    defineField({name: 'entryId', title: 'Glossary entry ID', type: 'string'}),
    defineField({name: 'gram', title: 'Grammar (DCS)', type: 'string'}),
    defineField({name: 'pos', title: 'POS (DCS)', type: 'string'}),
    defineField({name: 'grp', title: 'Sandhi/compound group no.', type: 'number'}),
    defineField({name: 'surface', title: 'Sandhied surface (first member of a group)', type: 'string'}),
  ],
  preview: {
    select: {title: 'form', lemma: 'lemma', entry: 'entryId', gram: 'gram'},
    prepare: ({title, lemma, entry, gram}) => ({title, subtitle: [lemma, entry, gram].filter(Boolean).join(' · ')}),
  },
})

export const verseWords = defineType({
  name: 'verseWords',
  title: 'Verse words',
  type: 'object',
  readOnly: true,
  fields: [
    defineField({name: 'shlokaId', title: 'Shloka ID (Samhitalaya)', type: 'string'}),
    defineField({name: 'words', type: 'array', of: [{type: 'wordRef'}]}),
  ],
  preview: {
    select: {title: 'shlokaId', words: 'words'},
    prepare: ({title, words}) => ({title, subtitle: `${(words || []).length} words`}),
  },
})

export const chapterWords = defineType({
  name: 'chapterWords',
  title: 'Chapter words (verse → words)',
  type: 'document',
  readOnly: true,
  fields: [
    defineField({name: 'title', type: 'string'}),
    defineField({name: 'chapterKey', title: 'Chapter key (CS-1-1)', type: 'string'}),
    defineField({name: 'samhitaCode', type: 'string'}),
    defineField({name: 'sthana', type: 'number'}),
    defineField({name: 'chapter', type: 'number'}),
    defineField({name: 'source', type: 'string'}),
    defineField({name: 'sourceFile', type: 'string'}),
    defineField({name: 'coverage', title: 'Alignment coverage (0-1)', type: 'number'}),
    defineField({name: 'verseCount', type: 'number'}),
    defineField({name: 'wordCount', type: 'number'}),
    defineField({name: 'generatedAt', type: 'string'}),
    defineField({name: 'verses', type: 'array', of: [defineArrayMember({type: 'verseWords'})]}),
  ],
  orderings: [{title: 'Chapter key', name: 'chapterKey', by: [{field: 'chapterKey', direction: 'asc'}]}],
  preview: {
    select: {title: 'title', verses: 'verseCount', words: 'wordCount', cov: 'coverage'},
    prepare: ({title, verses, words, cov}) => ({title, subtitle: `${verses || 0} verses · ${words || 0} words · coverage ${cov ?? '?'}`}),
  },
})

export const glossaryTypes = [
  translationItem, textBlock, exampleItem, dhatuItem, glossarySense,
  formItem, referenceItem, synonymItem, glossaryGrammar, glossaryEntry, glossaryPage,
  wordRef, verseWords, chapterWords,
]

/* ---- Studio desk structure: paste this item into your S.list().items([...]) ----
S.listItem()
  .title('Glossary (शब्दकोश)')
  .icon(() => '📚')
  .child(
    S.documentList()
      .title('Glossary pages')
      .filter('_type == "glossaryPage"')
      .defaultOrdering([{field: 'letter', direction: 'asc'}, {field: 'page', direction: 'asc'}])
  ),
S.listItem()
  .title('Verse words (श्लोक → शब्द)')
  .icon(() => '🔗')
  .child(
    S.documentList()
      .title('Chapter words')
      .filter('_type == "chapterWords"')
      .defaultOrdering([{field: 'chapterKey', direction: 'asc'}])
  ),
*/
