"""Lecture en direct (lecture seule) de GTA London 1969 lancé dans DOSBox (même moteur que GTA 1).

DOSBox garde toute la mémoire du PC émulé dans un seul bloc de son processus. On y
cherche deux structures du jeu, par leur forme (pas d'adresse fixe) :

- la fiche du joueur : score (int32), multiplicateur (int32), puis plus loin le même
  score écrit en texte sur 9 chiffres (pour l'affichage), deux fois ;
  la position (x, y, z en 1/64 de case) est 0xBC octets avant le score, les vies
  0x94 octets après ;
- les compteurs du chapitre (objets MISSION_COUNTER, SECRET_MISSION_COUNTER et
  MISSION_TOTAL du MISSION.INI) : trois fiches de 29 octets qui se suivent,
  « 01 <type> 00 00 00 <valeur> <valeur de départ> ».
"""

import ctypes
import ctypes.wintypes as wt
import re
import struct
import subprocess
import time

from .model import Snapshot

DOSBOX_NAMES = ("dosbox.exe", "dosbox-x.exe", "dosbox_with_debugger.exe")
WINDOWS_NAMES = ("gta_london.exe", "gta_london_intro.exe")                  # version Windows (Rockstar Classics, Ready2Play…)
PROCESS_NAMES = DOSBOX_NAMES + WINDOWS_NAMES
MEM_IMAGE = 0x1000000

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
PAGE_GUARD = 0x100

# Fiche du joueur, décalages depuis le score.
# Le texte contient le score affiché (qui défile vers le vrai score) puis le vrai score :
# seul le second est toujours égal à l'entier.
OFF_MULT = 0x04
OFF_TEXT = 0x2F            # "NN\0" multiplicateur puis "#########\0#########"
OFF_LIVES = 0x94
OFF_POS = -0xBC            # x, y, z (int32)
OFF_NAME = -0x0F

TYPE_MISSION_COUNTER = 0x42
TYPE_SECRET_COUNTER = 0x43
TYPE_MISSION_TOTAL = 0x44
REC = 29

_PLAYER_RE = re.compile(rb"(\d\d)\x00(\d{9})\x00(\d{9})\x00")


class GameNotRunning(Exception):
    pass


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wt.DWORD), ("Protect", wt.DWORD),
                ("Type", wt.DWORD)]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]
k32.ReadProcessMemory.restype = wt.BOOL
k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
k32.CloseHandle.argtypes = [wt.HANDLE]


def find_game_process() -> tuple[int, str] | None:
    try:
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             creationflags=0x08000000).stdout
    except OSError:
        return None
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower() in PROCESS_NAMES:
            try:
                return int(parts[1]), parts[0].lower()
            except ValueError:
                pass
    return None


