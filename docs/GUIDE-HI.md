# संहिताालय ऑटोमेशन — उपयोग गाइड (हिन्दी)

यह गाइड बताती है कि यह प्रोजेक्ट **क्या करता है**, **कैसे चलाएँ**, और **GitHub + Cloudflare पर कैसे डालें**।
लक्ष्य एक ही है: **आपका Sanity Studio अपने-आप भरता रहे** और विद्वान केवल जाँचें और स्वीकृत करें।

> इस zip में स्क्रैपर (AyuReader, DCS, NIIMH आदि) **शामिल नहीं हैं और छुए नहीं गए हैं**।
> वेबसाइट से डेटा खींचने वाला हिस्सा जैसा था वैसा ही छोड़ा है (`pdf-import/sources.json` में सभी `command` खाली हैं)।

---

## 1. यह सिस्टम क्या करता है

तीन हिस्से हैं, और तीनों Sanity Studio में ही लिखते हैं:

| हिस्सा | कहाँ चलता है | क्या करता है |
|---|---|---|
| **PDF इम्पोर्ट** (`pdf-import/`) | GitHub Actions | स्कैन/डिजिटल PDF का हर पृष्ठ पढ़ता है (OCR), श्लोक और टीका अलग करता है, अध्याय बनाकर Sanity में डालता है। छन्द, श्लोक-संख्या, अक्षर-त्रुटि की जाँच करके संदिग्ध श्लोकों पर निशान लगाता है। किताब की जानकारी (लेखक, टीकाकार, प्रकाशन वर्ष, विषय-सूची) भी बनाता है। |
| **दैनिक AI जॉब** (`job/`) | GitHub Actions (रोज़) | स्वीकृत अध्यायों में **पदच्छेद (सन्धि-विच्छेद)**, **अन्वय**, **अनुवाद** (हिन्दी/अंग्रेज़ी…), टीका का अनुवाद, **छन्द**, लिप्यन्तरण, टैग, एक-पंक्ति सारांश, **समानान्तर श्लोक (cross-reference)**, और **शब्द-स्तर विश्लेषण** (विभक्ति, वचन, लिङ्ग, समास, धातु, अर्थ) भरता है। |
| **समीक्षा वेबसाइट** (`review-app/`) | Cloudflare Pages | विद्वान लॉगिन करके नमूना श्लोक देखते हैं, सुधारते हैं, **Approve / Reject** करते हैं। PDF समीक्षा में **पृष्ठ का चित्र बाईं ओर, पाठ दाईं ओर**। नई किताब भी यहीं से जोड़ी जा सकती है। |

### पूरा प्रवाह

```
PDF / लिंक  →  पृष्ठ-चित्र  →  OCR + स्वचालित जाँच  →  अध्याय (Sanity में draft)
      →  विद्वान "PDF review" में जाँचकर Approve करता है
      →  दैनिक जॉब: पदच्छेद, अन्वय, अनुवाद, छन्द, टैग, शब्द-विश्लेषण…  (सब "auto-draft" के रूप में)
      →  विद्वान "Sample review / Translations" में जाँचकर Approve करता है
      →  Studio में पक्का डेटा → आपकी सार्वजनिक वेबसाइट
```

**महत्त्वपूर्ण नियम (डेटा की सुरक्षा):**
- जिस अध्याय को किसी विद्वान ने **Approve या Edit** किया है, उसे सिस्टम **कभी दोबारा नहीं लिखता**।
- PDF वाला अध्याय जब तक **Approve नहीं हुआ**, दैनिक जॉब उस पर AI खर्च नहीं करता (`CHAPTER_FILTER`)।
- Sanity में कहीं भी AI/मॉडल का नाम नहीं लिखा जाता। मशीन का लिखा `auto-draft` कहलाता है।
- किताब की अपनी छपी टीका "मूल टीका" की तरह रखी जाती है; जॉब उसे बदलता या मिटाता नहीं।
- `vivechan` (विवेचन) AI से **नहीं** बनता — यह विद्वानों का काम है।

