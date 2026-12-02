import {defineType, defineField, defineArrayMember} from 'sanity'
import {isFlatBook, sthanaLabel} from './structure'

// ======================================================================================
// CHAPTER = ONE ADHYAYA. Only what differs from adhyaya to adhyaya lives here.
//   * Same for the whole granth (book name, sthana names, author, edition, source link, language) -> `granth` document in structure.ts
//   * Words, forms, dhatus (Koshalaya project)                                                      -> glossary.ts (the word-by-word layer below is still stored here for now: see docs/FIELD-MAP.md)
// `samhitaCode` + `sthana` + `chapter` are the only links back to the granth.
// ======================================================================================

// ======================================================================================
// AUTOMATION FIELDS (everything the PDF import, daily job and review site write). All in this one file.
// ======================================================================================
// Sanity Studio additions for the enrichment job. I could not see your chapter.ts, so this file is standalone:
//   1. add `...enrichmentTypes` to your schema's `types` array
//   2. add `...enrichmentFields` to the `fields` of BOTH your verse object and your group object
// Fields marked readOnly are computed by code. Tags, summaries and cross references stay editable so scholars can correct them.

const TAGS = ['dosha', 'dhatu', 'mala', 'srotas', 'rasa', 'guna', 'viryavipaka', 'roga', 'lakshana', 'dravya', 'kalpa',
  'chikitsa', 'ahara', 'vihara', 'anga', 'kala', 'concept', 'person', 'other']
const VERSE_TYPES = ['definition', 'enumeration', 'etiology', 'symptoms', 'treatment', 'formulation', 'diet_regimen',
  'dravya_properties', 'anatomy_physiology', 'prognosis', 'procedure_surgery', 'pharmacy', 'principle', 'conduct_ethics', 'narrative', 'other']

export const enrichmentTypes = [
  defineType({name: 'transliteration', title: 'Transliteration', type: 'object', fields: [
    defineField({name: 'script', type: 'string', readOnly: true}),
    defineField({name: 'text', type: 'text', rows: 3, readOnly: true}),
  ], preview: {select: {title: 'script', subtitle: 'text'}}}),

  defineType({name: 'verseTag', title: 'Tag', type: 'object', fields: [
    defineField({name: 'category', type: 'string', options: {list: TAGS}}),
    defineField({name: 'term', title: 'Term (Devanagari)', type: 'string'}),
    defineField({name: 'termIast', title: 'Term (IAST)', type: 'string', readOnly: true}),
    defineField({name: 'explicit', title: 'Named in the verse', type: 'boolean', description: 'False = not found in the verse text; check it'}),
    defineField({name: 'ref', title: 'Link to Koshalaya / Dravyaguna / Kalpa', type: 'object', fields: [
      defineField({name: 'source', type: 'string'}), defineField({name: 'id', type: 'string'}), defineField({name: 'url', type: 'url'}),
    ]}),
  ], preview: {select: {title: 'term', subtitle: 'category'}}}),

  defineType({name: 'verseSummary', title: 'One-line summary', type: 'object', fields: [
    defineField({name: 'language', type: 'string'}),
    defineField({name: 'text', type: 'text', rows: 2}),
    defineField({name: 'auto', type: 'boolean', hidden: true}),
    defineField({name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'edited']}}),
  ], preview: {select: {title: 'language', subtitle: 'text'}}}),

  defineType({name: 'crossRef', title: 'Cross reference', type: 'object', fields: [
    defineField({name: 'relation', type: 'string', options: {list: ['parallel', 'partial', 'related']}}),
    defineField({name: 'chapterId', type: 'string'}), defineField({name: 'unitKind', type: 'string'}), defineField({name: 'unitKey', type: 'string'}),
    defineField({name: 'citation', type: 'string'}), defineField({name: 'samhitaCode', type: 'string'}),
    defineField({name: 'chapterTitle', type: 'string'}), defineField({name: 'score', type: 'number'}),
  ], preview: {select: {title: 'citation', subtitle: 'relation'}}}),
]

