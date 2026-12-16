"""Configurazione di VideoOptimizer.

config.json e' personale (percorsi dell'archivio) e non va nel repository. Al primo
avvio viene creato da config.example.json. ffmpeg e ffprobe si prendono da config.json
se indicati, altrimenti dal PATH.
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
EXAMPLE = ROOT / "config.example.json"


def load_config():
    if not CONFIG.exists():
        shutil.copyfile(EXAMPLE, CONFIG)
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    cfg.setdefault("libraries", [])
    return cfg


def save_config(cfg):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG)


def _tool(cfg, name):
    """Percorso di ffmpeg/ffprobe: da config.json, accanto a ffprobe indicato, oppure dal PATH."""
    given = cfg.get(name)
    if given and Path(given).exists():
        return given
    probe = cfg.get("ffprobe")
    if probe and Path(probe).exists():
        sibling = Path(probe).with_name(Path(probe).name.replace("ffprobe", name))
        if sibling.exists():
            return str(sibling)
    return shutil.which(name) or name


def ffprobe_path(cfg=None):
    return _tool(cfg or load_config(), "ffprobe")


def ffmpeg_path(cfg=None):
    return _tool(cfg or load_config(), "ffmpeg")
