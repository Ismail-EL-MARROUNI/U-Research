"""Une fonction par base scientifique : OpenAlex, Semantic Scholar, arXiv, HAL, Scopus, Springer, Web of Science, Crossref."""

import os
import re
import sys
import xml.etree.ElementTree as ET
from urllib.parse import quote

from parametres import requests
from outils_recherche import (
    ARXIV_URL, CROSSREF_URL, EBSCO_URL, HAL_URL, OPENALEX_URL, PAPER_HEADERS, S2_URL, SCOPUS_URL, SPRINGER_URL,
    WOS_EXPANDED_URL, WOS_STARTER_URL, _clean_doi, _fold, _http_json, _paper, _src_key, author_match, inst_match, institution_info, name_variants,
)
from recherche_semantique import boolean_query, concepts


# ---- OpenAlex (couvre aussi ce que Google Scholar référence : revues, éditeurs, preprints, citations) ----
OA_SELECT = "id,doi,title,type,publication_year,publication_date,cited_by_count,authorships,primary_location,abstract_inverted_index,open_access"


def _oa_abstract(inv) -> str:
    if not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def _oa_work(w: dict, rank: int = 0) -> dict:
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    auths = w.get("authorships") or []
    insts = []
    for a in auths:
        for i in a.get("institutions") or []:
            n = i.get("display_name")
            if n and n not in insts:
                insts.append(n)
    raw_aff = " ".join(" ".join(a.get("raw_affiliation_strings") or []) for a in auths)
    return _paper(title=w.get("title") or w.get("display_name"), kind="Thèse" if w.get("type") == "dissertation" else "", affil_text=raw_aff,
                  authors=[(a.get("author") or {}).get("display_name", "") for a in auths][:40],
                  institutions=insts[:4], year=w.get("publication_year"), date=w.get("publication_date") or "",
                  venue=src.get("display_name") or "", citations=w.get("cited_by_count"), doi=_clean_doi(w.get("doi")),
                  url=loc.get("landing_page_url") or "", abstract=_oa_abstract(w.get("abstract_inverted_index")),
                  oa_url=(w.get("open_access") or {}).get("oa_url") or "", source="OpenAlex",
                  oa_id=str(w.get("id", "")).rsplit("/", 1)[-1], rank=rank)


def _oa_lookup(kind: str, name: str, n: int) -> str:
    """Identifiants OpenAlex de l'auteur ou de l'établissement demandé ; seuls ceux dont le NOM correspond sont gardés."""
    query = institution_info(name)["server"] if kind == "institutions" else name
    results = []
    for form in ([query] if kind == "institutions" else name_variants(name)):  # « El Firdoussi » puis « Elfirdoussi »
        r = _http_json(f"{OPENALEX_URL}/{kind}", {"search": form, "per-page": 25 if kind == "authors" else 10,
                                                    "select": "id,display_name,display_name_alternatives,display_name_acronyms"})
        results += r.json().get("results", [])
    ids = []
    for x in results:
        names = [x.get("display_name") or ""] + list(x.get("display_name_alternatives") or []) + list(x.get("display_name_acronyms") or [])
        ok = any(author_match(name, nm) for nm in names) if kind == "authors" else any(inst_match(nm, query) or inst_match(nm, name) for nm in names)
        if ok:
            ids.append(str(x.get("id", "")).rsplit("/", 1)[-1])
    return "|".join(list(dict.fromkeys(i for i in ids if i))[:n])


def _search_openalex(q: dict) -> list[dict]:
    """Avec un sujet : recherche par le SENS d'OpenAlex (search.semantic) ; si elle échoue, recherche par expressions."""
    if q["query"]:
        try:
            res = _openalex_once(q, semantic=True)
            if res:
                for p in res:
                    p["par_sens"] = True
                return res
        except Exception:
            pass  # recherche par le sens indisponible (quota, clé...) : on passe à la recherche par expressions
    return _openalex_once(q, semantic=False)