class GameMemory:
    def __init__(self, pid: int, exe: str = "dosbox.exe"):
        self.pid = pid
        self.native = exe not in DOSBOX_NAMES
        self.h = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not self.h:
            raise PermissionError("Impossible d'ouvrir DOSBox en lecture "
                                  f"(erreur {ctypes.get_last_error()}).")
        self.ram: tuple[int, int] | None = None     # (adresse, taille) de la RAM émulée
        self.player_at: int | None = None           # adresse du score
        self.counters_at: int | None = None         # fiche MISSION_COUNTER
        self._last_scan = 0.0
        self.version = "Windows" if self.native else "DOSBox"

    # -- bas niveau ------------------------------------------------------
    def alive(self) -> bool:
        code = wt.DWORD()
        return bool(k32.GetExitCodeProcess(self.h, ctypes.byref(code))) and code.value == 259

    def close(self):
        if self.h:
            k32.CloseHandle(self.h)
            self.h = None

    def read(self, addr: int, size: int) -> bytes:
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            raise GameNotRunning()
        return buf.raw[:got.value]

    def _regions(self):
        addr, mbi = 0, MBI()
        while k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            base = mbi.BaseAddress or 0
            ok = mbi.State == MEM_COMMIT and not mbi.Protect & PAGE_GUARD and mbi.Protect not in (0, 1)
            if self.native:      # le jeu Windows : ses données et son tas
                ok = ok and mbi.Type in (MEM_PRIVATE, MEM_IMAGE) and mbi.RegionSize <= 64 << 20
            else:                # DOSBox : la RAM du PC émulé, un seul gros bloc
                ok = ok and mbi.Type == MEM_PRIVATE and mbi.RegionSize >= 8 << 20
            if ok:
                yield base, mbi.RegionSize, mbi.Type
            addr = base + mbi.RegionSize
            if addr >= 1 << 47:
                break

    # -- recherche -------------------------------------------------------
    @staticmethod
    def _find_player(data: bytes) -> int | None:
        for m in _PLAYER_RE.finditer(data):
            s = m.start() - OFF_TEXT
            if s < 0x100:
                continue
            score, mult = struct.unpack_from("<ii", data, s)
            if score == int(m.group(3)) and mult == int(m.group(1)) and 0 < mult < 100:
                return s
        return None

    @staticmethod
    def _find_counters(data: bytes) -> int | None:
        head = bytes([1, TYPE_MISSION_TOTAL, 0, 0, 0])
        i = data.find(head)
        while i != -1:
            a = i - 2 * REC
            if a >= 0 and data[a:a + 5] == bytes([1, TYPE_MISSION_COUNTER, 0, 0, 0]) \
                    and data[i - REC:i - REC + 5] == bytes([1, TYPE_SECRET_COUNTER, 0, 0, 0]):
                cur, init = struct.unpack_from("<ii", data, i + 5)
                if cur == init and 0 < init < 100:
                    return a
            i = data.find(head, i + 1)
        return None

    def resolve(self, force: bool = False):
        now = time.monotonic()
        if not force and now - self._last_scan < 4.0:
            return
        self._last_scan = now
        if self.ram:
            regions = [self.ram]
        else:            # les données du jeu Windows sont dans son exe : ces zones d'abord
            found = sorted(self._regions(), key=lambda r: r[2] != MEM_IMAGE)
            regions = [(b, n) for b, n, _t in found]
        player = counters = None
        for base, size in regions:
            try:
                data = self.read(base, size)
            except GameNotRunning:
                continue
            if player is None:
                p = self._find_player(data)
                if p is not None:
                    player = base + p
                    if not self.native:
                        self.ram = (base, size)
            if counters is None:
                c = self._find_counters(data)
                if c is not None:
                    counters = base + c
            if player is not None and counters is not None:
                break
        self.player_at, self.counters_at = player, counters

    def _player_valid(self) -> bytes | None:
        if self.player_at is None:
            return None
        start = self.player_at + OFF_POS
        try:
            blob = self.read(start, -OFF_POS + 0xA0)
        except GameNotRunning:
            return None
        s = -OFF_POS
        m = _PLAYER_RE.match(blob, s + OFF_TEXT)
        if not m:
            return None
        score, mult = struct.unpack_from("<ii", blob, s)
        if score != int(m.group(3)) or mult != int(m.group(1)):
            return None
        return blob

    def _counters(self) -> tuple[int, int, int, int, int] | None:
        if self.counters_at is None:
            return None
        try:
            d = self.read(self.counters_at, 3 * REC)
        except GameNotRunning:
            return None
        if d[0:2] != bytes([1, TYPE_MISSION_COUNTER]) or d[REC:REC + 2] != bytes([1, TYPE_SECRET_COUNTER]) \
                or d[2 * REC:2 * REC + 2] != bytes([1, TYPE_MISSION_TOTAL]):
            return None
        mc_cur, mc_init = struct.unpack_from("<ii", d, 5)
        sc_cur, sc_init = struct.unpack_from("<ii", d, REC + 5)
        total = struct.unpack_from("<i", d, 2 * REC + 9)[0]
        return mc_cur, mc_init, sc_cur, sc_init, total

    def _tail(self, n: int = 32) -> list[tuple[int, int, int]]:
        """Rang et case des objets rangés après les compteurs (voir gtadata.tail_positions)."""
        try:
            d = self.read(self.counters_at + 3 * REC, n * REC)
        except GameNotRunning:
            return []
        out = []
        for i in range(len(d) // REC):
            x, y = struct.unpack_from("<ii", d, i * REC + 17)
            if (x or y) and 0 <= x < 256 * 64 and 0 <= y < 256 * 64:
                if x < 256 and y < 256:       # zones (TRIGGER…) : déjà en cases
                    out.append((i, x, y))
                else:                         # bonus, voitures : en 1/64 de case
                    out.append((i, x // 64, y // 64))
        return out

    def snapshot(self) -> Snapshot:
        if not self.alive():
            raise GameNotRunning()
        blob = self._player_valid()
        counters = self._counters()
        if blob is None and self.player_at is not None:
            # fiche en cours d'écriture par le jeu : on relit avant de tout rechercher
            for _ in range(3):
                time.sleep(0.02)
                blob = self._player_valid()
                if blob is not None:
                    break
        if blob is None or counters is None:
            self.resolve(force=blob is None and self.player_at is not None)
            blob = self._player_valid()
            counters = self._counters()
        snap = Snapshot(source="memory", label=f"{self.version} — partie en cours")
        snap.diagnostics = {
            "pid": self.pid,
            "version": self.version,
            "RAM émulée": f"{self.ram[0]:#x} ({self.ram[1] >> 20} Mo)" if self.ram else "—",
            "fiche joueur": f"{self.player_at:#x}" if self.player_at else "non trouvée",
            "compteurs": f"{self.counters_at:#x}" if self.counters_at else "non trouvés",
        }
        if blob is None:
            snap.in_game = False
            return snap
        s = -OFF_POS
        snap.in_game = True
        snap.score, snap.multiplier = struct.unpack_from("<ii", blob, s)
        snap.lives = blob[s + OFF_LIVES]
        x, y, z = struct.unpack_from("<iii", blob, 0)
        if 0 <= x < 256 * 64 and 0 <= y < 256 * 64:
            snap.player = (x / 64.0, y / 64.0, z / 64.0)
        snap.player_name = blob[s + OFF_NAME:s + OFF_NAME + 15].split(b"\0")[0].decode("cp1252", "replace")
        if counters:
            mc_cur, mc_init, sc_cur, sc_init, total = counters
            snap.counter_key = (total, sc_init, mc_init)
            snap.counter_tail = self._tail()
            snap.frenzies_done = max(0, sc_init - sc_cur)
            snap.missions_total = total
        snap.missions_done = max(0, snap.multiplier - 1)
        snap.label = (f"{self.version} — {snap.player_name or 'joueur'} · score {snap.score:,} · "
                      f"×{snap.multiplier}".replace(",", " "))
        return snap
