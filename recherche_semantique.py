"""Recherche par le sens : garde ensemble les mots d'un même sujet (« machine learning ») et reclasse les résultats par leur sens."""

import math
import re
import threading

from moteur_ia import OLLAMA_URL, _local_http, _ollama_models
from outils_recherche import _fold


# ---- 1. Comprendre le sujet : découper la requête en notions (expressions gardées entières) ----
# Mots qui séparent deux notions (« machine learning POUR la flottation »). Les mots qui lient une expression
# (de, du, des, of, à, en, par...) ne coupent pas : « réseaux de neurones », « apprentissage par renforcement ».
_SEPARATEURS = r"[,;+/]|\b(?:et|and|ou|or|pour|for|dans|in|avec|with|sur|on|using|via|vs|versus)\b"
_MOTS_VIDES = {"le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "the", "a", "an", "of", "to", "au", "aux", "en"}


def concepts(text: str, maxi: int = 4) -> list[str]:
    """« machine learning for phosphate flotation » -> ["machine learning", "phosphate flotation"]."""
    text = str(text or "")
    found = [p.strip() for p in re.findall(r'"([^"]+)"', text) if p.strip()]  # expressions entre guillemets : gardées telles quelles
    text = re.sub(r'"[^"]*"', " , ", text)
    for part in re.split(_SEPARATEURS, text, flags=re.I):
        words = re.findall(r"[\w'’-]+", part)
        while words and _fold(words[0]) in _MOTS_VIDES:
            words.pop(0)
        while words and _fold(words[-1]) in _MOTS_VIDES:
            words.pop()
        content = [w for w in words if _fold(w) not in _MOTS_VIDES]
        if not content:
            continue
        if len(content) <= 3:
            found.append(" ".join(words))           # une expression courte = une seule notion
        else:                                        # suite de mots trop longue : groupes de 2 ou 3 mots qui se suivent
            sizes = {4: [2, 2], 5: [3, 2], 6: [3, 3], 7: [3, 2, 2]}.get(len(content), [3, 3, 2])
            i = 0
            for n in sizes:
                if i < len(content):
                    found.append(" ".join(content[i:i + n]))
                    i += n
    out = []
    for c in found:
        if _fold(c) not in {_fold(x) for x in out}:
            out.append(c)
    return out[:maxi]


def boolean_query(parts: list[str], joiner: str = " AND ", quote: str = '"') -> str:
    """["machine learning", "phosphate"] -> '"machine learning" AND phosphate' (syntaxe comprise par presque toutes les bases)."""
    clean = [re.sub(r'["()\[\]{}=:]', " ", p).strip() for p in parts]
    return joiner.join(f"{quote}{p}{quote}" if " " in p else p for p in clean if p)


# ---- 2. Le sens : vecteurs (embeddings) calculés sur l'ordinateur par Ollama ----
EMBED_MODELS = ["granite-embedding:278m", "nomic-embed-text"]  # 1er choix : multilingue (français + anglais), environ 560 Mo
_EMB = {"model": "", "state": "idle"}  # idle -> telechargement -> pret (ou indisponible)
_EMB_LOCK = threading.Lock()


def _pull_embed_model():
    for m in EMBED_MODELS:
        try:
            r = _local_http().post(OLLAMA_URL + "/api/pull", json={"model": m, "name": m, "stream": False}, timeout=(10, 3600))
            if r.ok and "error" not in r.text[:200]:
                _EMB.update(model=m, state="pret")
                return
        except Exception:
            pass
    _EMB["state"] = "indisponible"


def embed_model() -> str:
    """Nom du modèle de sens s'il est prêt ; sinon lance son téléchargement (une seule fois, en arrière-plan) et renvoie ""."""
    if _EMB["state"] == "pret":
        return _EMB["model"]
    models = _ollama_models()
    if models is None:  # Ollama n'est pas lancé : on se contente du classement par expressions
        return ""
    have = set(models) | {m.split(":latest")[0] for m in models}
    for m in EMBED_MODELS:
        if m in have:
            _EMB.update(model=m, state="pret")
            return m
    with _EMB_LOCK:
        if _EMB["state"] == "idle":
            _EMB["state"] = "telechargement"
            threading.Thread(target=_pull_embed_model, daemon=True).start()
    return ""


def embed(texts: list[str]) -> list[list[float]] | None:
    model = embed_model()
    if not model:
        return None
    try:
        r = _local_http().post(OLLAMA_URL + "/api/embed", json={"model": model, "input": texts, "keep_alive": "30m"}, timeout=60)
        vecs = r.json().get("embeddings") if r.ok else None
        return vecs if vecs and len(vecs) == len(texts) else None
    except Exception:
        return None


def _cosine(a: list[float], b: list[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    den = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return num / den if den else 0.0


# ---- 3. Classer les résultats : sens général + présence des expressions ----
def _has_phrase(text: str, phrase: str) -> bool:
    """L'expression est-elle présente, mots dans l'ordre et côte à côte (pluriel accepté) ?"""
    words = re.findall(r"\w+", _fold(phrase))
    if not words:
        return False
    def forms(w):
        f = {w, w + "s", w + "es"} | ({w[:-1]} if w.endswith("s") and len(w) > 3 else set())
        return "(?:" + "|".join(re.escape(x) for x in sorted(f, key=len, reverse=True)) + ")"
    pattern = r"\b" + r"\W+".join(forms(w) for w in words) + r"\b"
    return re.search(pattern, text) is not None


def rank_by_meaning(query: str, papers: list[dict], strict: bool = True) -> tuple[list[dict], str]:
    """Range les articles du plus proche au plus éloigné du sujet et écarte ceux qui ne traitent pas TOUT le sujet.

    Un article est gardé s'il traite tout le sujet : toutes les notions sont dans son titre ou son résumé, ou la base
    l'a trouvé en cherchant toutes les notions dans le titre, le résumé et les mots-clés (« par_champs »), ou bien
    son sens est très proche du sujet (vecteurs calculés par Ollama). Un article qui ne parle que d'une des notions
    (« machine » ou « learning », « machine learning » sans « supply chain ») est écarté s'il n'est pas proche par le sens.
    """
    parts = concepts(query)
    if not parts or not papers:
        return papers, ""
    texts = [_fold(p["title"] + " " + p["abstract"]) for p in papers]
    cover = [sum(_has_phrase(t, c) for c in parts) / len(parts) for t in texts]
    in_title = [sum(_has_phrase(_fold(p["title"]), c) for c in parts) / len(parts) for p in papers]
    vecs = embed([query] + [(p["title"] + ". " + p["abstract"])[:900] for p in papers])
    sims = [_cosine(vecs[0], v) for v in vecs[1:]] if vecs else [None] * len(papers)
    best = max((s for s in sims if s is not None), default=None)
    keep = []
    for p, cv, ti, s in zip(papers, cover, in_title, sims):
        p["score_sens"] = round(s, 3) if s is not None else None
        full = cv >= 1 or bool(p.get("par_champs"))  # tout le sujet est traité
        p["_score"] = (s if s is not None else 0) + 0.25 * (1 if full else cv) + 0.1 * ti - 0.001 * p["rank"]
        if not strict:      # recherche interne par mots-clés (pistes EMINES, articles cités dans le chat) : filtre souple
            multi = any(" " in c for c in parts)
            on_topic = not (multi and cv == 0 and (s < best - 0.10 if s is not None else not p.get("par_sens")))
        elif s is not None:  # sens connu : tout le sujet et pas trop loin, ou très proche par le sens
            on_topic = (full and s >= best - 0.20) or s >= best - 0.06 or (cv > 0 and s >= best - 0.10)
        else:               # sens inconnu (modèle de sens pas encore prêt) : il faut tout le sujet, ou un résultat de la recherche par le sens d'OpenAlex
            on_topic = full or bool(p.get("par_sens"))
        if on_topic:
            keep.append(p)
    if not strict and len(keep) < min(3, len(papers)):  # filtre souple trop sévère : on garde tout, simplement mieux classé
        keep = list(papers)
    keep.sort(key=lambda p: -p["_score"])
    for p in papers:
        p.pop("_score", None)
    if vecs:
        note = "Recherche par le sens : résultats classés selon le sens du sujet (" + " + ".join(f"« {c} »" for c in parts) + ")."
    elif _EMB["state"] == "telechargement":
        note = ("Recherche par le sens en préparation : le modèle de sens se télécharge une seule fois (environ 560 Mo). "
                "En attendant, les expressions (" + " + ".join(f"« {c} »" for c in parts) + ") sont gardées entières.")
    else:
        note = "Expressions gardées entières : " + " + ".join(f"« {c} »" for c in parts) + "."
    removed = len(papers) - len(keep)
    if removed:
        note += f" {removed} résultat(s) hors sujet écarté(s)."
    return keep, note
