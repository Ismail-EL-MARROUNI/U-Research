"""Thèses EMINES : index des thèses déposées (recherche BM25) et vérification « cette piste existe-t-elle déjà ? »."""

import json
import math
import os
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from parametres import DATA_DIR
from moteur_ia import call_qwen, get_engine
from lecture_pdf import extract_text_from_pdf
from analyse_theses import split_text
from comptes_historique import UPLOADS
from outils_recherche import EMINES_NAME, SOURCE_NAMES, _src_key
from recherche_articles import _paper_key, search_papers
from chat_ia import CHAT_CHUNKS, _words


# ==========================================================================
# INDEX DES THÈSES EMINES : « une piste comme celle-ci existe-t-elle déjà ? »
# ==========================================================================

THESES_DIR = os.path.join(DATA_DIR, "Theses_EMINES")
THESES_INDEX = os.path.join(THESES_DIR, "index.json")
THESES_KINDS = os.path.join(THESES_DIR, "types.json")  # ancien format (version W) : nature de chaque PDF
ARTICLES_SUB = "Articles"                               # les ARTICLES EMINES ont leur propre dossier
ARTICLES_DIR = os.path.join(THESES_DIR, ARTICLES_SUB)   # les THÈSES restent dans Theses_EMINES


def doc_kind(key: str) -> str:
    """« article » pour un document du dossier Articles, « these » sinon."""
    return "article" if str(key).startswith(ARTICLES_SUB + "/") else "these"


def _doc_path(key: str) -> str:
    """Chemin d'un document à partir de sa clé (« nom.pdf » ou « Articles/nom.pdf ») ; refuse tout autre chemin."""
    key = str(key).replace("\\", "/")
    if key.startswith(ARTICLES_SUB + "/"):
        folder, name = ARTICLES_DIR, key[len(ARTICLES_SUB) + 1:]
    else:
        folder, name = THESES_DIR, key
    if not name or name != os.path.basename(name) or name in (".", "..") or not name.lower().endswith(".pdf"):
        raise ValueError("Document inconnu.")
    return os.path.join(folder, name)


def _migrate_kinds():
    """Version W : les articles étaient mélangés aux thèses (types.json). On les range dans leur propre dossier."""
    try:
        with open(THESES_KINDS, encoding="utf-8") as f:
            kinds = json.load(f)
    except (OSError, ValueError):
        return
    moved = {}
    if isinstance(kinds, dict):
        for name, kind in kinds.items():
            src = os.path.join(THESES_DIR, os.path.basename(name))
            if kind == "article" and os.path.isfile(src):
                os.makedirs(ARTICLES_DIR, exist_ok=True)
                dst = os.path.join(ARTICLES_DIR, os.path.basename(name))
                if not os.path.exists(dst):
                    os.replace(src, dst)
                    moved[os.path.basename(name)] = ARTICLES_SUB + "/" + os.path.basename(name)
    with THESIS_LOCK:
        for old, new in moved.items():
            if old in _TINDEX:
                _TINDEX[new] = _TINDEX.pop(old)
        if moved:
            _thesis_save()
            _bm25_build()
    try:
        os.remove(THESES_KINDS)
    except OSError:
        pass


THESIS_LOCK = threading.RLock()
THESIS_STATE = {"running": False, "done": 0, "total": 0, "current": "", "errors": {}}
_TINDEX: dict = {}  # nom de fichier -> {"size","mtime","title","chunks":[...]}
_TBM25: dict = {}   # structure de recherche (reconstruite à chaque modification)
_FR_EN = {  # petit pont français <-> anglais pour retrouver des thèses rédigées dans l'autre langue
    "gisement": "deposit", "gisements": "deposits", "minerai": "ore", "mine": "mining", "minier": "mining", "flottation": "flotation",
    "broyage": "grinding", "lixiviation": "leaching", "eau": "water", "energie": "energy", "optimisation": "optimization",
    "modelisation": "modeling", "simulation": "simulation", "apprentissage": "learning", "reseau": "network", "reseaux": "networks",
    "chaine": "chain", "logistique": "logistics", "approvisionnement": "supply", "sol": "soil", "roche": "rock", "stabilite": "stability",
    "pente": "slope", "talus": "slope", "forage": "drilling", "explosif": "blasting", "dechets": "waste", "recyclage": "recycling",
    "solaire": "solar", "hydrogene": "hydrogen", "batterie": "battery", "phosphate": "phosphate", "carbone": "carbon",
}
_EN_FR = {v: k for k, v in _FR_EN.items()}