---

## 2. शुरू करने से पहले चाहिए

1. **GitHub खाता** (मुफ़्त)। *सार्वजनिक (public) repo* में Actions असीमित मुफ़्त हैं; निजी repo में 2,000 मिनट/माह।
2. **Cloudflare खाता** (मुफ़्त)।
3. **Sanity project** — Project ID, और एक **Editor token** (Sanity Manage → API → Tokens → Add token → *Editor*)।
4. **Google Gemini API key** (aistudio.google.com)। जितनी ज़्यादा key, उतना ज़्यादा कोटा — पर तभी जब हर key **अलग Google project** की हो।
5. (वैकल्पिक) DeepSeek key; WhatsApp सूचना के लिए Evolution API सर्वर।

> **सावधानी:** token/password कभी फ़ाइल में न लिखें, न चैट में भेजें। वे केवल GitHub *Secrets* और Cloudflare *Variables* में रहते हैं।

---

## 3. चरण 1 — Sanity Studio में schema जोड़ना (सबसे पहले)

यह **जॉब चलाने से पहले** ज़रूरी है, वरना Studio "unknown field" चेतावनी दिखाएगा।

`studio/schema/` में अब **सिर्फ़ 3 फ़ाइलें** हैं:

| फ़ाइल | क्या करना है |
|---|---|
| `chapter.ts` | आपकी पुरानी `chapter.ts` की जगह रखें। यह **एक अध्याय** का schema है: आपका पूरा schema + नए फ़ील्ड (छन्द, टैग, शब्द-विश्लेषण, PDF-जानकारी)। जो बात पूरे ग्रन्थ के लिए एक-सी है (ग्रन्थ का नाम, स्थान-नाम, लेखक, संस्करण) वह अब यहाँ नहीं, `structure.ts` के `granth` document में है। आपके पुराने फ़ील्ड (`ayureaderExtras`, `padacchedaVersions`…) जस के तस हैं। |
| `structure.ts` | पुरानी की जगह रखें। श्रेणी > ग्रन्थ > स्थान की सूची + हर ग्रन्थ का `granth-<CODE>` document (पुराने `granthInfo` और `granthStats` मिलकर यही बने हैं)। schema-types में `...structureTypes` भी जोड़ें। |
| `glossary.ts` | आपकी मूल फ़ाइल, बिना बदलाव — बदलने की ज़रूरत नहीं। |

**बस एक पंक्ति जोड़नी है:** अपनी schema-types सूची में `chapter` के बाद `...automationTypes` जोड़ें:
```ts
import {chapter, automationTypes} from './chapter'
// types: [chapter, ...automationTypes, ...glossaryTypes, ...बाकी]
```
फिर `npm run dev` से जाँचें और `npx sanity deploy` करें।

---

## 4. चरण 2 — GitHub पर डालना

1. github.com → **New repository** → नाम `samhitalay-automation` → *Public* (सुझाया गया) → Create।
2. अपने कंप्यूटर पर zip खोलें, फ़ोल्डर में टर्मिनल (Windows: PowerShell / Git Bash) खोलें:

```
cd samhitalay-automation
git init
git add -A
git commit -m "first version"
git branch -M main
git remote add origin https://github.com/आपका-नाम/samhitalay-automation.git
git push -u origin main
```

3. **Secrets जोड़ें:** repo → *Settings → Secrets and variables → Actions → Secrets → New repository secret*

| Secret | मान |
|---|---|
| `SANITY_PROJECT_ID` | आपका Sanity project ID |
| `SANITY_TOKEN` | Editor token |
| `GEMINI_API_KEYS` | key1,key2 (कॉमा से अलग, कोई space नहीं) |
| `DEEPSEEK_API_KEYS` | वैकल्पिक |
| `PDF_GEMINI_API_KEYS` | वैकल्पिक — OCR के लिए अलग Google project की key, ताकि दैनिक जॉब का कोटा न खाए |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | वैकल्पिक — सूचना के लिए |