export const enrichmentFields = [
  defineField({name: 'chandas', title: 'Chandas (metre)', type: 'string', readOnly: true}),
  defineField({name: 'chandasNote', type: 'string', readOnly: true}),
  defineField({name: 'laghuGuru', title: 'Laghu / guru pattern', type: 'string', readOnly: true}),
  defineField({name: 'syllableCount', type: 'number', readOnly: true}),
  defineField({name: 'transliterations', type: 'array', of: [{type: 'transliteration'}], readOnly: true}),
  defineField({name: 'verseType', type: 'string', options: {list: VERSE_TYPES}}),
  defineField({name: 'tags', type: 'array', of: [{type: 'verseTag'}]}),
  defineField({name: 'summaries', title: 'One-line summaries', type: 'array', of: [{type: 'verseSummary'}]}),
  defineField({name: 'crossRefs', title: 'Cross references', type: 'array', of: [{type: 'crossRef'}]}),
  defineField({name: 'lexiconMiss', title: 'Words not found in the dictionary (check)', type: 'array', of: [{type: 'string'}], readOnly: true}),
  defineField({name: 'enrichMeta', type: 'object', hidden: true, fields: [
    defineField({name: 'source', type: 'string'}), defineField({name: 'reviewStatus', type: 'string'}),
    defineField({name: 'importedAt', type: 'datetime'}), defineField({name: 'reviewedBy', type: 'string'}),
    defineField({name: 'reviewedAt', type: 'datetime'}), defineField({name: 'qualityFlags', type: 'array', of: [{type: 'string'}]}),
  ]}),
  defineField({name: 'autoChecks', type: 'object', hidden: true, fields: [
    defineField({name: 'version', type: 'number'}), defineField({name: 'at', type: 'datetime'}),
  ]}),
]

// Studio additions for the word-level layer (job/words_daily.py). Standalone, because chapter.ts was not available:
//   1. add `...wordTypes` to your schema's `types` array
//   2. add `...wordFields` to the `fields` of BOTH your verse object and your group object
// Field names deliberately copy Koshalaya's wordRef / formItem / dhatuItem (form, lemma, entryId, gram, pos, grp; vibhakti, vachana, linga,
// lakara, purusha, pada; root, upasarga, pratyaya) and its language codes, so the data can be moved to Koshalaya without renaming.
// `entryId` is a plain STRING pointing at Koshalaya's glossaryEntry.entryId (never a Sanity reference: it is another project).

const POS = ['noun', 'pronoun', 'adjective', 'numeral', 'verb', 'participle', 'indeclinable', 'upasarga', 'nipata', 'dhatu', 'compound', 'prefix', 'suffix', 'other']

