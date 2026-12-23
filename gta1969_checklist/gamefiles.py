"""Dossier du jeu, réglages, et données tirées des fichiers du jeu (chapitres, cartes)."""

import json
import os
import struct
from pathlib import Path

from . import gtadata

# Profil du jeu : où sont les fichiers et comment s'appellent les chapitres.
# « save » = position du chapitre dans les scores de PLAYER_A.DAT.
GAME = {
    "code": "GTA1969",
    "appdata": "GTA1969_Checklist",
    "missions": "MISSUK.INI",
    "texts": ("FREUK.FXT", "ENGUK.FXT"),
    "key_file": "UK.CMP",
    "chapters": [
        {"id": 1, "city": "Londres", "name": "Chapitre 1 : Boys will be Thieves", "boss": "les jumeaux Crisp", "save": 0},
        {"id": 2, "city": "Londres", "name": "Chapitre 2 : Mods and Sods", "boss": "les jumeaux Crisp", "save": 1},
        {"id": 3, "city": "Londres", "name": "Chapitre 3 : Chelsea Smile", "boss": "les jumeaux Crisp", "save": 2},
        {"id": 4, "city": "Londres", "name": "Chapitre 4 : Dead Certainty", "boss": "les jumeaux Crisp", "save": 3},
    ],
}

DATA_VERSION = 10


def app_dir() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home())) / GAME["appdata"]
    base.mkdir(parents=True, exist_ok=True)
    return base


