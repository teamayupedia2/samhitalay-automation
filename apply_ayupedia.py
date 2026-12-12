#!/usr/bin/env python3
"""
apply_ayupedia.py - one file that applies the AyuPedia changes to the samhitalay-automation repo. Pure Python, no git needed.

  site     review site: "AI" wording -> AyuPedia / neutral wording (review-app/)
  cleanup  job/clean_metadata.py (covers verses, groups, teekas; credits AyuPedia), its workflow, TRANSLATION_AUTHOR=AyuPedia
  teeka    NEW teeka workflow: job/teeka_daily.py, .github/workflows/teeka.yml, tests/test_teeka.py, docs/TEEKA-WORKFLOW.md,
           TEEKA_* settings, and translate.yml now defaults to verses
  docs     README.md and START-HERE.md notes

Usage (run from the repo root, the folder that contains job/ and review-app/):
  python apply_ayupedia.py --dry-run              show what would change, write nothing
  python apply_ayupedia.py                        apply everything
  python apply_ayupedia.py --only site,teeka      only some parts
  python apply_ayupedia.py --undo                 put back the files from the latest apply (and delete the files it created)
  python apply_ayupedia.py --undo --dry-run       show what undo would do
  python apply_ayupedia.py --undo 20261213-101500 undo a specific apply (folder name in .apply-backup/ayupedia-<time>)
  python apply_ayupedia.py --root PATH            repo folder, if you are not inside it

Safe to run again: edits that are already in place are skipped. Each part is all-or-nothing: if one edit does not fit your
file (the file was changed after this script was made) that part is skipped and reported; the other parts still go in.
Before anything is written, old files are copied to .apply-backup/ayupedia-<time>/ together with a manifest used by --undo.
Undo skips a file you edited after the apply (use --force to overwrite it anyway).
"""
import argparse, base64, datetime, hashlib, json, shutil, sys, zlib
from pathlib import Path