export const wordTypes = [
  defineType({name: 'wordMeaning', title: 'Meaning', type: 'object', fields: [
    defineField({name: 'lang', type: 'string'}),
    defineField({name: 'words', type: 'array', of: [{type: 'string'}]}),
  ], preview: {select: {title: 'lang', words: 'words'}, prepare: ({title, words}) => ({title, subtitle: (words || []).join('; ')})}}),

  defineType({name: 'samasaInfo', title: 'Samasa', type: 'object', fields: [
    defineField({name: 'type', type: 'string', options: {list: ['tatpurusha', 'karmadharaya', 'dvigu', 'dvandva', 'bahuvrihi', 'avyayibhava', 'upapada', 'nan', 'other']}}),
    defineField({name: 'subtype', type: 'string'}),
    defineField({name: 'vigraha', title: 'Vigraha', type: 'string'}),
  ], preview: {select: {title: 'type', subtitle: 'vigraha'}}}),

  defineType({name: 'wordItem', title: 'Word (pada)', type: 'object', fields: [
    defineField({name: 'grp', title: 'Word no. in the verse', type: 'number'}),
    defineField({name: 'idx', title: 'Member no. (compounds)', type: 'number'}),
    defineField({name: 'count', title: 'Members in this word', type: 'number'}),
    defineField({name: 'form', title: 'Word (unsandhied)', type: 'string'}),
    defineField({name: 'lemma', type: 'string'}),
    defineField({name: 'entryId', title: 'Koshalaya entry ID', type: 'string'}),
    defineField({name: 'pos', type: 'string', options: {list: POS}}),
    defineField({name: 'meanings', title: 'Padartha (meaning in this verse)', type: 'array', of: [{type: 'wordMeaning'}]}),
    defineField({name: 'samasa', type: 'samasaInfo'}),
    defineField({name: 'gram', title: 'Grammar (short)', type: 'string'}),
    defineField({name: 'vibhakti', type: 'number', validation: (r) => r.min(1).max(8)}),
    defineField({name: 'vibhaktiName', type: 'string'}),
    defineField({name: 'vachana', type: 'string', options: {list: ['eka', 'dvi', 'bahu']}}),
    defineField({name: 'linga', type: 'string', options: {list: ['masculine', 'feminine', 'neuter', 'any']}}),
    defineField({name: 'lakara', type: 'string'}),
    defineField({name: 'purusha', type: 'string', options: {list: ['prathama', 'madhyama', 'uttama']}}),
    defineField({name: 'pada', type: 'string', options: {list: ['parasmaipada', 'atmanepada', 'ubhayapada']}}),
    defineField({name: 'dhatu', type: 'string'}),
    defineField({name: 'upasarga', type: 'string'}),
    defineField({name: 'pratyaya', type: 'string'}),
    defineField({name: 'uncertain', type: 'boolean', description: 'The AI was not sure: please check'}),
  ], preview: {
    select: {title: 'form', lemma: 'lemma', gram: 'gram', m: 'meanings.0.words.0'},
    prepare: ({title, lemma, gram, m}) => ({title, subtitle: [lemma, gram, m].filter(Boolean).join(' · ')}),
  }}),

  defineType({name: 'verseDhatu', title: 'Dhatu', type: 'object', fields: [
    defineField({name: 'root', type: 'string'}), defineField({name: 'roman', title: 'IAST', type: 'string'}),
    defineField({name: 'upasarga', type: 'string'}), defineField({name: 'pratyaya', type: 'string'}),
    defineField({name: 'entryId', title: 'Koshalaya entry ID', type: 'string'}),
  ], preview: {select: {title: 'root', subtitle: 'upasarga'}}}),
]

export const wordFields = [
  defineField({name: 'words', title: 'Words (pada-vibhaga with grammar and meaning)', type: 'array', of: [{type: 'wordItem'}]}),
  defineField({name: 'dhatus', title: 'Dhatus in this verse', type: 'array', of: [{type: 'verseDhatu'}]}),
  defineField({name: 'wordsMeta', type: 'object', fields: [
    defineField({name: 'source', type: 'string'}),
    defineField({name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'edited']}}),
    defineField({name: 'importedAt', type: 'datetime'}),
    defineField({name: 'sandhiHash', type: 'string', readOnly: true}),
    defineField({name: 'qualityFlags', type: 'array', of: [{type: 'string'}]}),
    defineField({name: 'unlinked', title: 'Members with no Koshalaya entry', type: 'number', readOnly: true}),
    defineField({name: 'reviewedBy', type: 'string'}), defineField({name: 'reviewedAt', type: 'datetime'}),
  ]}),
]

// Sanity Studio additions for the PDF import (pdf-import/) and the review site's "PDF review" tab.
// All fields are hidden + read-only: the importer and the review site write them, scholars never need to see them.
// Without these the data is still saved, but the Studio warns about "unknown fields".
//
//   1. chapter.ts, top:     import {pdfImportField, pdfMetaField, verseHeadingField} from './pdf-import-fields'
//   2. chapter document:    add `pdfImportField,` to its `fields`          (next to `aiBatch`)
//   3. verse object:        add `pdfMetaField,` to its `fields`            (next to `mula`)
//   4. OPTIONAL headings:   add `verseHeadingField,` to the verse `fields`, then set "writeHeadings": true
//                           in pdf-import/books/<book>.json (recipe names such as "त्रिपुरभैरवरसः").
//   5. chapter.ts isFlatBook(): add 'RASENDRACINTAMANI' to flatBooks so the empty Sthana fields are hidden for this book.
//
// `pdfImport` is deliberately separate from `aiBatch`: aiBatch belongs to the daily AI job.

