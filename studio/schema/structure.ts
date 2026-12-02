import {StructureResolver} from 'sanity/structure'
import {defineType, defineField} from 'sanity'

// ======================================================================================
// STRUCTURE = everything that is the same for a WHOLE GRANTH.
//   * where each granth sits (category > granth > sthana)       -> the lists below
//   * what the granth is (names, author, edition, languages ...) -> the `granth` document (bottom of this file)
// One `granth-<CODE>` document per book replaces the old `granthInfo-<CODE>` + `granthStats-<CODE>` pair.
// `chapter` (chapter.ts) holds only what differs from adhyaya to adhyaya; `glossary` (glossary.ts, Koshalaya) holds words.
// ======================================================================================

const SHOW_ENGLISH = true
const label = (sa: string, en: string) => (SHOW_ENGLISH ? `${sa} · ${en}` : sa)

// Helper to generate generic sections
const makeSections = (count: number, nameSa: string, nameEn: string): Record<number, [string, string]> => {
  const obj: Record<number, [string, string]> = {}
  for (let i = 1; i <= count; i++) {
    obj[i] = [`${nameSa} ${i}`, `${nameEn} ${i}`]
  }
  return obj
}

// The "About this granth" entry inside every book: opens the book's own `granth-<CODE>` document.
const aboutItem = (S: any, book: any) =>
  S.listItem()
    .id(`${book.code}-about`)
    .title('About this granth · ग्रन्थपरिचय')
    .icon(() => 'ℹ️')
    .child(S.document().schemaType('granth').documentId(`granth-${book.code}`).title(label(book.sa, book.en)))

// Helper to render a book: its info document first, then its chapters
const renderBook = (S: any, book: any) => {
  const sthanaEntries = Object.entries(book.sthanas || {})

  const skipSthanaFolder = book.code === 'MN' || book.flat === true || sthanaEntries.length <= 1

  if (skipSthanaFolder) {
    return S.list()
      .title(label(book.sa, book.en))
      .items([
        aboutItem(S, book),
        S.divider(),
        S.listItem()
          .id(`${book.code}-chapters`)
          .title('Adhyayas · अध्यायाः')
          .icon(() => '📖')
          .child(
            S.documentList()
              .title(label(book.sa, book.en))
              .filter('_type == "chapter" && samhitaCode == $code')
              .params({code: book.code})
              .defaultOrdering([
                {field: 'sthana', direction: 'asc'},
                {field: 'chapter', direction: 'asc'}
              ])
          ),
      ])
  }

  return S.list()
    .title(label(book.sa, book.en))
    .items([
      aboutItem(S, book),
      S.divider(),
      ...sthanaEntries.map(([num, [sa, en]]) =>
        S.listItem()
          .id(`${book.code}-sthana-${num}`)
          .title(label(sa, en))
          .child(
            S.documentList()
              .title(label(sa, en))
              .filter('_type == "chapter" && samhitaCode == $code && sthana == $sthanaNum')
              .params({code: book.code, sthanaNum: parseInt(num, 10)})
              .defaultOrdering([{field: 'chapter', direction: 'asc'}])
          )
      ),
    ])
}