def _thesis_terms(text: str) -> list[str]:
    ws = _words(text)
    extra = []
    for w in ws:
        if w in _FR_EN:
            extra.append(_FR_EN[w])
        elif w in _EN_FR:
            extra.append(_EN_FR[w])
    return ws + extra


def _guess_title(text: str, fallback: str) -> str:
    for line in text.split("\n")[:40]:
        line = line.strip()
        if 25 <= len(line) <= 200 and not re.search(r"(universit|royaume|ecole|école|mines|thèse de|these de|mémoire|memoire)", line.lower()[:30]):
            return line
    return fallback


def _bm25_build():
    docs, df, names = [], Counter(), []
    for name, t in _TINDEX.items():
        for i, c in enumerate(t["chunks"]):
            toks = _thesis_terms(c)
            tf = Counter(toks)
            docs.append((name, i, tf, len(toks) or 1))
            df.update(tf.keys())
    n = len(docs)
    _TBM25.clear()
    _TBM25.update({"docs": docs, "df": df, "n": n, "avg": (sum(d[3] for d in docs) / n) if n else 1})


def _thesis_load():
    with THESIS_LOCK:
        try:
            with open(THESES_INDEX, encoding="utf-8") as f:
                data = json.load(f)
            _TINDEX.clear()
            _TINDEX.update({k: v for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("chunks"), list)})
        except (OSError, ValueError):
            _TINDEX.clear()
        _bm25_build()


def _thesis_save():
    os.makedirs(THESES_DIR, exist_ok=True)
    tmp = THESES_INDEX + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_TINDEX, f, ensure_ascii=False)
    os.replace(tmp, THESES_INDEX)


def thesis_files() -> list[str]:
    """Clés des documents : « nom.pdf » (thèses) puis « Articles/nom.pdf » (articles)."""
    out = []
    for folder, prefix in ((THESES_DIR, ""), (ARTICLES_DIR, ARTICLES_SUB + "/")):
        try:
            out += sorted(prefix + f for f in os.listdir(folder) if f.lower().endswith(".pdf") and os.path.isfile(os.path.join(folder, f)))
        except OSError:
            pass
    return out


def _thesis_worker():
    try:
        tried: set = set()
        with THESIS_LOCK:
            THESIS_STATE.update(total=0, done=0, errors={})
        while True:  # reprend la liste tant que de nouvelles thèses arrivent pendant la lecture
            files = thesis_files()
            with THESIS_LOCK:
                for gone in [k for k in _TINDEX if k not in files]:
                    _TINDEX.pop(gone)
                todo = []
                for f in files:
                    if f in tried:
                        continue
                    st = os.stat(_doc_path(f))
                    old = _TINDEX.get(f)
                    if not old or old.get("size") != st.st_size or old.get("mtime") != int(st.st_mtime):
                        todo.append(f)
                THESIS_STATE["total"] += len(todo)
            if not todo:
                break
            for f in todo:
                tried.add(f)
                with THESIS_LOCK:
                    THESIS_STATE["current"] = f
                p = _doc_path(f)
                try:
                    text = extract_text_from_pdf(p)
                    chunks = split_text(text, 1200)
                    st = os.stat(p)
                    with THESIS_LOCK:
                        _TINDEX[f] = {"size": st.st_size, "mtime": int(st.st_mtime), "title": _guess_title(text, os.path.splitext(os.path.basename(f))[0]), "chunks": chunks}
                        _thesis_save()
                        _bm25_build()
                except (Exception, SystemExit) as e:
                    with THESIS_LOCK:
                        THESIS_STATE["errors"][f] = (str(e) or "lecture impossible")[:300]
                with THESIS_LOCK:
                    THESIS_STATE["done"] += 1
        with THESIS_LOCK:
            _thesis_save()
            _bm25_build()
    finally:
        with THESIS_LOCK:
            THESIS_STATE.update(running=False, current="")


