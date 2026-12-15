"""h-index d'un chercheur : nom vérifié mot par mot, chiffres pris dans OpenAlex et Semantic Scholar (jamais inventés par l'IA)."""

import difflib
import os
import re

from outils_recherche import NAME_PARTICLES, OPENALEX_URL, S2_URL, _fold, _http_json, _squeeze, name_variants


# ---- serveur ----------------------------------------------------------------

# --------------------------------------------------------------------------
# h-index d'un chercheur : le nom est vérifié mot par mot, seul le h-index de la personne qui correspond exactement est donné.
# Jamais de chiffre inventé par l'IA : tout vient d'OpenAlex et de Semantic Scholar.
# --------------------------------------------------------------------------

_IND_RE = re.compile(r"h[\s_-]?index|indice[\s-]+h\b|bibliom[eé]tri", re.I)
_TITLE_RE = re.compile(r"^(?:(?:pr|prof|professeure?|dr|docteure?|monsieur|madame|mr|mme)\.?\s+)+", re.I)


def indicator_query(text: str):
    """Reconnaît « h-index de X ». Renvoie (type, nom) ou None."""
    if re.search(r"facteur[s]? d['’ ]?impact|impact[\s-]?factor", text or "", re.I) and not _IND_RE.search(text or ""):
        return ("noif", "")
    if not _IND_RE.search(text or ""):
        return None
    kind = "author"
    rest = _IND_RE.sub(" ", re.sub(r"\s+", " ", text)).strip().rstrip(" ?!.;")
    m = re.search(r"(?:(?<![\w'’])(?:de|du|des|d['’]|of|pour|for|on|sur)\s*|:\s*)(?:la |le |l['’]|les |l )?(?:(?:revues?|journal|magazine|auteure?|chercheu[rs]e?)\s+)?(.+)$", rest, re.I)
    name = m.group(1) if m else ""
    if not name:  # pas de préposition : on garde les derniers mots écrits avec une majuscule
        caps = re.findall(r"(?:[A-ZÀ-Ý][\w'’\-]+(?:\s+(?:of|and|&|de|du|la|des)\s+|\s+))*[A-ZÀ-Ý][\w'’\-]+", rest)
        name = caps[-1] if caps else ""
    if not name:  # « h index selwa el firdoussi » (sans préposition ni majuscule) : les mots qui restent
        words = re.findall(r"[^\W\d_][\w'’\-]*", rest)
        if 2 <= len(words) <= 5 and not re.search(r"\b(quel|quelle|est|le|la|du|des|mon|ma|son|sa)\b", rest, re.I):
            name = " ".join(words)
    name = _TITLE_RE.sub("", name.strip(" \"'«»“”?!.,;"))
    name = re.sub(r"^(?:la |le |l['’]|les )", "", name, flags=re.I)
    name = re.sub(r"\s+(?:s['’]il vous pla[iî]t|svp|merci|stp)$", "", name, flags=re.I).strip()
    return (kind, name[:120])


def _num(v, nd=None):
    if v is None or v == "":
        return None
    try:
        return round(float(v), nd) if nd is not None else int(v)
    except (TypeError, ValueError):
        return None


def _tokens(name: str) -> list:
    """Mots du nom, sans accents ni ponctuation ; « Curie, Marie » devient « marie curie »."""
    name = str(name or "")
    if "," in name:
        last, _, first = name.partition(",")
        name = first + " " + last
    words = [t for t in re.sub(r"[^a-z0-9 ]", " ", _fold(name).replace("-", " ").replace("'", " ")).split() if t]
    out, i = [], 0
    while i < len(words):  # « El Firdoussi » = « Elfirdoussi » ; lettres doublées ignorées (« Firdoussi » = « Firdousi »)
        if words[i] in NAME_PARTICLES and i + 1 < len(words) and len(words[i + 1]) > 1:
            out.append(_squeeze(words[i] + words[i + 1]))
            i += 2
        else:
            out.append(_squeeze(words[i]))
            i += 1
    return out


