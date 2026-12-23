"""Lecture des fichiers de GTA 1 (et de London, même moteur).

- *.FXT : textes du jeu, légèrement chiffrés.
- MISSION.INI : chapitres, objets (cabines, voitures, bonus) et script des missions.
- *.CMP + STYLE*.GRY : carte de la ville, dessinée à partir des tuiles de toit.

Les formats viennent de la documentation communautaire (référence MISSION.INI de
Daniel Marschall, lecteur OpenGTA) et ont été vérifiés sur les fichiers du jeu.
"""

import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

BLOCK = 64                 # une case de la carte = 64 unités de position
MAP_CELLS = 256            # la carte fait 256 x 256 cases

BRIEF_CMDS = ("SPEECH_BRIEF", "MOBILE_BRIEF", "BRIEF", "P_BRIEF", "P_BRIEF_TIMED")


# ===================================================================== FXT
def decode_fxt(data: bytes) -> bytes:
    """Les 8 premiers octets sont décalés de 0x63 << i, puis tous de 1."""
    out = bytearray(len(data))
    for i, c in enumerate(data):
        if i < 8:
            c = (c - (0x63 << i)) & 0xFF
        out[i] = (c - 1) & 0xFF
    return bytes(out)


def load_fxt(path: Path) -> dict[str, str]:
    text = decode_fxt(path.read_bytes())
    res = {}
    for m in re.finditer(rb"\[([^\]]+)\]([^\x00]*)", text):
        raw = m.group(2)
        if b"\x83" in raw and b"\xc3" not in raw:
            # FXT de London : UTF-8 dont les octets ont perdu un bit (é = 83 29 au lieu de C3 A9)
            raw = re.sub(rb"\x83(.)", lambda c: bytes([0xC3, c.group(1)[0] | 0x80]), raw, flags=re.S)
        try:
            text = raw.decode("utf-8")              # textes français de la version DOS
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
        res[m.group(1).decode("latin-1")] = clean_text(text)
    return res


def clean_text(s: str) -> str:
    # quelques caractères de contrôle propres au jeu (#, retours) ; espaces insécables
    s = s.replace("\xa0", " ").replace("#", "")
    return re.sub(r"\s+", " ", s).strip()


# ============================================================ MISSION.INI
@dataclass
class Obj:
    num: int
    type: str
    pos: tuple[int, int, int]
    args: list[int]


@dataclass
class Level:
    id: int
    header: list[str]
    objs: dict[int, Obj] = field(default_factory=dict)
    cmds: list[tuple[int, str, list[int]]] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.header[0].split(",")[0].strip() if self.header else f"Niveau {self.id}"

    @property
    def cmp_name(self) -> str:
        parts = [p.strip() for p in self.header[0].split(",")] if self.header else []
        return parts[2] if len(parts) > 2 else ""

    def value(self, obj_type: str) -> int | None:
        for o in self.objs.values():
            if o.type == obj_type and o.args:
                return o.args[0]
        return None


_OBJ_RE = re.compile(r"(\d+)\s+(?:\d+\s+)?\(\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*\)\s*(\w+)\s*(.*)")
_CMD_RE = re.compile(r"(\d+)\s+([A-Z_]+)\s*(.*)")


def _ints(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"-?\d+", text)]


def parse_missions(path: Path) -> dict[int, Level]:
    levels: dict[int, Level] = {}
    cur: Level | None = None
    mode = None
    for raw in path.read_bytes().decode("latin-1").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.fullmatch(r"\[(\d+)\]", line)
        if m:
            cur = Level(int(m.group(1)), [])
            levels[cur.id] = cur
            mode = "head"
            continue
        if cur is None:
            continue
        if line == "-1":
            mode = "cmds" if mode == "objs" else "end"
            continue
        if mode in ("head", "objs"):
            m = _OBJ_RE.fullmatch(line)
            if m:
                mode = "objs"
                n = int(m.group(1))
                cur.objs[n] = Obj(n, m.group(5), (int(m.group(2)), int(m.group(3)), int(m.group(4))),
                                  _ints(m.group(6)))
            elif mode == "head":
                cur.header.append(line)
            continue
        if mode == "cmds":
            m = _CMD_RE.fullmatch(line)
            if m:
                cur.cmds.append((int(m.group(1)), m.group(2), _ints(m.group(3))))
    return levels


