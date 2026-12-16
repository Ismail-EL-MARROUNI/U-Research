"""Recherche d'articles : interroge seulement les sources cochées, fusionne les doublons, filtre et trie ; articles similaires."""

import difflib
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from parametres import requests
from outils_recherche import (
    OPENALEX_URL, SOURCE_NAMES, _clean_doi, _default_sources, _fold, _http_json, _paper, author_match,
)
from universites import inst_evidence, inst_member, resolve_institution
from recherche_semantique import rank_by_meaning
from sources_articles import (
    OA_SELECT, _oa_authorships, _oa_work, _search_arxiv, _search_hal, _search_openalex, _search_scopus,
    _search_springer, _search_wos, _search_ebsco,
)


# ---- orchestration ----
def _paper_key(p: dict) -> str:
    return p["doi"] or re.sub(r"\W+", "", _fold(p["title"]))[:80]


def _clean_query(raw: dict) -> dict:
    def s(k, n=200):
        return str(raw.get(k) or "").strip()[:n]

    def i(k, lo, hi):
        try:
            v = int(raw.get(k) or 0)
        except (TypeError, ValueError):
            return 0
        return v if lo <= v <= hi else 0
    sources = [x for x in raw["sources"] if x in SOURCE_NAMES] if isinstance(raw.get("sources"), list) else _default_sources()
    limit = i("limit", 1, 30) or 12
    return {"query": s("query"), "author": s("author", 100), "institution": s("institution", 120), "doi": _clean_doi(s("doi", 120)),
            "year_from": i("year_from", 1900, 2100), "year_to": i("year_to", 1900, 2100), "min_citations": i("min_citations", 0, 1000000),
            "sort": raw.get("sort") if raw.get("sort") in ("citations", "recent") else "relevance", "sources": sources, "limit": limit,
            "doc_type": "these" if raw.get("doc_type") == "these" else "",
            "strict": raw.get("strict") is not False}  # sujet saisi par l'utilisateur : seuls les articles qui traitent TOUT le sujet


def _oa_apply(p: dict, w: dict):
    """Complète un article avec sa fiche OpenAlex : affiliations de tous les auteurs, noms des auteurs, année."""
    affs, ids = [], list(p.get("_inst_ids") or [])
    for a in w.get("authorships") or []:
        for i in a.get("institutions") or []:
            affs.append(i.get("display_name") or "")
            for u in [i.get("id")] + list(i.get("lineage") or []):   # l'établissement et ses maisons mères
                u = str(u or "").rsplit("/", 1)[-1]
                if u and u not in ids:
                    ids.append(u)
        affs += list(a.get("raw_affiliation_strings") or [])
    segs = [" ".join(_fold(x).split()) for x in affs if x and x.strip()]
    p["_affs"] = list(p.get("_affs") or []) + segs
    p["_aff"] = (p.get("_aff", "") + " " + " ".join(segs)).strip()
    p["_inst_ids"] = ids
    p["_oa_auth"] = list(p.get("_oa_auth") or []) + _oa_authorships(w.get("authorships") or [])
    p["_raw_affs"] = list(p.get("_raw_affs") or []) + [str(r) for a in (w.get("authorships") or []) for r in (a.get("raw_affiliation_strings") or [])]
    p["_oa_authors"] = [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])]
    if not p["year"] and w.get("publication_year"):
        p["year"] = w["publication_year"]
    p["_oa_checked"] = True


