import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import rename_code as r
assert r.new_id("chapter-AH-1-2", "AH", "AHX") == "chapter-AHX-1-2"
assert r.new_id("drafts.chapter-AH-1-2", "AH", "AHX") == "drafts.chapter-AHX-1-2"
assert r.new_id("granth-AH", "AH", "AHX") == "granth-AHX"
assert r.new_id("chapter-AHA-1", "AH", "AHX") == "chapter-AHA-1"          # another book with a similar code is untouched
d = {"verses": [{"shlokaId": "AH.1.2", "groupId": "AH.1.2-3", "mula": "AH.1 text"}], "groups": [{"shlokaIds": ["AH.1.2", "XX.1"]}]}
r.fix_ids(d, "AH", "AHX")
assert d["verses"][0]["shlokaId"] == "AHX.1.2" and d["groups"][0]["shlokaIds"] == ["AHX.1.2", "XX.1"] and d["verses"][0]["mula"] == "AH.1 text"
print("test_rename OK")