def name_match(query: str, cand: str) -> str:
    """« exact » : mêmes mots que le nom écrit (une initiale de deuxième prénom en plus est tolérée, ex. « Marie S. Curie »).
    « proche » : il y a des mots en plus (« Marie Curie Hospital », « Marie Salomea Curie ») ou le prénom n'est qu'une initiale (« M. Curie »).
    « non » sinon. Seul « exact » donne droit à un h-index."""
    q, c = _tokens(query), _tokens(cand)
    if not q or not c:
        return "non"
    if sorted(q) == sorted(c):
        return "exact"
    extra = list(c)
    for t in q:
        if t in extra:
            extra.remove(t)
        else:
            break
    else:   # tous les mots écrits sont dans le nom trouvé
        return "exact" if all(len(t) == 1 for t in extra) else "proche"
    ini = [t for t in c if len(t) == 1]
    rest = [t for t in q if t not in c]
    if rest and q[-1] in c and all(t[0] in ini for t in rest):
        return "proche"
    return "non"


def _from_openalex(name: str, res: dict) -> list:
    """Candidats OpenAlex (nom, établissement, h-index, nombre de travaux)."""
    out, seen = [], set()
    try:
        results = []
        for form in name_variants(name):  # « Selwa El Firdoussi » puis « Selwa Elfirdoussi »
            r = _http_json(f"{OPENALEX_URL}/authors", {"search": form, "per-page": 25,
                           "select": "id,display_name,display_name_alternatives,works_count,summary_stats,last_known_institutions,affiliations"}).json()
            results += [a for a in r.get("results", []) if a.get("id") not in seen and not seen.add(a.get("id"))]
        for a in results:
            inst = ", ".join(i.get("display_name", "") for i in (a.get("last_known_institutions") or [])[:2] if i.get("display_name"))
            if not inst:
                inst = ", ".join((x.get("institution") or {}).get("display_name", "") for x in (a.get("affiliations") or [])[:1])
            out.append({"name": a.get("display_name", ""), "alts": a.get("display_name_alternatives") or [], "institution": inst.strip(", "),
                        "works": _num(a.get("works_count")), "h_index": _num((a.get("summary_stats") or {}).get("h_index")),
                        "source": "OpenAlex", "url": str(a.get("id", ""))})
    except Exception as e:
        res["errors"]["OpenAlex"] = str(e)[:150] or e.__class__.__name__
    return out


def _from_s2(name: str, res: dict) -> list:
    out = []
    try:
        headers = {"x-api-key": os.environ["S2_API_KEY"]} if os.getenv("S2_API_KEY") else {}
        r = _http_json(f"{S2_URL}/graph/v1/author/search", {"query": name, "limit": 20,
                       "fields": "name,hIndex,paperCount,affiliations,url"}, headers).json()
        for a in r.get("data", []):
            out.append({"name": a.get("name", ""), "alts": [], "institution": ", ".join((a.get("affiliations") or [])[:2]),
                        "works": _num(a.get("paperCount")), "h_index": _num(a.get("hIndex")), "source": "Semantic Scholar",
                        "url": str(a.get("url") or "")})
    except Exception as e:
        res["errors"]["Semantic Scholar"] = str(e)[:150] or e.__class__.__name__
    return out


def _classify(name: str, cands: list):
    exact, close = [], []
    for c in cands:
        m = name_match(name, c["name"])
        if m != "exact" and any(name_match(name, alt) == "exact" for alt in c["alts"]):   # variante d'écriture connue du même chercheur
            m = "exact"
        if m == "exact":
            exact.append(c)
        elif m == "proche" or difflib.SequenceMatcher(None, " ".join(_tokens(name)), " ".join(_tokens(c["name"]))).ratio() >= 0.8:
            close.append(c)
    return [c for c in exact if c["h_index"] is not None], close


