"""Filtre « Université » : le nom donné est vérifié dans la liste mondiale des établissements (OpenAlex),
puis chaque article ou thèse est gardé seulement s'il vient VRAIMENT de cet établissement."""

import difflib
import re
import sys

from outils_recherche import OPENALEX_URL, _fold, _http_json, _squeeze

# ---- UM6P et EMINES : les bases écrivent leur nom de plusieurs façons ; on les reconnaît toutes ----
_INST_GROUPS = [
    {"names": {"emines", "emines um6p", "emines-um6p", "emines - um6p", "school of industrial management", "ecole de management industriel",
               "emines school of industrial management", "emines - school of industrial management"},
     "server": "Mohammed VI Polytechnic University", "text_required": True, "label": "EMINES – School of Industrial Management (UM6P)",
     "variants": ["emines", "school of industrial management", "ecole de management industriel"]},
    {"names": {"um6p", "universite mohammed vi polytechnique", "mohammed vi polytechnic university", "universite mohammed 6 polytechnique",
               "mohammed 6 polytechnic university", "mohammed vi polytechnic", "universite polytechnique mohammed vi", "polytechnique mohammed vi"},
     "server": "Mohammed VI Polytechnic University", "text_required": False, "label": "Université Mohammed VI Polytechnique (UM6P)",
     "variants": ["um6p", "mohammed vi polytechnic", "mohammed 6 polytechnic", "mohammed vi polytech", "polytechnique mohammed vi",
                  "polytechnique mohammed 6", "universite mohammed vi polytechnique", "mohamed vi polytechnic", "emines"]},
]

# Petits mots sans importance, mots « de genre » (université, école, institut…) et chiffres romains
_SMALL = {_squeeze(w) for w in ("de", "du", "des", "d", "of", "the", "la", "le", "l", "les", "et", "and", "en", "in", "at", "y", "del", "della",
                                "di", "da", "do", "dos", "das", "von", "van", "zu", "fur", "a", "au", "aux", "for", "um", "na", "no")}
_SOFT = {"national", "nationale", "nacional", "superieure", "superieur", "higher"}
_KINDS = {}
for _kind_key, _kind_words in {"U": ("universite", "university", "univ", "universidad", "universidade", "universita", "universitat", "universiteit",
                         "universitaet", "uniwersytet"),
                   "E": ("ecole", "school", "escuela", "escola", "scuola", "hochschule"),
                   "I": ("institut", "institute", "instituto", "istituto", "institution"),
                   "F": ("faculte", "faculty", "facultad", "faculdade", "facolta"),
                   "C": ("centre", "center", "centro"),
                   "H": ("hopital", "hospital", "chu", "clinique", "clinic"),
                   "L": ("laboratoire", "laboratory", "laboratorio", "lab"),
                   "K": ("college",), "A": ("academie", "academy", "academia")}.items():
    for _kind_word in _kind_words:
        _KINDS[_squeeze(_kind_word)] = _kind_key
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
          "xi": "11", "xii": "12", "xiii": "13", "xiv": "14", "xv": "15"}
COUNTRY_FR = {"Morocco": "Maroc", "Algeria": "Algérie", "Tunisia": "Tunisie", "France": "France", "Spain": "Espagne", "Belgium": "Belgique",
              "Switzerland": "Suisse", "Germany": "Allemagne", "Italy": "Italie", "United Kingdom": "Royaume-Uni", "United States": "États-Unis",
              "Canada": "Canada", "Senegal": "Sénégal", "Egypt": "Égypte", "Netherlands": "Pays-Bas", "Portugal": "Portugal",
              "Saudi Arabia": "Arabie saoudite", "United Arab Emirates": "Émirats arabes unis", "Lebanon": "Liban", "China": "Chine",
              "Japan": "Japon", "India": "Inde", "Brazil": "Brésil", "Mauritania": "Mauritanie", "Ivory Coast": "Côte d'Ivoire",
              "Côte d'Ivoire": "Côte d'Ivoire", "Cameroon": "Cameroun", "Qatar": "Qatar", "Turkey": "Turquie", "Russia": "Russie"}
_INST_SEL = "id,display_name,display_name_alternatives,display_name_acronyms,international,geo,type,works_count,lineage"
_CACHE: dict[str, dict] = {}   # nom donné (replié) -> établissement reconnu