4. **Variables (वैकल्पिक):** उसी पेज पर *Variables* टैब — `REVIEW_URL` = आपकी समीक्षा साइट का पता (चरण 3 के बाद), `SANITY_DATASET` (डिफ़ॉल्ट `production`)।
5. **Workflow permissions (केवल ज़रूरत पड़ने पर):** *Granth public-page info* जॉब खुद लिखने की अनुमति माँगता है। यदि उसका commit चरण 403 त्रुटि दे, तो *Settings → Actions → General → Workflow permissions →* "Read and write permissions" चुनें।
6. **पहला परीक्षण:** *Actions* टैब → **Samhita daily AI job** → *Run workflow*। लॉग की पहली पंक्तियों में `book order for this run` दिखे और कोई error न हो।

> GitHub 60 दिन बिना गतिविधि के schedule बन्द कर देता है — Actions टैब से एक क्लिक में फिर चालू करें।

---

## 5. चरण 3 — Cloudflare Pages पर समीक्षा साइट

1. dash.cloudflare.com → **Workers & Pages → Create → Pages → Connect to Git** → अपना repo चुनें।
2. Build settings **ठीक यही**:
   - **Root directory:** `review-app`
   - **Build command:** `npm run build`
   - **Build output directory:** `dist`
3. **Save and Deploy**। (`wrangler.toml` कभी न जोड़ें — इससे dashboard के variables लॉक हो जाते हैं।)
4. Deploy के बाद: *Settings → Variables and secrets* (Production) में जोड़ें:

| Variable | प्रकार | उदाहरण / अर्थ |
|---|---|---|
| `SANITY_PROJECT_ID` | Text | Project ID |
| `SANITY_TOKEN` | **Secret** | Editor token |
| `REVIEW_USERS` | Text | `alice:pass1,bob:pass2` — सिर्फ़ अक्षर/अंक, कोई space या कॉमा पासवर्ड में नहीं। यही username `reviewedBy` में लिखा जाता है। |
| `SESSION_SECRET` | Secret (वैकल्पिक) | कोई लम्बा यादृच्छिक वाक्य |
| `SANITY_DATASET` | Text (वैकल्पिक) | डिफ़ॉल्ट `production` |
| `GITHUB_TOKEN` | **Secret** | "Add book" टैब के लिए: GitHub fine-grained token, केवल इसी repo, अनुमति **Actions: Read and write** |
| `GITHUB_REPO` | Text | `आपका-नाम/samhitalay-automation` |
| `GITHUB_DISPATCH_TOKEN` | Secret (वैकल्पिक) | अध्याय Approve होते ही दैनिक जॉब तुरन्त शुरू करने के लिए (वही अनुमति) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | वैकल्पिक | Approve/Reject पर सन्देश |

5. **Redeploy** करें (Deployments → ⋯ → Retry deployment)। साइट खोलने पर लॉगिन पेज आएगा।
6. साइट का पता (`https://<नाम>.pages.dev`) GitHub के `REVIEW_URL` में डालें।

यदि पेज पर *"Setup problem: REVIEW_USERS is not set"* दिखे, तो variable deployment तक नहीं पहुँचा — Production में जोड़कर फिर Redeploy करें।

---

## 6. रोज़ का उपयोग

### (क) नई किताब जोड़ना — तीन तरीके
1. **समीक्षा साइट → "Add book" टैब:** लिंक चिपकाएँ (Internet Archive, public Google Drive, सीधा .pdf) या PDF अपलोड करें (95 MB तक)।
2. **GitHub → Actions → "PDF import" → Run workflow:** `url` और `name` भरें।
3. **`pdf-import/links.txt`** में एक पंक्ति: `Rasendra Chintamani | https://archive.org/details/...` — commit करते ही अपने-आप शुरू।

किताब का नाम आपके Studio की सूची (`catalog.json`) से मिलाया जाता है, इसलिए सही Studio कोड, संस्कृत नाम और समूह मिल जाता है। न मिले तो अध्याय Studio में *"Unlisted books"* में दिखेंगे।

