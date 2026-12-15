"""Moteur d'IA : Llama 3.2 3B sur l'ordinateur via Ollama (installation, démarrage, envoi des questions, nettoyage des réponses)."""

import json
import os
import re
import subprocess
import sys
import threading
import time

from parametres import DATA_DIR, requests
from prompts import FR_REMINDER, SYSTEM_PROMPT


# Moteur d'IA : uniquement Llama 3.2 3B, sur cet ordinateur (Ollama), sans clé et sans internet.
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
LOCAL_MODEL = os.getenv("QWEN_LOCAL_MODEL", "llama3.2:3b")

PROVIDERS = {
    "ollama": {"url": OLLAMA_URL, "models": [LOCAL_MODEL], "discover": None, "chunk": 6000},
}


LOCAL_KEY = "ollama-local"  # « clé » spéciale : on utilise Llama 3.2 3B installé sur cet ordinateur (Ollama)
ENGINE_FILE = os.path.join(DATA_DIR, "moteur.txt")


def get_engine() -> str:
    """Un seul moteur : Llama 3.2 3B sur cet ordinateur."""
    return "local"


LOCAL_MODELS = {"3b": ("llama3.2:3b", "Llama 3.2 3B", "2 Go")}
LOCAL_SIZE_FILE = os.path.join(DATA_DIR, "modele_local.txt")


def local_size() -> str:
    """Un seul modèle : Llama 3.2 3B."""
    return "3b"


def local_model() -> str:
    return os.getenv("QWEN_LOCAL_MODEL") or LOCAL_MODELS[local_size()][0]


def local_label() -> str:
    return LOCAL_MODELS[local_size()][1]


def set_engine(engine: str):
    """Rien à enregistrer : le moteur est toujours Llama 3.2 3B sur le PC."""
    return None


def provider_name(api_key: str) -> str:
    return "ollama"


def provider_config(api_key: str) -> tuple[str, list[str]]:
    """Renvoie (adresse du service, liste de modèles à essayer) selon le type de clé."""
    p = PROVIDERS[provider_name(api_key)]
    base_url = os.getenv("QWEN_BASE_URL", p["url"])
    if os.getenv("QWEN_MODEL"):
        return base_url, [os.getenv("QWEN_MODEL")]
    models = list(p["models"])
    if p["discover"]:  # on demande au service sa liste ACTUELLE de modèles
        models = discover_models(base_url, api_key, p["discover"]) + models
    models = list(p.get("first", [])) + models
    return base_url, list(dict.fromkeys(models))  # sans doublons, ordre conservé


_dead_models: set[str] = set()  # modèles qui ont répondu « indisponible » pendant cette session
_discovered: list[str] | None = None


def discover_models(base_url: str, api_key: str, keep) -> list[str]:
    """Liste des modèles réellement disponibles maintenant (les listes changent souvent)."""
    global _discovered
    if _discovered is not None:
        return _discovered
    try:
        r = requests.get(
            base_url.rstrip("/") + "/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30,
        )
        r.raise_for_status()
        found = [m["id"] for m in r.json()["data"] if keep(m["id"])]
        # on évite si possible les modèles spécialisés (code, vision)
        found.sort(reverse=True)  # les versions les plus récentes d'abord
        found.sort(key=lambda i: any(x in i.lower() for x in ("coder", "-vl", "vision")))
        _discovered = found
    except Exception:
        _discovered = []
    return _discovered


def chunk_chars() -> int:
    """Taille d'un morceau envoyé au LLM (plus petite avec les plans gratuits limités)."""
    if os.getenv("QWEN_CHUNK_CHARS"):
        return int(os.getenv("QWEN_CHUNK_CHARS"))
    return PROVIDERS[provider_name(get_api_key())]["chunk"]


# --------------------------------------------------------------------------
# 1. Pas de clé API : Llama 3.2 3B tourne sur cet ordinateur (Ollama)
# --------------------------------------------------------------------------
def get_api_key() -> str:
    return LOCAL_KEY


def describe_key(key: str) -> str:
    return local_label() + " sur cet ordinateur (Ollama)"


def forget_api_key():
    """Plus de clé à effacer (conservé pour compatibilité)."""
    return None

# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# 3. Appel au modèle Llama 3.2 3B (Ollama)
# --------------------------------------------------------------------------
# ---- Llama 3.2 3B local (Ollama) -------------------------------------------------
_local_session = None


def _local_http():
    global _local_session
    if _local_session is None:
        _local_session = requests.Session()
        _local_session.trust_env = False  # jamais de proxy pour l'ordinateur lui-même
    return _local_session


