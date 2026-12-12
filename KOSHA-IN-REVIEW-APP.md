# Koshalaya in the Samhita review app

One review website for everything. Two new tabs in https://samhitalay-automation.pages.dev:

* **Add kosha**: paste the link of a scanned dictionary (Internet Archive etc.) and its name. Page numbers are optional: empty = the whole book is read and the AI skips the preface, abbreviation list and index by itself. The importer (GitHub Actions, repo koshalaya-automation) reads the pages and writes draft glossary entries. Progress and "Read more now" are on the same tab.
* **Glossary**: review the drafts (from kosha pages and from words used in your verses): fix part of speech / gender / meanings, Approve or Reject.

Nothing is typed into GitHub any more to add a kosha. The old separate Koshalaya review site (review-app folder of koshalaya-automation, Cloudflare project "Koshalaya review") is no longer needed: delete that folder and project.

## One-time setup (Cloudflare Pages > samhitalay-automation > Settings > Variables and secrets > add, then redeploy)
| Name | Type | Value |
|---|---|---|
| `KOSHALAYA_PROJECT_ID` | Text | the Koshalaya Sanity project id |
| `KOSHALAYA_TOKEN` | Secret | an Editor API token of the Koshalaya Sanity project |
| `KOSHA_REPO` | Text | `teamayupedia2/koshalaya-automation` |

`GITHUB_TOKEN` (already there for "Add book") must also be allowed to start workflows in the koshalaya-automation repo:
GitHub > Settings > Developer settings > Fine-grained tokens > your token > Repository access > add **koshalaya-automation**, permission *Actions: Read and write*. (A token made for one repo only cannot start workflows in another.)

In the koshalaya-automation repo (Settings > Secrets and variables > Actions) the secrets `GEMINI_API_KEYS` and `KOSHALAYA_TOKEN` and the variable `KOSHALAYA_PROJECT_ID` must exist, as before.

## Use
Add kosha > name, link, first/last page > Start import. The importer also continues every unfinished kosha once a day by itself.
When "Drafts ready" shows, open the Glossary tab. Approved drafts are exported with GitHub Actions > Glossary (koshalaya-automation) > mode `export`, then applied on your computer with `python sanskrit_glossary.py patch FILE`.
