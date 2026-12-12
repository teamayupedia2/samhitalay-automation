#!/usr/bin/env python3
"""
apply_kosha_to_review_app.py - adds two tabs to the Samhita review app: "Add kosha" (paste a link, name, first/last page; progress) and
"Glossary" (review the draft glossary entries). Run it in the samhitalay-automation repo root (the folder with job/ and review-app/).

  python apply_kosha_to_review_app.py --dry-run     only show what would change
  python apply_kosha_to_review_app.py               apply

NEW files: review-app/functions/api/kosha/[[path]].js, review-app/functions/api/gloss/[[path]].js, review-app/src/AddKosha.jsx,
           review-app/src/GlossaryReview.jsx, KOSHA-IN-REVIEW-APP.md (the Cloudflare variables to add)
EDITS:     review-app/functions/api/[[path]].js (two routes), review-app/src/App.jsx (two imports, two tabs)
Safe to run twice (parts already there are skipped; the Glossary part is skipped if an earlier script already added it). Backups in .apply-backup/<time>/.
"""
import argparse, base64, datetime, shutil, sys, zlib
from pathlib import Path

NEWFILES = {
 "review-app/functions/api/gloss/[[path]].js": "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",
 "review-app/functions/api/kosha/[[path]].js": "eNrNWW1z2zYS/u5fsdFkSrKVSNlJMxleHY+aOI6bTOyxleZuFNWGREiiTZEsX/xSlf/9ngVAiZLlXO8uH+rxxCS4WCz25dkHiOdRqxcEdJ3kM9Gi3ukx2a+jpAwmkcgknYqpzOltGY+LMIkdl87DadwJYwpzkvEkycYyoNE9TYxE7l3MwyCI5C1mu1c52YEohJvJm1Deyoz2KYcCGbCKWMyl4+54HvX08vgqKB+LGAIUhEqhyO7p9M1bsqU7dSmJSWTjWXgj3SSbOlTMRIF/JL3n+ZG4F3SVjHLKpAgohe1sm/obxkVC0yjJc9b45qz3tn/OS9vaNFYyh5BS1joyci0qxAib7mNQ6Y2wci11XS/ZEWWRzAVbS0dh8a4cYf004Z3xCkSnJ+d98kQaemqOJ+Bv/fPL+clHWpRZ1FbeaNMkzPLioE2RUH9uk+z6dRJINXKflPpTPO2NRtmBT61IjGQEt40h04J1sczbWHyy+X0uRRzGUyNSabMe/+m8QiAulbG/JKPOT3lUTl9dUpCMy7mMC/bA0uFtdobxmxqkcJ4mWdFSxk+i5JZzJS9EViCqyBgKi+1uGSdxEcalrN3Cq1bKGBVOXiGWd4WKZ05xcqvVHB32qalGBarehryRCLfOrtuwmJnJSqFHQSYmRU63IsTCUwyINM2SGxls15yV8Uozm8NRIjWaTNTAcss2NlyUOf3AHr8m5J6ST6aOyYpfRRaKUQRbHpbbKzqXBVvEjytBEQeUy3Emi9xp00jmYYBR1pvE9QP+yThpcypz6ettvD85f9f70PtX7+L07OSXw9f9i+M3ZPfhSqhZfeyfvD/8SPa5WqFNh0FYIFhFco3omu2tqgxuupJjVpCkqkyjhqY3vX7v/LDfWP3i7PD0xKxJlNzGMvM44WvFW2uJi8gE4rj/7tPP6xY6NC/h/ZEkEcHjyC04GbGgngYiTtL+u15fqcG3hOwJkr8zzUQYK2lszCeuRbaApdqAQj3ZpzPOEPb4bRYWsuVoQ+rN+mZbn0/O3r/9cPIZMCcnoowKvZOOLgH3fh7BQ8b6s8O3K7E5jHB2tBgtrvIkrmiSJXOyXNfTv1E48nKZ51gQQGothbkswsl9Q15/8QaDVBSz4VBJ76Ca4J6jd6h+a1YUae57nMruFFVQjtxxMreMzPUIMraMbxzaf0WXtfDTBYbcbclTuawoB6QU926YeDd73b3nne4ufj2G+0ujOMibite1mRyhP/8kC8kUlMrxtUnjCIDFkwFnsZp9XmQoCDtXEywHHSWNxFja3uBL2cVPh//sTobetE0WQQDyc9tx8yiEVJfVGN3TWdMqe9Eri1mShX+opPPp8meJSsxIb7+ZedVlG8k1lmnhkwWkgGY1x7uJA+PWHziSFiz4Z0d3gk4vDTu/yoyjaGEaPLXX2d3t7L1kqU+5zDq9KSCVv+ViPgsL0dEdyapqgz/0Ph4he2C199tAdP4YLvbaz6qn3s6OyO/j8bL30u8lwI531qbf20C6TMw5AovKocUOkdbGPVgw4tFEFuOZffl0cT1S7qg8pQCBD3I9gA0v5hLuCWAewzWMnqEwsB+fvu64DVxhVdZrADz22unfp9La8KFyXAVYS4J7XzUAN1chR6rbC2WYv9pV5cA79Y6uljvKXFaDqEMptmabCFcOC4cTsp9kbnLNtCEDRsdo+4dZlmT2lSv574ELQB1noSpyTrQrd44CZPqAl8tzlfDYX+ZqdK8uWS+wqMxiyGYyR2nvVJthmZeQljou6pkR5q+GRE/+O8ZkuZW/TzCqByURhHmqllfeD+O0LNZcfzuBvUvfrPCcUWYTyq2vBezoXeVxD8mbuKnaXuUJQ41rdsAyt5PKq42T+VeDOlXWO4/FAXTPpwZWcZ9h87nFWPWeTYzY7bXD6Mn+Pu11nz+MwKVhsbkIg6aHfbzYdXAL9HLbaQDsXrfrVOhwCbjIWsMO43FUBlK12QfO0e1ZUbNHm++Bo2OLFryN8TIbGyzUB82OqyH94zHuuyZsPlVDg7SpAP3m7sCba9O1vG/2Hh6s20+OKils60uM57lIbTtSklH9Yd+CayZhVMjMtlP1LXUjGU+xz1dwOwdDT0xNXSiTfN357HTQHbbpWRdBH8CK4XLcuHvXca+SMFbrtOkFHN9Y7k5pvHO1A777ju6UjkaonnednR15p/jERsEk8ZkE2uYFJ5Z6aJOqHW7sa40klmBR+zSwtlEE7m4bcMNDzbxYiqhEsIZL+6+V/U+w6uB6WGctr2Yc6Cwhl/FlodACUAfOXKZMTEGW55yqaop2E5ZCbsZJAQKtji8POLedS6lJXef4Y+fs8Nfjw8+d3umpOw8c9xIg+CPSe7l3JlrYO5fMp7MPtvGUi4Oc4/I35rYrivLF++Gp1+a8gYIC5xF2oilGM1MXP+2jJC0cOywOm16ERzZON5ZjNCxBl488NSQ1WMDl94OLAsAOLdSqj3OtIf1JSQZsqVeXQQ9kDWjrDLqu6/7YHdbqiS7CoD6bMvFskzqsakDgAlKI3NbHKi5b89hPCgG5NJi85ROtevog+EGfuT7K2/qxFwQa7ACPgTq+GqN+vm+89DC1TJGE+pFPXmdl/AnGLE1tpTIOuNJRLUkZF3Zz9/XR/w2v2WL3miuHffrN5Z3xkAFGlq91DZ3GAvXx8JussFS2toSuym+0xFLZ0NFchX/Wioczp9Jfqv89KfkI/CAp/9vWupr5jdorW3WQyuyCM3L/JffYzZ5a1U5p8JGt4PJIR9TAsOesV+MDCrTN82ydT2A7tdkX6iIB3hkMTU+5M60hBCu4c7kQRcFPOP5yHVwIxuYbsDceVA91ZfJAXaMwCv03V3wQc5dvqpR5aFbMows8o4f8p1RgyqD5yXY/WR8BsRPkbcC88TnIxc7KL6OVX4zWrxBEvfzWbMOR/UGyqcuEfdMlR64GrN09bqDYWeOLgi+D5avp6toNUjhd5PIYVTdyJxq3drsOx6SrIWddJBJNiWYmqavN7R464ivE5Z0HCWW6q93VXUtH7zd1FD/wv6CDeCEYF7oyt5hHNJ/CHAmF6sbJxvkZVsosRsPr6TtTBc1tYD+EgjCT44Jc4LKa4GwzwdZ+we54qw7Xv/3EDL4ive8ntnIMSI0ad2pp6lAtCGbYdb7mjlGCMGtpZn1qurq1Fbm6/FXPcTkfoXZBzmb1S30Vqy+XfWpxL6cXe2S/3PVevHzmtBTFy+nlrmPuVumnfdJxgxuQE/Xqcp7iOMFXSPVd4+0sifhjcr3pGp0zCm/BFXVKm1sZW0W+QbVebMwKmTOtrlaf6lvOy/VkBhvX5OINHxwdt0iOz08MC90wQnJOLh40aLRxE6cDWtRd2KfJWjP2lScq8vmKYAUdFoqzlIG1bO8Y+myuSPn+lp2joZvvGhN9t2utNW6f1q/9FWte6+Y+77LR0vX7sg/WF9/+snDrET5osEc+pYD21yKHf+rL8ZWwfmfvd53VjbmvCb76rkdAyvjR2iTP5spFl9ydEnec5c36So8ZgBpzlADNNHvQadE8+w8WGriPJ0DJw7swL/jEfsHoztiu2rxveiNyw9IBrZB7C3VMhDDLoUtIbHVgLTkX09sV6+K3JclavYBm8cuSaFlq7zWLUipMmphnzhBr+GB5LF5VQ2dtl+unbCYVvrZ9a+dLrn2w4NIk7IOWsxXz6/8beAD8pgrrwOsSeLlRdME2cmxtJceKQSmd+/Q0H+IctlAU2DR8+GaRb2xOgXXwCL7p/xKJt7bF7UmycjaqyL0wPsfA/1ufzVp7BFuqbxTataD+ZaJQkWICZKN3LrZOM3bK5lWQbKDtM76D0P0di1c7/wYF3UUG",
 "review-app/src/GlossaryReview.jsx": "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",
 "review-app/src/AddKosha.jsx": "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",
 "KOSHA-IN-REVIEW-APP.md": "eNqFVsFu4kgQvfsrSuQCCIi0R6SNxE6YDJvZJAqZWc0JGruAXuxuq7sdYikfv6/adsJk2d0Dst1uV7169eo1F3Rr/V7lqlakDYU901IVex0UOX7WfCRVlklyb7h7PvLG68C0tY74mV0d9trsJvR0tGTwPqiNl1D7EEo/vbz0TThkGKsq2EIFbc2kVDv2k4yfp0kypOFwlmV0ECTD4ZRK5ZFAsOTaHMhuSZFPlTGcUaZTCaBcTf2FCewMB5q5dK+fmTikkwEpk5EOnowqeEIPyESmKjbsPCnHZMsYIJ8SF2Wo6deY6bi3OdPG2gNpj1pVFuPIq9mC/EGXPj6Ujrcq5RGpzUYYieUApw9NXpPxC21qAcD5FrTgG12U1gEq9W90+FJtaBZr8CPkKW1Tt3TghKBBhNCmFK5i9KMD854yp7aBdrn1XnhgE5wGm/Tg7M6xb/b2HqWGwqJiY4+9pvSmw2gJS58mkfqbNo4w3/ZYNsUknvpbZ4sG4gmQuHi0Dggrz1I21bZyBD149oMpbfULtrsgzfMlc7qnS9ox2HG4KVgZiAYEzMrSWXQOYnrkvzgNkyS5s1FS0odQlzF6sNRSp0zdFIUlBdGoBltDtM0z8oy8Cvp5F3ZbVZRtv3kYQ9aQcC54APFcC0b0KbdVts2FOaAUdNT7GLU3EJzGUm7NDsEMc8bZlDLOOYpYhS6PENfGQZUXF4SpGgeNXngOVUn9k3wPkeorOjs9WF9yCMIgbr8rp9UmbzvjOXUcZB3sjKSTBkgzLnNbD5JXupPev9ITiMXlu8orXJPX8Xj89sOu9e398svs6+zHbPXweP/7/NPTanG9lu/4JeAiAnlnYoluYpA6jnRGH2I83d/O7+TzZUSHG2VonumAts8eFujlATDRh/+M+x509Th/uD+Bsw6sClVXEItWv1ye6yZ2J8n6ZvH05dtvHZ6+ymXKaknrGkfriRGJC6CvRSVDnXtLG8Y1t0doEbLzQYQN9R+2WPOdb57LGgd8mrTa/alt1zDP3JbQhX9f/KwhiZ1T2sRUYEVW42g1HF1hTErrhbmaVJrKtMdWY5DPARgOR4QchfZe4Axb55nSY+dw0VOGE+rP2hSFyhoubDR9GJQ1eU3ivzacK15hHQROBkmy+B8qqH/CwLKVqqB4fhPxVeeOg8ar2k3rm/kfi7vFCnJZ3c5/LNfxs39qrDPtLuC/STk2l1/g27Byjw6jYm7G8pvn5O08Ah45R0bxKBrB15wPlzkOqOiGUkUkpLH4D3YftZNag4IrVBZPS6rMVhvt99wlsCaFvChT9cm5kfwpg9u7bkw4qrRHfg/GRzjAuKG5c+7o5Z2VZp1zi43wS4SCLuuwp59PH2B/C9A/fwZdwWohhnUTZt3aCawz14hpW9NPbVFWUm9Msi7xjwCvvDL+AG2tunNqUmKUVcBJ8Hnxdb6eJH8De5n31g=="
}