def _openalex_once(q: dict, semantic: bool) -> list[dict]:
    params = {"per-page": q["limit"], "select": OA_SELECT}
    flt = []
    if q["query"] and semantic:
        params["search.semantic"] = q["query"]
    elif q["query"]:
        params["search"] = boolean_query(concepts(q["query"]))  # ex. "machine learning" AND phosphate
    if q["year_from"]:
        flt.append(f"from_publication_date:{q['year_from']}-01-01")
    if q["year_to"]:
        flt.append(f"to_publication_date:{q['year_to']}-12-31")
    if q["min_citations"] and not semantic:  # filtre non accepté par la recherche par le sens (appliqué ensuite par le programme)
        flt.append(f"cited_by_count:>{q['min_citations'] - 1}")
    if q["doi"]:
        flt.append("doi:https://doi.org/" + q["doi"])
    if q["doc_type"] == "these":
        flt.append("type:dissertation")
    if q["author"]:
        ids = _oa_lookup("authors", q["author"], 10)  # un même chercheur a parfois plusieurs fiches OpenAlex
        if not ids:
            return []
        flt.append("authorships.author.id:" + ids)
    if q["institution"]:
        ids = _oa_lookup("institutions", q["institution"], 3)
        if not ids:
            return []
        flt.append("authorships.institutions.id:" + ids)
    if flt:
        params["filter"] = ",".join(flt)
    if semantic:
        pass  # résultats classés par proximité de sens ; le tri choisi est appliqué ensuite par le programme
    elif q["sort"] == "citations" or (not q["query"] and q["sort"] != "recent"):
        params["sort"] = "cited_by_count:desc"
    elif q["sort"] == "recent":
        params["sort"] = "publication_date:desc"
    data = _http_json(f"{OPENALEX_URL}/works", params).json()
    return [_oa_work(w, i) for i, w in enumerate(data.get("results", []))]


# ---- Semantic Scholar ----
S2_FIELDS = "title,year,authors,venue,citationCount,externalIds,abstract,url,openAccessPdf,publicationDate"


def _s2_item(p: dict, rank: int = 0) -> dict:
    return _paper(title=p.get("title"), authors=[a.get("name", "") for a in (p.get("authors") or [])][:40], year=p.get("year"),
                  date=p.get("publicationDate") or "", venue=p.get("venue") or "", citations=p.get("citationCount"),
                  doi=_clean_doi((p.get("externalIds") or {}).get("DOI")), url=p.get("url") or "",
                  abstract=p.get("abstract") or "", oa_url=(p.get("openAccessPdf") or {}).get("url") or "",
                  source="Semantic Scholar", rank=rank)


def _search_semantic(q: dict) -> list[dict]:
    headers = {"x-api-key": _src_key("semantic")} if _src_key("semantic") else {}  # clé ajoutée dans « Connexions » (facultative)
    if q["doi"] and not q["query"]:
        r = _http_json(f"{S2_URL}/graph/v1/paper/DOI:{q['doi']}", {"fields": S2_FIELDS}, headers)
        return [_s2_item(r.json())]
    if q["author"]:  # travaux de L'AUTEUR : on cherche d'abord sa fiche, puis ses publications (pas une simple recherche du nom dans le texte)
        r = _http_json(f"{S2_URL}/graph/v1/author/search", {"query": q["author"], "limit": 10, "fields": "name,paperCount"}, headers)
        ids = [a["authorId"] for a in r.json().get("data", []) if a.get("authorId") and author_match(q["author"], a.get("name", ""))][:3]
        items = []
        for aid in ids:
            data = _http_json(f"{S2_URL}/graph/v1/author/{aid}/papers", {"fields": S2_FIELDS, "limit": 100}, headers).json().get("data", [])
            items += [_s2_item(p, len(items) + i) for i, p in enumerate(data)]
        return items
    if not q["query"]:
        return []
    params = {"query": q["query"], "limit": q["limit"], "fields": S2_FIELDS}
    if q["year_from"] or q["year_to"]:
        params["year"] = f"{q['year_from'] or ''}-{q['year_to'] or ''}"
    if q["min_citations"]:
        params["minCitationCount"] = q["min_citations"]
    return [_s2_item(p, i) for i, p in enumerate(_http_json(f"{S2_URL}/graph/v1/paper/search", params, headers).json().get("data", []))]


# ---- arXiv ----
_ATOM = "{http://www.w3.org/2005/Atom}"