def _verify_with_openalex(papers: list[dict]) -> bool:
    """Va chercher la fiche OpenAlex de chaque article (par DOI, sinon par titre identique). Renvoie False si OpenAlex est injoignable."""
    sel = "doi,title,display_name,publication_year,authorships"
    ok = True
    with_doi = [p for p in papers if p.get("doi") and not p.get("_oa_checked")]
    for i in range(0, len(with_doi), 40):
        chunk = with_doi[i:i + 40]
        try:
            r = _http_json(f"{OPENALEX_URL}/works", {"filter": "doi:" + "|".join(p["doi"] for p in chunk), "per-page": 50, "select": sel})
            by = {_clean_doi(w.get("doi")): w for w in r.json().get("results", [])}
            for p in chunk:
                w = by.get(_clean_doi(p["doi"]))
                if w:
                    _oa_apply(p, w)
        except Exception as e:
            ok = False
            print(f"[recherche] vérification OpenAlex par DOI impossible : {e}", file=sys.stderr)

    def by_title(p):
        try:
            r = _http_json(f"{OPENALEX_URL}/works", {"search": p["title"][:250], "per-page": 3, "select": sel})
            for w in r.json().get("results", []):
                t = w.get("title") or w.get("display_name") or ""
                same = difflib.SequenceMatcher(None, _fold(t), _fold(p["title"])).ratio() >= 0.9
                year_ok = not p["year"] or not w.get("publication_year") or abs(int(p["year"]) - int(w["publication_year"])) <= 1
                if same and year_ok:
                    _oa_apply(p, w)
                    return True
            return True
        except Exception:
            return False
    rest = [p for p in papers if not p.get("_oa_checked") and p.get("title")][:40]
    if rest:
        with ThreadPoolExecutor(8) as ex:
            ok = all(list(ex.map(by_title, rest))) and ok
    return ok


# Bases interrogées avec TOUTES les notions dans le titre, le résumé ou les mots-clés :
# Web of Science (TS=), Scopus (TITLE-ABS-KEY), arXiv (all: titre, résumé, auteurs). HAL et EBSCO le marquent eux-mêmes.
FIELD_SOURCES = ("wos", "scopus", "arxiv")
# Bases qui filtrent elles-mêmes par établissement (AFFIL, orgname, OG=, AF) : on leur fait confiance si elles ne renvoient pas l'affiliation
SERVER_INST_SOURCES = ("scopus", "springer", "wos", "ebsco")


