"""Éléments de la checklist, construits à partir des chapitres lus dans le jeu.

GTA London 1969 (comme GTA 1) n'enregistre qu'en fin de chapitre (PLAYER_A.DAT : meilleur score et
« chapitre terminé » de chaque joueur). Le reste se lit pendant la partie :
missions réussies (le multiplicateur monte de 1 à chaque mission), kill frenzies
réussies (compteur du chapitre) et score. L'appli garde le meilleur résultat vu
pour chaque chapitre (fichier live.json).

Règles :
    ("done", save)                chapitre terminé dans la sauvegarde
    ("score", chapitre, objectif) objectif de score atteint
    ("missions", chapitre, n)     n missions réussies
    ("frenzies", chapitre, n)     n kill frenzies réussies
    ("mission_n", chapitre, k, save)  k-ième mission : au moins k missions réussies
    None                          à cocher à la main (lieux de départ)
"""

from dataclasses import dataclass, field


@dataclass
class Item:
    id: str
    name: str
    category: str
    rule: tuple | None
    pos: tuple[float, float] | None = None     # en cases de la carte
    note: str = ""
    group: str = ""
    layer: str = ""                            # calque de la carte


@dataclass
class Category:
    id: str
    name: str
    chapter: dict
    items: list[Item] = field(default_factory=list)


def fmt(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def build_catalog(game_data: dict) -> list[Category]:
    cats = []
    for ch in game_data.get("chapters", []):
        cid = ch["id"]
        cat = Category(f"c{cid}", f"{ch['city']} — {ch['name']}", ch)
        base = f"c{cid}"
        label = "Réussir la mission" if ch["missions"] == 1 else f"Réussir les {ch['missions']} missions"
        cat.items.append(Item(f"{base}:missions", label, cat.id,
                              ("missions", cid, ch["missions"]),
                              note="Compté pendant la partie : le multiplicateur de score "
                                   "monte de 1 à chaque mission réussie."))
        if ch["frenzies"]:
            label = ("Réussir le kill frenzy" if ch["frenzies"] == 1
                     else f"Réussir les {ch['frenzies']} kill frenzies")
            cat.items.append(Item(f"{base}:frenzies", label,
                                  cat.id, ("frenzies", cid, ch["frenzies"]),
                                  note="Compté pendant la partie (compteur des missions secrètes)."))
        if ch["target"]:
            cat.items.append(Item(f"{base}:score", f"Atteindre {fmt(ch['target'])} points", cat.id,
                                  ("score", cid, ch["target"], ch["save"]),
                                  note="Objectif du chapitre. Lu pendant la partie, ou dans le "
                                       "meilleur score enregistré."))
        cat.items.append(Item(f"{base}:done", "Terminer le chapitre", cat.id, ("done", ch["save"]),
                              note="Lu dans la sauvegarde (PLAYER_A.DAT) du joueur en cours."))

        marked: set[tuple] = set()
        for k, m in enumerate(ch.get("mission_list", []), 1):
            briefs = m["briefs"]
            title = short(briefs[0], 70) if briefs else ""
            pos = layer = None
            note = "\n".join(f"« {b} »" for b in briefs)
            if "x" in m:
                pos = (m["x"], m["y"])
                key = (m["kind"], round(m["x"]), round(m["y"]))
                if key not in marked:                 # un repère par cabine / voiture
                    marked.add(key)
                    layer = "starts"
                note += "\nDépart : " + ("cabine" if m["kind"] == "phone" else "voiture piégée") \
                        + (f" ({m['area']})" if m.get("area") else "")
            cat.items.append(Item(f"{base}:m{k}", f"Mission {k}" + (f" — {title}" if title else ""),
                                  cat.id, ("mission_n", cid, k, ch["save"]), pos, note=note,
                                  group="Missions (dans l'ordre du jeu)", layer=layer or ""))

        for i, k in enumerate(ch["frenzy_spots"]):
            where = k["area"] or f"case {k['x']:.0f}, {k['y']:.0f}"
            cat.items.append(Item(f"{base}:k{i}", f"Kill frenzy — {where}", cat.id, None,
                                  (k["x"], k["y"]), note=f"« {k['brief']} »" if k["brief"] else "",
                                  group="Kill frenzies", layer="frenzies"))
        cats.append(cat)
    return cats


def short(text: str, n: int = 60) -> str:
    return text if len(text) <= n else text[:n - 1].rsplit(" ", 1)[0] + "…"


def all_items(cats: list[Category]) -> list[Item]:
    return [it for c in cats for it in c.items]


def evaluate(rule, ctx: dict) -> bool | None:
    """ctx : 'player' (PlayerRecord ou None), 'live' (meilleurs résultats vus par
    chapitre), 'snap_chapter' et 'snap' (partie en cours)."""
    if rule is None:
        return None
    op = rule[0]
    player = ctx.get("player")
    if op == "done":
        if not player:
            return None
        return bool(player.done[rule[1]])
    live = ctx.get("live", {}).get(str(rule[1]), {})
    if op == "score":
        _, cid, target, save = rule
        known = False
        if player:
            known = True
            if player.done[save] or player.scores[save] >= target:
                return True
        if "score" in live:
            known = True
            if live["score"] >= target:
                return True
        return False if known else None
    if op == "mission_n":
        _, cid, k, save = rule
        if player and player.done[save]:
            return True
        if "missions" not in live:
            return None
        return live["missions"] >= k
    if op in ("missions", "frenzies"):
        if op not in live:
            return None
        return live[op] >= rule[2]
    raise ValueError(f"Règle inconnue : {rule!r}")