def _search_arxiv(q: dict) -> list[dict]:
    parts = [f'all:"{c}"' if " " in c else f"all:{c}" for c in concepts(q["query"])]  # expressions gardées entières
    if q["author"]:
        parts += [f"au:{w}" for w in re.findall(r"\w+", _fold(q["author"])) if len(w) > 2]  # le nom complet est vérifié ensuite
    if q["year_from"] or q["year_to"]:
        parts.append(f"submittedDate:[{q['year_from'] or 1991}01010000 TO {q['year_to'] or 2100}12312359]")
    if not parts:
        return []
    params = {"search_query": " AND ".join(parts), "start": 0, "max_results": q["limit"],
              "sortBy": "submittedDate" if q["sort"] == "recent" else "relevance", "sortOrder": "descending"}
    root = ET.fromstring(_http_json(ARXIV_URL, params).content)
    out = []
    for i, e in enumerate(root.findall(_ATOM + "entry")):
        txt = lambda tag: (e.findtext(_ATOM + tag) or "").strip()
        link = ""
        pdf = ""
        for l in e.findall(_ATOM + "link"):
            if l.get("title") == "pdf":
                pdf = l.get("href", "")
            elif l.get("rel") == "alternate":
                link = l.get("href", "")
        date = txt("published")[:10]
        doi = e.findtext("{http://arxiv.org/schemas/atom}doi") or ""
        out.append(_paper(title=txt("title"), authors=[(a.findtext(_ATOM + "name") or "").strip() for a in e.findall(_ATOM + "author")][:40],
                          year=int(date[:4]) if date[:4].isdigit() else None, date=date, venue="arXiv (preprint)",
                          doi=_clean_doi(doi), url=link or txt("id"), abstract=txt("summary"), oa_url=pdf,
                          source="arXiv", rank=i))
    return out




def _hal_clause(c: str) -> str:
    """Une notion cherchée dans le titre, le résumé ou les mots-clés (pas dans le texte intégral, trop large)."""
    c = re.sub(r'["()\[\]{}:^~*?\\/+!-]', " ", c).strip()
    c = " ".join(c.split())
    t = f'"{c}"' if " " in c else c
    return f"(title_t:{t} OR abstract_t:{t} OR keyword_t:{t})"


def _search_hal(q: dict) -> list[dict]:
    words = [w for w in concepts(q["query"]) if re.sub(r"\W", "", w)]  # notions du sujet, expressions gardées entières
    if not (words or q["author"] or q["institution"]):
        return []
    fl = "halId_s,title_s,authFullName_s,producedDateY_i,uri_s,abstract_s,docType_s,structName_s,doiId_s,journalTitle_s,files_s"  # structName_s : affiliations

    def run(joiner):
        parts = []
        if words:
            parts.append("(" + joiner.join(_hal_clause(w) for w in words) + ")")
        if q["author"]:
            forms = set()
            for v in name_variants(q["author"]):  # « El Firdoussi » / « Elfirdoussi », dans les deux ordres
                words_a = re.findall(r"[\w'’-]+", v)
                forms |= {" ".join(words_a), " ".join(words_a[::-1])}
            parts.append("(" + " OR ".join(f'authFullName_t:"{f}"' for f in forms if f) + ")")
        if q["institution"]:  # établissement cherché dans les affiliations (structures), pas dans tout le texte
            info = institution_info(q["institution"])
            names = list(dict.fromkeys([info["server"]] + info["variants"]))
            parts.append("(" + " OR ".join('structName_t:"' + re.sub(r'["\\]', " ", v) + '"' for v in names if v) + ")")
        params = {"q": " AND ".join(parts), "rows": q["limit"], "fl": fl, "wt": "json"}
        fq = []
        if q["doc_type"] == "these":
            fq.append("docType_s:THESE")
        if q["year_from"] or q["year_to"]:
            fq.append(f"producedDateY_i:[{q['year_from'] or 1900} TO {q['year_to'] or 2100}]")
        if fq:
            params["fq"] = fq
        if q["sort"] == "recent":
            params["sort"] = "producedDate_tdate desc"
        return _http_json(HAL_URL, params).json().get("response", {}).get("docs", [])
    docs, whole = run(" AND "), True        # toutes les notions, chacune dans le titre, le résumé ou les mots-clés
    if not docs and len(words) > 1:
        docs, whole = run(" OR "), False   # rien : au moins une notion ; le classement par le sens écarte ensuite le hors-sujet
    out = []
    for i, d in enumerate(docs):
        one = lambda k: (d.get(k) or [""])[0] if isinstance(d.get(k), list) else (d.get(k) or "")
        files = d.get("files_s") or []
        p = _paper(title=one("title_s"), authors=(d.get("authFullName_s") or [])[:40], year=d.get("producedDateY_i"),
                   venue=one("journalTitle_s") or ("Thèse (HAL)" if d.get("docType_s") == "THESE" else "HAL"),
                   doi=_clean_doi(one("doiId_s")), url=d.get("uri_s") or "", abstract=one("abstract_s"),
                   oa_url=files[0] if files else "", source="HAL", rank=i, kind="Thèse" if d.get("docType_s") == "THESE" else "",
                   affil_text=" ".join(d.get("structName_s") or []))
        p["par_champs"] = bool(words) and whole
        out.append(p)
    return out


