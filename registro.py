"""Registro delle conversioni: registro_conversioni.csv nella cartella del progetto.

Una riga per ogni file elaborato (conversione, remux, errore) e per ogni originale
sostituito nell'archivio. CSV con separatore ";" e decimali con la virgola: si apre
direttamente in Excel. La scheda "Registro" dell'interfaccia lo legge e ne fa i totali.
"""
import csv
import threading
import time
from pathlib import Path

from percorsi import normale

FILE = Path(__file__).resolve().parent / "registro_conversioni.csv"
COLUMNS = ["Data e ora", "Operazione", "File di origine", "File risultante", "Esito", "Encoder", "Qualità (q)",
           "Originale (MB)", "Nuovo (MB)", "Risparmiato (MB)", "Tempo impiegato (s)", "Durata video (s)", "Note"]
_lock = threading.Lock()


def _mb(b):
    return f"{b / 2**20:.1f}".replace(".", ",") if b is not None else ""


def _num(x):
    return f"{x:.0f}" if x is not None else ""


def scrivi(operazione, origine, risultante, esito, orig_bytes=None, new_bytes=None, secs=None,
           encoder="", q="", durata=None, note="", quando=None):
    saved = (orig_bytes - new_bytes) if orig_bytes and new_bytes else None
    row = [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(quando or time.time())), operazione, normale(origine),
           normale(risultante or ""), esito, encoder, q, _mb(orig_bytes), _mb(new_bytes), _mb(saved), _num(secs),
           _num(durata), note]
    with _lock:
        new = not FILE.exists()
        for attempt in range(10):  # Excel puo' tenere il file aperto: si riprova per qualche secondo
            try:
                with open(FILE, "a", newline="", encoding="utf-8-sig" if new else "utf-8",
                          errors="backslashreplace") as f:
                    w = csv.writer(f, delimiter=";")
                    if new:
                        w.writerow(COLUMNS)
                    w.writerow(row)
                return True
            except PermissionError:
                time.sleep(1)
    return False


def leggi():
    if not FILE.exists():
        return []
    with open(FILE, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def num(s):
    try:
        return float((s or "").replace(",", "."))
    except ValueError:
        return 0.0
