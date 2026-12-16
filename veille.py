"""Veille scientifique : synthèse d'une liste d'articles par l'IA et suivi de sujets (nouveaux articles depuis la dernière visite)."""

import json
import re
import os
import secrets
import time

from moteur_ia import call_qwen
from outils_recherche import VEILLE_FILE, VEILLE_LOCK
from universites import resolve_institution
from recherche_articles import _clean_query, _paper_key, search_papers


SYNTH_PROMPT = """Voici une liste d'articles scientifiques trouvés pour le sujet « {topic} » (titre, année, citations, résumé).
Rédige en français une SYNTHÈSE structurée de 250 mots maximum avec exactement ces titres :
1. Tendances principales
2. Méthodes et données les plus fréquentes
3. Lacunes ou désaccords visibles
4. Articles à lire en priorité (2 à 3, avec titre et année)
Règles : n'utilise QUE les articles numérotés ci-dessous (ce sont exactement ceux affichés à l'écran, dans l'ordre choisi par
l'utilisateur) ; cite-les par leur numéro [n] ; n'ajoute AUCUN autre article ; si un résumé manque, ne devine pas son contenu ;
n'invente aucun chiffre ni aucune référence ; ne donne aucune formule mathématique.

ARTICLES :
{text}"""


def papers_synthesis(topic: str, papers: list) -> str:
    rows = []
    for i, p in enumerate(papers[:8], 1):
        rows.append(f"{i}. {str(p.get('title', ''))[:200]} ({p.get('year') or 's.d.'}, {p.get('citations') if p.get('citations') is not None else '?'} citations)\n"
                    f"   Résumé : {str(p.get('abstract') or 'non disponible')[:550]}")
    if not rows:
        raise ValueError("Aucun article à synthétiser.")
    text = call_qwen(SYNTH_PROMPT.format(topic=str(topic)[:150] or "recherche", text="\n".join(rows)), max_tokens=650)
    n = len(rows)  # sécurité : un numéro [k] qui ne correspond à aucun article affiché est retiré
    return re.sub(r"\[(\d+)\]", lambda m: m.group(0) if 1 <= int(m.group(1)) <= n else "", text)


# ---- veille : sujets suivis ----
def _veille_load() -> dict:
    try:
        with open(VEILLE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _veille_save(data: dict):
    os.makedirs(os.path.dirname(VEILLE_FILE), exist_ok=True)
    tmp = VEILLE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, VEILLE_FILE)


def veille_list(email: str) -> list:
    with VEILLE_LOCK:
        return [{k: v for k, v in t.items() if k != "seen"} | {"n_seen": len(t.get("seen", []))} for t in _veille_load().get(email, [])]


def veille_add(email: str, raw: dict) -> dict:
    q = _clean_query(raw)
    if not q["query"]:
        raise ValueError("Saisissez d'abord le sujet à suivre (champ « Sujet »).")
    if not q["sources"]:
        raise ValueError("Cochez au moins une source à surveiller.")
    if q["institution"]:   # nom d'université faux : on refuse de suivre le sujet (sinon : articles d'autres établissements)
        res = resolve_institution(q["institution"])
        if res.get("ok") is False:
            raise ValueError(res["message"])
    topic = {"id": secrets.token_hex(6), "name": str(raw.get("name") or q["query"])[:80], "params": {k: q[k] for k in ("query", "author", "institution", "year_from", "year_to", "min_citations", "sources", "doc_type")},
             "created": time.time(), "last_check": 0, "seen": []}
    with VEILLE_LOCK:
        data = _veille_load()
        topics = data.setdefault(email, [])
        if len(topics) >= 12:
            raise ValueError("12 sujets suivis au maximum : supprimez-en un.")
        topics.append(topic)
        _veille_save(data)
    return {k: v for k, v in topic.items() if k != "seen"}


def veille_delete(email: str, tid: str):
    with VEILLE_LOCK:
        data = _veille_load()
        data[email] = [t for t in data.get(email, []) if t["id"] != tid]
        _veille_save(data)


def veille_check(email: str, tid: str, again: bool = False) -> dict:
    """Nouveaux articles depuis la dernière visite ; again=True (« Revoir à nouveau ») : les articles récents, même déjà vus."""
    with VEILLE_LOCK:
        topic = next((t for t in _veille_load().get(email, []) if t["id"] == tid), None)
    if not topic:
        raise ValueError("Sujet introuvable.")
    this_year = time.localtime().tm_year
    params = dict(topic["params"], sort="recent", limit=15, year_from=max(topic["params"].get("year_from") or 0, this_year - 1))
    res = search_papers(params)
    seen, first = set(topic.get("seen", [])), not topic.get("seen")
    new = [p for p in res["papers"] if _paper_key(p) not in seen]
    if first:
        new = new[:8]
    if again:
        new = res["papers"][:15]
    with VEILLE_LOCK:
        data = _veille_load()
        for t in data.get(email, []):
            if t["id"] == tid:
                t["seen"] = (t.get("seen", []) + [_paper_key(p) for p in res["papers"]])[-600:]
                t["last_check"] = time.time()
        _veille_save(data)
    return {"papers": new, "errors": res["errors"], "notes": res["notes"], "first": first and not again, "again": again,
            "total_checked": len(res["papers"])}