def thesis_reindex():
    with THESIS_LOCK:
        if THESIS_STATE["running"]:
            return
        THESIS_STATE["running"] = True
    threading.Thread(target=_thesis_worker, daemon=True).start()


def thesis_status() -> dict:
    with THESIS_LOCK:
        files = [{"name": f, "file": os.path.basename(f), "title": (_TINDEX.get(f) or {}).get("title", ""),
                  "chunks": len((_TINDEX.get(f) or {}).get("chunks", [])), "indexed": f in _TINDEX,
                  "error": THESIS_STATE["errors"].get(f, ""), "kind": doc_kind(f)} for f in thesis_files()]
        return {"files": files, "count": sum(1 for f in files if f["indexed"]), "chunks": _TBM25.get("n", 0),
                "theses": sum(1 for f in files if f["indexed"] and f["kind"] == "these"),
                "articles": sum(1 for f in files if f["indexed"] and f["kind"] == "article"),
                "n_theses": sum(1 for f in files if f["kind"] == "these"), "n_articles": sum(1 for f in files if f["kind"] == "article"),
                "running": THESIS_STATE["running"], "done": THESIS_STATE["done"], "total": THESIS_STATE["total"],
                "current": os.path.basename(THESIS_STATE["current"]), "dir": THESES_DIR}


def thesis_save_pdf(name: str, raw: bytes, kind: str = "these") -> str:
    """Range le PDF dans le dossier des thèses OU dans celui des articles ; renvoie sa clé."""
    folder = ARTICLES_DIR if kind == "article" else THESES_DIR
    prefix = ARTICLES_SUB + "/" if kind == "article" else ""
    os.makedirs(folder, exist_ok=True)
    base = os.path.basename(str(name).replace("\\", "/"))
    if not base.lower().endswith(".pdf"):
        base += ".pdf"
    path = os.path.join(folder, base)
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{os.path.splitext(base)[0]} ({n}).pdf")
    with open(path, "wb") as f:
        f.write(raw)
    return prefix + os.path.basename(path)


def thesis_delete(key: str):
    path = _doc_path(key)
    if os.path.isfile(path):
        os.remove(path)
    with THESIS_LOCK:
        _TINDEX.pop(key, None)
        THESIS_STATE["errors"].pop(key, None)
        _thesis_save()
        _bm25_build()


def thesis_file_path(key: str) -> str:
    """Pour « Voir » : chemin du PDF (thèse ou article) s'il existe."""
    p = _doc_path(key)
    if not os.path.isfile(p):
        raise ValueError("Document introuvable : il a peut-être été retiré.")
    return p


def thesis_search(query: str, per_thesis: int = 3, top: int = 5) -> list[dict]:
    """Classe les thèses par proximité avec la requête (BM25 sur les passages)."""
    with THESIS_LOCK:
        if not _TBM25.get("n"):
            return []
        q = list(dict.fromkeys(_thesis_terms(query)))[:40]
        if not q:
            return []
        n, avg, df, docs = _TBM25["n"], _TBM25["avg"], _TBM25["df"], _TBM25["docs"]
        scored = []
        need = 1 if len(q) <= 2 else 2
        for name, i, tf, ln in docs:
            hit = [w for w in q if w in tf]
            if len(hit) < need:
                continue
            s = 0.0
            for w in hit:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * (tf[w] * 2.2) / (tf[w] + 1.2 * (0.25 + 0.75 * ln / avg))
            scored.append((s, name, i, len(hit)))
        scored.sort(reverse=True)
        by: dict[str, dict] = {}
        for s, name, i, nh in scored:
            t = by.setdefault(name, {"name": name, "file": os.path.basename(name), "title": _TINDEX[name]["title"], "score": 0.0, "passages": [], "terms": 0, "kind": doc_kind(name)})
            if len(t["passages"]) < per_thesis:
                t["passages"].append({"text": _TINDEX[name]["chunks"][i], "score": round(s, 2)})
                t["score"] += s
                t["terms"] = max(t["terms"], nh)
        res = sorted(by.values(), key=lambda t: -t["score"])[:top]
        for t in res:
            t["score"] = round(t["score"], 2)
        return res


