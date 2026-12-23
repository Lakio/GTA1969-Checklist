"""État du jeu lu en mémoire (DOSBox) ou dans la sauvegarde PLAYER_A.DAT."""

import time
from dataclasses import dataclass, field


@dataclass
class Snapshot:
    source: str                                   # "memory" ou "save"
    label: str                                    # texte pour la barre d'état
    # -- partie en cours (mémoire) ------------------------------------
    in_game: bool = False
    player_name: str = ""
    score: int | None = None
    multiplier: int | None = None
    lives: int | None = None
    player: tuple[float, float, float] | None = None   # position en cases (x, y, z)
    counter_tail: list = field(default_factory=list)
    counter_key: tuple[int, int, int] | None = None    # identifie le chapitre chargé
    missions_total: int | None = None
    missions_done: int | None = None              # multiplicateur - 1
    frenzies_done: int | None = None
    # -- sauvegarde ----------------------------------------------------
    players: list = field(default_factory=list)   # gtadata.PlayerRecord
    current_player: int | None = None
    timestamp: float = field(default_factory=time.time)
    diagnostics: dict = field(default_factory=dict)
