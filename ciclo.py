"""Ciclo completo su una cartella: analisi dell'origine, verifica della destinazione, sostituzione.

1. analizza_origine: legge ogni video con ffprobe e decide cosa farne (stesse regole del report).
2. verifica_destinazione: dopo la conversione controlla ogni file prodotto (leggibile, stessa durata).
3. sostituisci: manda gli originali nel Cestino e mette al loro posto i file convertiti.
   Ogni file viene prima copiato accanto all'originale con un nome temporaneo, poi
   l'originale va nel Cestino e il nuovo prende il suo nome: un'interruzione lascia
   al massimo un file .vo-tmp, mai un video perso.

Lo stato vive in stato/analisi.json ed e' mostrato nella scheda "Analisi" dell'interfaccia.
"""
import ctypes
import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

import core
import registro
from analyze import analyze_row
from convert import EXTRA_EXT, guess_content

FILE = core.STATE_DIR / "analisi.json"


# ------------------------------------------------------------------ stato
def carica():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def salva(an):
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(an, ensure_ascii=False, indent=0), encoding="utf-8")
    for _ in range(10):
        try:
            os.replace(tmp, FILE)
            return
        except OSError:
            time.sleep(0.2)


def categoria(action, ext):
    if action.startswith("Ricodificare"):
        return "da ricodificare"
    if action.startswith("Da controllare"):
        return "errore lettura"
    if "ottimizzato" in action:
        return "già ottimizzato"
    if action.startswith("Solo audio") or ext != ".mkv":
        return "remux in MKV"
    return "già a posto"


# ---------------------------------------------------------------- analisi
def analizza_origine(src, recursive=True, content_mode="auto", progress=None):
    src = Path(src).resolve()
    videos, _ = core.list_files(src, recursive)
    done = [0]

    def one(p):
        stt = p.stat()
        try:
            info, err = core.probe(p), None
        except Exception as e:  # file illeggibile o corrotto
            info, err = None, str(e)
        r = analyze_row(str(p), "", guess_content(p, content_mode), stt.st_size,
                        json.dumps(info) if info else None, err)
        done[0] += 1
        if progress:
            progress(done[0], len(videos), p.name)
        return {"rel": str(p.relative_to(src)), "size": stt.st_size, "mtime": stt.st_mtime,
                "codec": r.get("vcodec", ""), "res": r.get("res", ""), "kbps": r.get("video_kbps"),
                "duration": r.get("duration"), "action": r["action"].replace("gia'", "già"),
                "category": categoria(r["action"], p.suffix.lower()),
                "est_saving": r.get("saving_bytes", 0) if r["action"].startswith("Ricodificare") else 0,
                "error": err or "", "audio": r.get("audio", "")}

    with ThreadPoolExecutor(8) as ex:
        files = list(ex.map(one, videos))
    an = {"src": str(src), "recursive": recursive, "scanned_at": time.time(), "files": files,
          "dst": None, "verified_at": None, "verify_ok": False, "replaced_at": None}
    salva(an)
    return an


# --------------------------------------------------------------- verifica
def verifica_destinazione(an, dst, conv_status=None, progress=None):
    src, dst = Path(an["src"]), Path(dst).resolve()
    conv = {f["name"]: f for f in (conv_status or {}).get("files", [])}
    errors = ok = 0
    for i, f in enumerate(an["files"], 1):
        if progress:
            progress(i, len(an["files"]), f["rel"])
        rel = Path(f["rel"])
        cands = [dst / rel.with_suffix(".mkv"), dst / rel]
        out = next((c for c in cands if c.is_file()), None)
        c = conv.get(f["rel"], {})
        f.update(out_rel=None, out_size=None, out_codec="", out_check="", replaced=False)
        if out is None:
            if c.get("state") == "errore":
                f["out_check"] = "errore: " + (c.get("detail") or "conversione fallita")[:200]
                errors += 1
            elif c.get("action", "").startswith("nessuna modifica") or f["category"] in ("già a posto", "già ottimizzato"):
                f["out_check"] = "nessun file nuovo (resta l'originale)"
            elif c.get("action", "").startswith("saltato"):
                f["out_check"] = "saltato (resta l'originale)"
            else:
                f["out_check"] = "non ancora convertito"
            continue
        try:
            info = core.probe(out)
            v = core.main_video(info)
            d_out = float(info["format"].get("duration") or 0)
            d_in = float(f.get("duration") or 0)
            if d_in and abs(d_in - d_out) > max(2.0, d_in * 0.01):
                raise RuntimeError(f"durata diversa ({d_out:.0f} s invece di {d_in:.0f} s)")
            f.update(out_rel=str(out.relative_to(dst)), out_size=out.stat().st_size, out_codec=v.get("codec_name", ""),
                     out_check="ok")
            ok += 1
        except Exception as e:
            f["out_check"] = f"errore: {e}"[:200]
            errors += 1
    an.update(dst=str(dst), verified_at=time.time(), verify_ok=errors == 0 and ok > 0,
              verify_errors=errors, verify_ok_count=ok)
    salva(an)
    return an


