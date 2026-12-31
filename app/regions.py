"""Offline WoS C1 parsing. Positions are schematic tile coordinates, not geocodes."""
import re, json
from pathlib import Path

# West to east on each row. Gaps separate geographic groups.
GRID = """
. . . . . Iceland . Faroe_Islands . Norway Sweden Finland . . . . . . . . .
. Canada . . . . Ireland UK Denmark Netherlands Germany Estonia Latvia . Russia . . . . . .
USA . . . . . Portugal Spain France Belgium Poland Czech_Republic Slovakia Ukraine Kazakhstan . . . . . .
. Mexico . . . . . Switzerland Italy Austria Croatia Hungary Romania Bulgaria Azerbaijan . Mongolia China South_Korea Japan .
. . Panama . . Morocco Algeria Tunisia Malta Bosnia_&_Herceg Montenegro Greece Turkey Iraq Iran Pakistan India Taiwan . .
. . Colombia . . . . Libya Egypt Cyprus Israel Jordan Kuwait Qatar U_Arab_Emirates Oman Bangladesh Vietnam Thailand . .
. . Ecuador . Brazil . Nigeria Cameroon Sudan Ethiopia . Saudi_Arabia . . . Sri_Lanka Malaysia Singapore Indonesia . .
. . . . . . . . Rwanda Tanzania . . . . . . . Australia . New_Caledonia Tonga
. . Chile Argentina Uruguay . . . South_Africa Mozambique . . . . . . . . New_Zealand . .
"""
TILES = {key.replace("_", " "): [x, y] for y, row in enumerate(GRID.strip().splitlines())
         for x, key in enumerate(row.split()) if key != "."}
NAMES = {k.casefold(): k for k in TILES}
NAMES.update({k:"UK" for k in ("england","scotland","wales","north ireland","northern ireland","united kingdom")})
NAMES.update({"peoples r china":"China", "p r china":"China", "turkiye":"Turkey",
              "united states":"USA","united states of america":"USA",
              "united arab emirates":"U Arab Emirates", "czechia":"Czech Republic",
              "republic of korea":"South Korea","russian federation":"Russia"})


# Additional Natural Earth country names, preserving WoS labels already in use.
WORLD=json.loads(Path(__file__).with_name("world-names.json").read_text("utf8"))
for code, name in WORLD.items():
    NAMES.setdefault(name.casefold(),name)
NAMES.update({"u.s.a":"USA","u.k":"UK","pr china":"China","p.r. china":"China",
              "hong kong":"China","macao":"China","macau":"China","viet nam":"Vietnam",
              "bosnia and herzegovina":"Bosnia & Herceg","republic of serbia":"Serbia"})


def address_parts(raw):
    """Keep only country suffixes for auditing, never the author/address block."""
    for address in re.sub(r"\[[^\]]*\]", "", raw or "").split(";"):
        if not address.strip():
            continue
        suffix = " ".join(address.rsplit(",", 1)[-1].split()).rstrip(".")
        key = suffix.casefold()
        country = "USA" if re.search(r"\b(?:usa|u\.s\.a)$",key) else NAMES.get(key)
        yield suffix[:80], country


def countries(raw):
    return sorted({name for _,name in address_parts(raw) if name})