export const pdfImportField = defineField({
  name: 'pdfImport',
  title: 'PDF import (automation)',
  type: 'object',
  hidden: true,
  readOnly: true,
  fields: [
    {name: 'importedAt', type: 'datetime'},
    {name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'rejected']}},
    {name: 'reviewedBy', type: 'string'},
    {name: 'reviewedAt', type: 'datetime'},
    {name: 'verses', type: 'number'},
    {name: 'flagged', type: 'number'},
    {name: 'redo', title: 'Bad OCR: read again', type: 'boolean'},
    {
      name: 'pages',
      title: 'Page pictures (for the review site)',
      type: 'array',
      of: [{
        type: 'object',
        name: 'pdfPage',
        fields: [
          {name: 'page', title: 'PDF page number', type: 'number'},
          {name: 'image', type: 'image'},
        ],
        preview: {select: {title: 'page', media: 'image'}, prepare: ({title, media}: any) => ({title: `PDF page ${title}`, media})},
      }],
    },
  ],
})

export const pdfMetaField = defineField({
  name: 'pdfMeta',
  title: 'PDF import (verse)',
  type: 'object',
  hidden: true,
  readOnly: true,
  fields: [
    {name: 'page', title: 'PDF page where the verse starts', type: 'number'},
    {name: 'pages', title: 'PDF pages the verse spans', type: 'array', of: [{type: 'number'}]},
    {name: 'tikaKey', title: '_key of the imported commentary in translations[]', type: 'string'},
    {name: 'flags', type: 'array', of: [{type: 'string'}]},
    {name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'edited', 'rejected']}},
    {name: 'editedBy', type: 'string'},
    {name: 'ocrMula', title: 'Sanskrit as first read by OCR', type: 'text'},
    {name: 'ocrTika', title: 'Commentary as first read by OCR', type: 'text'},
    {
      name: 'boxes',
      title: 'Where the verse sits on the page (0-1000)',
      type: 'array',
      of: [{type: 'object', name: 'pdfBox', fields: [
        {name: 'page', type: 'number'},
        {name: 'box', type: 'array', of: [{type: 'number'}]},
      ]}],
    },
  ],
})

// Optional: the small heading printed above a verse (for example a recipe name).
export const verseHeadingField = defineField({name: 'heading', title: 'Heading (from the book)', type: 'string'})

// Book information (`granthInfo`) and counts (`granthStats`) now live in ONE document per book, `granth`, in structure.ts.
// Chapter documents still get `pdfImport` / `pdfMeta` from the importer (import bookkeeping).

// Register these in your schema list next to `chapter`:   types: [chapter, ...automationTypes, ...structureTypes, ...glossaryTypes, ...]
export const automationTypes = [...enrichmentTypes, ...wordTypes]
// ======================================================================================


// Reusable translation array definition
const translationArray = defineField({
  name: 'translations',
  title: 'Translations',
  type: 'array',
  of: [
    defineArrayMember({
      type: 'object',
      name: 'translation',
      fields: [
        {name: 'language', title: 'Language', type: 'string', options: {list: ['Hindi', 'Marathi', 'English', 'Gujarati', 'Telugu']}},
        {name: 'author', title: 'Translated by (Ref/Name)', type: 'string'},
        {name: 'text', title: 'Translation Text', type: 'text'},
        // NEW (all hidden): written by the review automation. `auto` marks a machine-written draft; the others record its review.
        {name: 'auto', title: 'Machine-written draft', type: 'boolean', hidden: true, readOnly: true},
        {name: 'reviewStatus', type: 'string', hidden: true, readOnly: true, options: {list: ['unreviewed', 'approved', 'edited']}},
        {name: 'editedBy', type: 'string', hidden: true, readOnly: true},
        {name: 'reviewedBy', type: 'string', hidden: true, readOnly: true},
        {name: 'reviewedAt', type: 'datetime', hidden: true, readOnly: true},
      ],
      preview: {
        select: {lang: 'language', author: 'author', text: 'text'},
        prepare({lang, author, text}) {
          return {title: author ? `${lang} - ${author}` : `${lang}`, subtitle: text ? text.substring(0, 50) + '...' : 'Empty'}
        }
      }
    })
  ]
})