def _ollama_exe() -> str | None:
    import shutil
    found = shutil.which("ollama")
    if found:
        return found
    for p in (os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
              r"C:\Program Files\Ollama\ollama.exe", "/usr/local/bin/ollama", "/usr/bin/ollama",
              "/opt/homebrew/bin/ollama"):
        if os.path.isfile(p):
            return p
    return None


def _ollama_models() -> list[str] | None:
    """Liste des modèles installés, ou None si Ollama ne répond pas."""
    try:
        r = _local_http().get(OLLAMA_URL + "/api/tags", timeout=3)
        return [m.get("name", "") for m in r.json().get("models", [])] if r.ok else None
    except Exception:
        return None


def ensure_local_model(report=None):
    """Fait tout le nécessaire : démarre Ollama, télécharge Llama 3.2 3B (une seule fois, environ 2 Go). report(message, pct)."""
    say = report or (lambda msg, pct=None: print(msg, file=sys.stderr))
    models = _ollama_models()
    if models is None:
        exe = _ollama_exe()
        if not exe:
            raise RuntimeError("Ollama n'est pas installé sur cet ordinateur. Installez-le (https://ollama.com/download), "
                               "puis rechoisissez le moteur « sur mon PC » dans le menu de votre nom (en bas à gauche) > « Connexions ».")
        say("Démarrage d'Ollama...", None)
        flags = 0x08000000 if os.name == "nt" else 0  # pas de fenêtre noire
        env = dict(os.environ, OLLAMA_FLASH_ATTENTION="1", OLLAMA_NUM_PARALLEL="1", OLLAMA_KEEP_ALIVE="30m")  # réglages de vitesse
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, env=env)
        for _ in range(60):
            time.sleep(0.5)
            models = _ollama_models()
            if models is not None:
                break
        if models is None:
            raise RuntimeError("Ollama n'a pas démarré. Ouvrez l'application « Ollama » depuis le menu Démarrer, "
                               "attendez quelques secondes puis réessayez.")
    have = {m for m in models} | {m.split(":latest")[0] for m in models}
    model, label, weight = local_model(), local_label(), LOCAL_MODELS[local_size()][2]
    if model not in have:
        say(f"Téléchargement de {label} (environ {weight}, une seule fois)...", 0)
        last = -10
        with _local_http().post(OLLAMA_URL + "/api/pull", json={"model": model, "name": model, "stream": True},
                                stream=True, timeout=(10, 1800)) as r:
            if not r.ok:
                raise RuntimeError(f"Téléchargement impossible ({r.status_code}) : {r.text[:200]}")
            for line in r.iter_lines(chunk_size=1):
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("error"):
                    raise RuntimeError(f"Téléchargement de {label} impossible : " + str(d["error"])
                                       + " (vérifiez votre connexion internet et l'espace libre sur le disque : 5 Go minimum).")
                st = str(d.get("status", ""))
                if d.get("total") and d.get("completed") is not None and d["total"] > 100_000_000:   # le gros fichier du modèle seulement
                    pct = min(99, int(100 * d["completed"] / d["total"]))
                    if pct >= last + 2:
                        last = pct
                        say(f"Téléchargement de {label} : {pct} %", pct)
                elif "verifying" in st:
                    say("Téléchargement terminé. Vérification du fichier (quelques instants, ne fermez pas la fenêtre)...", 99)
                elif "writing manifest" in st or st == "success":
                    say("Enregistrement du modèle...", 99)
    if report is not None:
        _warm_up(model, label, say)
    say(label + " est prêt.", 100)


def _warm_up(model: str, label: str, say):
    """Charge le modèle en mémoire (quelques secondes à 1 minute la première fois) en affichant le temps écoulé : sinon l'écran semble bloqué."""
    try:
        r = _local_http().get(OLLAMA_URL + "/api/ps", timeout=3)
        if r.ok and any(m.get("name", "").split(":latest")[0] == model or m.get("model", "") == model for m in r.json().get("models", [])):
            return   # déjà chargé
    except Exception:
        pass
    done, out = threading.Event(), {}

    def load():
        try:
            resp = _local_http().post(OLLAMA_URL + "/api/generate", json={"model": model, "prompt": "", "stream": False, "keep_alive": "30m"},
                                      timeout=(10, 1500))
            out["err"] = None if resp.ok else (resp.text[:300] or f"erreur {resp.status_code}")
            if resp.ok:
                try:
                    out["err"] = resp.json().get("error") or None
                except ValueError:
                    pass
        except Exception as e:
            out["err"] = str(e)[:200]
        finally:
            done.set()

    threading.Thread(target=load, daemon=True).start()
    t0 = time.time()
    while not done.wait(3):
        say(f"Chargement de {label} en mémoire ({int(time.time() - t0)} s) : quelques secondes à 1 minute la première fois, ensuite c'est rapide...", 99)
        if CANCEL.is_set():
            break
    if out.get("err"):
        raise RuntimeError(f"{label} n'a pas pu être chargé en mémoire : {out['err']}. Fermez les autres programmes (navigateur, Excel...) "
                           "pour libérer de la mémoire (il faut environ 4 Go libres), puis réessayez.")