**पहली बार परीक्षण:** `max_pages = 5` और `auto_push = off` रखकर चलाएँ; run के *Artifacts* में `report.txt` और अध्याय JSON पढ़ें। ठीक लगे तो बिना सीमा के `auto_push = draft` से चलाएँ।

`pdf-import/settings.env` में `AUTO_PUSH`:
- `off` — केवल फ़ाइलें बनें, Sanity में कुछ नहीं
- `draft` — Studio में drafts बनें, आप Publish करें *(सुझाया गया)*
- `live` — सीधे पक्के documents

### (ख) PDF की समीक्षा (विद्वान)
समीक्षा साइट → **PDF review**:
- **Chapters:** बाईं ओर पृष्ठ-चित्र (श्लोक की जगह लाल डिब्बे में), दाईं ओर संस्कृत + टीका। संदिग्ध श्लोक पहले। पाठ सुधारें → **Approve chapter**।
- **Bad OCR – read again:** पढ़ाई बहुत खराब हो तो यह दबाएँ; अगला run उन पृष्ठों को दोबारा पढ़ेगा और अध्याय फिर समीक्षा-सूची में भेजेगा।
- **Book info:** किताब की जानकारी जाँचें, सुधारें, *Approve for the public page*।
- **History:** किसने क्या Approve/Reject किया।

### (ग) AI से भरे डेटा की समीक्षा
- **Sample review:** हर अध्याय के कुछ यादृच्छिक श्लोक — *Approve / Reject / ✎ Edit*।
- **All verses:** सारे श्लोक, फ़िल्टर (flagged / कम match / unreviewed)।
- **Translations:** टीका और अनुवाद का नमूना; सब Approve करें, या मिटाकर दोबारा बनवाएँ।
- आपका **Edit** सबसे कीमती है: जॉब अगली बार इन्हीं सुधारे हुए श्लोकों से सीखता है (`FEWSHOT_K`)।

### (घ) स्वचालित जॉब कब चलते हैं

| Workflow | कब | काम |
|---|---|---|
| Samhita daily AI job | दिन में 6 बार | पदच्छेद + अन्वय |
| Samhita translations | दिन में 2 बार | अनुवाद, टीका-अनुवाद |
| Samhita enrichment | दिन में 2 बार | छन्द, लिप्यन्तरण, टैग, सारांश, cross-ref, शब्द-स्तर |
| PDF import | हर 6 घण्टे + `links.txt`/PDF बदलने पर | अधूरी किताबें आगे बढ़ाता है |
| Granth public-page info | सोमवार | हर किताब की गिनती (`public-data/`) |
| Export / compare | हाथ से | किताब JSON/Markdown/EPUB में निकालना; दो संस्करणों की तुलना |
| Clean AI/model names | हाथ से | पुराने डेटा से मॉडल नाम हटाना (पहले `apply` बिना टिक के) |

कोटा खत्म हो तो जॉब रुक जाता है और अगला run वहीं से जारी रखता है — कुछ दोबारा खर्च नहीं होता।

### (ङ) सेटिंग बदलना
`job/settings.env` और `pdf-import/settings.env` को GitHub पर सीधे खोलकर ✏️ से बदलें (इनमें key/token कभी न लिखें)। मुख्य:
- `TRANSLATION_LANGS=English,Hindi` — भाषाएँ बढ़ाएँ (पहले Studio schema की भाषा-सूची में जोड़ें)
- `PDF_OCR_MODEL`, `GEMINI_MODEL` — **जाँच लें कि ये मॉडल नाम आपके Google खाते में उपलब्ध हैं**; मैंने इन्हें बदला नहीं है
- `CHAPTER_FILTER` — खाली करें तो PDF अध्यायों का Approval-इन्तज़ार बन्द
- `MAX_CHAPTERS_PER_RUN` — निजी repo में मिनट बचाने के लिए सीमा लगाएँ