// Reusable teeka array definition
const teekaArray = defineField({
  name: 'teekas',
  title: 'Teekas (Commentaries)',
  type: 'array',
  of: [
    defineArrayMember({
      type: 'object',
      name: 'teeka',
      fields: [
        {name: 'name', title: 'Teeka Name', type: 'string'},
        {name: 'author', title: 'Author', type: 'string'},
        {name: 'text', title: 'Teeka Text (Devanagari)', type: 'text'},
        {name: 'iast', title: 'Teeka Text (IAST)', type: 'text', readOnly: true},
        translationArray,
        {name: 'vivechan', title: 'Teeka Vivechan (Detailed Notes)', type: 'text'}
      ]
    })
  ]
})

// Padaccheda (sandhi-viccheda) block, reused for verses and verse groups.
// Text is written by the Python importer; analysisMeta is read-only provenance.
const analysisFields = [
  defineField({name: 'anvaya', title: 'Anvaya (Devanagari prose order)', type: 'text', rows: 3}),
   {name: 'anvayaDraft', title: 'Samsaadhanii / AI Anvaya Draft (Hidden from Frontend)', type: 'text', rows: 3},
   {name: 'hindiGlossDraft', title: 'Samsaadhanii Hindi word meanings (Draft)', type: 'text', rows: 3},
   {name: 'anvayaMeta', title: 'Anvaya Status', type: 'object', readOnly: true, fields: [
   {name: 'source', type: 'string'},
   {name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'edited', 'rejected']}},
   {name: 'reviewedBy', type: 'string'},   // NEW
   {name: 'reviewedAt', type: 'datetime'}, // NEW
   {name: 'importedAt', type: 'datetime'},
   {name: 'qualityFlags', type: 'array', of: [{type: 'string'}]},
  ]},
  defineField({
    name: 'sandhiviccheda',
    title: 'Padaccheda / Sandhi-viccheda (Devanagari)',
    type: 'text',
    rows: 3,
  }),
     {
        name: 'sandhivicchedaDraft',
        title: 'DCS Draft Match (Hidden from Frontend)',
        type: 'text',
        rows: 3,
      },
  // All padaccheda versions of this verse (DCS import, AyuReader, replaced public value, manual).
  // Written by dcs_padaccheda_to_sanity.py, compared/edited in samhita_editor "Padaccheda versions" tab.
  // Hidden here on purpose: delete the `hidden: true` line if you want to see / edit them in Studio too.
  defineField({
    name: 'padacchedaVersions',
    title: 'Padaccheda versions (all sources)',
    type: 'array',
    hidden: true,
    of: [
      defineArrayMember({
        type: 'object',
        name: 'padacchedaVersion',
        fields: [
          {name: 'source', title: 'Source', type: 'string'},
          {name: 'label', title: 'Label', type: 'string'},
          {name: 'text', title: 'Padaccheda (Devanagari)', type: 'text', rows: 3},
          {name: 'autoText', title: 'Text as imported (lets a re-import refresh unedited versions)', type: 'text', rows: 3},
          {name: 'origin', title: 'Origin (file / field)', type: 'string'},
          {name: 'verses', title: 'Source verse numbers', type: 'string'},
          {name: 'similarity', title: 'Text match with mula', type: 'number'},
          {name: 'addedAt', title: 'Added at', type: 'string'},
        ],
        preview: {select: {title: 'label', subtitle: 'text'}},
      }),
    ],
  }),
  defineField({
    name: 'analysisMeta',
    title: 'Padaccheda Status',
    type: 'object',
    readOnly: true,
    fields: [
      {
		  name: 'source',
		  type: 'string',
		  options: {
			list: [
			  { value: 'human',           title: 'Human' },
			  { value: 'ai-approved',     title: 'AI (approved)' },
			  { value: 'ai-edited',       title: 'AI (edited)' },
			  { value: 'glossary-import', title: 'Glossary import' },
			  { value: 'dcs-import',      title: 'DCS import' },   // ← add
			  // NEW: written by the review automation (no AI/model names are stored anywhere)
			  { value: 'auto-draft',      title: 'Auto draft (unreviewed)' },
			  { value: 'auto-approved',   title: 'Auto (approved)' },
			  { value: 'auto-edited',     title: 'Auto (edited by reviewer)' },
			],
		  },
		},
	  {name: 'modelVersion', type: 'string'},
      {name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'edited', 'rejected']}},
      {name: 'reviewedBy', type: 'string'},
      {name: 'reviewedAt', type: 'datetime'},
      {name: 'glossaryIds', title: 'Glossary document IDs', type: 'array', of: [{type: 'string'}]},
      {name: 'importedAt', type: 'datetime'},
      {name: 'qualityFlags', type: 'array', of: [{type: 'string'}]},
    ],
  }),
]