def _search_scopus(q: dict) -> list[dict]:
    key = _src_key("scopus")
    if not key:
        raise RuntimeError("clé gratuite Elsevier à ajouter (menu de votre nom en bas à gauche > Connexions)")
    words = concepts(q["query"])
    parts = []
    if words:
        parts.append("TITLE-ABS-KEY(" + boolean_query(words) + ")")
    if q["author"]:
        parts.append("AUTH(" + q["author"].replace('"', "").replace("(", "").replace(")", "") + ")")
    if q["institution"]:
        info = institution_info(q["institution"])
        names = list(dict.fromkeys([info["server"]] + [v for v in info["variants"] if len(v) > 3]))
        parts.append("(" + " OR ".join('AFFIL("' + v.replace('"', "") + '")' for v in names) + ")")
    if q["year_from"]:
        parts.append(f"PUBYEAR > {q['year_from'] - 1}")
    if q["year_to"]:
        parts.append(f"PUBYEAR < {q['year_to'] + 1}")
    if q["doi"]:
        parts.append("DOI(" + q["doi"] + ")")
    if q["year_from"]:
        parts.append(f"PUBYEAR > {q['year_from'] - 1}")
    if q["year_to"]:
        parts.append(f"PUBYEAR < {q['year_to'] + 1}")
    if not parts:
        return []
    params = {"query": " AND ".join(parts), "count": min(q["limit"], 25)}
    if q["sort"] == "citations":
        params["sort"] = "-citedby-count"
    elif q["sort"] == "recent":
        params["sort"] = "-coverDate"
    data = _http_json(SCOPUS_URL, params, {"X-ELS-APIKey": key, "Accept": "application/json"}).json()
    out = []
    for i, e in enumerate(data.get("search-results", {}).get("entry", [])):
        if e.get("error"):
            continue
        date = e.get("prism:coverDate") or ""
        cites = e.get("citedby-count")
        out.append(_paper(title=e.get("dc:title"), authors=[e.get("dc:creator", "")] if e.get("dc:creator") else [],
                          year=int(date[:4]) if date[:4].isdigit() else None, date=date, venue=e.get("prism:publicationName") or "",
                          citations=int(cites) if str(cites).isdigit() else None, doi=_clean_doi(e.get("prism:doi")),
                          abstract=e.get("dc:description") or "", source="Scopus",
                          affil_text=" ".join(a.get("affilname", "") for a in e.get("affiliation", []) if isinstance(a, dict)), rank=i))
    return out


