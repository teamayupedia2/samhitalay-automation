"""Books that print verses in groups, followed by ONE Sanskrit teeka and then ONE Hindi "भा.टी." for the whole group."""
import re

_D = "0-9०-९"
_BAR = r"(?:॥|।।|\|\|)"
MARK = re.compile(rf"{_BAR}\s*([{_D}]+)\s*(?:[-–—]\s*([{_D}]+)\s*)?{_BAR}")     # ॥८॥  ।।१३।।  ॥ ५–८ ॥
VERSE_END = re.compile(rf"{_BAR}\s*([{_D}]+)\s*{_BAR}")
BHA_TI = re.compile(r"भा\s*[.॰]\s*टी\s*[.॰]?")
_HINDI = set("है हैं के की का को से में और हुआ हुई हुए करता करती करते करने वाला वाले वाली जो यह इस उस था थी थे पर ही भी कि "
             "लिए होता होती होते चाहिए चाहिये नहीं एवं".split())


def is_grouped_book(blocks) -> bool:
    return any(b.get("kind") == "tika" and BHA_TI.search(b.get("text") or "") for b in blocks)


def split_mula(block: dict) -> list[dict]:
    """A mula block holding '... ॥१३॥ ... ॥१४॥' becomes one block per verse."""
    text = (block.get("text") or "").strip()
    if block.get("kind") != "mula":
        return [block]
    out, last = [], 0
    for m in VERSE_END.finditer(text):
        out.append({**block, "text": text[last:m.start()].strip(), "number": int(m.group(1))})
        last = m.end()
    if not out:
        return [block]
    rest = text[last:].strip()
    if rest:                                             # the start of the next verse
        out.append({**block, "text": rest, "number": block.get("number")})
    elif block.get("number") is not None:
        out[-1]["number"] = block["number"]
    return out


def _is_hindi(text: str) -> bool:
    toks = [t.strip("।॥,;:.()[]-–—") for t in text.split()]
    hits = sum(t in _HINDI for t in toks)
    return hits >= 2 and hits / len(toks) >= 0.12


def is_range_book(blocks) -> bool:
    """No "भा.टी." label, but commentaries end in ranges and both a Sanskrit teeka and Hindi are printed."""
    ranges = sanskrit = hindi = 0
    for b in blocks:
        if b.get("kind") != "tika":
            continue
        text = b.get("text") or ""
        ranges += any(m.group(2) for m in MARK.finditer(text))
        for kind, piece in split_tika(text, ""):
            if len(piece.split()) >= 8:
                sanskrit += kind == "teeka"
                hindi += kind == "hindi"
    return ranges >= 3 and sanskrit >= 3 and hindi >= 3


def split_tika(text: str, current: str) -> list[tuple[str, str]]:
    """-> [("teeka" | "hindi", text)]. `current` = the part the previous block of this group ended in (or "")."""
    text = text.strip()
    m = BHA_TI.search(text)
    if m:
        return [(k, t) for k, t in (("teeka", text[:m.start()].strip()), ("hindi", text[m.start():])) if t]
    for mk in MARK.finditer(text):                       # one block: Sanskrit teeka ॥५-८॥ and then the Hindi
        head, rest = text[:mk.end()].strip(), text[mk.end():].strip()
        if rest and _is_hindi(rest) and not _is_hindi(head):
            return [("teeka", head), ("hindi", rest)]
    if current == "hindi":                               # nothing but Hindi can follow Hindi inside one group
        return [("hindi", text)]
    toks = [t.strip("।॥,;:.()[]-–—") for t in text.split()]
    hits = sum(t in _HINDI for t in toks)
    return [("hindi" if hits >= 2 and hits / len(toks) >= 0.12 else "teeka", text)]


def verse_range(*texts):
    """(first, last) from the last range marker such as ॥५–८॥ in the commentary, else None."""
    found = None
    for t in texts:
        for m in MARK.finditer(t or ""):
            if m.group(2):
                found = (int(m.group(1)), int(m.group(2)))
    return found