def search_papers(raw: dict) -> dict:
    q = _clean_query(raw)
    if not (q["query"] or q["author"] or q["doi"] or q["institution"]):
        return {"papers": [], "errors": {}, "notes": [], "error": "Saisissez au moins un sujet, un auteur, une université ou un DOI."}
    if not q["sources"]:
        return {"papers": [], "errors": {}, "notes": [], "error": "Cochez au moins une source : la recherche se fait seulement dans les sources choisies."}
    shown_sort = q["sort"]
    if shown_sort == "citations":
        q["sort"] = "relevance"  # on cherche les articles les plus PROCHES du sujet, puis on les range du plus cité au moins cité
    errors, notes, jobs = {}, [], {}
    inst_note = ""
    if q["institution"]:   # le nom de l'université est vérifié AVANT toute recherche : un nom faux ne donne aucun résultat
        res = resolve_institution(q["institution"])
        if res.get("ok") is False:
            return {"papers": [], "errors": {}, "notes": [], "error": res["message"], "inst_error": True}
        inst_note = res.get("message", "")
    funcs = {"openalex": _search_openalex, "arxiv": _search_arxiv, "hal": _search_hal,
             "scopus": _search_scopus, "springer": _search_springer, "wos": _search_wos,
             "ebsco": _search_ebsco}
    for src in q["sources"]:
        if src not in funcs:   # ex. Semantic Scholar (retiré) dans un ancien sujet de veille
            continue
        if q["doc_type"] == "these" and src not in ("openalex", "hal"):
            continue
        if src == "arxiv" and (q["min_citations"] or q["institution"] or q["doi"] or not q["query"] and not q["author"]):
            notes.append("arXiv ignoré pour cette recherche (pas de citations, d'université ni de DOI disponibles sur arXiv).")
            continue
        jobs[src] = (src, q)
    if q["author"] and q["doc_type"] != "these":  # les THÈSES de l'auteur sont cherchées en plus (OpenAlex, HAL)
        for src in ("openalex", "hal"):
            if src in jobs:
                jobs["these:" + src] = (src, dict(q, doc_type="these", limit=max(q["limit"], 15)))
    results: dict[str, list] = {}

    def run(key):
        src, qq = jobs[key]
        try:
            items = funcs[src](qq)
            for p in items:
                if src in FIELD_SOURCES and qq["query"]:
                    p["par_champs"] = True   # la base a exigé toutes les notions dans le titre, le résumé ou les mots-clés
                if qq["doc_type"] == "these" and not p["kind"]:
                    p["kind"] = "Thèse"
            return key, items, None
        except requests.ConnectionError:
            return key, [], "pas de connexion à internet"
        except requests.Timeout:
            return key, [], "la source met trop de temps à répondre"
        except Exception as e:  # une source en panne ne bloque pas les autres
            return key, [], str(e)[:140] or e.__class__.__name__
    if jobs:
        with ThreadPoolExecutor(len(jobs)) as ex:
            for key, items, err in ex.map(run, list(jobs)):
                results[key] = items
                if err:
                    errors[SOURCE_NAMES[jobs[key][0]]] = err
    merged: dict[str, dict] = {}
    order = ["these:openalex", "these:hal", "openalex", "hal", "wos", "ebsco", "scopus", "springer", "arxiv", "crossref"]
    for key in order + [k for k in results if k not in order]:
        for p in results.get(key, []):
            k = _paper_key(p)
            if not k:
                continue
            if k in merged:
                m = merged[k]
                for f in ("abstract", "oa_url", "venue", "doi", "url", "date", "kind", "affil", "wos_url", "wos_uid"):
                    if not m[f] and p[f]:
                        m[f] = p[f]
                if m["citations"] is None and p["citations"] is not None:
                    m["citations"] = p["citations"]
                if not m["oa_id"] and p["oa_id"]:
                    m["oa_id"] = p["oa_id"]
                if not m["year"] and p["year"]:
                    m["year"] = p["year"]
                if len(p["authors"]) > len(m["authors"]):
                    m["authors"] = p["authors"]
                m["_aff"] = (m.get("_aff", "") + " " + p.get("_aff", "")).strip()
                m["_affs"] = list(m.get("_affs") or []) + list(p.get("_affs") or [])
                m["_inst_ids"] = list(dict.fromkeys(list(m.get("_inst_ids") or []) + list(p.get("_inst_ids") or [])))
                m["_raw_affs"] = list(m.get("_raw_affs") or []) + list(p.get("_raw_affs") or [])
                m["_oa_auth"] = list(m.get("_oa_auth") or []) + list(p.get("_oa_auth") or [])
                m["_oa_checked"] = m.get("_oa_checked") or p.get("_oa_checked")
                for f in ("par_sens", "par_champs", "_inst_server", "_auth_server"):
                    m[f] = m.get(f) or p.get(f)
                if p["source"] not in m["source"]:
                    m["source"] += ", " + p["source"]
                m["rank"] = min(m["rank"], p["rank"])
            else:
                merged[k] = p
    papers = list(merged.values())
    before = len(papers)
    verif_failed = False
    # 0. Vérification : pour chaque article dont l'affiliation, l'auteur ou l'année n'est pas connu, on va chercher sa fiche
    #    OpenAlex (par DOI, sinon par titre exact). Aucune base n'est crue sur parole.
    def _unknown(p):
        return ((q["institution"] and not inst_member(p, q["institution"]))
                or (q["author"] and not any(author_match(q["author"], a) for a in p["authors"]))
                or ((q["year_from"] or q["year_to"]) and not p["year"]))
    todo = [p for p in papers if _unknown(p)]
    if todo:
        verif_failed = not _verify_with_openalex(todo)
    # 1. Années : seulement les articles publiés dans l'intervalle demandé (année inconnue = non vérifiable = écarté)
    if q["year_from"] or q["year_to"]:
        papers = [p for p in papers if p["year"] and (not q["year_from"] or p["year"] >= q["year_from"]) and (not q["year_to"] or p["year"] <= q["year_to"])]
    # 2. Établissement : l'affiliation de l'article (ou de sa fiche OpenAlex) doit correspondre — sinon il est écarté
    if q["institution"]:
        kept = []
        for p in papers:
            proof = inst_evidence(p, q["institution"])
            if proof:
                p["inst_proof"] = proof[:200]   # affiché sous l'article : la preuve qu'il vient bien de cet établissement
                kept.append(p)
        papers = kept
    # 3. Auteur : un des auteurs de l'article doit être la personne demandée
    if q["author"]:
        papers = [p for p in papers if any(author_match(q["author"], a) for a in p["authors"] + p.get("_oa_authors", []))]
    if len(papers) < before:
        print(f"[recherche] filtres université / auteur / années : {before - len(papers)} résultat(s) écarté(s)", file=sys.stderr)
    if q["query"]:  # recherche par le sens : écarte les articles qui ne parlent que d'un des mots, classe par proximité de sens
        papers, note = rank_by_meaning(q["query"], papers, q["strict"])
        if note:
            notes.append(note)
    if q["min_citations"]:
        papers = [p for p in papers if p["citations"] is None or p["citations"] >= q["min_citations"]]
    if shown_sort == "citations":
        papers.sort(key=lambda p: -(p["citations"] if p["citations"] is not None else -1))
    elif shown_sort == "recent":
        papers.sort(key=lambda p: p["date"] or str(p["year"] or 0), reverse=True)
    elif not q["query"]:
        papers.sort(key=lambda p: p["rank"])
    # détails techniques (source en panne, quota, notions utilisées...) : écrits dans la console, pas montrés à l'utilisateur
    for k, v in errors.items():
        print(f"[recherche] {k} : {v}", file=sys.stderr)
    for n in notes:
        print(f"[recherche] {n}", file=sys.stderr)
    shown = [inst_note] if inst_note else []
    no_key = [k for k, v in errors.items() if "à ajouter" in v]  # base dont la clé a été retirée (ou jamais ajoutée)
    if no_key:
        shown.append(" et ".join(no_key) + (" n'est" if len(no_key) == 1 else " ne sont") + " pas connecté" + ("" if len(no_key) == 1 else "s")
                     + " : ajoutez ou remettez la clé dans Connexions.")
    if not papers and jobs and len(errors) >= len(jobs) and len(no_key) < len(errors):
        shown.append("Les bases choisies ne répondent pas pour le moment (connexion internet ou trop de recherches d'affilée) : réessayez dans une minute.")
    if verif_failed and (q["institution"] or q["author"]):
        shown.append("La vérification des affiliations n'a pas pu se faire entièrement (connexion internet) : seuls les articles dont "
                     "l'université et les auteurs sont certains sont affichés.")
    if q["institution"] and before and not papers:
        shown.append(f"Aucun des articles trouvés n'a pu être confirmé comme venant de « {q['institution']} » : ils ont tous été écartés. "
                     "Essayez une autre période ou d'autres bases.")
    for p in papers:
        for f in ("_aff", "_affs", "_raw_affs", "_oa_auth", "_inst_ids", "_inst_server", "_auth_server", "_oa_authors", "_oa_checked"):
            p.pop(f, None)
    out = {"papers": papers[:q["limit"] * 2], "errors": {}, "notes": shown, "sort": shown_sort, "sources": [SOURCE_NAMES[x] for x in q["sources"]]}
    if q["author"] and q["doc_type"] != "these":  # thèses de l'auteur présentées à part, avant ses articles
        out["theses"] = [p for p in papers if p["kind"] == "Thèse"][:20]
        out["papers"] = [p for p in papers if p["kind"] != "Thèse"][:q["limit"] * 2]
        out["author"] = q["author"]
    return out