PERF = {"tps": 0.0, "gpu": None, "card": ""}  # vitesse mesurée (mots/s) et part du modèle placée sur la carte graphique (%)
def _hard_close(resp):
    """Coupe une connexion en cours de lecture, même si le programme attend encore le premier mot de Llama.
    (shutdown réveille tout de suite la lecture bloquée ; la fermeture complète est faite par le fil qui lisait.)"""
    import socket
    for get in (lambda: resp.raw._fp.fp.raw._sock, lambda: resp.raw.connection.sock):
        try:
            sock = get()
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
                return
        except Exception:
            continue


class _ScopedCancel:
    """Un drapeau d'arrêt PAR fonction (analyse de documents, chaque discussion...) : arrêter l'une n'arrête jamais les autres.
    Chaque fil de travail déclare sa fonction avec use(« nom »)."""

    def __init__(self):
        self._lock, self._ev, self._tl = threading.Lock(), {}, threading.local()
        self._open = {}  # connexions en cours avec Llama, par fonction : coupées net au clic sur « Arrêter »

    def _get(self, name):
        with self._lock:
            return self._ev.setdefault(name, threading.Event())

    def use(self, name: str):
        self._tl.name = name
        self._get(name).clear()

    def _cur(self):
        return self._get(getattr(self._tl, "name", "autre"))

    def is_set(self):
        return self._cur().is_set()

    def clear(self):
        self._cur().clear()

    def set(self, name: str = "job"):
        self._get(name).set()
        with self._lock:
            conns = list(self._open.pop(name, ()))
        for r in conns:  # Llama arrête d'écrire dès que la connexion est coupée : l'arrêt est immédiat
            _hard_close(r)

    def track(self, resp):
        name = getattr(self._tl, "name", "autre")
        with self._lock:
            self._open.setdefault(name, set()).add(resp)

    def untrack(self, resp):
        with self._lock:
            for conns in self._open.values():
                conns.discard(resp)


CANCEL = _ScopedCancel()  # posé par les boutons « Arrêter » de l'interface
_REASON_START = re.compile(r"^\s*(?:(?:okay|ok|alright|hmm)[,.]?\s+(?:let'?s|let me|i need|i have to|the user|so\b|first)|"
                           r"let me\b|let's\b|the user (?:wants|asked|is asking|provided|says|has))", re.I)


def _check_cancel():
    if CANCEL.is_set():
        raise RuntimeError("Analyse arrêtée à votre demande.")


def clean_reasoning(text: str) -> str:
    """Retire la « réflexion » du modèle (balises <think>, y compris quand la balise ouvrante manque)."""
    if "</think>" in text:
        text = text.split("</think>")[-1]
    return re.sub(r"<think>.*?(?:</think>|$)", "", text, flags=re.S).strip()


def looks_like_reasoning(text: str) -> bool:
    """Llama 3.2 n'a pas de mode « réflexion » : on écarte seulement un éventuel brouillon en anglais."""
    if _REASON_START.match(text[:300]):
        return True
    low = text.lower()
    return len(text) > 600 and sum(low.count(k) for k in ("the user", "i need to", "let me check", "wait,",
                                                          "let's see", "the text mentions", "the user says")) >= 4


def _guarded(lines):
    """Lit les lignes envoyées par Llama ; si la connexion a été coupée par « Arrêter », on le dit clairement."""
    try:
        yield from lines
    except Exception:
        _check_cancel()
        raise