def _key(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", _fold(name)))


def _toks(s: str) -> list[str]:
    """Mots sans accents ; chiffres romains -> chiffres (« Hassan II » = « Hassan 2 ») ; lettres doublées réduites (« Ayyad » = « Ayad »)."""
    out = []
    for t in re.findall(r"[a-z0-9]+", _fold(s)):
        t = _ROMAN.get(t, t)
        out.append(_squeeze(t) if t.isalpha() else t)
    return out


def _parts(s: str, fuzzy: bool = False) -> tuple[list[str], set]:
    """Mots distinctifs du nom (« cadi », « ayad ») et genre de l'établissement (U = université, E = école, I = institut…).
    fuzzy : une faute de frappe dans « université », « école »… est tolérée (« Univesité »)."""
    words, kinds = [], set()
    for t in _toks(s):
        if t in _SMALL or t in _SOFT:
            continue
        k = _KINDS.get(t)
        if not k and fuzzy and len(t) >= 5 and t.isalpha():
            close = difflib.get_close_matches(t, list(_KINDS), 1, 0.86)
            k = _KINDS[close[0]] if close else None
        if k:
            kinds.add(k)
        elif t not in words:
            words.append(t)
    return words, kinds


def _group(name: str):
    k = _key(name)
    for g in _INST_GROUPS:
        if k in {_key(n) for n in g["names"]}:
            return g
    return None


def _cand_names(c: dict) -> list[str]:
    names = [c.get("display_name") or ""] + list(c.get("display_name_alternatives") or [])
    intl = (c.get("international") or {}).get("display_name") or {}
    names += [v for v in intl.values() if isinstance(v, str)]
    out = []
    for n in names:
        if n and re.search(r"[A-Za-z]", n) and n not in out:  # noms écrits en lettres latines
            out.append(n)
    return out


def _geo(c: dict) -> set:
    g = c.get("geo") or {}
    s = " ".join(str(g.get(k) or "") for k in ("city", "region", "country")) + " " + COUNTRY_FR.get(g.get("country") or "", "")
    return set(_toks(s))


def _place(c: dict) -> str:
    g = c.get("geo") or {}
    parts = [g.get("city") or "", COUNTRY_FR.get(g.get("country") or "", g.get("country") or "")]
    return ", ".join(p for i, p in enumerate(parts) if p and p not in parts[:i])


def _label(c: dict) -> str:
    return (c.get("display_name") or "") + (f" ({_place(c)})" if _place(c) else "")


def _short(u) -> str:
    return str(u or "").rsplit("/", 1)[-1]


def _fetch(search: str) -> list[dict]:
    r = _http_json(f"{OPENALEX_URL}/institutions", {"search": search, "per-page": 25, "select": _INST_SEL}, timeout=15)
    return r.json().get("results", [])


def _fits(words: list[str], kinds: set, c: dict) -> int:
    """0 : ce n'est pas cet établissement ; 2 : même nom ; 1 : même nom à la ville ou au pays près (« Université Hassan II » →
    « University of Hassan II Casablanca »). Un mot du nom officiel absent du nom donné (« Privée », « Souissi »…) = autre établissement."""
    geo, best = _geo(c), 0
    for n in _cand_names(c):
        w2, k2 = _parts(n)
        if not w2 or not set(words) & set(w2):
            continue
        if kinds and k2 and not kinds & k2:   # « Université X » n'est pas « Institut X »
            continue
        if set(words) <= set(w2) | geo and set(w2) <= set(words) | geo:
            best = max(best, 2 if set(words) == set(w2) else 1)
    return best


def resolve_institution(name: str) -> dict:
    """Vérifie le nom de l'université dans OpenAlex.
    ok = True : établissement reconnu (identifiant, nom officiel) ; ok = False : nom incorrect, inconnu ou ambigu (message à afficher) ;
    ok = None : vérification impossible (OpenAlex ne répond pas)."""
    k = _key(name)
    if k in _CACHE:
        return _CACHE[k]
    g = _group(name)
    if g:   # UM6P / EMINES : connus du programme ; on cherche seulement l'identifiant OpenAlex de l'UM6P
        res = {"ok": True, "known": True, "id": "", "display": g["label"], "names": [g["server"]], "rivals": [], "message": ""}
        try:
            for c in _fetch(g["server"]):
                if _key(c.get("display_name") or "") == _key(g["server"]):
                    res["id"] = _short(c.get("id"))
                    break
        except Exception as e:
            print(f"[université] identifiant UM6P non lu : {e}", file=sys.stderr)
            return res   # pas mis en mémoire : on réessaiera à la prochaine recherche
        _CACHE[k] = res
        return res
    words, kinds = _parts(name, fuzzy=True)
    shown = " ".join(str(name).split())
    acr = re.sub(r"[^a-z0-9]", "", _fold(name)) if len(words) == 1 and len(_toks(name)) == 1 and 2 <= len(_key(name)) <= 10 else ""
    if not words:
        return {"ok": False, "message": f"Le nom « {shown} » est incomplet : écrivez le nom complet de l'université "
                                         "(par exemple « Université Cadi Ayyad »)."}
    cands, failed, searches = {}, 0, list(dict.fromkeys([shown, " ".join(words)]))
    for s in searches:
        try:
            for c in _fetch(s):
                cands.setdefault(_short(c.get("id")), c)
        except Exception as e:
            failed += 1
            print(f"[université] vérification du nom impossible : {e}", file=sys.stderr)
    if failed == len(searches):
        return {"ok": None, "message": f"Le nom de l'université « {shown} » n'a pas pu être vérifié (pas de réponse de la base "
                                       "mondiale des établissements) : seuls les articles qui citent clairement ce nom sont gardés."}
    def pick():
        scored = [(_fits(words, kinds, c), c) for c in cands.values()]
        exact = [c for s, c in scored if s == 2]
        near = [c for s, c in scored if s == 1]
        if acr:   # sigle (UCA, USMBA, MIT…)
            exact += [c for c in cands.values() if acr in {re.sub(r"[^a-z0-9]", "", _fold(a)) for a in (c.get("display_name_acronyms") or [])}
                      and c not in exact]
        return sorted(exact or near, key=lambda c: -(c.get("works_count") or 0))
    pool = pick()
    if not pool:   # petite faute (« Ayad » / « Ayyad ») ou chiffre (« Mohammed 5 » / « Mohammed V ») : on cherche mot par mot
        for w in sorted((w for w in words if len(w) >= 3 and not w.isdigit()), key=len, reverse=True)[:3]:
            try:
                for c in _fetch(w):
                    cands.setdefault(_short(c.get("id")), c)
            except Exception:
                pass
        pool = pick()
    if pool:
        top = pool[0]
        second = pool[1] if len(pool) > 1 else None
        if second and (top.get("works_count") or 0) < 5 * (second.get("works_count") or 0):
            return {"ok": False, "ambiguous": True,
                    "message": f"Le nom « {shown} » correspond à plusieurs établissements : " + " ; ".join(_label(c) for c in pool[:5])
                               + ". Écrivez le nom complet de celui que vous voulez (avec la ville)."}
        others = [_label(c) for c in pool[1:4]]
        rivals = []
        for c in cands.values():   # établissements voisins (même nom + autre mot) : leurs articles ne doivent pas être confondus
            if c is not top:
                rivals += [_parts(n) for n in _cand_names(c)]
        res = {"ok": True, "known": False, "id": _short(top.get("id")), "display": top.get("display_name") or shown,
               "place": _place(top), "names": _cand_names(top), "rivals": rivals, "geo": sorted(_geo(top)),
               "acronyms": list(top.get("display_name_acronyms") or []),
               "message": f"Université reconnue : {_label(top)}."
                          + (f" Si vous pensiez à {' ou '.join(others)}, écrivez son nom complet." if others else "")}
        _CACHE[k] = res
        return res
    # nom inconnu : propositions proches (même orthographe à peu près)
    target = " ".join(sorted(words))

    def sim(c):
        return max((difflib.SequenceMatcher(None, target, " ".join(sorted(_parts(n)[0]))).ratio() for n in _cand_names(c)), default=0)
    sug = sorted((c for c in cands.values() if sim(c) >= 0.5), key=lambda c: (-round(sim(c), 1), -(c.get("works_count") or 0)))[:3]
    res = {"ok": False, "message": f"Le nom d'université « {shown} » est incorrect : aucun établissement de ce nom n'existe dans la base "
                                   "mondiale des établissements (OpenAlex). Vérifiez l'orthographe."
                                   + (" Vouliez-vous dire : " + " ; ".join(_label(c) for c in sug) + " ?" if sug else "")}
    _CACHE[k] = res
    return res


def institution_info(name: str) -> dict:
    """Nom à envoyer aux bases + formes acceptées dans les affiliations des articles."""
    g = _group(name)
    if g:
        return {"server": g["server"], "variants": g["variants"], "names": [g["server"]], "text_required": g["text_required"], "known": True}
    res = _CACHE.get(_key(name))
    if res and res.get("ok"):   # nom vérifié : on interroge les bases avec le nom officiel et ses autres formes
        return {"server": res["display"], "variants": [_key(n) for n in res["names"]], "names": res["names"],
                "text_required": False, "known": False}
    f = _key(name)
    acr = re.findall(r"\(([^)]{2,15})\)", str(name))  # « Université Cadi Ayyad (UCA) » : le sigle compte aussi
    variants = ([f] if f else []) + [_key(a) for a in acr]
    server = re.sub(r"\s*\([^)]*\)", "", str(name)).strip() or str(name)
    return {"server": server, "variants": [v for v in variants if v], "names": [server], "text_required": False, "known": False}


def _seg_match(seg: str, res: dict) -> bool:
    """Une affiliation (un seul établissement) cite-t-elle l'université reconnue ?"""
    toks = set(_toks(seg))
    seg_words, seg_kinds = _parts(seg)
    found = set()
    for n in res["names"]:
        w, kinds = _parts(n)
        if not w or not set(w) <= toks or (kinds and not kinds & seg_kinds):
            continue
        if len(w) == 1 and f" {_key(n)} " not in f" {_key(seg)} ":
            continue   # nom d'un seul mot (« Université de Lyon ») : il doit apparaître en entier
        found |= set(w)
    if not found:
        return False
    own = set(_toks(" ".join(res["names"]))) | set(res.get("geo", []))
    for w2, k2 in res.get("rivals", []):   # « Université Hassan II Mohammedia » n'est pas « Université Hassan II Casablanca »
        if set(w2) & found and set(w2) <= toks and (not k2 or k2 & seg_kinds) and set(w2) - own:
            return False   # l'affiliation cite un mot propre à un AUTRE établissement du même nom (« Mohammedia », « Souissi »)
    return True


def inst_match(aff: str, name: str) -> bool:
    """L'affiliation (texte) correspond-elle à l'établissement demandé ?"""
    aff_k = " " + _key(aff) + " "
    if not aff_k.strip():
        return False
    g = _group(name)
    if g:
        return any(f" {v} " in aff_k for v in g["variants"])
    res = _CACHE.get(_key(name))
    if res and res.get("ok"):
        return _seg_match(aff, res)
    words, kinds = _parts(name, fuzzy=True)   # nom non vérifié : tous ses mots distinctifs, et le même genre d'établissement
    _, aff_kinds = _parts(aff)
    toks = set(_toks(aff))
    return bool(words) and set(words) <= toks and (not kinds or bool(kinds & aff_kinds))


def _acronym_in(seg: str, acronyms: list) -> bool:
    toks = set(re.findall(r"[a-z0-9]+", _fold(seg)))
    return any(len(a) >= 3 and a in toks for a in acronyms)


def inst_evidence(p: dict, name: str) -> str:
    """Preuve que l'article ou la thèse vient de l'établissement demandé : le texte de l'affiliation qui le nomme.
    « » (vide) = pas de preuve = l'article est écarté.
    1. Une affiliation écrite dans l'article (ou donnée par la base : WoS, HAL, Scopus…) nomme l'établissement.
    2. Sinon, OpenAlex a rattaché un auteur à cet établissement ET l'affiliation de cet auteur ne dit rien d'autre
       (OpenAlex se trompe parfois : « CHU Mohammed VI » rattaché à l'UM6P ; on ne le croit que si rien ne le contredit)."""
    g = _group(name)
    res = _CACHE.get(_key(name)) or {}
    for raw in p.get("_raw_affs") or []:
        if inst_match(raw, name):
            return raw
    tid = res.get("id") if res.get("ok") else ""
    if tid and not (g and g["text_required"]):
        acr = [re.sub(r"[^a-z0-9]", "", _fold(a)) for a in res.get("acronyms", [])] + (["um6p"] if g else [])
        for a in p.get("_oa_auth") or []:
            if tid in a.get("ids", []):
                if not a.get("raw"):
                    return (res.get("display") or name) + " (fiche OpenAlex de l'auteur)"
                for raw in a["raw"]:
                    if _acronym_in(raw, acr):
                        return raw
    if not p.get("_oa_auth") and not p.get("_raw_affs"):   # ancienne forme (sans détail par auteur)
        for seg in p.get("_affs") or ([p["_aff"]] if p.get("_aff") else []):
            if inst_match(seg, name):
                return seg
    return ""


def inst_member(p: dict, name: str) -> bool:
    """L'article ou la thèse vient-il VRAIMENT de l'établissement demandé ? (voir inst_evidence)"""
    return bool(inst_evidence(p, name))