def similar_papers(raw: dict) -> dict:
    doi, oa_id, title = _clean_doi(raw.get("doi")), str(raw.get("oa_id") or "")[:30], str(raw.get("title") or "")[:300]
    errors, papers = {}, []
    try:
        ident = oa_id if re.fullmatch(r"W\d+", oa_id) else ("doi:" + doi if doi else "")
        if ident:
            w = _http_json(f"{OPENALEX_URL}/works/{ident}", {"select": "id,related_works"}).json()
            rel = [str(u).rsplit("/", 1)[-1] for u in (w.get("related_works") or [])][:10]
            if rel:
                data = _http_json(f"{OPENALEX_URL}/works", {"filter": "openalex:" + "|".join(rel), "per-page": 10, "select": OA_SELECT}).json()
                papers = [_oa_work(x, i) for i, x in enumerate(data.get("results", []))]
    except Exception as e:
        errors["OpenAlex"] = str(e)[:120]
    if not papers and title:  # à défaut : articles proches par le titre
        res = search_papers({"query": title, "limit": 10, "sources": ["openalex"], "strict": False})
        key = _paper_key(_paper(title=title, doi=doi))
        papers = [p for p in res["papers"] if _paper_key(p) != key][:10]
        errors.update(res["errors"])
    for p in papers:
        for f in ("_aff", "_affs", "_raw_affs", "_oa_auth", "_inst_ids", "_inst_server", "_auth_server", "_oa_authors", "_oa_checked"):
            p.pop(f, None)
    return {"papers": papers, "errors": errors}