def to_blocks(pos: tuple[int, int, int]) -> tuple[float, float]:
    """Coordonnées du MISSION.INI → cases de la carte (centre de la case).

    Les objets placés « au pixel » ont un z multiple de 64 (ex. 256) et des x/y
    au-delà de 255 ; les autres sont en cases."""
    x, y, z = pos
    if x > 255 or y > 255 or z >= BLOCK:
        return x / BLOCK, y / BLOCK
    return x + 0.5, y + 0.5


def tail_positions(level: Level, n: int = 32) -> list[list[int]]:
    """Rang et case des objets qui suivent MISSION_TOTAL dans le script : [rang, x, y].

    En mémoire, le jeu range ses objets dans le même ordre : ces positions servent à
    reconnaître le chapitre en cours quand deux chapitres ont les mêmes compteurs."""
    objs = list(level.objs.values())
    idx = next((i for i, o in enumerate(objs) if o.type == "MISSION_TOTAL"), None)
    if idx is None:
        return []
    out = []
    for i, o in enumerate(objs[idx + 1:idx + 1 + n]):
        if o.pos[0] or o.pos[1]:
            x, y = to_blocks(o.pos)
            out.append([i, int(x), int(y)])
    return out


def mission_list(level: Level, fxt: dict[str, str]) -> list[dict]:
    """Missions dans l'ordre du script (London : une par MISSION_END), avec leurs briefings.

    La consigne de la mission est donnée par BRIEF (réponse au téléphone) ; viennent
    ensuite les messages du portable. Les phrases reprises dans plusieurs missions
    (« va jusqu'au bigophone… ») et les répliques passent en dernier."""
    rank = {"BRIEF": 0, "P_BRIEF": 1, "P_BRIEF_TIMED": 1, "MOBILE_BRIEF": 2, "SPEECH_BRIEF": 3}
    cmds = sorted(level.cmds, key=lambda c: c[0])
    ends = [(ln, args) for ln, cmd, args in cmds if cmd == "MISSION_END"]
    segments: list[list[tuple[int, str]]] = []
    spots: list = []
    start = cmds[0][0] if cmds else 0
    prev_end = -1
    for end, args in ends:
        # mission = de la ligne où reprend la mission précédente jusqu'à son MISSION_END
        # (les messages d'échec, rangés juste après un MISSION_END, sont ainsi écartés)
        if start < 0 or start > end:
            start = prev_end + 1
        cur: list[tuple[int, str]] = []
        for ln, cmd, a in cmds:
            if start <= ln <= end and cmd in rank and a:
                text = fxt.get(str(a[-1]))
                if text and all(text != t for _r, t in cur):
                    cur.append((rank[cmd], text))
        segments.append(cur)
        spots.append(_mission_start(level, cmds, start, end))
        prev_end = end
        start = args[1] if len(args) > 1 else -1
    uses: dict[str, int] = {}
    for seg in segments:
        for _r, t in seg:
            uses[t] = uses.get(t, 0) + 1
    out = []
    for seg, spot in zip(segments, spots):
        order = sorted(range(len(seg)), key=lambda i: (uses[seg[i][1]] > 1, seg[i][0], i))
        item = {"briefs": [seg[i][1] for i in order[:3]]}
        if spot:
            item["kind"], item["x"], item["y"] = spot
        out.append(item)
    return out