def _stream_ollama(url: str, payload: dict, raw: bool):
    """Lit la réponse au fil de l'eau : permet d'arrêter tout de suite si le modèle écrit son brouillon,
    d'afficher l'avancement et de répondre au bouton « Arrêter ». Retourne (ok, texte, brouillon_détecté, erreur)."""
    text, checked, last_log, t0 = "", False, time.time(), time.time()
    with _local_http().post(url, json=payload, stream=True, timeout=(10, 1800)) as r:
        if not r.ok:
            return False, "", False, f"erreur {r.status_code} : {r.text[:200]}"
        CANCEL.track(r)
        try:
            lines = r.iter_lines(chunk_size=64)
            for line in _guarded(lines):
                _check_cancel()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("error"):
                    return False, "", False, str(d["error"])[:200]
                if d.get("done") and d.get("eval_count") and d.get("eval_duration"):
                    PERF["tps"] = round(d["eval_count"] / (d["eval_duration"] / 1e9), 1)  # jetons par seconde
                text += d.get("response", "") if raw else (d.get("message") or {}).get("content", "")
                if not checked and len(text) >= 250:
                    checked = True
                    head = text.lstrip()
                    if looks_like_reasoning(clean_reasoning(text)) or (head.startswith("<think>") and "</think>" not in text and len(text) > 400):
                        return True, text, True, ""  # brouillon : inutile d'attendre la fin
                if time.time() - last_log > 20:
                    last_log = time.time()
                    print(f"  rédaction en cours : {len(text.split())} mots, {time.time() - t0:.0f} s...", file=sys.stderr)
        finally:
            CANCEL.untrack(r)
    return True, text, False, ""


def _detect_card() -> str:
    """Nom et mémoire de la carte graphique NVIDIA, si elle existe (« » sinon)."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=8,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.strip().splitlines()[0].strip() if r.returncode == 0 and r.stdout.strip() else ""
    except Exception:
        return ""


def _measure_gpu():
    """Regarde si Ollama a mis le modèle sur la carte graphique (rapide) ou sur le processeur (lent)."""
    if not PERF["card"]:
        PERF["card"] = _detect_card() or "aucune"
    try:
        r = _local_http().get(OLLAMA_URL + "/api/ps", timeout=3)
        for m in (r.json().get("models", []) if r.ok else []):
            if m.get("size"):
                PERF["gpu"] = int(100 * (m.get("size_vram") or 0) / m["size"])
                return
    except Exception:
        pass


def _call_ollama(user_prompt: str, messages: list | None, system: str | None, retries: int = 4,
                 max_tokens: int | None = None) -> str:
    ensure_local_model()
    sys_text = system or SYSTEM_PROMPT
    msgs = [dict(m) for m in (messages or [{"role": "user", "content": user_prompt}])]
    opts = {"num_ctx": 8192, "temperature": 0.2, "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.05, "num_predict": max_tokens or 1400}
    last = None
    for attempt in range(1, retries + 1):
        _check_cancel()
        try:
            t0 = time.time()
            ok, text, draft, err = _stream_ollama(OLLAMA_URL + "/api/chat", {
                "model": local_model(), "keep_alive": "30m",  # le modèle reste chargé en mémoire entre deux demandes
                "messages": [{"role": "system", "content": sys_text}] + msgs, "stream": True,
                "options": opts}, False)
            if not ok:
                last = err
            else:
                text = clean_reasoning(text)
                if draft or (text and looks_like_reasoning(text)):
                    last = "le modèle a répondu par son raisonnement interne au lieu du résultat"
                    continue
                if text:
                    _measure_gpu()
                    print(f"  réponse de {local_label()} : {len(text.split())} mots en {time.time() - t0:.0f} s", file=sys.stderr)
                    return text
                last = "réponse vide"
        except requests.RequestException as e:
            _check_cancel()  # connexion coupée par « Arrêter » : on s'arrête, sans réessayer
            last = str(e)
            ensure_local_model()  # Ollama s'est peut-être arrêté : on le relance
        _check_cancel()
        time.sleep(2)
    raise RuntimeError(local_label() + " local n'a pas donné de réponse exploitable (" + str(last) + "). Essayez de "
                       "fermer les programmes lourds (navigateur, etc.), puis réessayez.")


def call_qwen(user_prompt: str = "", retries: int = 8, messages: list | None = None,
              system: str | None = None, max_tokens: int | None = None) -> str:
    api_key = get_api_key()
    if not messages:
        user_prompt = user_prompt + FR_REMINDER
    return _call_ollama(user_prompt, messages, system, max_tokens=max_tokens)


def _server_message(resp) -> str:
    """Extrait le message d'erreur renvoyé par le serveur (pour comprendre le problème)."""
    try:
        err = resp.json().get("error", {})
        return str(err.get("message") or err)[:300]
    except Exception:
        return resp.text[:300]