def _search_springer(q: dict) -> list[dict]:
    key = _src_key("springer")
    if not key:
        raise RuntimeError("clé gratuite Springer Nature à ajouter (menu de votre nom en bas à gauche > Connexions)")
    words = concepts(q["query"])
    parts = []
    if words:
        parts.append(boolean_query(words, joiner=" "))
    if q["author"]:
        parts.append('name:"' + q["author"].replace('"', "") + '"')
    if q["institution"]:
        parts.append('orgname:"' + institution_info(q["institution"])["server"].replace('"', "") + '"')
    if q["doi"]:
        parts.append("doi:" + q["doi"])
    if not parts:
        return []
    data = _http_json(SPRINGER_URL, {"q": " ".join(parts), "p": min(q["limit"], 25), "api_key": key}).json()
    out = []
    for i, r in enumerate(data.get("records", [])):
        date = r.get("publicationDate") or ""
        urls = [u.get("value", "") for u in r.get("url", []) if isinstance(u, dict)]
        y = int(date[:4]) if date[:4].isdigit() else None
        if (q["year_from"] and y and y < q["year_from"]) or (q["year_to"] and y and y > q["year_to"]):
            continue
        out.append(_paper(title=r.get("title"), authors=[c.get("creator", "") if isinstance(c, dict) else str(c) for c in r.get("creators", [])][:40],
                          year=y, date=date, venue=r.get("publicationName") or "", doi=_clean_doi(r.get("doi")),
                          url=urls[0] if urls else "", abstract=r.get("abstract") or "", source="Springer Nature", rank=i))
    return out


# ---- Web of Science (Clarivate) : API « Starter », et API « Expanded » si la clé est de ce type ----
WOS_STATE = {"api": ""}  # mémorise quelle API accepte la clé ("starter" ou "expanded")


def _wos_list(x) -> list:
    return x if isinstance(x, list) else ([x] if x else [])


def _wos_clean(text: str) -> str:
    return re.sub(r'[()"=]', " ", str(text or "")).strip()


def _wos_query(q: dict) -> str:
    words = concepts(q["query"])
    parts = []
    if words:
        parts.append("TS=(" + boolean_query(words) + ")")
    if q["author"]:
        parts.append('AU=("' + _wos_clean(q["author"]) + '")')
    if q["institution"]:
        info = institution_info(q["institution"])
        names = [info["server"]] + (["Universite Mohammed VI Polytechnique", "UM6P"] if info["known"] else [])
        parts.append("OG=(" + " OR ".join('"' + _wos_clean(v) + '"' for v in dict.fromkeys(names)) + ")")
    if q["doi"]:
        parts.append('DO=("' + q["doi"].replace('"', "") + '")')
    if q["year_from"] or q["year_to"]:
        parts.append(f"PY=({q['year_from'] or 1900}-{q['year_to'] or 2100})")
    return " AND ".join(parts)


def _wos_get(url: str, params: dict, key: str):
    r = requests.get(url, params=params, headers=dict(PAPER_HEADERS, **{"X-ApiKey": key, "Accept": "application/json"}), timeout=30)
    if r.status_code == 429:
        raise RuntimeError("limite de requêtes Web of Science atteinte (quota du jour ou trop de recherches d'affilée), réessayez plus tard")
    return r


def _wos_starter(q: dict, query: str, key: str):
    params = {"db": "WOS", "q": query, "limit": min(q["limit"], 50), "page": 1}
    if q["sort"] == "citations":
        params["sortField"] = "TC+D"
    elif q["sort"] == "recent":
        params["sortField"] = "PY+D"
    r = _wos_get(WOS_STARTER_URL, params, key)
    if r.status_code in (401, 403):
        return None
    r.raise_for_status()
    out = []
    for i, d in enumerate(r.json().get("hits", [])):
        src = d.get("source") or {}
        y = src.get("publishYear")
        cites = next((c.get("count") for c in (d.get("citations") or []) if str(c.get("db", "")).upper() == "WOS"), None)
        if cites is None and d.get("citations"):
            cites = d["citations"][0].get("count")
        kw = (d.get("keywords") or {}).get("authorKeywords") or []
        out.append(_paper(title=d.get("title"), authors=[a.get("displayName") or a.get("wosStandard") or "" for a in ((d.get("names") or {}).get("authors") or [])][:40],
                          year=int(y) if str(y).isdigit() else None, date=str(y or ""), venue=src.get("sourceTitle") or "",
                          citations=cites, doi=_clean_doi((d.get("identifiers") or {}).get("doi")),
                          url=(d.get("links") or {}).get("record") or "", wos_uid=str(d.get("uid") or ""),
                          abstract=("Mots-clés : " + ", ".join(kw)) if kw else "", source="Web of Science", rank=i,
                          kind="Thèse" if any("dissertation" in str(t).lower() or "thesis" in str(t).lower() for t in (d.get("types") or [])) else ""))
    return out


