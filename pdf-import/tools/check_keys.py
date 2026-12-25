"""Run on your own PC:  GEMINI_API_KEYS=key1,key2,... python tools/check_keys.py
Tells for every key whether it is valid and which of your OCR models answer (or say 'daily quota')."""
import os, sys
from google import genai
keys = [k.strip() for k in os.environ.get("GEMINI_API_KEYS", "").split(",") if k.strip()]
models = [m for m in os.environ.get("PDF_OCR_FALLBACK_MODELS", "gemini-3.8-flash,gemini-4-hydrogen,gemini-3.6-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",") if m]
for i, k in enumerate(keys, 1):
    c = genai.Client(api_key=k)
    try:
        avail = {m.name.split("/", 1)[-1] for m in c.models.list()}
    except Exception as e:
        print(f"key {i}: INVALID / blocked -> {' '.join(str(e).split())[:160]}"); continue
    for m in models:
        if m not in avail:
            print(f"key {i} {m}: not available for this key"); continue
        try:
            c.models.generate_content(model=m, contents="say ok"); print(f"key {i} {m}: ok")
        except Exception as e:
            print(f"key {i} {m}: {' '.join(str(e).split())[:140]}")