def load_json(name: str, default):
    try:
        return json.loads((app_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(name: str, data) -> None:
    path = app_dir() / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------ Dossier du jeu
def is_data_dir(path: str | Path | None) -> bool:
    """Dossier GTADATA : contient le script des missions et la carte de la ville."""
    if not path:
        return False
    p = Path(path)
    return (p / GAME["missions"]).is_file() and (p / GAME["key_file"]).is_file()


def locate_data_dir(path: str | Path | None) -> str | None:
    """Accepte GTADATA\\UK, GTADATA, le dossier du jeu, ou celui de DOSBox (C\\GTA\\GTADATA\\UK)."""
    if not path:
        return None
    p = Path(path)
    if is_data_dir(p):
        return str(p)
    for sub in ("UK", r"GTADATA\UK", r"Game\GTADATA\UK", r"C\GTA\GTADATA\UK", r"GTA\GTADATA\UK",
                r"C\GTADATA\UK"):
        if is_data_dir(p / sub):
            return str(p / sub)
    try:                                       # recherche limitée en profondeur
        for q in p.glob("*/*/GTADATA/UK"):
            if is_data_dir(q):
                return str(q)
    except OSError:
        pass
    return None


def find_data_dir() -> str | None:
    saved = load_json("settings.json", {}).get("data_dir")
    if is_data_dir(saved):
        return saved
    subs = [r"Rockstar Games\GTA_R2P", r"GTA_R2P", r"Rockstar Games\GTA", r"Rockstar Games\GTA London", r"Rockstar Games\GTA London 1969",
            r"Rockstar Games\Grand Theft Auto", r"Rockstar Games\GTA1", r"GTA London", r"GTA London 1969",
            r"Program Files (x86)\Rockstar Games\GTA", r"Program Files\Rockstar Games\GTA",
            r"Program Files (x86)\Rockstar Games\Grand Theft Auto",
            r"Games\GTA", r"GTA", r"GTA1", r"Grand Theft Auto"]
    for drive in "CDEFG":
        for sub in subs:
            found = locate_data_dir(Path(f"{drive}:\\") / sub)
            if found:
                return found
    return None


def player_file(data_dir: str | None) -> Path | None:
    if not data_dir:
        return None
    p = Path(data_dir) / "PLAYER_A.DAT"
    return p if p.is_file() else None


# ------------------------------------------------------------ Données générées
def _texts(data_dir: Path) -> dict[str, str]:
    for name in GAME["texts"]:
        if (data_dir / name).is_file():
            return gtadata.load_fxt(data_dir / name)
    return {}


def _areas(cmp_path: Path) -> list[tuple[int, int, int, int, str]]:
    """Quartiers nommés (fin du fichier CMP) : x, y, largeur, hauteur, nom."""
    d = cmp_path.read_bytes()
    nav = struct.unpack_from("<I", d, 24)[0]
    off = len(d) - nav
    out = []
    for i in range(nav // 35):
        x, y, w, h, _sample = d[off + i * 35:off + i * 35 + 5]
        name = d[off + i * 35 + 5:off + i * 35 + 35].split(b"\0")[0].decode("cp1252", "replace")
        name = name.strip()
        if name:
            out.append((x, y, w, h, name[0].upper() + name[1:]))
    return out


def area_name(areas, x: float, y: float) -> str:
    best = None
    for ax, ay, w, h, name in areas:
        if ax <= x < ax + w and ay <= y < ay + h and (best is None or w * h < best[0]):
            best = (w * h, name)
    return best[1] if best else ""


def build_game_data(data_dir: str, say=lambda _t: None) -> dict:
    """Chapitres (missions, kill frenzies, objectifs) et cartes PNG. Mis en cache."""
    d = Path(data_dir)
    out_dir = app_dir()
    say("Lecture du script des missions…")
    levels = gtadata.parse_missions(d / GAME["missions"])
    texts = _texts(d)
    areas_cache: dict[str, list] = {}
    chapters = []
    for meta in GAME["chapters"]:
        level = levels.get(meta["id"])
        if not level:
            continue
        ch = gtadata.extract_chapter(level, texts)
        cmp_path = d / ch.cmp
        if ch.cmp not in areas_cache:
            areas_cache[ch.cmp] = _areas(cmp_path) if cmp_path.is_file() else []
        areas = areas_cache[ch.cmp]
        chapters.append({
            **meta,
            "cmp": ch.cmp,
            "missions": ch.missions,
            "frenzies": ch.frenzies,
            "target": ch.target,
            "key": [ch.missions, ch.frenzies, level.value("MISSION_COUNTER") or 0],
            "tail": gtadata.tail_positions(level),
            "mission_list": [{**m, "area": area_name(areas, m["x"], m["y"])} if "x" in m else m
                             for m in gtadata.mission_list(level, texts)],
            "starts": [{"kind": s.kind, "x": s.x, "y": s.y, "area": area_name(areas, s.x, s.y),
                        "briefs": s.briefs} for s in ch.starts],
            "frenzy_spots": [{"x": x, "y": y, "area": area_name(areas, x, y), "brief": b}
                             for x, y, b in ch.frenzy_spots],
        })
    maps = {}
    for cmp_name in sorted({c["cmp"] for c in chapters}):
        cmp_path = d / cmp_name
        if not cmp_path.is_file():
            continue
        style_no = cmp_path.read_bytes()[4]
        gry = d / f"STYLE{style_no:03d}.GRY"
        png = out_dir / f"map_{cmp_name.split('.')[0].lower()}.png"
        say(f"Dessin de la carte {cmp_name}…")
        try:
            gtadata.render_map(cmp_path, gry, px=8).save(png)
            maps[cmp_name] = str(png)
        except (OSError, ValueError) as exc:
            print("Carte non générée :", cmp_name, exc)
    data = {"version": DATA_VERSION, "data_dir": data_dir, "chapters": chapters, "maps": maps}
    save_json("game_data.json", data)
    return data


def load_game_data(data_dir: str | None, say=lambda _t: None) -> dict:
    cached = load_json("game_data.json", {})
    if data_dir and (cached.get("version") != DATA_VERSION or cached.get("data_dir") != data_dir
                     or not all(Path(p).exists() for p in cached.get("maps", {}).values())):
        try:
            return build_game_data(data_dir, say)
        except (OSError, ValueError) as exc:
            print("Données du jeu illisibles :", exc)
    return cached