def _wos_expanded(q: dict, query: str, key: str):
    params = {"databaseId": "WOS", "usrQuery": query, "count": min(q["limit"], 50), "firstRecord": 1}
    if q["sort"] == "citations":
        params["sortField"] = "TC.D"
    elif q["sort"] == "recent":
        params["sortField"] = "PY.D"
    r = _wos_get(WOS_EXPANDED_URL, params, key)
    if r.status_code in (401, 403):
        return None
    r.raise_for_status()
    recs = _wos_list((((r.json().get("Data") or {}).get("Records") or {}).get("records") or {}).get("REC"))
    out = []
    for i, rec in enumerate(recs):
        st = rec.get("static_data") or {}
        summ = st.get("summary") or {}
        titles = {t.get("type"): t.get("content") for t in _wos_list((summ.get("titles") or {}).get("title")) if isinstance(t, dict)}
        names = [n for n in _wos_list((summ.get("names") or {}).get("name")) if isinstance(n, dict) and n.get("role") == "author"]
        pub = summ.get("pub_info") or {}
        y = pub.get("pubyear")
        dyn = rec.get("dynamic_data") or {}
        ids = _wos_list((((dyn.get("cluster_related") or {}).get("identifiers") or {}).get("identifier")))
        doi = next((x.get("value") for x in ids if isinstance(x, dict) and x.get("type") in ("doi", "xref_doi")), "")
        tc = _wos_list(((dyn.get("citation_related") or {}).get("tc_list") or {}).get("silo_tc"))
        cites = next((t.get("local_count") for t in tc if isinstance(t, dict) and t.get("coll_id") == "WOS"), None)
        if cites is None and tc and isinstance(tc[0], dict):
            cites = tc[0].get("local_count")
        meta = st.get("fullrecord_metadata") or {}
        abst = []
        for a in _wos_list((meta.get("abstracts") or {}).get("abstract")):
            p = (a.get("abstract_text") or {}).get("p") if isinstance(a, dict) else ""
            abst += [str(x) for x in _wos_list(p)]
        orgs = []
        for ad in _wos_list((meta.get("addresses") or {}).get("address_name")):
            spec = (ad.get("address_spec") or {}) if isinstance(ad, dict) else {}
            orgs += [o.get("content", "") if isinstance(o, dict) else str(o) for o in _wos_list((spec.get("organizations") or {}).get("organization"))]
        uid = str(rec.get("UID") or "")
        out.append(_paper(title=titles.get("item") or "", authors=[n.get("display_name") or n.get("full_name") or "" for n in names][:40],
                          year=int(y) if str(y).isdigit() else None, date=str(pub.get("sortdate") or y or ""), venue=titles.get("source") or "",
                          citations=int(cites) if str(cites).isdigit() else None, doi=_clean_doi(doi), abstract=" ".join(abst),
                          url=("https://www.webofscience.com/wos/woscc/full-record/" + uid) if uid else "",
                          source="Web of Science", rank=i, affil_text=" ".join(orgs), wos_uid=uid))
    return out


def _wos_links(items: list) -> list:
    """Le titre ouvre l'article chez l'éditeur (lien DOI, accessible à tous) ou, sans DOI, une recherche Google Scholar ;
    la fiche Web of Science reste disponible à part (elle demande un accès UM6P à Web of Science)."""
    for p in items:
        p["wos_url"] = ("https://www.webofscience.com/wos/alldb/full-record/" + quote(p["wos_uid"], safe=":")) if p["wos_uid"] else p["url"]
        p["url"] = ("https://doi.org/" + p["doi"]) if p["doi"] else ("https://scholar.google.com/scholar?q=" + quote('"' + p["title"] + '"'))
    return items