// --- 1. BRUHATTRAYI (The Great Triad) ---
const BRUHATTRAYI = [
  {
    code: 'CS', sa: 'चरकसंहिता', en: 'Charaka Samhita', icon: '🌿',
    sthanas: {
      1: ['सूत्रस्थानम्', 'Sutrasthana'], 2: ['निदानस्थानम्', 'Nidanasthana'], 3: ['विमानस्थानम्', 'Vimanasthana'],
      4: ['शारीरस्थानम्', 'Sharirasthana'], 5: ['इन्द्रियस्थानम्', 'Indriyasthana'], 6: ['चिकित्सास्थानम्', 'Chikitsasthana'],
      7: ['कल्पस्थानम्', 'Kalpasthana'], 8: ['सिद्धिस्थानम्', 'Siddhisthana'],
    },
  },
  {
    code: 'SS', sa: 'सुश्रुतसंहिता', en: 'Sushruta Samhita', icon: '🔪',
    sthanas: {
      1: ['सूत्रस्थानम्', 'Sutrasthana'], 2: ['निदानस्थानम्', 'Nidanasthana'], 3: ['शारीरस्थानम्', 'Sharirasthana'],
      4: ['चिकित्सास्थानम्', 'Chikitsasthana'], 5: ['कल्पस्थानम्', 'Kalpasthana'], 6: ['उत्तरतन्त्रम्', 'Uttaratantra'],
    },
  },
  {
    code: 'AH', sa: 'अष्टाङ्गहृदयम्', en: 'Ashtanga Hridaya', icon: '📜',
    sthanas: {
      1: ['सूत्रस्थानम्', 'Sutrasthana'], 2: ['शारीरस्थानम्', 'Sharirasthana'], 3: ['निदानस्थानम्', 'Nidanasthana'],
      4: ['चिकित्सास्थानम्', 'Chikitsasthana'], 5: ['कल्पसिद्धिस्थानम्', 'Kalpasiddhisthana'], 6: ['उत्तरस्थानम्', 'Uttarasthana'],
    },
  },
  {
    code: 'ASHTANGA_SANGRAHA', sa: 'अष्टाङ्गसंग्रहः', en: 'Ashtanga Sangraha', icon: '📚',
    sthanas: {
      1: ['सूत्रस्थानम्', 'Sutrasthana'], 2: ['शारीरस्थानम्', 'Sharirasthana'], 3: ['निदानस्थानम्', 'Nidanasthana'],
      4: ['चिकित्सास्थानम्', 'Chikitsasthana'], 5: ['कल्पसिद्धिस्थानम्', 'Kalpasiddhisthana'], 6: ['उत्तरस्थानम्', 'Uttarasthana'],
    },
  },
]

// --- 2. LAGHU TRAYI (The Lesser Triad) ---
const LAGHU_TRAYI = [
  {
    code: 'MN', sa: 'माधवनिदानम्', en: 'Madhav Nidana', icon: '🩺',
    sthanas: { 1: ['अध्यायाः', 'Chapters'] },
  },
  {
    code: 'SG', sa: 'शार्ङ्गधरसंहिता', en: 'Sharngadhara Samhita', icon: '🏹',
    sthanas: {
      1: ['पूर्वखण्ड', 'Purva Khanda'],
      2: ['मध्यमखण्ड', 'Madhya Khanda'],
      3: ['उत्तरखण्ड', 'Uttara Khanda'],
    },
  },
  {
    code: 'BHAVAPRAKASHA', sa: 'भावप्रकाश', en: 'Bhavaprakasha', icon: '📕',
    sthanas: {
      1: ['पूर्वखण्ड', 'Purva Khanda'], 2: ['मध्यखण्ड', 'Madhya Khanda'], 3: ['उत्तरखण्ड', 'Uttara Khanda']
    },
  },
]