def author_indicators(name: str, hint: str = "") -> dict:
    """UN SEUL h-index : celui du profil dont le nom correspond exactement au nom écrit (le plus complet s'il y a des doublons).
    OpenAlex d'abord ; Semantic Scholar seulement si OpenAlex ne trouve pas ce nom. Les noms proches sont proposés sans h-index."""
    res = {"authors": [], "errors": {}, "notes": [], "close": [], "name": " ".join(str(name).split())}
    if len(_tokens(name)) < 2:
        res["notes"].append("Écrivez le prénom ET le nom : un seul mot ne permet pas d'identifier un chercheur.")
        return res
    cands = _from_openalex(name, res)
    exact, close = _classify(name, cands)
    if not exact:
        c2 = _from_s2(name, res)
        e2, cl2 = _classify(name, c2)
        exact, close = e2, close + cl2
    hint_f = _fold(hint)
    if hint_f:
        keep = [c for c in exact if any(w in _fold(c["institution"]) for w in hint_f.split() if len(w) > 3)]
        if keep:
            exact = keep
    if exact:
        exact.sort(key=lambda c: -(c["works"] or 0))
        res["authors"] = exact[:1]
        if len(exact) > 1:
            res["notes"].append(f"{len(exact)} profils portent exactement ce nom (doublons ou homonymes) : l'agent affiche le plus complet (celui qui a le plus de publications). "
                                "Pour un autre chercheur, écrivez son établissement dans le champ « Établissement ».")
    seen, names = set(), []
    for c in close:
        key = (" ".join(_tokens(c["name"])), _fold(c["institution"]))
        if key not in seen:
            seen.add(key); names.append(c["name"] + (f" ({c['institution']})" if c["institution"] else ""))
    res["close"] = names[:4]
    return res


def _fmt(v, suffix=""):
    return "—" if v is None else (f"{v:,}".replace(",", " ") if isinstance(v, int) else str(v).replace(".", ",")) + suffix


def format_author_indicators(res: dict, name: str) -> str:
    name = res.get("name") or name
    if not res["authors"]:
        msg = f"**h-index de « {name} » : aucun chercheur ne porte exactement ce nom.**"
        if res["errors"]:
            msg += " Source(s) injoignable(s) : " + "; ".join(f"{k} ({v})" for k, v in res["errors"].items()) + "."
        for n in res["notes"]:
            msg += "\n\n" + n
        if res["close"]:
            msg += "\n\nNoms proches trouvés (sans h-index, pour corriger l'orthographe) :\n" + "\n".join(f"- {c}" for c in res["close"]) + "\n\nRelancez avec l'orthographe exacte."
        elif not res["notes"]:
            msg += "\n\nVérifiez l'orthographe (prénom + nom) ou essayez une autre écriture, par exemple avec l'accent ou le nom complet."
        return msg
    a = res["authors"][0]
    out = (f"**h-index de {a['name']} : {_fmt(a['h_index'])}**\n\n"
           f"Établissement : {a['institution'] or 'non indiqué'} · Source : {a['source']}" + (f" — {a['url']}" if a["url"] else "") +
           "\n\nNom vérifié : correspondance exacte avec « " + name + " ».")
    for n in res["notes"]:
        out += "\n\n" + n
    return out


def indicators_reply(kind: str, name: str) -> str:
    """Réponse complète pour le chat (tableau rangé, nom vérifié, sources)."""
    if kind == "noif":
        return "L'agent ne donne plus le facteur d'impact des revues. Il donne le **h-index** d'un chercheur (nom vérifié) : écrivez par exemple « h-index de Marie Curie »."
    if not name:
        return "Pour donner un h-index, j'ai besoin du **nom du chercheur** (prénom + nom). Exemple : « h-index de Marie Curie »."
    return format_author_indicators(author_indicators(name), name)

# ==========================================================================