def _mission_start(level: Level, cmds, start: int, end: int):
    """Cabine (ANSWER/MPHONE) ou voiture piégée qui lance la mission située dans [start, end]."""
    for ln, cmd, args in cmds:
        if start <= ln <= end and cmd in ("ANSWER", "MPHONE") and args:
            o = level.objs.get(args[0])
            if o and o.type == "TELEPHONE" and (o.pos[0] or o.pos[1]):
                return ("phone", *to_blocks(o.pos))
    for o in level.objs.values():
        if o.type == "CARTRIGGER" and o.args and start <= o.args[0] <= end:
            pos = _obj_pos(level, o)
            if pos:
                return ("car", *to_blocks(pos))
    return None


@dataclass
class Start:
    """Lieu où commence une mission (cabine ou voiture piégée)."""
    kind: str                      # "phone" ou "car"
    x: float
    y: float
    briefs: list[str]


@dataclass
class Chapter:
    id: int
    title: str                     # titre interne (MISSION.INI)
    cmp: str                       # fichier de carte
    missions: int                  # MISSION_TOTAL
    frenzies: int                  # SECRET_MISSION_COUNTER
    target: int                    # TARGET_SCORE
    starts: list[Start]
    frenzy_spots: list[tuple[float, float, str]]


def _brief_after(level: Level, line: int, fxt: dict, common: set, limit: int = 3) -> list[str]:
    """Textes des briefings qui suivent une ligne, jusqu'à la fin de la mission.

    Les vrais briefings (BRIEF, P_BRIEF, MOBILE_BRIEF) passent avant les répliques
    dites par les personnages (SPEECH_BRIEF)."""
    found = []
    started = False
    for ln, cmd, args in level.cmds:
        if ln == line:
            started = True
        if not started:
            continue
        if cmd in ("MISSION_END", "END") and ln != line:
            break
        if cmd in BRIEF_CMDS and args:
            key = str(args[-1])
            if key in common:
                continue
            text = fxt.get(key)
            if text and all(text != t for _r, _i, t in found):
                found.append((1 if cmd == "SPEECH_BRIEF" else 0, len(found), text))
                if len(found) >= 8:
                    break
    return [t for _r, _i, t in sorted(found)[:limit]]


_KF_TRIGGERS = ("POWERUP", "CARTRIGGER", "TRIGGER")


def _obj_pos(level: Level, o: Obj, depth: int = 0):
    """Position d'un objet ; un CARTRIGGER posé en (0,0,0) suit la voiture qu'il désigne."""
    if o.pos[0] or o.pos[1]:
        return o.pos
    if o.type == "CARTRIGGER" and len(o.args) > 1 and o.args[1] in level.objs and depth < 2:
        return _obj_pos(level, level.objs[o.args[1]], depth + 1)
    return None


def frenzy_spots(level: Level, fxt: dict) -> list[tuple[float, float, str]]:
    """Un kill frenzy par commande FRENZY_SET (autant que de SECRET_MISSION_COUNTER).

    Son emplacement : l'objet (bonus, zone, voiture piégée) qui lance le bloc du kill
    frenzy, sinon le bonus utilisé juste après FRENZY_SET."""
    cmds = sorted(level.cmds, key=lambda c: c[0])
    out = []
    for i, (ln, cmd, _a) in enumerate(cmds):
        if cmd != "FRENZY_SET":
            continue
        j = i
        while j > 0 and cmds[j][1] != "KF_PROCESS" and ln - cmds[j][0] < 40:
            j -= 1
        start = cmds[j][0]
        pos, in_car = None, False
        for o in level.objs.values():
            if o.type in _KF_TRIGGERS and o.args and start - 15 <= o.args[0] <= ln:
                pos = _obj_pos(level, o)
                if pos:
                    in_car = o.type == "CARTRIGGER"
                    break
        if not pos:
            for k in range(i, min(i + 20, len(cmds))):
                c2, a2 = cmds[k][1], cmds[k][2]
                o = level.objs.get(a2[0]) if a2 else None
                if c2 in ("STOP_FRENZY", "POWERUP_ON", "IS_POWERUP_DONE") and o and _obj_pos(level, o):
                    pos = _obj_pos(level, o)
                    break
        if not pos:
            continue
        brief = ""
        for ln2, c2, a2 in cmds[j:min(i + 15, len(cmds))]:
            if c2 in ("FRENZY_BRIEF", "KF_BRIEF_TIMED", "KF_BRIEF_GENERAL") and a2:
                text = fxt.get(str(a2[-1]), "")
                if sum(ch.isalpha() for ch in text) >= 8:
                    brief = text
                    break
        x, y = to_blocks(pos)
        out.append((x, y, ("En voiture. " if in_car else "") + brief))
    return out