DATA = """
eNrtfXtzHMlx51epxeo8PeBMA1w9LA8XlLEkuISXBHkAVmsdZjzTmOnBtNDTPdvdQxAaToRshb2+cFz4D1t3EQrH3R/m+hSO8yMcoTvp/rC+yo
Y+wX2Ey19mVXd1Tw8A7nIl6kFpyelXVVZWVr4qM2uxkQaZv9FRiw1/FGQp/0r8Z4F/0fZms60gGvnP3Uk2DenJycmGUu9updll6N/tRu9uTXxv
hB+n8ejy7ru48pO7R950EmSe2t1X0pC8R0/eHQXPVDDa6W4kcZx1N+6+u0V37r6bDpNglqnscubTs2k8mod+d0OlyZAut+ifrakXRO530+f8jb
xOP7hbhoPgox8bLXUTAHcv509psN4vHbxejwC0kItPd2czfGmwiz/vjuNkqoahl6YH3hR9Dr1kRD3G0dH8dBpkO4uU/11So0r/eXfyzt2j4CxS
ATp8x34yK7U1nWc+NVY3TTP7q9A79cO7H6Z+EtGHxQN6FESzeaaeeeHc31mM3bl+Z6m8eRY/iIfzlH/di6ez0M/QqXmFB3Fv4kVn9KXjN9XOXZ
X62QNn4bruuKXMex3lu5mXnPmZy90sm0u1dVfm95eHohVCeeMRRAQGKqK39sZjf5g5DrewUMFYOcN50lRh7I1o6qlfuV7SF/Sj18QAhnGUZmrk
D4ORr3aUl15GQ+V4wyyII2lIhonW5K7a2dlRjcT/LnXWUL/3e+otamMcJFOncS/0vURlEx8klvnPMxWP6TJI1XDizTI/UWmsgkzRjcQ/8yM/8Q
jt32o0m3SdzZNI+sqSS9OtUt6FR1/M4jRzBlveLNjSTaVbX1n40TAe+R8e7gOtceRHGY9wSY8E1uWgKRT0hqFnlHjj7I3BEJPQG00Mn2OM+6Py
KO/wRL8Xx+epoy/uTfSLaqmGXjacKCy/BVbfXpI4vjv109Q7o3tLwLIEKb3pRPGGYEpzpfIfEpR+SBi4a3NOeQCpu3I3nXphePdoEl8E0ZlaPP
ayiTsNIicMiM23VEoPIjf0o7NsQryQcLawby3VMxq1n7rqMUP8H2iq6DGx/ZjAuDSUGc8zcO5xHIbxRcp34yQ4CyIvlAaU883tW+osjkct9Y3t
9u//Ac2KPzwnxkyKUkK3CEPxuWm2qX7x/b9RHk1AEBHWWyqKM7qklkbBMHMJBTyo8ljrxq/HkobB0He2W4oH3XSn3sxx5kJlhXB8k3EsZP1rid
867e3paHzId8o6XIkjC4NIwBuqq3E2Gr8qfy63Suwh8dCyxVgItiR+5jfUt5STuCMvINTzg5QUBmIVeNBQx5gMfkZk/934VE28VJ36fqT0a25D
dZT5/ltqoBx5saO+stC3l80BvVPT1iwYnqdgUvMZqTP0I1UROFkyj9xGk7/Zz9RFEIbUJbEtb6S8M9KhWSuaelkwpGm7dBtmsMRZHqdnzsDgYW
WgjV35PVK/+Lu/BeCNI8KeOvWG50RsCdFE5F9wR40lYcUfxsmIXqYhf2VBelnTJeQDlRaCqc9788SJ5mFIfI+u7nuZZy7BBh8FNI9Ns+x+TaY8
V2nlpZtNfP7umrmvafS3iQLWMIbHnmXZdaOtLdXdoHtqRqIxhf04TAjrpMgTu7rku8wPA6KDBGIe88KIcQiZJNh9dUsRUkQnOA1jQnDTVR9NaO
bwXY44/gj8exwT0ySWyH0bmmtpJk18lwhqOiUkecllC5dnxDyppam6SOLorKWmXnKufI84OfemTi8JpmjkqqcYgUo9YHviE2Ae/UdK9YgsqzQD
yKyyQKJy3zyKQMBkKpAxghjugGVPAG2QlsiAIZcn2cQjUiFsEMa8GXpJCf1p5nYjWRIf7B/cP6IlcSI62W8jpssw/ZKxXqPfvXs6zzJapqMg9U
5Df7SzOJ2nl+rFC/XWKEiyyyXMXJK252TlipFLY3TGXpj6zeXdI7rgeXp3S9q5u2ioxnJFX6ntpL7pLJnnLfMwgZFffP//3qwH2zvghRnR1DV9
sjb8HpOOMztzoeRg8Cc9zUmAA4FJLZcqC7IQTT+da451AeRrnZTnJ47EBmDidTKQ4iwhNVthQM3uxt1DP83iJP8gH1Z1RItpegab49105tnjwn
2XNCvipJl31o7PmYfiZxQ3lnf5OxcLYklaFX16d1nVqmZ3V1XQ35HB6yGDnFW9GjGUucKvhiYs5sAO1lWnne1UO72bM24C9+4VmM8xDUm8pCGP
CQWTmjGuce4xO/fUKcwJCIAotjh3LEa4ZuAglIKDqwswYlgawvZJkyB1IgsvNR9nxs7MmufnVCSOq/YgfQxvrU4pzea5P8vuqMt4nnA7qc3rCy
ZO3Jvh0cwhgkyjJtpoBQYV2UWCPrfsrlz4ScJzXMaGTCahA8+X+MSaw0UQjeM1H8Xn+AgvyFeWb/Z3s/xaZzlv4s2Z6zqN9/HlPgOa2qbwiKxq
zByhg+407heX6un9B42WahzbIyT8jP1smGOP3lHjJJ4KvsIgOncbvRaA1poXGj3UShhjAk2K0gS8nvp4gHdd9R6xXpBBCjsqC6K5X7Y1tHb4DT
WhvlLTD8w33c9Tj6fJ+XgeZ57aUoTEOEmb6PEonuqZUGMygegtTVq5VSwf0fi4jfnMZcMpn2sDUgpCImPJD8cGApoKf3oaaiDemwchj9ZQMbrf
JV11lg8aw72TP7fwcErfZkLm8KnA0pMuZvN04o9kgiK/U3yLpi7Rwz27NSLUIy8KsktXifNDFoOmXxJfNGtCHLSAM+8U3Qh7+B05gBx+62mhyj
7G84iN+jT3kJyczLxs0usRLxFWQvbMkxne8cIW22Yp4ZXs+wvwd3Bp0qY6bPYo9f7+8cMP3+vf3z96unt872H/+MkHewdk0un7h3tPnyiHSM9P
trCV1lQn+bOPnhx+8ODRk492eKbcyyn1ln/2YAf7vD3dC/607ypxQQClXuGghyMlLTMAOEVI+5tkcAld6jaO9x7tvX+4+7j/3pPjHMz85r2Hu8
f9/fsspw6+edD/aO+9h0+efND/8PCRcm6Vbj3c272/d0hUaN882rt3uHfcZCiV9sl3I20FLr6bxtFSllPDdbfk/2FwukWyMCVEE+obWLW/3pj/
9US7pTOLA5HUGS/znZPFDJ71DklrWqIjtx+MWipgFzS+3b/PN2lltTAry2Wv4jvkLWsy2QdfWYzcVAcAkD3SaCwVbrEBom8M3CwJpk6lhRRTb9
ya8FHE47HjR9Sh9sXBY/iLv/tzao47W5r7I3Az6sPLPFeWvp8shfPp1TH0QE8Xyo+SYDghzufCwzj4f//jb/+0aE12zepb68DfuOpSdAc5cPlg
ZKdMYTKcRXzeUbDBWsp1XQxwqd+zlNrfhmkwXtw3dTLyVaHVVlrLbfpTdvat9/Jd5+FrGR1fBsQOuLyjkl5y7vszYTJa0qZqQFILisaAdJzhHD
ZEegcbU4DCct8Zob/iJ1311sFTXuwcQxy6wt0+CrKJ08hF5dSbbWHzt7L5kHvnGpo39pmqIMBTn6VtfyKaEm5N56GHf7PgnP8dxmE8m8QRfo/j
OCM+z58m/piGEQ35IiZYk0bPLJLfuFkpe09+TSenqmuxqAmmQegl0Nos/eqhP0+CFMPtboxiP63sidMTmpop7+zmVvO32Lsek03eUtvt29vbzE
ou1Tj0zoxdfUHTMyGsY+P2Dj69ZM2xvFVrnMr3975NeNk66Xbn23+wvd3mf7/x1d7WWeFWIljv+8+8iBhKEqjQz7S3Pb7woZ2cRbgIEm/qgYco
Bz2NiG482R8eBWekVcvvdOYN/XRrcjkjbSZtGigiRJftKCdlJ55zRCw4OnNSYcnYFiYkOARqUzvz3O/GQeTQI60w1aJStr5/h8aboLHXWxImI/
8C8ahL/B6GvhfNZ5VIVRJVW/ykP/UzjyXQ7FLvuPH/nkR+OwvIHNPfd2gtT0n4pKDsLTWNRzRY6KKp6GRoQl3Q0shIuyV+43tJGBBzwSTAQjG8
gTomZMuqnl1mtBpVLSy2O3REDBAGXlvFEammCDlIxcV7Ec9DWGII++M9rC8bdrH8EkYk7nWjqQc722+b75kHZ7Hw0znZnEPuSnoirQZmcOqSyq
Gc48Pdg6NHu8f7Tw76ux8eP3xyuGN0ieaXhSStC2yqlMzzISxNL2if+dMgCmgtbcn1CBLB98/pDigYGjkeEFtv82I0b+KG0Y/se0AP7mAEm4Lv
bwsu2UgndUasj2ImtGmiJ2okH2aJF6Whx9vW1O6E7IruBk2hI/A2u/mmifUp2UmJWsXsKv5JQmIywSrOsKFNgIsGJZ1/PPdCYvTCShgrZGz7CY
DvljdrBDvWU2nAC97DOnXZ2EIMzpo/FuyiEfwGzk3NfDg5qbfWzoFeW3ZnRNOkKaiDJ6bXm/XghWmsHb+krCDiMCMceqn0I8r6Y5/9USQvRqn+
zS+R2jPyhsOJP/KgZ0XPvEvYp7IK1ZkvO00pMKUnTvOYNmNPM6FfIVXxmhf6Z5dT3wv6YuVr4/osiT9uaSOtRYLyrFWDTzCkD/b2nvaPnnx4eG
8PatiCR1BQWUuGZEiMFNvHT+7vPYKPgtW2xHeH8XQWhL6TdDeEUl4Ygn5xNsteDENvPvJfhCFJzxcfX/jRiynpA4kXvqC3px66oEb2SVJ+eLB/
3H+wv/eIW24s+uf+JVa0F16mAc9fS8+V/LZpaNnoRvce7j493jvs/0f6etxoNDZPyBpVOzvqK8God7LdWyzYOhVrlLVMjG7ipfdllXVoucyjzM
m/I40FT1KXJvKW+hMYt72muqu22T3Y3TAzhk+rs4imRV3BU/l10ltYY1ziFZqn+YxfkV+VV5ZLGgemqRuN/LEQXp8tbmc4aXZEnoiIPGTTMSUV
w88QI8j/8IBI50DYT0zLzjiHjA3gyrfSTsrfgQgQ6t2Tm5EQhSwDwLkNsHkx5FeybvNLrIT84hTA8hW7EH4VNCvL521xlccXUa4NzIKZHxI3uk
MUiIU9EkHL7KjdDqJhSJTbDv0zb3j5ZRL+8d7eB7sW5QsjI1KQFWDTectiXdUVgTXwqmuo4JOtgk1Wu2ywT9CC8ZZq/HYsuH6Q9rXI6ls4cTKz
9rTDJnNJaDgij7sbTZjRxyTz4DelKXesx7xQmoqFK/3QtjJIzhFpSzet/kUxtftOHVmnZG4QUk+91C9PV5krPK7qsrbcNYLOVmqha0XEKpq2C6
ABwHjNNxskCj1aQtMZyTwZT4mJgNNk7CCwe6KbJ71OscUajNlYuha95o/ZCCrual1h5xr8lrrU4NahHB+wWafbhR65ynyqYGUzpvwFT8PStYd8
gpW3s9PdWGQn3Q1cdDd6S/qvUW4izU7GeGm2dIV4etTkcTL3y68R9KvgdKrRK9XmGBncYA0ftT/zw9SvaW0eucRW/WjkVBttll+OTgrk99StHX
V7ndBqKc1X+8JXdx5whNNrFmVwgIE2iCqawF25Tx6usqXIL0kAlqIDMZA5VgoxMZDveRCNmisrBX9AXUJoeGdZkNb8StJCB1Bq0QcWhyUEtJDM
BQFNaM30w2MxZ9jQDMO2WK6+huGm9OpUr0KtET/Abb20DDJLpJoM9fI1Hxoc1y1fayHQh+U1TMIeH2HNolEsYxqyPb81g2PubYMtnsEj0j7maW
3XvFBYqYD8T0VgGS1DMdO4dDCecYWtyzvt00sGE9MCihS8relHr2PhKwugf+ka9GBBV+xDwooBaB7pjQcAxYTuVOxEvK3Hwc9XTMs1MGGRFzDI
Iq+ZHoNP2xA102PpUG5KahixBCaAk+rrvWZzzZyVeVIJQZUe149Cr94rBrFiyJn56tiRnV/6Esa4QKMnjgh6iOiWXpO8bSzkxJL7Jqsc14XKJ9
e52kco661yEF5Lcz2n2sTeqB8ki8RTGaaWiKLJ3lAWFiO+hSFnp2bA2RUDLuvDNYythvVcr1a1cpXOfodaa9bwWJmbKWvOHPDBg1jDUKdvBBvF
Pg0miuZkaq8hI0A/H8uF2P11ZbXAyO94bB2PFcz8cphrbX6s9enYkFrkX6wBPofFv8hH8QpStrzsQAfU0PrRiq5XN9hV5lnmJGtZKNbbqxuNa7
BhTJTPb6G8oqXyqhbLF7RcrrFgXtmSucqi0cPSwt52R9jYL7oCnZedFPRmXXLyl03gsoJfG2VfJz5FHs6vFKBfHI85q/BA4l5yNvOS1Hd3kzO2
B5/iKjHRQt7M9UajvqcfUpNtMOPwEgqD5FHSSuBUkT7vVtDtiR/OUAHH5yBYeFAkYEP23cg8JevWm4dZx+zUNXNq4qzUmcsQodPUwBGMIAfh6X
TgLkMhHREp2pwlZvh7v6eo4SDyR44edpMrIzhwkhFhYDKd3FO2uQmc9uAqa+S09SZipKa7iod1bb/1NMrANHgbSNy3hYM3DrGPwtVgUlXxDptd
t1xSZ/FNNtcav+KZLQlG7T4bTq51k+WrkmCr7B6seOPSzGQ90idrWra51+uAgqbcLTtnPidcK4pDHqAIE0G7YPhHHoMYxmcsDRpCvqMG+whdXg
SitTXsjfbGUi30m8siFtxJz4MZckIX+sey2VG2Fs3yJs688KQhil2jtzS7ikKhLWVeYNUJz62AhuKpiCM8Xt2qTVvrOgUbxze8PxkGaWa1yL4p
POQfKt+B5I7zpaunwWBGIuUZD52qMPstQXqqA0b80a8I7RzK5p6RAjg/3SID/nyMIiISTtLOw0kuTak6KZOFijqR2t3fWgmXkbwF5cQ6zIZ3IN
5Wj72IVAbeFHPV4Zz4Kunssj0mMJFmCe8tWGjq+6uxKS3FGZmSUV36DpzdBfUIaLt8Ow+7FezykGXHm3qI3wiIS2wGPL6D1BkgtqCCXAhyVwDs
u/Fp2XF0wy/lrvDFjv2aFNYjSgTZ71oikMvI2NLPkn3YuTFyDwgoyTw8rAaT3AxWCe4wg7QQ1IYG0MEuK+8lIZw18T8moLLUNNNWFmkWbct3V4
VJfWWxUFxaLtXLg+RoQyswDYmqU8ulqYP4ZkBjv6Y3IuS9sh5UAp8XOjq145xkUduW0aPdg/ePdvaiM+I0k9bDIBoFWA4HHMGCej4IAe5uHGsW
xgHEnFKqpldsELrqkY/s8L3HT4+/w0uGU6mjWPxvtHQIi243qol6Q+/bXAOMeogurbwriQCVxC+Pax/dUbfpze/OSc7bGzszhETTEnZQAkmsaZ
oswgGt9ce7f9zXu89H/ad7h/3DDw92tjHZbzRWDIP71WBnNZKU3bOVONJVqWIG71cFiqmbWZKMjvh8mXlLgZ6QGOscceiaSef4TnXIlnLyZOOA
3uJPyVhIq98D2aau1pFeDx1VXR3oggMMUvBuFJGLJVxdfHYKVV5b1rSLXaoro7jCMrRUMvJI6nGVh1k/tt1rwD7WAy681iYeo6U0oRInZlJtqg
nIjCAPxKoxM9IRtGE23C882JJAqwiWj7jmQpwP3F8VC8NJHAwtTT/mj2lWTk7jjLR7htSUf+nVSA+8BtSRIj+cJ4jZvyxJytcJkkCRA4Wu60DS
USRVoG4q2arS5DgPSzRWTceWBFDG1Fs7qiHdCt9fJ3ryYUvkFGRPu80t8JhuLO/qYSR1Kk9vhHaUk1nzauh3TMwSi67qE6CZxZ8Ow0IoPPsPRu
Bnp5dFN19k3FcIyreRhaOsFZCvpJxZ3VphVYKBa5ghGsYKfJQvdTBiDpU6ctUex8jsSBwpdbIimpR3SqqXywKJJAFYfJENYUBh4wHeAfZuHGXz
UUAih1jH1HNN6JgIOkBCenF6TkILciLxhixUICo4rYpnHxFknIgpD/K7psbCLPBJZU6D7/k8GM5VCmOknWs6NsPY67/Hma0kaQ6Pdr6xvc3y97
cF2Staxa8W88ycbq5U2G3VawsizjCXT7V5Suzhvu/PjggYFfn+SFq9v7f39Ijw0t99ut//YO87RzSVJFyyOyS9kmmIUjxkyBI6RZpJaFmb/wi5
fBkgMzuz5OUNpG3Jp+Iwz0EjOb9p1ZFnzh8NbT6tneB1pPGqFKAcLuLpI+xtjNRSBdM3Jm6bB5EKYewf7z0+2vla+aZQy9eIWsz9ew8/PPhA37
/9ddy/+XSQCsNJ5v6sHr0WOnPg1k3b26zicp6hhOLHY+XpSP0AsBCf58hc0nNQCyNL7QB+/zm8K8oJfZ3urhs59U1BBzHnUwl2RLiDSmdhkOVw
7R58e/c79M8DBLM+3b2/e+/ew737uzu3fxmLoKSVb6wSHt3WSVBlqq4ozXWzwHR1BZ1Di555KJosTpU8CW9dTlcZMiOCrbmgPwV+MY2S65ovAJ
lTJyXAJgEK2RImENo3naGykM4EKXLnbtS9HqsJbEiQEYKKlsna/rmenxdyGQ8uhWQnhNyw11w0ca9XMZMcCj14S4pA0pQSmG46ZFLmrC3eCawE
UuhFxLUkPTdIBQuYxo8ktzeTLRuiYZ0xw3UWZca3JB66BfuBb3PPZj/ORKS79lzfqsSiq9KbZlpuWfHm5TdKm9GkiFv1ogLMCe+DdKzUKSsao6
XsGJJKSEar3lcLu6FuO7nIKiLtIBZXI8J6inQpAoeN/BGtGG/sa6N/ph2UvBvf0bkDIC1+nXNbgzTVwxFKZ8vW6KyZfhde3pxCHSGgLfUYC3OC
X4a4iopcTYRuA0XdDe0AJ5sONbTAHYuwbY9ZZ3s+yxMAsKh1mKxOujC7hPkN1B7IL5LifnqZ5r/n82DUjUympc+ZmfqRuW6xbPoejbpbNFdN/P
BQcsjuQ2OhjzlgsZNm+cOKDcBCKdFQrMkocfZIzv8xzXn/wf4jYu4tBebc0iEyJIr2D1rq6eGTb+/fJ5FE7z6feKQYwq3/wCOT6R6K0Z+1lKkt
T78IiGzSp7/PW1fvzut0Fk5jMTktsySIsj7RC3YD+kYIdSNLapMgpHecPYf4fVWiS3Db17AtaDp5u1anNC2yaF/TIj/TLUInMI2+fZ26grwP0h
tWmrW0CWmWVQoLVm4c6gwUF+0kIrY0nGdwmqHABTL2lQ9BgIWCFGgjvMtOrZW+6zQLAWJbQg7WiHhqqGhkzTt6MAjAeWtHWrR1UWHkO3o6LZj4
AY+fq94mvit3jE7xBf9A0pHNQ4vy6DtHRB0MMUet4X/fIV0DyEWqxnOavEyXp5KJJSqeErtgLOtaDlzoDvW+lK1WGJutadxKxCqTZ8Qrh8b5B5
ayz2e8/NHRk4MOQuWJ1045wwbbgBxWBM+N67qCSaRTy613C0qzigIXmfh3uxvL3rIbPSAE7n177/A7Ck2bnBs79BPt5SmbnK/NmoTIXdFItKbD
pTPAlENf5+pLEKOtkaCeRVuZyqFol0vuh5fg5bo6QEc9C1JiniTQP3v5089e/oDZOP1E8isX8f/s5T9/9ul/kYrb0Tx9Rt2jUpQIYmpau23lNR
INzzyalgm39+dc6yMiTkzchuHTpQgYSgHvnlaa1NSfnpoaZHrJ0BA9rUahuf/52ct/pT6opza1bS4+bQPwT//0s5f/lX+9/Hd+88cCEMnC+7Gu
aABdzhM02jLLyxU3gegDJF0gn06dkmp1TiyOayTo4o7OZ5++bKnPPv2UxhbNp8RPQ1MXGtenXHFhSBQlQpslZWTUgYia9EiVJ6G398e7944ffU
fbJFz5Qbrfl5R+q24l7BXMr/TS0iPJxIUYk7DnKpK5XGlhqYTEbPJCK3zOQ4INAEziaCQpctJdKZNXdsGkENilXnrzKEUdF5bD3HPLwpgpg6er
9d1RXKTkIiBk8N4f9SFZMOrJAQ02X1ukbczD7IrVVV4T1oMStNwHry1Su57zIT/KIWQE48AfQenDGuoQbf7FZy//hWlEaOZnn738+WcvXzKt5L
//jN77CT/+F01En35iPvgxv/QPfP/H8ur/BoGZC/r8U3pIdPGyGxWwl7r+gco7E/rNe+YFVtc5Pql0rd/Ne9fXJQDMqP8c99Hmv5bg4K//Fz/4
B+7mx9IgDfX7/Ddumcf4miH4F15c0p78/ROGSX7/Mz/9M+7jrz57+d/ob8X//ADj1OOiVz+pQ9EaONvXAErP6yFtr4La5oZf5uyjDCwjeh2wWt
HMBRTJ198u+SSGj5FNYpk6ERksxPuahY3KgktrP5q5fERGfqERQWKZ30AJZ7eVvjJYYvnHDd+BHiWWHItCmhDCtIeyvVoKce0pxgxrXEFmxB6E
iGWTO1Gcm+Su2hfL0cv77uD3/JQ6JamXwZBMfFhez3jO5hiyIQsQGokAXGHN6Z8/0P/SSv15k2RnAo9YZk4YQLVD3dAdVrgDA4Dc7KBz1F6TYc
I3RIYb+BjkSd4Ms1d1TjKYqMW6P4NtOGTmT+zvVBGVaTzsFjg3Qs+4DBCdK7NYcjeQXn/JRgsfSVXITxEhJEvmIOrATtj1rRMR8plnpxI8FLqm
kZ5bKQU21/d9fyQW7VCfnGcIgsA5i/FNwnLGyE0Sbu6Zi7n4J2ZAL4HtFq7/0fB3+vv/MLf4+6Yl0F9VVltIymX2iqx+BeEpMp2M2mQux518WZ
KzWK2/TlKTJ/Pnho/n7Ndacar8yk/Mj3/im2DgP10F+ScMzT/Qg//82csfVVj7p91IkNWpdlQns8vDrordLyS8a4YOZvJTaeOaUdePWJ5VB10S
Z6/FemNHUb7txP4u8Q+akJMg+lY36j/c12nM3Q0WsX+p5B+hgx/KXNM/35d//opHzzf/mceDt/5W5uZnPNi/yH/9Zf7rr/ljKAEvZU7MhW5WX3
ySX/xYLkSP+Tczj3JResIN/J3ARaj8mWLN46eCYfyjieBTefNT+fpn8sE/5nDj2T/l0PxcWbP67wwQ2vg3ntm/1t/nYzEX/HV+8YkyqpF+zVzw
a/nFJwy+aGv8mrnQA9MXnwjR/TB/zVzwaz+yVsBfE28RRwG8Ev3Hh9b0/gXD94mQ5t/LOP/ZMJC/Zzx+oizC/Hd+jkXD14YUPslnIZ+5v6pOY4
6Hv6oi5aW1HH+0euvfDBrMrfJ4pNheuTbKSuW9UoULsMy+WQcOrsq1ABq+eD8b6oVqTOAb5V9T8Y7yb+M15Asp9uhqPzznw2lHKsRKFockqmYe
6ZsmjFQUPFKxTOltMfK03xurNH9JhD1XMYRcxl7OHfG08/qdmFKHMPT4OCN1NsfeD3uGp76HQhiRbzx27CbWcczsI4CL1h+V6higsq0cfCmpX3
J3hHoqpD3Qw9CPHGDdHdN4vTB0siZJddylSTD3MAm77f/ktb/XY+e4lYODVu6iQSu8NNdfNepNt/Q6vajeVd+se5kRn8ONavI76uS5S3I7mIG8
SVR9+mnrTsd1mie99i++/ze/+P7fNrpdTmhjR8hzVnQMNfUqDVmv4BbB8rxXVByRNGGeOE4Lpg6ZVjBc4qFQdLobmmb43uPDUvLjBHrjDjQ0h/
uQlkpdlvMS+IO7O+qrTGJ8tUW66nMHqOfXW+p2E29su7ffqSQtaJwVZyXnSDSkLILmNYmaZ14YjPTGNuiP+rjgPeQU/g8osdqF3NRFZxCh08dA
0kqZmxVqS/OcRLtoDRtYDoJj4Qvzw1GLfcdBIloSoxCvEAgcQWuSgrWCJhU7Uo5aIvVLN4Sink3JEMCNUoy89TI33OI4DnuCEw8K4rcRE72H0w
movwhB09wlv53H3SfY3d5Ri0TDxZpis6MSpgdssGjoy1AmGkQdvRXPMy4kUtAoV2JCsjR0c40OV1BVghQMlECQggK+nQ9DE6lTvZ1Essib/Bbj
2EoPTfxZ6BFIdEV/ItFk+UdTr8fVJBtqu0qlVZSNiSNwlM2CO1zyqBYE4rKURZmA1OAQz8noGczdLeVYhJUMGd7b1ndh3KKFhCKp2+7vf52Wj/
sNpgTuTFKpbOeWzrvedvnVP1gdURird3c0NPRjEnTWbNS8rT3GZKWMktjw4yB6BvtvRJpaHPqpF/rXo2cFMby7vGAYOu474+VziTYSF7Kxbsyx
ryUsEv2cUAvI0pRWO5iiFZMEYfkVaii90TT0qFcwNVssVM0Y/D7wqpdZdaEKHZeWdHkerE8sWm/JQqGv60hcZ5fqLFS01udrxzR1ct5r8Wt2T/
qWNTqTVHTl4MhUeZWxGTPwi49LWlo3MtPPq43KwhWIVsrBIblOf10up2RKSpi6EShh4JuiABWtAA/mp7jb7Tonf9LsbXa7zRfd7snJn3S7PVz1
NCPZkF5LApR7KvJ14QCK2tg/LOUz4TNXar4ZhkTqhGNrODmHqrx3RV8I1OeX7a5yjKz/0F4mGuPMXl3ZZunzsrXQXDSemC2QA5GnI7rzLr482j
24/3C//3j/YH230npbM4Gib5ltoZ98vks0JKB4ONugMuEC4A7A+dLnnvr/HFP/ueZDk4z1yVRmSAdW9MeJZAw7sgy8PITG1MlYmagpqbvUgN7r
xb7x4/2jo/2D9yvSrwKbzENbTIP1U/Za9LWP5z58293oGCUcTcYwm0ZIGOLV8pY40u1ShfMoyPokb5xhHI0qitu4IatJx94sjpdoaYE3l1Jh0W
4Jt7ncX66tjZUJ567sMK0YAg3nLQNx8SJXNbdCh3YEesl+Xn0doUK6EkuzUQNB7qkrekcNHKtreYO71XFItV0WkUmV7qwBDdUt5TTs3G17XHTb
GpeZFYC7LuJAl4MpiKiqRzDiLY5PBAhSB1Vc8sMW+41Ki72EHis3wsYQTSqXAhFKGMak0aRDHANql/o86TVPcq8Ut7bAJcqCNHG9rRFUKbehG7
coR55NuHpVhTR1C/rw7rEkxjsLO1Bn2ZQSOva9AnOF4sY+bRysJQE/qR0m6ilzAktx4gtO5NK1/sjy5t0oycDXR8/cAxJJvn8FjzUMtYgtgCmt
M2d8Re7/lXn++shtTmjmxVkt5tdwZOJ0ZdMFoVMvXVC5PNMlTa1nzZ56IdsTpSF66ZBskWziRZ78NmlldNFc6VnXcdUVXK12TBv598tlQ5OuXR
tWPBor1WHtRr9QWViQVyrfaaLWSLKZHn/Qg+efbFfx8ptysS0lZXLNjobsAkqls46JV7ySD+dpRLrgri5blqsO1ehoDPeZL1sfdhCka9Ye15jk
+mUddVLLGe06vvpWb8l1K/UCu1WgQ9PFNegwpXF/09CxLFz3wlJx2GHucyxUeHltYdF3x44mMR8sO+YU1Qs5dhRBfX7pwFRSOsT/KCHiUVwfFh
yUi5ZmiZ3krd0QNQVFJAaxXE+k6NykxzR7JN5HEl1deUSL1K4m5z8f+rNM7fE/yLNbkYGLshG5gMGCxmmmO+yPkBvVfiA0cnU+jC9QfKZwovAA
oZVqq1UabC5foyaFWHkpvqAnHsdE9nGXS48UwjQtSdP8zBFF48FRTSZgUfzBEtsrUztAG4PSNKL5Vu7ZhQJeFJOtFozMeddqNbBXrL3Iy29H5V
XDJIqhuWJWrZQVhnbM+5ar4ayrhVzYT0P40m7piuO+/J5EGUiNQRlDw3AUob/5SQPsAYUwttRCAG+AVchjnVK4UpJQl9K0WBdqaMrvXkuLA3Nb
lzXLWRjzmPJ9dsPSbYbXDgARfgWLJuJyvqIIVfF3nd6Vu5iR+UFgY7k8Ly8H9jHnMyesUM8ye8Ce11SLREIwI0H7ucHAc5e35evuqJLj23Lqd+
yLJXeOEdZUEjNh7ETLjxjgRwCY1w3Ae5QPRkcrTMyR8sUTEgwEca++mKE0v6baGZaTscMWm5tSW6y7kcShL2Mo+I4MkOHCI91ui/WweXQu4iuR
HYY+Zldb1By53Fw2b7oCtEeSp36FHvQ8Vn2yevndeJXx3gzhnCVqsS1QV/JbOI3BERDUXOfotFMNOnJ6N4JRYwlZ4cfxGEen5WHXN4Z21TxjEl
hnBpmKTjnZ22blF8Nb3qRoDLKSDjj/An+ThbO93qIVxf52r2NQZuJZzP4cp4Yg1WJkZ1/cFLw11FyJZL4KJa9Kzlpml6SSpQohBZZ0IDw2SB7O
k5YkIYrw2i5k10XQUhdY4r6EBWV+6Uvz2jAQba/y5kkBea86o6gHOJeIP95DowvePrNTI3CaAsC6xRtRonneVVY6Qx2ZXPJipeZqpqh+oNZjM1
Xs3L8Ilu5iGCx5DxWdVxiGwLZTAFdUOpwnFmQWRK9P00n4NG7twGED82LFB7S4KASlVYL64sTITC7/uVK0Gc+18DT1QXNXEZaYww6wlk7U2ikn
alWAKFXSN5p7tSBwZyWfq7uhz7Yc7bJoNllGbhRfOCbRyJ1nw6YbpPEYFQYyp4nvykUvO+KsWxYj4Iy4PnNr0gnZJL3Idy25hlJLVw8uKYcfSS
IdvIqipqR6M1HNI873TOOpj6dj0hVxnmYexoc4AE6Yckx2Kgcu6jKKMzkIVE7PbZaP5+GDcutmUTtqKvNIJrY9ldZL9mTSW4182Rt7Y1x3lAuf
4kIreM4HHSwIHFoOsuFlm2elB5Y1tlw2Whx9yyobo3pZrnQGAMA85rlFMDdlb4t705XTCjRlPShKZmkN0SwDuVlXmq4MDpOZdXQxP5jDtMHYtb
aY+kyAC6tusAyVT53R9FJ99ljjxlouzWVxGLIewbEupGUTJhh2lS7N4N8QgvgSJn7dJL++mVybu1eeYUNCa2byBFEEWbtQz3oWF8x1AzPVr43Z
W3WgtI84iYfEdPr6pjNcb9sOJ2ZOcw+dPTtAUcCEVJmiyeqK216t5Fs48ezJ0zUf2eW6GE5OGnLEb2/ZUTGJV1Nnw0iMdR1VDev11nyz7BV/a7
11xkoNp2FLsxUFwl6EOWp4JVpObo0iALIWSabsZXn0C6gKrEAtTUYkhw6g8aVyFohH4ldwOjIUp0avWYCsPyyidwzqzmLSAk0cqZxmY+lwUnQS
4dk1ul9RyRbBLA6/Yk1I2UX1ihZw4n8MaM47DPkJMjjPdbhXw22QVt5r9k5y+61nNtz7OazLunMMLsPYAzUgb9kdzaez1FmT43EOtlC4O6t2Y2
72GyNybg7sJsBPzntLA1CWA9RbXpcEnJcn53j2vpcOg0Dv0dccS4GdWHb66XxjwX8Ludc0nh1S9nUqzfFhywx9R//byiMedkJvejrylIRd7dB/
bCeYx47cr2qvawqoS9ctKaUBB5OVbdoqR5A0r7OqnCIRqFWKz2i+honNp69+nl7PDBhs3AT3tIx26D+Nuh3+uyMXjjy2p0A7YZ36FPRmXWzWys
e5BxcJF35nPTW+zSIkzeanp3GicSQlkaTecjyz9dGK+084mXxjmLGz8JfNO5x9o/kYkmHsvA/xZ1qHxq9U3l81mImPufMZ02zi2wGYV5qiteOV
WuV2HQ7tvEfFHcmdRVGNEdcrqPC3Cy3c+KHoo5z+GoYVsxDQEMzaBGYfN2rKahZuG7/Nmzs0EKzMcRzU8km5v95Neup9bn6NFcWRkI86Jn5Qji
WfnVSr+vdOHgkwM9nfTMxJbewpvLC4eg0PJ97E01MVsdx/zSKNz2sPnljDwHRK9E51CMDCCszrT+WpO3qn/PEa/6U0gAONxsV5NDM7Usw+9YFv
rnGTXhX/cG2PpUAi0fmfi8IqCGopHUh0UY26a94IQJ6UkjG9qi8VfdWdx4OOZYnVHyxiFBqcRwGQqEeWKttlP5e89Rq1bfAqOxKjNjLmChVTA8
Y692owh5EB4KT908u+3l2xA4eHuWLLAq2yeVkTh2i35ZI5oytbsnufd0SNW2tYKLGpr3XFot/Cy9+ny/y0D99Zcfcx41sdXwkjLfWoyZYGoGPv
jw0lOGy+WyC7tlUWCQhPCqoCkQzL0elBmjl4y5Xa144dlH7VOIz9Xa7pUXxLFNDHXOnom6n33FhauVdINkN26ru5JorkIBc6WTxC5HTKni6nRG
8txI8b7WLYsQvROENz8Fexc42QEqtIjF3OUFeFsmT5iRgcPbFHAETTKrZ/4Ylr0chrLmVCX/Y1CBJdwl/p9BQoFzu2yTGUJIpRXD4C1kYke375
y7s7pQfVg/RQWuIqg4TbMDziasO4WWIgJUVKK2GdVd2HEwdoLnQV/SEXj9cpFY5UH5I6eXNsFnBFrUTFpHhAUfR1qeY45kI4pDJB2ZoRepEuDJ
0sVmOPw0tT7xknAzVrc0ce2AXic7gtjVFUwDrwH+we7z7qYEFWNWDSbl3/OZljt5vX6Za1OqHxXy6GhZFLwwlCQqQiDTEfTJXuClqDKzTyL/LM
DM6u4mqwC0zsshp7WfaZIVk8X9Wf9xAc3tXbaOk6wunOSTXe3Y4Rr7A4ehSGLPI0z93Rd67qz3veNgjgrYXLmb9DxnHRhl3d6NpjaERSO7xKnx
4++aO9e8dydgRuHD/5YO+gJCrMlHc3jvxMHe0e7B9/p6+/6+/f50/1Xf44H0ouISpsc/WUZ2SizcOQq63akcf6X0Wgd9u9TRERnTUkSeTyHpmD
eWwi12VbPHorWVaL6FWpTNT9k4XnCrVBmVW38NcLZdRBPiTLOGRQI+xkRhIIy9xBJhcv9VQtrLph9AI0/lwFzKuIWUvnFgc3vrAqgS8qyFrSU7
GkFtZGV+HTQWCEtb/FXJmWyQvFCr5a8FZfsSgAJyurNybZnhy/YumWoFbhiydy3wpdkcMt0UnNLOdCEmf61MnIEgtXN/zztuamxAbOiAF0ChsS
ZXlHc2yuoA6+MZ504qZVac3RWgDB2e+DbPp9GWq/D37R7+famrAPKaJ9RbVXVOSsFIjPbl7WvVIZlUsHX1GFk0uBpKa8SX29/LzCZKWUY6WOMQ
tqrhiv7KDl9l0TI02/LOBa2kngz7iMCDzbxHZkNthFgDwY80bEpZROw3h4nhYFN1JXhreuVL8phrkpXzZdFN1ivg+DXII+JWBMqtnrLTQZDxco
1dFqhhb0RLbVMJF68V/dVttqE//Lw4bfVh8e31POfoSJ21G3vt756nazo7a/0dneVvtHxzVN3H6n3Mbb9bR6+5u6CRLmPtfk8KQeVhYzjfLGYD
zOuPK+yiu59kdByhsZxqbgAur5osGiWn/4iymIzx6Vm5fCp2XeurJur19XGR/MwUBVr6JVoDviKpkcjs2SvFxW2FQQVo5ddXjNGRjMAHTNNE/K
xPCRF0172DmkukxfuYQ/3uOl0TFBzG0vKDOblPirvSUrdWNwtA3In51ZQupIcMcMG7cWV95hmNHLECmhYTuI2qSBnpEyk1ZPA8JbvJqNDTKP0j
aQNj+dR9m8zedjZNoskCrP7SkxOLrbIULTOiutoRz5K7JbCvVLJeLUXRXtxUEDtoCv/YqfWB+8v/d4/2A/L3dc/qby0PpspU5y+cPVMsrFp0+e
7h0cPvkQG1b1H9e8YH2+vkyktOKYUwtskwSnMmxz6kfN02Zxrg9nIuj682x6CiNfPZhEzsLzZ8WKacNMoBmVNKZ0i93DNNd/+Oxr616hJueztt
QI/sNnXy+IH0RbErXyTvuZHNrLvMy9/U6xXl7hSKQjPxy3QZHKicdjMLVm/WkNeAeyMkVIEgTm7HL1uImnhfRBDuwNDsjAQRK1p0sQ0LX3C952
zYka15S0XgV+N69Rvg7wt2T5k2ricGi884VGIpy50fwcw9BK38oQrilX/csZVy5pPtfQCh2W1bUasisKp68nTZWTcwdR+nKqXAs/d/eblUrJcd
qSIsgxr+aA1APbuUbCrsphRdt+zur5NR9p26rufVLma6pW6xPK8xOlCE7YSohXcGkx+0nmbJMGp++wkWMuRkECMnD6/TGZ5v0+x0mZgleEcanm
YKouF9jnYzXyB+VT0PDsHgjtlPfstsUej8/Z42IMgLMwPvVCMnhGlpKOWh3xOUdecCiByax6sLv/SGG75RY1cAcfwavjcDAC681HUu32Da7WSH
PC9Zt0cZ/6+lo/lIo6RVlWlRd6+juG9CcC+Q/zMks/N/V3/ruUxypKPOkSS8UgixpRpepIf2nAI6EO8B6aeoBc4zUMxr4uVyO1bzVbOI1HqGCB
EnPiriN9hMvVRDTPx245IeBotylWVhEcA/KqVOKHc8cfxmdRkHKkTG1TD/d1U1Z8u/CtcsrN9S3tHeiW8rh3tGW4oUSs3qQdTGhRwexHgk3dtK
6D05L8sksp/5e3resT6RJIsj9hFWjpRnkV5ze/umeE8LBjt1xF4opKe9vudl2NWokkqNS1eKBL7fGOAX9IOsjuUqYDgVx8r1fdq8IUMAZBnqup
9mYTq9SA2YcDDGxhWLYx/evPeDOeRAJe1M4jk/O00khT19BJfNSkTJ1x1FJ58QlihWm+lQ/PtRpHRWkKYnI0Nr0LhxdL2VlFgrDe3AdZJnN5Vd
xZZL7nwPnNk87Xv46oMwNJZaJa6tVnqkqUoILVOWpxvqbUUSmWFIDQC+qmENW2bHJRdLTt5237RqNdNzrR9S0yWYGivDBQgeQm/dsVKH+1Yu3q
lb+yWkGIN1qsRXUUdlLaRU9KjQKjQy9JAiSioLbaTdfemDFf2uw+Yu5SwecVY9MrEGxERlCt/sDb4MV8SVJgGKeZKUCWMrhnlYOH7NLN+UDGTV
sQ5JUfPuZhVHdTS/kgDFrjuuoJgPVj5oaNPN1cbpYJnru+5D1ZOauEbAMT3GMd6GlHakodjHpIDSVrKGsqJxRAaCximzHN3SmVodb3Utl6kaPY
TJ/lKgb6mYWP7sZXZCc6B6QoyivICMRDlTfEuyiehIryNnxaFuN2timH2dJq4G0wWdHHZuEEFg+oyUU3yYl897ZO+NGJk3L3tnvbhCyarOwTER
YL++NMv2USHMlaKEc6ysowqdcnvVKWtZUwZaIcy62/U239vXLrD/dLred6ll7rN+/oq9WO7tUNo16pWDO46mFCee89Lu9bjTQ+diuxxnVr8cSO
pC9H6Rp+hxnpMR2teVl3mb//jkaWzTtyFdpkpLW0Fa8/bsn6xX+hP0acmsSt3WhY5YV7kyF9VYNoKgJzBY58r+Kas7YKqPr18JSWuE1D1oKHlo
OwO1pwNrydUtxZGfolD48/kmV6u0qjdvstTYXr31iWYO0YtwpjQNcA8AN2JcsTB+m7hrEgbzbJfTIOSLZpiQiCsiQkSBjO4ambR7l4oVveua/d
F/qQKb6zu18512nohWEqrGk6z4qVgegdrXSRZX385HBPXpJ8CUCTGFYk+T+yaosldcC786z7ouc+hwMxH8U+Q+JN02rBGjtbgHkwXq6pPVDHRO
1iIVpe22VAJif5VW9ZzT/73EPSeSdTmhxG44nGYc8lRoRwqmnTRkB9BLF0YuKH5SoPHi5hSFfI5PBnvJw6+qvmSR4GXdT2kuYhs45dK0Tb3pqB
m2ZnvSIcnOifvVey0XhhBXlVTIPvSjTmq3VeDi7t6AjULGnzorBy0IOTUqh+b7kOnLzC6nNMeREKT2DhGEhXDus6ds1JXXRHzx9SrAxBt2xCaJ
XnGa2YSFYOBJNILZ24xbGsK3RjEoFLI8aAHZuRmUhYKNSRKEKVsKaFDorjtAYi6mWNhEp9CSOenuRpU1CeOdupV+zulyGUdapf583/HnPOCHzz
NnrJMyDzyEstO7zo0jl3cbQE9iWcRiWrlEWhdZxgQ+KFUx3NIZrgOV81K6qqCQQ1J50HZxPtT+K+sXwx0Gd1DdLc8w0TNYkBWlDa/TzW2eOiLA
JefHmO5DceIPo5KdJZezp+wtIrxEkmr5UzXPXL1STXyJ9nKMjL3+sD/bQkqPZWIPmZif7Tj4zfLT8Y8LWi4R2NhmbhhZPpP+MToRq624aG3lBD
NR8PbZxMX4HsCOsW4aJzfZYlIgVoPWRsffNx4jWZtAxGZfHBgc2BYDdcTzdVRbILs8xKi/qaNVZ611ppOhZUkgoynQ2VXTQtjdKoJ6JZZhdA1e
2e1mz27HIfxEHroNaP9NWyyoHzBWeMM2vFiQl0Gsan5Uyd8hBrs29MtK8wFFAPETOXQuHmisIopJ340yDSnt+R789S6lqukD+YxPPMuFxRUNwL
2tqfEuDjJpMqdcDHk5ixRHwMuKdP+YxxTnfZmuP9jfmMg2u8JAyImqTudMy1PxZ1Zpo5ZtNkiZay3RkweyTXJ70zcN+W7Vtdo4u/b3/V/WZ7HH
pcuaVIQYNfOwmGk/Xdl5G3CoAplCfPq7nzJ9yG7bQpdV6V2iclHJk4tHk2iRNtju4rRwbUrB699JzpsNTAad5AbHxO5W8uS8hY+VNqbLgKzf3E
VUc4r9mrAvM9OAJLIy3s7lqL+2pMjK4byEW5v3J6cpUzfzEqW7K9ixOX5lFLQbu458rOHrNacELjmaBhEOkba4ErxRnrYaZPx7ZplNqWpZ1mJw
1dj88I/2cs/Eu13swjj/UinpaGlpLFHieveFp+DYtyGkreVqf+MMaaLl7/PP2fXtf/1BtOOKbL2jOXsOXYQMKH81bBMByukXc1RC0NFqaWspMx
t/IQ0RaHXtJIudKT3Rmp+PMoi+eggevHWKd11Q58dN3AtT1vQVI7zrWgFLxJeycbtspU5jzFu+b4ZybKzzvgWudoo0ZjK8Zp6ZusUFb6r+/c5v
+uzbx5mmGwsxLlBe9hcbnFspHHOctXOmSH35f4YPMuqTRTwdPN0W3z8cY637vN2dl/TT1BSEpPoX/mDS9X5N47N5V75em9SvAsl/lyuYoVCUAr
3GiJNHJmE7RqiFUQwiQZyPKFQUnUARgGi5+npxZzbvS3OgPvrFDDtSTvuq5GuLCTdjuIhuF85LcFAK2dSMwE5zLuPnqknnwgYRNAF0IkOHhizI
8XdL1UCKPYuy8WYJ7egS/yt7d1xPMoHqZbHCfX/ujJ4QcPHj35yJ2OEEXztjoWC08HrHbUK8Y58xn0+mO1uVkJm97cVM7ginjrQUtJUKkarMYD
DXAmoRy5vj6KGueVcZh4SupxgFMUSZe7VA5x3c3DeZQPbFMauzAh13a+sGMfv64PIeTjFW8QdN2NnPeS+cTLCCeXgQSvNuU0+AmHuyY+yg6PfL
gDqA8JEpSIU7hPa6Ku1wRcd4DqF9S5P1MvlK5S5NBQBpox9gZNenDAPskX9Cqpuvl/+HJzs5hbmpgXalBc00QMyqx0QC94qhLUwZu+ujEhDmlI
fqORolQrGsidxSTsLLbr6NhJNbjyeO6d24NmSwfnmkB27NKc+soUWDJu0iAHK7flBLJy1dmBcjQtG8/6joGBkzYYg4hULg+3G4GU5CypCU1tR+
1KxKa6q1ZInu7ZhNfShUQRBh2GREwWHrbMqLbso4oHdiwqvru9EhnNAfJvv00dhT4fSjmOOZq6G20SCp7AT1+euRQSva5rl9DEmGjlp2lZHuty
FM7I16Y4qJs1BM/4AkihdQa1sliVPBYDSRBWA7u4DmG9qFPIxF+qVGgKCsp50WlxfAv7A4ELDHq3iDuKyoc/ozB3FnMFA9s3D97kldz5PCQzdG
x2EM94D5uBuqLAQNIi3dVyuAMgIC8NDL8FyyScQqJPgpEnsvtozvUkLiewHxSDQzqhNmQxNXtgQ0VAROEfoxkOpGUpWQkuycVrOYJBGFC1+hhX
MhOviaR8cPQo0S4cUiMJDLuYBKFPX0apq+6Vcvdo4a2U9OGhmiqVMha7ZDs2foV2WR56IYY0MNWJpPb7QJj6wA6nHvCpa7MZmeYjhjSlZY9U/y
KlVB+gqt07PocdnvpjnOq+rjq8BvC+5J4AhQyOkGmnoi6Cl9m6TNW6GrRKBa3VEKfNZnJu62A1qJMYTyEcNzc5AIixOkCnckzqwFUHMRJI2Wkh
2iLnwvHcxkmO4ntgfvokWaYEOWhAQilY5Jajowq+LHEOuLbO8uDL/KQVXOXa4qB5B/Ouc2DRIQBHCFBaHKSEY3nTnNCrcUFyhoqfccCH9utykh
fqlG3JMHlcj3CqnglIoGkc4jzcrDiql48ydjS35uw4yZwbiANTF4NgjuFaiUnor5SKBEAH1QD+geGoQt0dPhKePk31+kqF+XYjvRHH8wFr7TwC
T5F3WnyGb5HGJJOTTlAN2wGMIRgMzsHVh9A3TeP5ocDmsGfiolPPVbsjJii61Y1EzA9ULGciO6wZRL5RWAZaUSUZh64GujA8XVKbA71w3CwdoJ
ZLadt2gCnDtIPYmFbYVMQvm8QHTdZABoOBrrlN+H7A9SAWEnpuB+a3dJpSA2039FkAdGmlBzgckcpFopr0BmqGd9TXls3WdY1DuBQd2Kp4bUco
Y44V3MAZZCPSwWS1UUdKqa2tIsWHy7DrFCVGZiNVJfOnFi4dw79uwDqlwLFOk77JaAs16tqR7urd+XWj5CnrRvtjUV7NyAZ2cwMZvGzijwKWvq
SrCvcpk08LOStCsHgMrTo1THTAMTJSbkjiK6nzgqtqytTyYiAknGvyOU0iJ0bZn93h1Zh/18y1H+bG3eiYy5FzkWPN+tspturItPCNb7tq+eeq
16WfdYxLJtW1sCAtyhmJxHhsaQDT5Nj2BEZ5bgVkju8l+RaWpDcCHkL65qb9FbFqDWIYnPtafJnBfTS5LNafz8YSxF90Bll3vOKwITZErTwjzA
EZ7sqnOFheSFtOZykSl4GezU3hHpubUulp6kVzLzSaqygWrJOlBR/aUoNT0luIIEhnIC1lFFtLSc4L10n+RhUmBBSBWJIdyGYWs0lUU03l7GRk
E5oC3ynnP0ZoDr3hGRy5yLcEHWzgIAi2b+Gb2IAMll+He7v3H++JlXtyskEkwjTGNjaIfMDHPMjp7rL5IdUIBpLW6QkfpzWVZEUSLj0303OAPB
Ijv/SWA1GMiAcmSe7vwhSTDZFdKFuA4rXoFJqHReoVrQIqApRIyGBxQMKwrdUvoEXxVnAu05pqFs759FpmCCVVg1UFDn0e2M4sUkF2WWUCvnlP
cVDyZ/Cs8x3RdiA2d0VSqnQK+0YkFxZsIEMQ7c5iIMrRNbYHB3sfkfAm+WZb1VqJM5OeCSKpn+NYPHUScGA0YbLIzB4OnAC2ZdbduMfv7+5v2b
NkTgfGPG1UjDUS06R1XnJgALtb2Jx3ZT41Gs0GZEXvxrYYBqU9gDRM9vmwWp/pSCFPYJ8GZ4kkiRtqeowh7z7dh1KUwmPz2un16fw0DIaqktzu
RDVkTPavHPAAU+E0RDrgY/GMtw3WS0TKypql/tqKLhS2FWLdMc9FNynpYU1tbNQRbTcC1bpqD4MTFsNuLk0jqS4FxxYgL7V1a2yF7PmW8cNevw
aMVDOLQB2XOT0xwcvU8rLrZ92NO0ILME9FLfRq9H2h9XHwfIXSNzdtWt/cLFP7LpNu3qdMiVa/4ViWrq5fBN2obhW0gOaIJ0JcaUOYqqnIb1J9
Rd+UfWoWhKYIuOZ3LZvGSLXEPo/rus2B5mx4QaisG13NA6GhWh7tga6KxrpF1f8++NLWrrplOJZI5SbK/EiRRT+Egh5kRgeYydoDZfDc5rMgvW
uFgZbC5ub7QfZwfppPaxjrgbEywlbVLG7AGAl9nv85233EJZ5BpuKpuAU8mPRyFC3qZonVFWeszR0d7x4etx/uHe6t4T841WYDZ+YSCWn/CXWy
uVkohu/H8VnIwRmwRbDMw2Aa6OIOiKzWT5pwImiNCvfbMPoyj5iK4Vhk1YFfeTavsnWkjh2jXlFdaBnW+JbLeo9jeYVbctBCidY3muI8Fv+z+b
bwQZPN04ZXUbuzO+sdx+VSHVu8HoyXrLTJF4lzOQ8+hz1q+yDB/98Y7Fe1RX3+WlProCkrnnwqDLUXJOxhK6TpDTYTmh2Uf1OD+j0KrN/fzEnu
0SrbKJZirqmSUfpUexGeMsZJlUKVCXFi4rbmEc+8JOC5HBzufXt/76P+h4ePBoX14GXGXMiZx9RPzny4Wgaz0bgtTrqtgcxgLG4In9AQ+Rd+Cr
LSBzMkYIdt2GYYhcl/mQE4xL6GIUPBllOLWGnmEddSXBKKNXhiO8E4GJpjKP3n3C18oB4OZTr1Ru0n9w6V6SKM41nTxRp4PZh4xNU2NC4s1Ydt
21smwDEXfZsrspwZT6Fx5MoGu4CYAZcUnq1cz4d/g764IznnLfU+RzXU+PYmvKOZFE4+pZynZlNYJAVJcC8wft+qztQSJ6+UBRiVhIcxznJ/qd
YP+axyMhdFKLE78gEpHLKtyoIuhs+NdbHXo2M4I1FIC516Ux0Qji+u2Dys243kzm5U5cBV788DjRMtqsXd1rmK22yq/bG23CFMUy29W2wXs9xd
QbKW42ASgRH5evoIiN2yeCZNxNcOP8c0oqu/8CyxlsX83B81f2OWcw+b6hsECozz5XL5/wHBEi8k
"""
PARTS = json.loads(zlib.decompress(base64.b64decode("".join(DATA.split()))).decode("utf-8"))
ORDER = ["site", "cleanup", "teeka", "docs"]
BACKUP_DIR = ".apply-backup"
PREFIX = "ayupedia-"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read(p):
    raw = p.read_bytes()
    text = raw.decode("utf-8")
    crlf = "\r\n" in text
    return text.replace("\r\n", "\n"), crlf