# ------------------------------------------------------------ sostituzione
class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def cestina(path):
    """Manda un file nel Cestino (su un NAS QNAP finisce nel cestino di rete @Recycle, se attivo)."""
    op = _SHFILEOPSTRUCTW(wFunc=3, pFrom=str(Path(path).resolve()) + "\0",
                          fFlags=0x40 | 0x10 | 0x04 | 0x400)  # ALLOWUNDO, NOCONFIRMATION, SILENT, NOERRORUI
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or Path(path).exists():
        raise RuntimeError(f"impossibile spostare nel Cestino (codice {rc})")


def _copia(srcf, dstf, on_bytes):
    with open(srcf, "rb") as a, open(dstf, "wb") as b:
        while True:
            buf = a.read(8 * 2**20)
            if not buf:
                break
            b.write(buf)
            on_bytes(len(buf))
    shutil.copystat(srcf, dstf)


def da_sostituire(an):
    return [f for f in an.get("files", []) if f.get("out_check") == "ok" and not f.get("replaced")]


def sostituisci(an, progress=None):
    src, dst = Path(an["src"]), Path(an["dst"])
    todo = da_sostituire(an)
    total = sum(f["out_size"] for f in todo) or 1
    moved = [0]
    replaced = errors = 0
    for f in todo:
        orig, out = src / f["rel"], dst / f["out_rel"]
        target = orig.with_suffix(out.suffix)
        tmp = target.with_name(target.name + ".vo-tmp")
        t0 = time.time()
        try:
            if not orig.is_file() or orig.stat().st_size != f["size"]:
                raise RuntimeError("l'originale è cambiato o sparito dopo l'analisi: non toccato")
            if target != orig and target.exists():
                raise RuntimeError(f"esiste già {target.name}: non sovrascritto")

            def on_bytes(n, name=orig.name):
                moved[0] += n
                if progress:
                    progress(moved[0], total, name)
            _copia(out, tmp, on_bytes)
            if tmp.stat().st_size != out.stat().st_size:
                raise RuntimeError("copia incompleta")
            cestina(orig)
            os.replace(tmp, target)
            out.unlink()
            f.update(replaced=True, out_check="sostituito", new_rel=str(target.relative_to(src)))
            replaced += 1
            registro.scrivi("sostituzione nell'archivio", orig, target, "sostituito", f["size"], f["out_size"],
                            time.time() - t0, durata=f.get("duration"), note="originale nel Cestino")
        except Exception as e:
            Path(tmp).unlink(missing_ok=True)
            f["out_check"] = f"errore sostituzione: {e}"[:200]
            errors += 1
            registro.scrivi("sostituzione nell'archivio", orig, None, "errore", f["size"], None, time.time() - t0,
                            note=str(e)[:200])
        salva(an)
    # pulizia della destinazione: accessori gia' presenti nell'origine e cartelle rimaste vuote
    for p in sorted(dst.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        try:
            if p.is_file() and p.suffix.lower() in EXTRA_EXT:
                twin = src / p.relative_to(dst)
                if twin.is_file() and twin.stat().st_size == p.stat().st_size:
                    p.unlink()
            elif p.is_dir() and not any(p.iterdir()):
                p.rmdir()
        except OSError:
            pass
    an.update(replaced_at=time.time(), replace_errors=errors, replaced_count=replaced, verify_ok=False)
    salva(an)
    return an