LEAD_PROMPT = """Un chercheur propose cette piste / ce sujet de recherche :
« {query} »

Voici des travaux de chercheurs EMINES / UM6P (thèses et articles) trouvés automatiquement dans des bases scientifiques, ainsi que d'éventuels extraits de thèses EMINES locales. Seuls le titre, le résumé ou l'extrait sont connus. Réponds en français, en 200 mots maximum, avec exactement ces trois titres :
**Verdict** : une seule de ces trois réponses — « Piste déjà traitée », « Piste partiellement traitée » ou « Piste non trouvée dans les travaux EMINES consultés ».
**Ce qui existe** : pour chaque travail réellement pertinent, son numéro entre crochets (ex. [2]), son titre, son année et en une phrase ce qu'il couvre de cette piste. Chaque information doit être suivie du numéro [n] de son travail ; le site d'origine sera ajouté automatiquement.
**Ce qui reste ouvert** : ce que la piste propose et que ces travaux ne couvrent pas (à vérifier en lisant les textes complets).
Règles strictes : n'utilise QUE les éléments ci-dessous ; ignore ceux qui ne traitent pas vraiment le sujet ; n'invente aucun travail, auteur ni résultat ; ne dis « déjà traitée » que si le titre ou le résumé le montre clairement.

TRAVAUX TROUVÉS :
{text}"""

_GENERIC = {"etude", "analyse", "approche", "methode", "modele", "systeme", "application", "cette", "piste", "theses", "these", "emines",
            "existe", "deja", "dans", "travail", "travaux", "recherche", "sujet", "utilisation", "using", "based", "study", "analysis",
            "approach", "method", "model", "system", "avec", "pour", "comme", "entre", "projet", "propose", "proposer", "idee"}


def _lead_keywords(text: str, n: int = 7) -> list[str]:
    cnt = Counter(w for w in _words(text) if w not in _GENERIC)
    first = {}
    for pos, w in enumerate(_words(text)):
        first.setdefault(w, pos)
    return [w for w, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], -len(kv[0]), first[kv[0]]))[:n]]


def emines_search(text: str) -> dict:
    """Cherche automatiquement les thèses / travaux EMINES-UM6P dans les bases scientifiques."""
    kws = _lead_keywords(text, 7)
    if not kws:
        return {"docs": [], "errors": {}, "sources": [], "keywords": []}
    bridged = [(_FR_EN.get(w) or _EN_FR.get(w) or w) for w in kws]
    base = {"institution": EMINES_NAME, "limit": 10, "strict": False}  # mots-clés extraits automatiquement : filtre souple
    srcs = ["openalex", "hal"] + [n for n in ("wos", "ebsco", "scopus", "springer") if _src_key(n)]
    jobs = [dict(base, query=" ".join(kws), sources=srcs), dict(base, query=" ".join(kws[:5]), sources=["openalex", "hal"], doc_type="these")]
    if bridged != kws:
        jobs.append(dict(base, query=" ".join(bridged), sources=["openalex"]))
    errors, merged = {}, {}
    with ThreadPoolExecutor(len(jobs)) as ex:
        for res in ex.map(search_papers, jobs):
            errors.update(res.get("errors", {}))
            for pp in res.get("papers", []):
                key = _paper_key(pp)
                if key in merged:
                    m = merged[key]
                    for f in ("abstract", "url", "oa_url", "kind", "affil", "wos_url", "wos_uid"):
                        if not m[f] and pp[f]:
                            m[f] = pp[f]
                    if pp["source"] not in m["source"]:
                        m["source"] += ", " + pp["source"]
                else:
                    merged[key] = pp
    terms = set(kws) | set(bridged)
    need = 1 if len(kws) <= 2 else 2
    scored = []
    for pp in merged.values():
        hit = terms & set(_thesis_terms(pp["title"] + " " + pp["abstract"]))
        if len(hit) < need:
            continue
        scored.append((len(hit) + (0.6 if pp["kind"] == "Thèse" else 0) + (0.4 if pp["affil"] == "EMINES" else 0.2 if pp["affil"] else 0), pp))
    scored.sort(key=lambda t: -t[0])
    docs = [pp for _, pp in scored[:8]]
    used = [SOURCE_NAMES[x] for x in srcs]
    return {"docs": docs, "errors": errors, "sources": used, "keywords": kws}