export const chapter = defineType({
  name: 'chapter',
  title: 'Chapter',
  type: 'document',
  fields: [
    defineField({name: 'title', title: 'Title', type: 'string', readOnly: true}), 
    defineField({name: 'chapterName', title: 'Chapter Name (Sanskrit)', type: 'string', readOnly: true}),
    defineField({name: 'samhitaCode', title: 'Granth code (links to the granth document)', type: 'string'}),
    
    // --- STHANA FIELDS (Hidden for flat books) ---
    defineField({
      name: 'sthana',
      title: 'Sthana',
      type: 'number',
      hidden: ({ document }) => isFlatBook(document?.samhitaCode),
    }),
    
    defineField({name: 'chapter', type: 'number'}),
    defineField({name: 'source', type: 'string'}),
    pdfImportField,   // NEW: written by pdf-import + the review site's "PDF review" tab (hidden, read-only)
    // NEW: written by the daily job + review site (review state of the chapter). Hidden: readers never see it.
    defineField({
      name: 'aiBatch',
      title: 'Review batch (automation)',
      type: 'object',
      hidden: true,
      readOnly: true,
      fields: [
        {name: 'generatedAt', type: 'datetime'},
        {name: 'units', type: 'number'},
        {name: 'flagged', type: 'number'},
        {name: 'reviewStatus', type: 'string', options: {list: ['unreviewed', 'approved', 'rejected']}},
        {name: 'reviewedBy', type: 'string'},
        {name: 'reviewedAt', type: 'datetime'},
        {name: 'notifiedAt', type: 'datetime'},
      ],
    }),
    // Temporary review list written by the AyuReader scraper / DCS importer; worked through in samhita_editor
    // (tab "AyuReader extras"). Hidden in Studio.
    defineField({
      name: 'ayureaderExtras',
      title: 'AyuReader / DCS extras (temporary review list)',
      type: 'array',
      hidden: true,
      of: [
        defineArrayMember({
          type: 'object',
          name: 'ayureaderExtra',
          fields: [
            {name: 'verseNumber', type: 'number'},
            {name: 'verseEnd', type: 'number'},
            {name: 'reason', type: 'string'},
            {name: 'bestMatchShlokaId', type: 'string'},
            {name: 'bestMatchCitation', type: 'string'},
            {name: 'candidateShlokaIds', type: 'array', of: [{type: 'string'}]},
            {name: 'bestSimilarity', type: 'number'},
            {name: 'mula', type: 'text'},
            {name: 'mulaIast', type: 'text'},
            {name: 'padaccheda', type: 'text'},
            translationArray,
            {name: 'source', type: 'string'},
            {name: 'sourceUrl', type: 'string'},
            {name: 'scrapedAt', type: 'string'},
          ],
        }),
      ],
    }),
    defineField({
      name: 'verses',
      title: 'Verses',
      type: 'array',
      of: [
        defineArrayMember({
          type: 'object',
          name: 'verse',
          fields: [
            {name: 'shlokaId', type: 'string', readOnly: true},
            {name: 'groupId', type: 'string', readOnly: true},
            {name: 'citation', title: 'Standard Citation', type: 'string', readOnly: true},
            {name: 'verseNumber', type: 'number'},
            {name: 'verseEnd', type: 'number'},
            
            // --- NEW FIELDS ADDED BY SCRAPER ---
            {name: 'isGrouped', title: 'Is Grouped?', type: 'boolean', readOnly: true},
            {name: 'groupStart', title: 'Group Start Verse', type: 'number', readOnly: true},
            {name: 'groupEnd', title: 'Group End Verse', type: 'number', readOnly: true},
            {name: 'groupCitation', title: 'Group Citation', type: 'string', readOnly: true},
            {name: 'isGroupFirst', title: 'Is First in Group?', type: 'boolean', readOnly: true},
            
            // --- MULA ---
            defineField({name: 'mula', title: 'Mula (Devanagari)', type: 'text'}),
            defineField({name: 'mulaItrans', title: 'Mula (ITRANS)', type: 'text', readOnly: true}),
            defineField({name: 'mulaIast', title: 'Mula (IAST)', type: 'text', readOnly: true}),
            pdfMetaField,          // NEW (hidden): page number, flags, OCR read of this verse
            verseHeadingField,     // NEW (optional): small heading printed above the verse
            ...analysisFields,
            ...enrichmentFields,   // NEW: chandas, transliterations, verse type, tags, summaries, cross references
            ...wordFields,         // NEW: words with grammar + meaning, dhatus
            
            // --- TEEKA (Commentaries) ---
            teekaArray,
            
            // --- VERSE TRANSLATIONS & VIVECHAN ---
            translationArray, 
            defineField({name: 'vivechan', title: 'Mula Vivechan (Detailed Explanation)', type: 'text'}),
            
            // --- PATHANTARA ---
            defineField({
              name: 'pathantara',
              title: 'Pāṭhāntara (Variant Readings)',
              type: 'array',
              of: [{type: 'string'}]
            }),
          ],
          preview: {
            select: {title: 'citation', subtitle: 'mula'},
          }
        })
      ]
    }),
    // --- NEW: GROUPS ARRAY ---
    defineField({
      name: 'groups',
      title: 'Verse Groups (Multi-Verse Blocks)',
      type: 'array',
      of: [
        defineArrayMember({
          type: 'object',
          name: 'verseGroup',
          fields: [
            {name: 'groupId', type: 'string', readOnly: true},
            {name: 'citation', title: 'Group Citation', type: 'string', readOnly: true},
            {name: 'verseStart', type: 'number', readOnly: true},
            {name: 'verseEnd', type: 'number', readOnly: true},
            {name: 'verseCount', type: 'number', readOnly: true},
            {name: 'shlokaIds', title: 'Included Shloka IDs', type: 'array', of: [{type: 'string'}], readOnly: true},
            {name: 'mula', title: 'Combined Mula', type: 'text', readOnly: true},
            {name: 'mulaItrans', title: 'Combined Mula ITRANS', type: 'text', readOnly: true},
            ...analysisFields,
            ...enrichmentFields,   // NEW
            ...wordFields,         // NEW
            teekaArray,
            translationArray,
            {name: 'vivechan', title: 'Group Vivechan', type: 'text'},
            {name: 'pathantara', title: 'Pathantara', type: 'array', of: [{type: 'string'}]}
          ],
          preview: {
            select: {title: 'citation', subtitle: 'mula'}
          }
        })
      ]
    })
  ],
    preview: {
    select: {
      title: 'title',
      samhitaCode: 'samhitaCode',
      chapter: 'chapter',
      sthana: 'sthana',
      verses: 'verses'
    },
    prepare({title, samhitaCode, chapter, sthana, verses}) {
      // The sthana name is the same for the whole granth: it comes from structure.ts, not from the chapter.
      const displaySthana = sthanaLabel(samhitaCode, sthana) || `Sthana ${sthana}`
      const contextStr = samhitaCode === 'MN' ? 'Madhav Nidana' : (isFlatBook(samhitaCode) ? '' : displaySthana)
      
      return {
        title: title || `Adhyaya ${chapter}`,
        subtitle: `${contextStr ? contextStr + ' · ' : ''}${verses ? verses.length : 0} Shloks`
      }
    }
  }
})