// --- 3. NIGHANTU (Lexicons) ---
const NIGHANTU = [
  { code: 'BIJANIGHANTU', sa: 'बीजनिघण्टु', en: 'Bijanighantu', icon: '🌱', flat: true, sthanas: {} },
  { code: 'AK', sa: 'अमरकोश', en: 'Amarakosha', icon: '📖', flat: false, sthanas: { 1: ['प्रथमकाण्ड', 'Prathamkanda'], 2: ['द्वितीयकाण्ड', 'Dwitiyakanda'] } },
  { code: 'AM', sa: 'अभिधानमञ्जरी', en: 'Abhidhanamanjari', icon: '📘', sthanas: { 1: ['प्रारम्भश्लोक', 'Prarambh Shlok'], 2: ['मदनादिगणवर्ग', 'Madanadigan Varga'], 3: ['शूकधान्यादिवर्ग ', 'Shukdhanya Varga'], 4: ['तोयादिवर्ग', 'Toyadi Varga'], 5: ['सङ्कीर्णवर्ग', 'Sankirna Varga'] } },
  { code: 'ABHIDHANARATNAMALA', sa: 'अभिधानरत्नमाला', en: 'Abhidhanaratnamala', icon: '📙', flat: true, sthanas: {} },
  { code: 'ASHTANGA', sa: 'अष्टाङ्गनिघण्टु', en: 'Ashtanga Nighantu', icon: '📗', flat: true, sthanas: makeSections(1, 'वर्ग', 'Varga') },
  { code: 'CAMATKARA', sa: 'चमत्कारनिघण्टु', en: 'Camatkara Nighantu', icon: '📔', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'DHANVANTARI', sa: 'धन्वन्तरिनिघण्टु', en: 'Dhanvantari Nighantu', icon: '📓', flat: true, sthanas: makeSections(7, 'वर्ग', 'Varga') },
  { code: 'DRAVYAGUNASANGRAHA', sa: 'द्रव्यगुणसङ्ग्रह', en: 'Dravyagunasangraha', icon: '📒', flat: true, sthanas: makeSections(5, 'अध्याय', 'Adhyaya') },
  { code: 'HRDUDAYADIPAKA', sa: 'हृदयदीपकनिघण्टु', en: 'Hrdudayadipaka Nighantu', icon: '📔', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'KD', sa: 'कैयदेवनिघण्टु', en: 'Kaiyadeva Nighantu', icon: '📖', flat: true, sthanas: { 1: ['ओषधिखण्ड', 'Oshadhi Khanda'], 2: ['पथ्यापथ्यखण्ड', 'Pathyapathya Khanda'] } },
  { code: 'LAGHU', sa: 'लघुनिघण्टु', en: 'Laghu Nighantu', icon: '📗', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'MADANADI', sa: 'मदनादिनिघण्टु', en: 'Madanadi Nighantu', icon: '📘', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'MADANAPALA', sa: 'मदनपालनिघण्टु', en: 'Madanapala Nighantu', icon: '📙', flat: true, sthanas: makeSections(13, 'वर्ग', 'Varga') },
  { code: 'MADHAVADRAVYAGUNA', sa: 'माधवद्रव्यगुण', en: 'Madhavadravyaguna', icon: '📕', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'NAMAMALA', sa: 'नाममाला', en: 'Namamala', icon: '📙', flat: true, sthanas: {} }, // 👈 Added
  { code: 'NIGHANTUSHESHA', sa: 'निघण्टुशेष', en: 'Nighantushesha', icon: '📓', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'PARYAYARATNAMALA', sa: 'पर्यायरत्नमाला', en: 'Paryayaratnamala', icon: '📒', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'RAJA', sa: 'राजनिघण्टु', en: 'Raja Nighantu', icon: '👑', flat: false, sthanas: { 1: ['गुणसङ्ग्रह', 'Gunasangraha'], 2: ['सामान्यवर्ग', 'Samanyavarga'], 3: ['द्रव्यवर्ग', 'Dravyavarga'], 4: ['वातादिवर्ग', 'Vatadivarga'], 5: ['नानार्थवर्ग', 'Nanarthavarga'] } },
  { code: 'RAJAVALLABHA', sa: 'राजवल्लभनिघण्टु', en: 'Rajavallabha Nighantu', icon: '📘', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'SARASVATI', sa: 'सरस्वतीनिघण्टु', en: 'Sarasvati Nighantu', icon: '📙', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'SHABDACANDRIKA', sa: 'शब्दचन्द्रिका', en: 'Shabdacandrika', icon: '📕', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'SHIVAKOSHA', sa: 'शिवकोष', en: 'Shivakosha', icon: '📗', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'SHODHALA', sa: 'सोढलनिघण्टु', en: 'Shodhala Nighantu', icon: '📓', flat: true, sthanas: { 1: ['नामसङ्ग्रह (प्रथम भाग)', 'Namasangraha'], 2: ['गुणसङ्ग्रह (द्वितीय भाग)', 'Gunasangraha'] } },
  { code: 'SIDDHAMANTRA', sa: 'सिद्धमन्त्र', en: 'Siddhamantra', icon: '📒', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'SIDDHASARA', sa: 'सिद्धसारनिघण्टु', en: 'Siddhasara Nighantu', icon: '📔', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'SOUSHRUTANIGHATU', sa: 'सौश्रुतनिघण्टु', en: 'Soushrutanighatu', icon: '📘', flat: true, sthanas: makeSections(5, 'वर्ग', 'Varga') },
  { code: 'VAIDIKANIGHANTU', sa: 'वैदिकनिघण्टु', en: 'Vaidika Nighantu', icon: '📕', flat: true, sthanas: {} }, // 👈 Added
]