def extract_chapter(level: Level, fxt: dict) -> Chapter:
    objs = level.objs
    # textes répétés partout (« J'ai une mission pour toi… ») : pas utiles pour décrire
    counts = Counter(str(a[-1]) for _ln, c, a in level.cmds if c in BRIEF_CMDS and a)
    common = {k for k, n in counts.items() if n >= 4}

    starts: list[Start] = []
    seen = set()
    for ln, cmd, args in level.cmds:
        if cmd in ("ANSWER", "MPHONE") and args:
            o = objs.get(args[0])
            if not o or o.type != "TELEPHONE":
                continue
            succ = args[2] if cmd == "ANSWER" and len(args) > 2 and args[2] > 0 else ln
            x, y = to_blocks(o.pos)
            key = ("phone", round(x), round(y))
            if key in seen:
                continue
            seen.add(key)
            starts.append(Start("phone", x, y, _brief_after(level, succ, fxt, common)))
    for o in objs.values():
        if o.type == "CARTRIGGER" and o.args and o.pos[:2] != (0, 0):
            x, y = to_blocks(o.pos)
            key = ("car", round(x), round(y))
            if key in seen:
                continue
            seen.add(key)
            starts.append(Start("car", x, y, _brief_after(level, o.args[0], fxt, common)))

    frenzy = frenzy_spots(level, fxt)

    return Chapter(level.id, level.title, level.cmp_name.split("\\")[-1].upper(),
                   level.value("MISSION_TOTAL") or 0, level.value("SECRET_MISSION_COUNTER") or 0,
                   level.value("TARGET_SCORE") or 0, starts, frenzy)