def _search_wos(q: dict) -> list[dict]:
    key = _src_key("wos")
    if not key:
        raise RuntimeError("clé Web of Science à ajouter (menu de votre nom en bas à gauche > Connexions)")
    query = _wos_query(q)
    if not query:
        return []
    order = ["expanded", "starter"] if WOS_STATE["api"] == "expanded" else ["starter", "expanded"]
    for api in order:
        res = (_wos_starter if api == "starter" else _wos_expanded)(q, query, key)
        if res is not None:
            WOS_STATE["api"] = api
            return _wos_links(res)
    raise RuntimeError("clé Web of Science refusée par Clarivate : vérifiez qu'elle est bien active sur developer.clarivate.com")


# ---- EBSCOhost (EIT : EBSCO Integration Toolkit), identifiants « profil + mot de passe » ----
_EBSCO_DBS = {}  # bases EBSCO ouvertes au profil (lues une fois par la méthode Info)


def _ebsco_get(method: str, params: list) -> tuple[ET.Element, str]:
    """Appelle EBSCO et renvoie (réponse XML sans espaces de noms, début du texte brut pour les messages d'erreur)."""
    prof, _, pwd = _src_key("ebsco").partition("|")
    if not (prof and pwd):
        raise RuntimeError("identifiants EBSCO à ajouter (menu de votre nom en bas à gauche > Connexions)")
    params = [("prof", prof), ("pwd", pwd), ("authType", "profile")] + params
    try:
        r = requests.get(f"{EBSCO_URL}/{method}", params=params, headers=PAPER_HEADERS, timeout=40)
    except requests.exceptions.SSLError:  # certains réseaux bloquent le https d'EBSCO : on réessaie en http
        r = requests.get(f"{EBSCO_URL.replace('https://', 'http://')}/{method}", params=params, headers=PAPER_HEADERS, timeout=40)
    raw = " ".join(r.text.split())[:300]
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        raise RuntimeError(f"réponse illisible d'EBSCO (erreur {r.status_code}) : {raw[:150]}")
    for el in root.iter():  # on retire les espaces de noms XML pour lire les balises simplement
        el.tag = el.tag.rsplit("}", 1)[-1]
    if root.tag == "Fault" or root.find(".//Fault") is not None or not r.ok:
        msg = " ".join((root.findtext(".//Message") or root.findtext(".//faultstring") or "").split())
        raise RuntimeError("EBSCO a refusé la demande" + (f" : {msg[:150]}" if msg else f" (erreur {r.status_code}) : {raw[:150]}"))
    return root, raw


def _ebsco_dbs() -> list[str]:
    key = _src_key("ebsco")
    if key not in _EBSCO_DBS:
        root, raw = _ebsco_get("Info", [])
        parent = {c: p for p in root.iter() for c in p}
        dbs = []
        for d in root.iter():
            if d.tag.lower() != "db":
                continue
            where = parent.get(d).tag.lower() if d in parent else ""
            name = d.get("shortName") or d.get("ShortName") or (d.text or "").strip()
            if "author" in where or re.search(r"(mesh|jnh)$", name or ""):
                continue  # base « d'autorité » (thésaurus de mots-clés) : elle ne contient pas d'articles
            dbs.append(name)
        dbs = [d for d in dbs if not (d and d.endswith("de") and d[:-2] in dbs)]  # ex. « ericde » = mots-clés d'« eric »
        _EBSCO_DBS[key] = [d for d in dict.fromkeys(dbs) if d and len(d) <= 12][:40]
        if not _EBSCO_DBS[key]:
            _EBSCO_DBS.pop(key)
            raise RuntimeError("EBSCO n'a donné aucune base ouverte à ce profil ; réponse reçue : " + raw[:200])
    return _EBSCO_DBS[key]