// --- 4. RASA SHASTRA (Unique Icons) ---
const RASA_SHASTRA = [
  { 
    code: 'ANANDAKANDA', sa: 'आनन्दकन्द', en: 'Anandkanda', icon: '✨', flat: false, 
    sthanas: { 1: ['अमृतीकरण विश्रान्ति', 'Amritikarana Vishranti'], 2: ['क्रियाकरण विश्रान्ति', 'Kriyakarana Vishranti'] } 
  },
  { code: 'RRS', sa: 'रसरत्नसमुच्चयः', en: 'Rasaratnasamuccaya', icon: '💎', flat: true, sthanas: {} },
  { code: 'RRS_COMM', sa: 'रसरत्नसमुच्चयः (टीका)', en: 'Rasaratnasamuccaya (Comm)', icon: '📜', flat: true, sthanas: {} },
  { code: 'RSK', sa: 'रससंकेतकालिका', en: 'Rasasamketakalika', icon: '🧪', flat: true, sthanas: {} },
  { code: 'RASAHRDAYATANTRA', sa: 'रसहृदयतन्त्रम्', en: 'Rasahrdayatantra', icon: '❤️', flat: true, sthanas: {} },
  { code: 'RASENDRACINTAMANI', sa: 'रसेन्द्रचिन्तामणिः', en: 'Rasendracintamani', icon: '👑', flat: true, sthanas: {} },
  { code: 'RASARATNAKARA', sa: 'रसरत्नाकरः', en: 'Rasaratnakara', icon: '📜', sthanas: { 1: ['रसखण्डः','Rasakhanda'], 2: ['रसायनखण्डः','Rasayanakhanda'], 3: ['वादिखण्डः','Vadikhanda'] } },
  { code: 'RASADHYAYA', sa: 'रसाध्यायः', en: 'Rasadhyaya', icon: '📖', flat: true, sthanas: {} },
  { code: 'RASARNAVA', sa: 'रसार्णवः', en: 'Rasarnava', icon: '🌊', flat: true, sthanas: {} },
  { code: 'RASAMANJARI', sa: 'रसमञ्जरी', en: 'Rasamanjari', icon: '🌸', flat: true, sthanas: {} },
  { code: 'RASENDRACUDAMANI', sa: 'रसेन्द्रचूडामणिः', en: 'Rasendracudamani', icon: '💠', flat: true, sthanas: {} },
  { code: 'RASAPRAKASASUDHAKARA', sa: 'रसप्रकाशसुधाकरः', en: 'Rasaprakasasudhakara', icon: '🌙', flat: true, sthanas: {} },
  { code: 'RASAVAISHESHIKASUTRA', sa: 'रसवैशेषिकसूत्रम्', en: 'Rasavaisheshika Sutram', icon: '⚛️', flat: true, sthanas: {} },
]