# ============================================================ Carte (CMP/GRY)
def load_cmp(path: Path) -> dict:
    d = path.read_bytes()
    _ver, style, _sample, _r, _route, _objs, col_size, blk_size, _nav = struct.unpack_from(
        "<IBBHIIIII", d, 0)
    base = np.frombuffer(d, "<u4", 65536, 28).reshape(256, 256)          # [y][x]
    col = np.frombuffer(d, "<u2", col_size // 2, 28 + 262144)
    blk = np.frombuffer(d, "u1", blk_size, 28 + 262144 + col_size).reshape(-1, 8)
    return {"style": style, "base": base, "col": col, "lid": blk[:, 7]}


def load_gry(path: Path) -> dict:
    d = path.read_bytes()
    ver, side, lid, aux, anim, _pal = struct.unpack_from("<6I", d, 0)
    if ver != 325:
        raise ValueError(f"{path.name} : version {ver} inattendue")
    n = (side + lid + aux) // 4096
    pad = (4 - n % 4) * 4096 if n % 4 else 0
    pal_off = 52 + side + lid + aux + pad + anim
    pal = np.frombuffer(d, "u1", 768, pal_off).reshape(256, 3).astype(np.uint16)
    if pal.max() < 64:                       # palette VGA 6 bits
        pal = pal * 4
    tiles = np.frombuffer(d, "u1", side + lid + aux, 52)
    return {"tiles": tiles, "side_tiles": side // 4096, "pal": pal.clip(0, 255).astype(np.uint8)}


def _tile(style: dict, n: int) -> np.ndarray:
    page = style["tiles"][(n // 4) * 16384:(n // 4) * 16384 + 16384].reshape(64, 256)
    return page[:, (n % 4) * 64:(n % 4) * 64 + 64]


def render_map(cmp_path: Path, gry_path: Path, px: int = 8):
    """Vue de dessus : le toit (lid) le plus haut de chaque case. Retourne une image PIL."""
    from PIL import Image

    city = load_cmp(cmp_path)
    style = load_gry(gry_path)
    pal, nside = style["pal"], style["side_tiles"]
    k = 64 // px
    cache: dict[int, np.ndarray] = {}
    img = np.full((MAP_CELLS * px, MAP_CELLS * px, 3), (38, 56, 86), np.uint8)
    col, lid, base = city["col"], city["lid"], city["base"]
    for y in range(MAP_CELLS):
        for x in range(MAP_CELLS):
            o = int(base[y, x]) // 2
            height = int(col[o])
            tile = None
            for bi in col[o + 1:o + 1 + max(0, 6 - height)]:
                if bi < len(lid) and lid[bi]:
                    tile = nside + int(lid[bi])
                    break
            if tile is None:
                continue
            rgb = cache.get(tile)
            if rgb is None:
                full = pal[_tile(style, tile)].astype(np.float32)        # 64 x 64 x 3
                rgb = full.reshape(px, k, px, k, 3).mean(axis=(1, 3)).astype(np.uint8)
                cache[tile] = rgb
            img[y * px:(y + 1) * px, x * px:(x + 1) * px] = rgb
    return Image.fromarray(img)


# ============================================================ PLAYER_A.DAT
@dataclass
class PlayerRecord:
    name: str
    scores: list[int]              # meilleur score par chapitre (-1 = jamais joué)
    done: list[bool]               # chapitre terminé


def read_players(path: Path, chapters: int = 6) -> tuple[list[PlayerRecord], int]:
    """Joueurs enregistrés et index du dernier joueur utilisé.

    8 fiches = nom, un meilleur score par chapitre (int32), 16 octets, un drapeau
    « terminé » par chapitre (int32). GTA 1 a 6 chapitres, London 4. Version Windows :
    nom de 16 octets (fiche de 80 pour GTA 1). Version DOS : nom de 15 octets (79). Elles sont suivies de l'index du joueur courant (1 octet)
    et du texte « GTA Game » ; en DOS, la fin de la dernière fiche est recouverte."""
    d = path.read_bytes()
    tail = d.rfind(b"GTA Game")
    if tail < 1:
        raise ValueError("fichier PLAYER_A.DAT inattendu")
    current = d[tail - 1]

    def record(o: int, name_len: int) -> PlayerRecord | None:
        raw = d[o:o + name_len].split(b"\0")[0]
        if raw and not all(32 <= c < 127 or c >= 160 for c in raw):
            return None
        scores = list(struct.unpack_from(f"<{chapters}i", d, o + name_len))
        if any(s < -1 for s in scores):
            return None
        flags = []
        for k in range(chapters):
            fo = o + name_len + 4 * chapters + 16 + 4 * k
            if fo + 4 > tail - 1:
                flags.append(None)                 # recouvert par la fin du fichier
                continue
            f = struct.unpack_from("<i", d, fo)[0]
            if f not in (0, 1):
                return None
            flags.append(f == 1)
        return PlayerRecord(raw.decode("cp1252"), scores, [bool(f) for f in flags])

    for name_len in (16, 15):
        stride = name_len + 8 * chapters + 16
        for delta in range(0, 9):
            start = tail - 1 - 8 * stride + delta
            if start < 0:
                continue
            players = [record(start + i * stride, name_len) for i in range(8)]
            if all(players) and any(p.name for p in players):
                return players, current
    raise ValueError("format de PLAYER_A.DAT non reconnu")