def _ebsco_records(root: ET.Element) -> list[dict]:
    """Lit les articles d'une réponse EBSCO (lecture souple : les balises sont cherchées où qu'elles soient)."""
    out = []
    for i, rec in enumerate(root.iter("rec")):
        def txt(*tags):
            for t in tags:
                el = rec.find(".//" + t)
                if el is not None and "".join(el.itertext()).strip():
                    return " ".join("".join(el.itertext()).split())
            return ""
        dt = rec.find(".//dt")
        y = (dt.get("year") or (dt.text or "")[:4]) if dt is not None else ""
        doi = next((u.text for u in rec.iter("ui") if u.get("type") == "doi" and u.text), "")
        plink = txt("plink", "pdfLink")
        title = txt("atl", "btl", "title")
        if not title:
            continue
        out.append(_paper(title=title, authors=[" ".join("".join(a.itertext()).split()) for a in rec.iter("au")][:40],
                          year=int(y) if str(y).isdigit() else None, date=str(y or ""), venue=txt("jtl", "btl"),
                          doi=_clean_doi(doi), url=("https://doi.org/" + _clean_doi(doi)) if doi else plink,  # clic : l'article chez l'éditeur
                          abstract=re.sub(r"^Abstract:\s*", "", txt("ab")), source="EBSCO", rank=i,
                          affil_text=" ".join(" ".join("".join(a.itertext()).split()) for t in ("affil", "aff", "affiliation") for a in rec.iter(t)),
                          kind="Thèse" if "dissert" in _fold(txt("doctype", "pubtype")) else ""))
    return out


def _search_ebsco(q: dict) -> list[dict]:
    words = concepts(q["query"])
    extra = []
    if q["author"]:
        extra.append('(AU "' + q["author"].replace('"', "") + '")')
    if q["institution"]:
        info = institution_info(q["institution"])
        names = list(dict.fromkeys([info["server"]] + [v for v in info["variants"] if len(v) > 3]))
        extra.append("(" + " OR ".join('AF "' + v.replace('"', "") + '"' for v in names) + ")")
    if not (words or extra):
        return []
    years = [f"(DT {q['year_from'] or ''}-{q['year_to'] or ''})"] if (q["year_from"] or q["year_to"]) else []
    # essais successifs, du plus précis au plus large, tant qu'EBSCO ne renvoie rien
    tries = []
    if words:
        tries.append(["(" + boolean_query(words) + ")"])                                 # "machine learning" AND "phosphate flotation"
        if len(words) > 1:  # rien : au moins une notion (expressions toujours entières) ; le classement par le sens écarte le hors-sujet
            tries.append(["(" + boolean_query(words, joiner=" OR ") + ")"])
    else:
        tries.append([])
    dbs = _ebsco_dbs()
    hits, raw = "0", ""
    for parts in tries:
        query = " AND ".join(parts + extra + years)
        params = [("query", query), ("numrec", min(q["limit"], 30)), ("startrec", 1), ("format", "detailed"),
                  ("sort", "date" if q["sort"] == "recent" else "relevance")]
        try:
            root, raw = _ebsco_get("Search", params + [("db", d) for d in dbs])
        except RuntimeError:
            if len(dbs) <= 8:
                raise
            dbs = dbs[:40]  # trop de bases d'un coup : on réessaie avec les 8 premières
            root, raw = _ebsco_get("Search", params + [("db", d) for d in dbs])
        hits = (root.findtext(".//Hits") or "0").strip()
        out = _ebsco_records(root)
        if out:
            for p in out:
                p["par_champs"] = bool(words) and parts is tries[0]  # 1er essai : toutes les notions trouvées par EBSCO
            return out
    # rien trouvé : ce n'est pas une erreur (les bases EBSCO du profil ne couvrent peut-être pas ce sujet) ; détail dans la console
    print(f"[EBSCO] 0 article (résultats annoncés : {hits} ; bases : {', '.join(dbs)}) ; réponse : {raw[:160]}", file=sys.stderr)
    return []


def _lookup_crossref(doi: str) -> list[dict]:
    m = _http_json(f"{CROSSREF_URL}/works/{doi}").json().get("message", {})
    dp = ((m.get("issued") or {}).get("date-parts") or [[None]])[0]
    return [_paper(title=(m.get("title") or [""])[0], authors=[f"{a.get('given', '')} {a.get('family', '')}".strip() for a in m.get("author", [])][:40],
                   year=dp[0], venue=(m.get("container-title") or [""])[0], citations=m.get("is-referenced-by-count"),
                   doi=_clean_doi(m.get("DOI") or doi), url=m.get("URL") or "", abstract=re.sub(r"<[^>]+>", "", m.get("abstract") or ""),
                   source="Crossref")]