// --- 5. VRIKSHAYURVEDA ---
const VRIKSHAYURVEDA = [
  { code: 'KP', sa: 'कृषिपराशरः', en: 'Kṛṣiparāśara', icon: '🌾', flat: true, sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
  { code: 'SV', sa: 'वृक्षायुर्वेदः', en: "Surapāla's Vṛkṣāyurveda", icon: '🌳', flat: true, sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
]


// --- 6. COMPLEMENTORY ---
const COMPLEMENTARY = [
{
  code: 'KAMASUTRA', sa: 'कामसूत्रम्', en: 'Kamasutra', icon: '💞',
  sthanas: {
    1: ['साधारणम्', 'Sadharana'],
    2: ['साम्प्रयोगिकम्', 'Samprayogika'],
    3: ['कन्यासम्प्रयुक्तकम्', 'Kanyasamprayuktaka'],
    4: ['भार्याधिकारिकम्', 'Bharyadhikarika'],
    5: ['पारदारिकम्', 'Paradarika'],
    6: ['वैशिकम्', 'Vaishika'],
    7: ['औपनिषदिकम्', 'Aupanishadika'],
  },
},
]

// --- 6b. DARSHANA (philosophy and allied sciences) --- TRACK1k
// Empty until the first philosophy granth is added. Example (remove the // to add one):
//   { code: 'NYAYASUTRA', sa: 'न्यायसूत्रम्', en: 'Nyaya Sutra', icon: '📜', sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
const DARSHANA = [
] as typeof COMPLEMENTARY

// --- 7. OTHERS ---
const OTHERS = [
  { code: 'BOWER', sa: 'बावरपाण्डुलिपिः', en: 'Bower Manuscript', icon: '📜', flat: true, sthanas: {} },
  { code: 'VAIDYAJIVANA', sa: 'वैद्यजीवनम्', en: 'Vaidyajivana', icon: '🩺', flat: true, sthanas: {} },
  { code: 'AYURVEDAMAHODADHI', sa: 'आयुर्वेदमहोदधिः', en: 'Ayurvedamahodadhi', icon: '🌊', flat: true, sthanas: {} },
  { code: 'YOGASHATAKA', sa: 'योगशतकम्', en: 'Yogashataka', icon: '🧘', flat: true, sthanas: {} },
  { code: 'VAIDYAVATAMSAH', sa: 'वैद्यावतंसः', en: 'Vaidyavatamsah', icon: '📖', flat: true, sthanas: {} }, // 👈 Added
  { code: 'AYURVEDASAUKHYAM', sa: 'आयुर्वेद सौख्यम्', en: 'Ayurveda Saukhyam', icon: '📗', flat: true, sthanas: {} }, // 👈 Added
  { code: 'AJIRNAMANJARI', sa: 'अजीर्णमञ्जरी', en: 'Ajirnamanjari', icon: '📜', flat: true, sthanas: {} }, // 👈 Added
  { code: 'KASHYAPA', sa: 'काश्यपसंहिता', en: 'Kashyapa Samhita', icon: '📜', sthanas: { 1: ['सूत्रस्थानम्', 'Sutrasthana'], 2: ['विमानस्थानम्', 'Vimanasthana'], 3: ['शारीरस्थानम्', 'Sharirasthana'], 4: ['इन्द्रियस्थानम्', 'Indriyasthana'], 5: ['चिकित्सास्थानम्', 'Chikitsasthana'], 6: ['सिद्धिस्थानम्', 'Siddhisthana'], 7: ['कल्पस्थानम्', 'Kalpasthana'], 8: ['खिलस्थानम्', 'Khilasthana'] } },
  { code: 'BHELA', sa: 'भेलसंहिता', en: 'Bhela Samhita', icon: '📜', sthanas: { 1: ['भेलसंहिता सूत्रस्थानम्', 'Sutrasthana'], 2: ['भेलसंहिता निदानस्थानम्', 'Nidanasthana'], 3: ['भेलसंहिता विमानस्थानम्', 'Vimanasthana'], 4: ['भेलसंहिता शारीरस्थानम्', 'Sharirasthana'], 5: ['भेलसंहिता इन्द्रियस्थानम्', 'Indriyasthana'], 6: ['भेलसंहिता चिकित्सास्थानम्', 'Chikitsasthana'], 7: ['भेलसंहिता कल्पस्थानम्', 'Kalpasthana'], 8: ['भेलसंहिता सिद्धिस्थानम्', 'Siddhisthana'] } },
  { code: 'AYURVEDASUTRAM', sa: 'आयुर्वेदसूत्रम्', en: 'Ayurveda Sutram', icon: '📜', flat: true, sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
  { code: 'ANJANANIDANAM', sa: 'अञ्जननिदानम्', en: 'Anjana Nidanam', icon: '🩺', flat: true, sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
  { code: 'RAJAMARTANDAH', sa: 'राजमार्तण्डः', en: 'Rajamartanda', icon: '👑', flat: true, sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
  { code: 'VAIDYAMANORAMA', sa: 'वैद्यमनोरमा', en: 'Vaidyamanorama', icon: '📖', flat: true, sthanas: { 1: ['अध्याय', 'Adhyaya'] } },
]

// Every code listed above.
const KNOWN_CODES: string[] = [...BRUHATTRAYI, ...LAGHU_TRAYI, ...NIGHANTU, ...RASA_SHASTRA, ...VRIKSHAYURVEDA, ...COMPLEMENTARY, ...DARSHANA, ...OTHERS].map((b) => b.code)

export const structure: StructureResolver = (S) =>
  S.list()
    .title('Content')
    .items([
      S.listItem().title('Bruhattrayi (बृहत्त्रयी)').icon(() => '🐘').child(S.list().title('Bruhattrayi').items(BRUHATTRAYI.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),
      S.listItem().title('Laghu Trayi (लघुत्रयी)').icon(() => '🌿').child(S.list().title('Laghu Trayi').items(LAGHU_TRAYI.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),
      S.listItem().title('Nighantu (निघण्टु)').icon(() => '📚').child(S.list().title('Nighantu (Lexicons)').items(NIGHANTU.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),
      S.listItem().title('Rasa Śāstra (रसशास्त्र)').icon(() => '⚗️').child(S.list().title('Rasa Śāstra').items(RASA_SHASTRA.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),
      S.listItem().title('Vṛkṣāyurveda (वृक्षायुर्वेद)').icon(() => '🌳').child(S.list().title('Vṛkṣāyurveda (Agriculture)').items(VRIKSHAYURVEDA.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),
	  S.listItem().title('Pūraka śāstra (पूरक शास्त्रे)').icon(() => '📖').child(S.list().title('Pūraka śāstra').items(COMPLEMENTARY.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),
      S.listItem().title('Others (अन्य)').icon(() => '📁').child(S.list().title('Others').items(OTHERS.map((book) => S.listItem().id(book.code).title(label(book.sa, book.en)).icon(() => book.icon).child(renderBook(S, book))))),

      S.listItem()
        .title('Unlisted books (not in structure)')
        .icon(() => '🆕')
        .child(
          S.documentList()
            .title('Chapters of books not listed in the structure')
            .filter('_type == "chapter" && !(samhitaCode in $known)')
            .params({known: KNOWN_CODES})
            .defaultOrdering([{field: 'samhitaCode', direction: 'asc'}, {field: 'sthana', direction: 'asc'}, {field: 'chapter', direction: 'asc'}])
        ),

      S.listItem()
        .title('PDF imports waiting for review')
        .icon(() => '🔎')
        .child(
          S.documentList()
            .title('Chapters read from a PDF, not yet approved on the review site')
            .filter('_type == "chapter" && pdfImport.reviewStatus == "unreviewed"')
            .defaultOrdering([{field: 'samhitaCode', direction: 'asc'}, {field: 'chapter', direction: 'asc'}])
        ),
      S.listItem().title('All granth records (structure + information)').icon(() => 'ℹ️').child(S.documentTypeList('granth').title('Granth records').defaultOrdering([{field: 'rank', direction: 'asc'}])),

      S.divider(),

      S.listItem().title('User Notes & Feedback').icon(() => '💬').child(S.documentTypeList('userNote').title('All User Notes').defaultOrdering([{field: 'createdAt', direction: 'desc'}])),
      
      ...S.documentTypeListItems().filter((listItem) => !['chapter', 'userNote', 'granth'].includes(listItem.getId() as string))
    ])
	
// 👇 RESTORED EXPORTS 
export const ALL_BOOKS = [...BRUHATTRAYI, ...LAGHU_TRAYI, ...NIGHANTU, ...RASA_SHASTRA, ...VRIKSHAYURVEDA, ...COMPLEMENTARY, ...DARSHANA, ...OTHERS]

export const BOOK_GROUP_MAP: Record<string, string> = {}
BRUHATTRAYI.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Bruhattrayi'))
LAGHU_TRAYI.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Laghu Trayi'))
NIGHANTU.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Nighantu'))
RASA_SHASTRA.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Rasa Shastra'))
VRIKSHAYURVEDA.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Vrikshayurveda'))
COMPLEMENTARY.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Complementary'))
DARSHANA.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Darshana'))   // TRACK1k
OTHERS.forEach((b) => (BOOK_GROUP_MAP[b.code] = 'Others'))

// Books whose chapters have no real Sthana: the chapter form hides the two Sthana fields (chapter.ts reads this).
export const FLAT_BOOKS: string[] = ['CAMATKARA', 'DRAVYAGUNASANGRAHA', 'AMARAKOSHA', 'LAGHU', 'RASENDRACINTAMANI']
export const isFlatBook = (code?: string) => FLAT_BOOKS.includes(code as string)

// English name of a sthana, from the lists above (chapter.ts uses it for the chapter preview). Same for the whole granth.
export const sthanaLabel = (code?: string, sthana?: number): string => {
  const book: any = ALL_BOOKS.find((b) => b.code === code)
  const s = book?.sthanas?.[sthana as number]
  return s ? s[1] : ''
}

// ======================================================================================
// THE `granth` DOCUMENT  (_id = granth-<CODE>, one per book)
// Merges the old `granthInfo` (book details, edited on the review site) and `granthStats` (counts, written by the weekly job)
// with what used to be repeated inside every chapter (book name, sthana names, source link, commentary language).
// Names, group and sthana list are filled from the lists above by the importer / weekly job; scholars edit the rest.
// ======================================================================================
export const granthType = defineType({
  name: 'granth',
  title: 'Granth (structure + information)',
  type: 'document',
  groups: [
    {name: 'structure', title: 'Structure', default: true},
    {name: 'info', title: 'Book information'},
    {name: 'source', title: 'Source and review'},
    {name: 'auto', title: 'Automatic'},
  ],
  fields: [
    // --- structure: the same for the whole granth ---
    defineField({name: 'code', title: 'Studio code (CS, SS, AH ...)', type: 'string', group: 'structure', readOnly: true}),
    defineField({name: 'titleSa', title: 'Title (Sanskrit)', type: 'string', group: 'structure'}),
    defineField({name: 'titleEn', title: 'Title (English)', type: 'string', group: 'structure'}),
    defineField({name: 'group', title: 'Category (Bruhattrayi, Nighantu ...)', type: 'string', group: 'structure'}),
    defineField({name: 'rank', title: 'Order in the sidebar', type: 'number', group: 'structure', readOnly: true}),
    defineField({name: 'flat', title: 'Has no Sthana (chapters only)', type: 'boolean', group: 'structure'}),
    defineField({name: 'sthanas', title: 'Sthanas of this granth', type: 'array', group: 'structure', of: [{
      type: 'object', name: 'granthSthana',
      fields: [
        defineField({name: 'number', type: 'number'}),
        defineField({name: 'nameSa', title: 'Name (Sanskrit)', type: 'string'}),
        defineField({name: 'nameEn', title: 'Name (English)', type: 'string'}),
      ],
      preview: {select: {title: 'nameSa', subtitle: 'nameEn', n: 'number'}, prepare: ({title, subtitle, n}: any) => ({title: `${n}. ${title || ''}`, subtitle})},
    }]}),
    // --- book information ---
    defineField({name: 'subtitle', title: 'Subtitle', type: 'string', group: 'info'}),
    defineField({name: 'authors', title: 'Author(s)', type: 'array', of: [{type: 'string'}], group: 'info'}),
    defineField({name: 'commentators', title: 'Commentator(s)', type: 'array', of: [{type: 'string'}], group: 'info'}),
    defineField({name: 'commentaryName', title: 'Name of the commentary', type: 'string', group: 'info'}),
    defineField({name: 'commentaryLanguage', title: 'Language of the commentary (PDF import)', type: 'string', group: 'info'}),
    defineField({name: 'translators', title: 'Translator(s)', type: 'array', of: [{type: 'string'}], group: 'info'}),
    defineField({name: 'editors', title: 'Editor(s)', type: 'array', of: [{type: 'string'}], group: 'info'}),
    defineField({name: 'period', title: "Original author's period", type: 'string', group: 'info'}),
    defineField({name: 'publisher', title: 'Publisher', type: 'string', group: 'info'}),
    defineField({name: 'printer', title: 'Printer', type: 'string', group: 'info'}),
    defineField({name: 'publicationPlace', title: 'Place of publication', type: 'string', group: 'info'}),
    defineField({name: 'publicationYear', title: 'Year (CE)', type: 'number', group: 'info'}),
    defineField({name: 'publicationYearLabel', title: 'Year as printed', type: 'string', group: 'info'}),
    defineField({name: 'edition', title: 'Edition', type: 'string', group: 'info'}),
    defineField({name: 'languages', title: 'Languages', type: 'array', of: [{type: 'string'}], group: 'info'}),
    defineField({name: 'subject', title: 'Subject', type: 'string', group: 'info'}),
    defineField({name: 'summary', title: 'Summary', type: 'text', group: 'info'}),
    defineField({name: 'cover', title: 'Cover', type: 'image', group: 'info'}),
    // --- source and review (written by the PDF importer, edited on the review site) ---
    defineField({name: 'source', title: 'Where the text came from', type: 'object', group: 'source', fields: [
      defineField({name: 'url', title: 'Link to the source (PDF page, website)', type: 'string'}),
      defineField({name: 'archiveId', type: 'string'}), defineField({name: 'archivePage', type: 'string'}),
      defineField({name: 'license', type: 'string'}), defineField({name: 'rights', type: 'string'}),
    ]}),
    defineField({name: 'reviewStatus', title: 'Review status', type: 'string', group: 'source', options: {list: ['unreviewed', 'approved']}}),
    // --- automatic: counts and public-page data (weekly job) ---
    defineField({name: 'stats', title: 'Counts from the PDF import', type: 'object', group: 'auto', readOnly: true, fields: [
      defineField({name: 'chapters', type: 'number'}), defineField({name: 'verses', type: 'number'}),
      defineField({name: 'versesWithCommentary', type: 'number'}), defineField({name: 'pdfPages', type: 'number'}),
    ]}),
    defineField({name: 'publicPage', title: 'Public page data (weekly job)', type: 'object', group: 'auto', readOnly: true, fields: [
      defineField({name: 'ready', title: 'Ready to publish', type: 'boolean'}),
      defineField({name: 'units', title: 'Verses + groups', type: 'number'}),
      defineField({name: 'updatedAt', type: 'datetime'}),
      defineField({name: 'json', title: 'Page data (JSON)', type: 'text', rows: 6}),
    ]}),
  ],
  orderings: [{title: 'Sidebar order', name: 'rank', by: [{field: 'rank', direction: 'asc'}]}],
  preview: {select: {title: 'titleEn', subtitle: 'code'}},
})

// Add to your schema list:   types: [chapter, ...automationTypes, ...structureTypes, ...glossaryTypes, ...]
export const structureTypes = [granthType]