def enc(text, crlf):
    return (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")


def plan_part(root, name):
    """Returns (writes, notes, error). writes: {rel: bytes}. Nothing is written here."""
    part, writes, notes = PARTS[name], {}, []
    for rel, hunks in part["edits"].items():
        p = root / rel
        if not p.exists():
            return {}, notes, f"{rel}: file not found"
        text, crlf = read(p)
        # find every hunk in the ORIGINAL text first, then replace from the end (hunks never shift each other)
        spots, applied = [], 0
        for old, new in hunks:
            if new in text:
                applied += 1
                continue
            n = text.count(old)
            if n != 1:
                return {}, notes, f"{rel}: an edit does not fit ({'not found' if n == 0 else 'found %d times' % n}): {old.strip()[:60]!r}"
            spots.append((text.index(old), old, new))
        if not spots:
            notes.append(f"{rel}: already applied")
            continue
        spots.sort()
        for (a, o, _), (b, _o, _n) in zip(spots, spots[1:]):
            if a + len(o) > b:
                return {}, notes, f"{rel}: two edits overlap"
        for pos, old, new in reversed(spots):
            text = text[:pos] + new + text[pos + len(old):]
        writes[rel] = enc(text, crlf)
        notes.append(f"{rel}: {len(spots)} edit(s)" + (f", {applied} already in place" if applied else ""))
    for rel, content in part["new"].items():
        p = root / rel
        data = content.encode("utf-8")
        if p.exists():
            if sha(p.read_bytes().replace(b"\r\n", b"\n")) == sha(data):
                notes.append(f"{rel}: already there")
                continue
            notes.append(f"{rel}: exists, will be replaced (old copy is backed up)")
        else:
            notes.append(f"{rel}: new file")
        writes[rel] = data
    return writes, notes, None


def apply(root, only, dry):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = root / BACKUP_DIR / (PREFIX + stamp)
    manifest = {"time": stamp, "files": []}
    done = skipped = 0
    for name in ORDER:
        if name not in only:
            continue
        writes, notes, err = plan_part(root, name)
        print(f"\n[{name}]")
        for n in notes:
            print("   " + n)
        if err:
            print(f"   SKIPPED this part: {err}")
            skipped += 1
            continue
        if not writes:
            print("   nothing to do")
            continue
        if dry:
            print(f"   (dry run) would write {len(writes)} file(s)")
            continue
        for rel, data in writes.items():
            p = root / rel
            ent = {"path": rel, "existed": p.exists(), "after": sha(data)}
            if p.exists():
                b = bdir / rel
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, b)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            manifest["files"].append(ent)
        done += 1
        print(f"   written {len(writes)} file(s)")
    if manifest["files"] and not dry:
        bdir.mkdir(parents=True, exist_ok=True)
        (bdir / "manifest.json").write_text(json.dumps(manifest, indent=1), "utf-8")
        print(f"\nBackup + undo manifest: {bdir.relative_to(root)}   (undo with: python apply_ayupedia.py --undo)")
    print(f"\n{'DRY RUN: ' if dry else ''}parts done {done}, skipped {skipped}")
    if not dry and done:
        print("Next: commit and push; Studio schema fields are listed in docs/TEEKA-WORKFLOW.md; "
              "run Actions > 'Apply AyuPedia credit ...' with apply=false first.")
    return 1 if skipped else 0