### (च) Studio में नई किताब जुड़े तो
`structure.ts` में किताब जोड़ने के बाद दोनों catalogs ताज़ा करें, फिर commit करें:
```
sh tools/update-catalogs.sh path/to/structure.ts
```

---

## 7. Studio में कौन-सा फ़ील्ड कौन भरता है

| फ़ील्ड (श्लोक/समूह पर) | कौन भरता है |
|---|---|
| `mula`, `teekas`/मूल टीका (`translations`) , `pdfMeta` | PDF इम्पोर्ट |
| `sandhiviccheda`, `anvaya` | दैनिक जॉब (`auto-draft`) |
| `translations` (English, Hindi…), टीका-अनुवाद | translations जॉब (`auto: true`) |
| `chandas`, `laghuGuru`, `syllableCount`, `transliterations` | enrichment (बिना AI) |
| `verseType`, `tags`, `summaries` | enrichment (AI, drafts) |
| `crossRefs` | enrichment (बिना AI) |
| `words`, `dhatus`, `wordsMeta` | शब्द-स्तर जॉब |
| `vivechan` | **केवल विद्वान** |
| `granth-<CODE>` document (किताब-जानकारी) | PDF इम्पोर्ट; समीक्षा साइट पर जाँच |
| `granth-<CODE>` का `publicPage` (गिनती) | `granth_info.py --push` (वैकल्पिक) |

पुराना डेटा नए ढाँचे में लाने का one-time migration (**undo सहित**): Actions > *Granth structure migration* — पहले `plan`, फिर `apply`; वापस जाने के लिए `undo`। पूरा नक्शा: `docs/FIELD-MAP.md`।

---

## 8. आम समस्याएँ

| लक्षण | कारण / हल |
|---|---|
| Studio में "unknown field" चेतावनी | चरण 1 के schema files नहीं जुड़े — जोड़कर Studio redeploy करें |
| साइट पर "Setup problem: … not set" | Variable *Production* में नहीं डाला, या Redeploy नहीं किया |
| लॉगिन के बाद बार-बार Sign in | `REVIEW_USERS` बदला गया है — नया पासवर्ड लें |
| "Add book" में GitHub error | `GITHUB_TOKEN` की अनुमति *Actions: Read and write* नहीं, या `GITHUB_REPO` गलत है |
| PDF import बीच में रुका | कोटा/समय सीमा। अगला run जारी रखेगा। `PDF_MAX_PAGES_PER_RUN` से सीमा तय होती है |
| अध्याय Studio में "Unlisted books" में | किताब का नाम `catalog.json` से नहीं मिला — `links.txt` में `| STUDIO_CODE` जोड़ें |
| दैनिक जॉब PDF अध्याय पर कुछ नहीं कर रहा | अध्याय अभी Approve नहीं हुआ (यही अपेक्षित है) |
| Actions चलना बन्द | 60 दिन की निष्क्रियता — Actions टैब में फिर चालू करें |
| "workflow is not valid" | YAML में खाली जगह/उद्धरण बिगड़े — मूल फ़ाइल फिर से लें |

---

## 9. कानूनी और सुरक्षा बातें

- **कॉपीराइट:** स्कैन की गई किताब की छपी टीका किसी सम्पादक/अनुवादक की हो सकती है। सार्वजनिक पेज पर डालने से पहले `edition`, `sourceCredit`, `license` भरें, या उस किताब के लिए `public: false` रखें। (`GRANTH-PAGE.md`, `docs/PUBLIC-PAGE.md`)
- **अपलोड की गई PDF** Sanity में फ़ाइल के रूप में रहती है; लिंक जिसके पास है वह खोल सकता है।
- `settings.env` public repo में सबको दिखती है — इसमें कोई गुप्त बात न रखें।
- टोकन लीक हुआ हो तो तुरन्त Sanity/GitHub/Cloudflare में उसे **रद्द करके नया बनाएँ**।
- दैनिक जॉब की गुणवत्ता जाँच (`sandhi-letters`, `anvaya-words`) केवल **चेतावनी** है; अन्तिम निर्णय विद्वान का है।