def thesis_check(query: str, extra: str = "") -> dict:
    query = str(query or "").strip()[:1500]
    if not query and not extra:
        raise ValueError("Décrivez la piste ou le sujet à vérifier.")
    on = emines_search(query + "\n" + extra[:1800])
    docs, errors = on["docs"], on["errors"]
    st = thesis_status()
    hits = thesis_search(query + " " + extra[:600]) if st["count"] else []
    where = ", ".join(on["sources"]) + (f" et {st['count']} thèse(s) locale(s)" if st["count"] else "")
    if not docs and not hits:
        if len(errors) >= len(on["sources"]) and on["sources"]:
            msg = "Je n'ai pas pu joindre les sites de recherche (" + "; ".join(f"{k} : {v}" for k, v in list(errors.items())[:3]) + "). Vérifiez la connexion internet puis réessayez."
        else:
            msg = (f"**Verdict** : Piste non trouvée dans les travaux EMINES consultés ({where}).\n\nAucun titre ni résumé de chercheur EMINES / UM6P ne correspond aux termes de cette piste. "
                   "Cela ne prouve pas qu'elle est nouvelle : les textes complets et les thèses non publiées en ligne ne sont pas consultés.")
        return {"verdict": msg, "hits": [], "docs": [], "errors": errors, "sources": on["sources"], "indexed": st["count"]}
    blocks, used, n, refs = [], 0, 0, []
    cap = 3200 if get_engine() == "local" else 6000
    for d in docs[:7]:
        if used > cap:
            break
        n += 1
        refs.append(f"[{n}] {d['title'][:120]} ({d['year'] or 's.d.'}) — site : {d['source']}" + (f" — {d['url']}" if d.get("url") else (f" — https://doi.org/{d['doi']}" if d.get("doi") else "")))
        blocks.append(f"[{n}] ({d['kind'] or 'Article'} · {d['source']} · {d['year'] or 's.d.'} · {d['affil'] or 'affiliation non précisée'}) {d['title'][:180]}\n    Auteurs : {', '.join(d['authors'][:3])}\n    Résumé : {(d['abstract'] or 'non disponible')[:480]}")
        used += min(len(d["abstract"]), 480) + 200
    for h in hits[:2]:
        if used > cap:
            break
        n += 1
        what = "article EMINES" if h.get("kind") == "article" else "thèse EMINES"
        refs.append(f"[{n}] {h['title'][:120]} — {what} ajouté(e) sur cet ordinateur (fichier : {h.get('file', h['name'])})")
        blocks.append(f"[{n}] ({what.capitalize()} locale · {h.get('file', h['name'])}) {h['passages'][0]['text'][:700]}")
        used += 700
    try:
        verdict = call_qwen(LEAD_PROMPT.format(query=(query or extra)[:600], text="\n".join(blocks)), max_tokens=560)
    except (Exception, SystemExit) as e:
        verdict = "Le moteur d'IA n'a pas pu rédiger le verdict (" + (str(e) or "erreur")[:90] + "). Voici néanmoins les travaux les plus proches."
    verdict = verdict.strip() + "\n\n**Sources (où chaque information a été trouvée) :**\n" + "\n".join(refs) + "\nSeuls les titres et résumés ont été lus : ouvrez le lien pour lire le travail complet."
    return {"verdict": verdict, "hits": hits, "docs": docs, "errors": errors, "sources": on["sources"], "indexed": st["count"]}


def _lead_text_from_files(ids: list) -> str:
    for fid in ids:
        if fid in UPLOADS and os.path.isfile(UPLOADS[fid]) and UPLOADS[fid].lower().endswith(".pdf"):
            try:
                if fid not in CHAT_CHUNKS:
                    CHAT_CHUNKS[fid] = split_text(extract_text_from_pdf(UPLOADS[fid]), 1500)
                return "".join(CHAT_CHUNKS[fid][:2])[:2500]
            except (Exception, SystemExit) as e:
                raise ValueError("Lecture du PDF impossible : " + (str(e) or "erreur"))
    return ""
