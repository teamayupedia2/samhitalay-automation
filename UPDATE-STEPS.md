# Updating your project with this zip (Windows)

This zip is COMPLETE. It merges samhita-pipeline-MERGED, samhita-pdf-automation and review-pdf-page, so you do not need the older zips. See START-HERE.md.

NAME CHANGE: the project is now called `samhitalay-automation`. If your folder is still `samhita-pipeline`, either rename it or use your own folder name in the
commands below. The name only matters for the folder and (optionally) the GitHub repository (GitHub > Settings > General > Rename; the old address keeps redirecting).
Cloudflare variable `GITHUB_REPO` must match the repository name if you rename it.

1. Open a terminal in your project and save your state:
       cd D:\samhitalay-automation
       git status
       git add -A
       git commit -m "before final update"
       git pull --no-rebase --no-edit -X ours

2. Unzip this file somewhere else, e.g. D:\new  (you get D:\new\samhitalay-automation).

3. Copy everything over your project (overwrites files, keeps your .git folder and your secrets, which are not in files):
       xcopy D:\new\samhitalay-automation\* D:\samhitalay-automation\ /E /Y /I /H

4. Remove old files that no longer exist (it is fine if some are not found):
       cd D:\samhitalay-automation
       git rm -f --ignore-unmatch review-app/wrangler.toml review-app/lib/granth-order.json review-app/lib/granth-rank.js

5. Update your Sanity Studio schema: replace your Studio's `chapter.ts` and `structure.ts` with the ones in `studio\schema\`
   (`chapter.ts` imports from `./structure`, so keep both files in the same folder; `glossary.ts` is unchanged),
   add `...automationTypes` and `...structureTypes` to your schema types
   (`import {chapter, automationTypes} from './chapter'`  and  `import {structureTypes} from './structure'`), then redeploy the Studio. Do this BEFORE running the job.
   `structure.ts` now also defines the `granth` document type (it replaces `granthInfo` and `granthStats`: remove those from your schema list if you added them by hand).

6. Push:
       git add -A
       git commit -m "Final update: catalog order, translations, neutral names, new review screens"
       git pull --no-rebase --no-edit -X ours
       git push

7. Cloudflare rebuilds the review site by itself (about 1-2 minutes). Everyone has to sign in again once.
   Do NOT add a wrangler.toml. Variables there stay as they are: SANITY_PROJECT_ID, SANITY_TOKEN, REVIEW_USERS.

8. On GitHub (repo > Actions), in this order:
   a) "Samhita daily AI job" > Run workflow. In the log, the first lines must show your models, 'book order for this run' and no errors.
   b) "Clean AI/model names from Sanity" > Run workflow with apply UNTICKED, read the counts, then run again with apply TICKED.
   c) "Samhita translations" > Run workflow (mode: both).

GitHub secrets needed (Settings > Secrets and variables > Actions > Secrets):
   SANITY_PROJECT_ID, SANITY_TOKEN (Editor), GEMINI_API_KEYS (comma separated), DEEPSEEK_API_KEYS (optional),
   N8N_WEBHOOK_URL, N8N_WEBHOOK_SECRET.
All other settings are in job/settings.env (edit it on GitHub with the pencil icon).

8b. Granth structure migration (once; has an UNDO): Actions > "Granth structure migration" > Run workflow.
   First `action = plan` and read the log, then `action = apply` (tick keep_chapter_fields while your website still reads chapter.samhita / sthanaName).
   To go back: the same workflow with `action = undo`. Details: docs/FIELD-MAP.md.

9. PDF import (new, optional): in repo > Actions > "PDF import" > Run workflow with
   url = a link to the book, name = Rasendra Chintamani, max_pages = 5, auto_push = off. Read the log and the report in Artifacts.
   Then run it again without the limits (auto_push = draft), publish the drafts in the Studio, and review them on the site
   ("PDF review" tab). No new secret is needed (optional: PDF_GEMINI_API_KEYS, keys from another Google project).
   After step 8 the review site's "PDF review" tab appears after Cloudflare rebuilds.

10. Add book from the review site (new, optional). Cloudflare Pages > Settings > Variables and secrets (Production), add:
       GITHUB_TOKEN  (Secret)  a fine-grained token for THIS repo only, permission "Actions: Read and write"
       GITHUB_REPO   (Text)    owner/name
    then redeploy. The review site now has an "Add book" tab (link or PDF upload).

11. Public pages (new, optional): fill job/granth-about.json (author, period, summary, licence ...) for the books you want public,
    then Actions > "Granth public-page info" > Run workflow with book = CS as a test. Details: GRANTH-PAGE.md.
