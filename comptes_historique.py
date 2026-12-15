"""Comptes locaux (mots de passe hachés), bibliothèque de documents, historique des conversations."""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading

from parametres import DATA_DIR
from moteur_ia import LOCAL_KEY, ensure_local_model, local_label


# --------------------------------------------------------------------------
# 5. Interface web « U-Research » : s'ouvre dans le navigateur, sur cet ordinateur uniquement
# --------------------------------------------------------------------------

ACCOUNTS_FILE = os.path.join(DATA_DIR, "comptes.json")
RESULTS_DIR = os.path.join(DATA_DIR, "Resultats")
EMAIL_RE = re.compile(r"[^@\s]+@([A-Za-z0-9-]+\.)*um6p\.ma", re.I)
MAX_UPLOAD = 100 * 1024 * 1024  # 100 Mo par PDF

HISTORY_FILE = os.path.join(DATA_DIR, "historique.json")

SESSIONS: dict[str, str] = {}  # jeton de session -> e-mail
_fails: dict[str, list] = {}  # e-mail -> [nombre d'échecs, heure du premier échec]
UPLOADS: dict[str, str] = {}  # identifiant -> chemin du document reçu (conservé dans la bibliothèque)
UPLOAD_DIR = ""  # (ancien réglage, plus utilisé)
LIB_DIR = os.path.join(DATA_DIR, "Bibliotheque")  # documents ajoutés par l'utilisateur
DATA_EXT = (".csv", ".tsv", ".xlsx", ".xls")  # fichiers de données acceptés (analyse de données)


def _fid(path: str) -> str:
    return hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()[:16]


def _register(path: str) -> str:
    fid = _fid(path)
    UPLOADS[fid] = path
    return fid


def _save_to_library(name: str, raw: bytes) -> str:
    """Enregistre le fichier dans la bibliothèque (sans doublon si le contenu est identique)."""
    os.makedirs(LIB_DIR, exist_ok=True)
    base, ext = os.path.splitext(name)
    path, n = os.path.join(LIB_DIR, name), 1
    digest = hashlib.sha256(raw).digest()
    while os.path.exists(path):
        with open(path, "rb") as f:
            if hashlib.sha256(f.read()).digest() == digest:
                return path
        n += 1
        path = os.path.join(LIB_DIR, f"{base} ({n}){ext}")
    with open(path, "wb") as f:
        f.write(raw)
    return path


def _file_info(path: str) -> dict:
    st = os.stat(path)
    return {"id": _register(path), "name": os.path.basename(path), "size": st.st_size, "date": st.st_mtime,
            "kind": "data" if path.lower().endswith(DATA_EXT) else "pdf"}
JOB_LOCK = threading.Lock()
JOB = {"state": "idle", "log": [], "result": "", "title": "", "filename": "", "saved": "", "error": ""}


# ---- comptes locaux (mot de passe jamais stocké en clair) -------------------
def _load_accounts() -> dict:
    try:
        with open(ACCOUNTS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_accounts(accounts: dict):
    with open(ACCOUNTS_FILE, "w", encoding="utf-8") as f:
        json.dump(accounts, f, indent=1)


def _hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return salt.hex(), digest.hex()


def _password_ok(password: str, salt_hex: str, hash_hex: str) -> bool:
    _, digest = _hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(digest, hash_hex)


def _display_name(email: str) -> str:
    """dalila.chahli@emines.um6p.ma -> « Dalila Chahli »"""
    parts = [p for p in re.split(r"[._\-]+", email.split("@")[0]) if p and not p.isdigit()]
    return " ".join(p.capitalize() for p in parts[:3]) or email


def _current_key() -> str:
    """Toujours Llama 3.2 3B sur le PC : aucune clé à fournir."""
    return LOCAL_KEY


HISTORY_LOCK = threading.Lock()
LOCAL = {"state": "idle", "message": "", "pct": 0}  # préparation de Llama 3.2 3B local (démarrage, téléchargement)
LOCAL_LOCK = threading.Lock()


def _prepare_local():
    def report(msg, pct=None):
        with LOCAL_LOCK:
            LOCAL["message"] = msg
            if pct is not None:
                LOCAL["pct"] = pct
    try:
        ensure_local_model(report)
        with LOCAL_LOCK:
            LOCAL.update(state="ready", message=local_label() + " est prêt : l'agent fonctionne maintenant sur cet ordinateur.", pct=100)
    except (Exception, SystemExit) as e:
        with LOCAL_LOCK:
            LOCAL.update(state="error", message=str(e) or e.__class__.__name__)


def _load_history() -> dict:
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_history(hist: dict):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False)