ROUTE_ANCHOR = "  if (pth === '/api/books' || pth.startsWith('/api/books/')) return booksApi(ctx)\n"
IMPORT_ANCHOR = "import {onRequest as booksApi} from './books/[[path]].js'\n"
APP_IMPORT = "import BookCodes from './BookCodes.jsx'\n"
TAB_ANCHOR = "['imports', 'My imports'], "
RENDER = "      {tab === 'imports' && <MyImports api={api} post={post} />}\n"

# part -> (file, marker that says "already applied", [(anchor, text to insert right after the anchor)])
PARTS = [
    ("gloss-api", "review-app/functions/api/[[path]].js", "glossApi", [
        (IMPORT_ANCHOR, "import {onRequest as glossApi} from './gloss/[[path]].js'\n"),
        (ROUTE_ANCHOR, "  if (pth === '/api/gloss' || pth.startsWith('/api/gloss/')) return glossApi(ctx)\n")]),
    ("kosha-api", "review-app/functions/api/[[path]].js", "koshaApi", [
        (IMPORT_ANCHOR, "import {onRequest as koshaApi} from './kosha/[[path]].js'\n"),
        (ROUTE_ANCHOR, "  if (pth === '/api/kosha' || pth.startsWith('/api/kosha/')) return koshaApi(ctx)\n")]),
    ("gloss-tab", "review-app/src/App.jsx", "GlossaryReview", [
        (APP_IMPORT, "import GlossaryReview from './GlossaryReview.jsx'\n"),
        (TAB_ANCHOR, "['gloss', 'Glossary'], "),
        (RENDER, "      {tab === 'gloss' && <GlossaryReview api={api} post={post} />}\n")]),
    ("kosha-tab", "review-app/src/App.jsx", "AddKosha", [
        (APP_IMPORT, "import AddKosha from './AddKosha.jsx'\n"),
        (TAB_ANCHOR, "['kosha', 'Add kosha'], "),
        (RENDER, "      {tab === 'kosha' && <AddKosha api={api} post={post} />}\n")]),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    if not (root / "review-app").is_dir():
        sys.exit(f"{root} has no review-app/ folder: run this in the samhitalay-automation repo root (or pass --root).")
    backup = root / ".apply-backup" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    report = []

    def save_backup(rel):
        src = root / rel
        if src.exists() and not a.dry_run:
            dst = backup / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    n = 0
    for rel, blob in NEWFILES.items():
        text = zlib.decompress(base64.b64decode(blob)).decode("utf-8")
        p = root / rel
        if p.exists() and p.read_text(encoding="utf-8").replace("\r\n", "\n") == text:
            continue
        save_backup(rel)
        if not a.dry_run:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="")
        n += 1
        print(f"  {'would write' if a.dry_run else 'wrote'} {rel}")
    report.append(f"files: {n} new/changed")

    cache = {}
    for name, rel, marker, edits in PARTS:
        p = root / rel
        if not p.exists():
            report.append(f"{name}: SKIPPED ({rel} not found)")
            continue
        raw = cache.get(rel) or p.read_text(encoding="utf-8")
        nl = "\r\n" if "\r\n" in raw else "\n"
        text = raw.replace("\r\n", "\n")
        if marker in text:
            report.append(f"{name}: already applied")
            continue
        bad = [anchor for anchor, _ in edits if text.count(anchor) != 1]
        if bad:
            report.append(f"{name}: SKIPPED - anchor not found exactly once: {bad[0].strip()[:60]!r}")
            continue
        for anchor, new in edits:
            text = text.replace(anchor, anchor + new)
        cache[rel] = text.replace("\n", nl)
        report.append(f"{name}: {'would edit' if a.dry_run else 'edited'} {rel}")
    for rel, text in cache.items():
        save_backup(rel)
        if not a.dry_run:
            (root / rel).write_text(text, encoding="utf-8", newline="")
    print("\n".join(report))
    if not a.dry_run:
        print("\nNext: read KOSHA-IN-REVIEW-APP.md (3 Cloudflare variables + token access), then commit and push; Cloudflare redeploys by itself.")


if __name__ == "__main__":
    main()