def undo(root, which, dry, force):
    base = root / BACKUP_DIR
    runs = sorted(d for d in base.glob(PREFIX + "*") if (d / "manifest.json").exists()) if base.exists() else []
    if which:
        runs = [d for d in runs if d.name in (which, PREFIX + which)]
    if not runs:
        print("No apply found to undo.")
        return 1
    d = runs[-1]
    man = json.loads((d / "manifest.json").read_text("utf-8"))
    print(f"Undoing {d.name} ({len(man['files'])} file(s)){' [dry run]' if dry else ''}")
    problems = 0
    for ent in reversed(man["files"]):
        p = root / ent["path"]
        if p.exists() and sha(p.read_bytes()) != ent["after"] and not force:
            print(f"   SKIP {ent['path']}: changed after the apply (use --force to overwrite)")
            problems += 1
            continue
        if ent["existed"]:
            print(f"   restore {ent['path']}")
            if not dry:
                shutil.copy2(d / ent["path"], p)
        else:
            print(f"   delete  {ent['path']}")
            if not dry and p.exists():
                p.unlink()
    if not dry and not problems:
        (d / "manifest.json").rename(d / "manifest.undone.json")
        print("Done. This apply is marked as undone.")
    return 1 if problems else 0


def main():
    ap = argparse.ArgumentParser(description="Apply / undo the AyuPedia changes.")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
    ap.add_argument("--undo", nargs="?", const="", metavar="TIME", help="undo the latest apply (or the one named TIME)")
    ap.add_argument("--only", default=",".join(ORDER), help="parts to apply: " + ",".join(ORDER))
    ap.add_argument("--root", default=".", help="repo folder (default: current folder)")
    ap.add_argument("--force", action="store_true", help="with --undo: overwrite files edited after the apply")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    if not (root / "job").is_dir():
        sys.exit(f"{root} does not look like the repo root (no job/ folder). Use --root PATH.")
    if a.undo is not None:
        sys.exit(undo(root, a.undo, a.dry_run, a.force))
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    bad = [x for x in only if x not in ORDER]
    if bad:
        sys.exit(f"unknown part(s): {bad}; choose from {ORDER}")
    sys.exit(apply(root, only, a.dry_run))


if __name__ == "__main__":
    main()
