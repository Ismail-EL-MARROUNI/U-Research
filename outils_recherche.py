"""Outils communs de la recherche d'articles : adresses des bases, clés des sites (Elsevier, Springer, Web of Science...), format commun d'un article."""

import json
import os
import re
import threading
import unicodedata

from parametres import DATA_DIR, requests


# RECHERCHE D'ARTICLES SCIENTIFIQUES (OpenAlex, Semantic Scholar, arXiv) + VEILLE
# ==========================================================================

OPENALEX_URL = os.getenv("UR_OPENALEX_URL", "https://api.openalex.org")
S2_URL = os.getenv("UR_S2_URL", "https://api.semanticscholar.org")
ARXIV_URL = os.getenv("UR_ARXIV_URL", "http://export.arxiv.org/api/query")
CROSSREF_URL = os.getenv("UR_CROSSREF_URL", "https://api.crossref.org")
PAPER_HEADERS = {"User-Agent": "U-Research/1.0 (EMINES-UM6P; veille scientifique)"}
SOURCE_NAMES = {"openalex": "OpenAlex", "semantic": "Semantic Scholar", "arxiv": "arXiv", "hal": "HAL (thèses et articles)",
                "scopus": "Scopus / ScienceDirect (Elsevier)", "springer": "Springer Nature", "wos": "Web of Science (Clarivate)",
                "ebsco": "EBSCOhost (EBSCO)"}
HAL_URL = os.getenv("UR_HAL_URL", "https://api.archives-ouvertes.fr/search/")
SCOPUS_URL = os.getenv("UR_SCOPUS_URL", "https://api.elsevier.com/content/search/scopus")
SPRINGER_URL = os.getenv("UR_SPRINGER_URL", "https://api.springernature.com/meta/v2/json")
WOS_STARTER_URL = os.getenv("UR_WOS_STARTER_URL", "https://api.clarivate.com/apis/wos-starter/v1/documents")
WOS_EXPANDED_URL = os.getenv("UR_WOS_EXPANDED_URL", "https://wos-api.clarivate.com/api/wos")
WOS_BUILTIN_KEY = "e97676a45624a4221bba1e1d1d2abab80b841994"  # clé Web of Science du projet (déjà branchée)
EBSCO_URL = os.getenv("UR_EBSCO_URL", "https://eit.ebscohost.com/Services/SearchService.asmx")
EBSCO_BUILTIN = "ns250984.main.eit|ebs6342"  # identifiants EIT du projet : profil (customerID.groupID.profileID)|mot de passe
KEYED_SOURCES = ("scopus", "springer", "openalex", "wos", "ebsco", "semantic")
SRC_KEYS_FILE = os.path.join(DATA_DIR, "cles_sources.json")
EMINES_NAME = "Mohammed VI Polytechnic University"  # EMINES est l'école de management industriel de l'UM6P


def _src_keys() -> dict:
    try:
        with open(SRC_KEYS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return {k: str(v) for k, v in d.items() if k in KEYED_SOURCES and v}
    except (OSError, ValueError):
        return {}


PROJECT_KEYS = {"wos": WOS_BUILTIN_KEY, "ebsco": EBSCO_BUILTIN}  # accès fournis avec le projet


def _retired() -> set:
    """Sources dont l'utilisateur a RETIRÉ la clé (même la clé du projet) : elles ne sont plus interrogées."""
    r = _raw_keys().get("retirees")
    return {x for x in r if x in KEYED_SOURCES} if isinstance(r, list) else set()


def _src_key(name: str) -> str:
    key = _src_keys().get(name, "")
    if key:
        return key
    if name in _retired():
        return ""
    key = os.getenv({"scopus": "ELSEVIER_API_KEY", "springer": "SPRINGER_API_KEY", "openalex": "OPENALEX_API_KEY",
                     "wos": "WOS_API_KEY", "semantic": "S2_API_KEY"}.get(name, "X_NONE"), "")
    return key or PROJECT_KEYS.get(name, "")


def src_keys_save(name: str, key: str, restore: bool = False):
    """Ajoute, remplace ou RETIRE (clé vide) la clé d'une source. restore=True remet la clé fournie avec le projet."""
    if name not in KEYED_SOURCES:
        raise ValueError("Source inconnue.")
    key = key.strip()
    if key and name == "ebsco":
        if not re.fullmatch(r"[\w.\-]{3,80}\|\S{1,80}", key):
            raise ValueError("Saisissez le profil EBSCO (forme client.groupe.profil) et son mot de passe.")
    elif key and not re.fullmatch(r"[\w\-]{16,80}", key):
        raise ValueError("Cette clé n'a pas le bon format : copiez-la entièrement depuis le site (sans espace).")
    existed = bool(_src_key(name))  # une clé était déjà active pour cette base : elle est remplacée
    d = _raw_keys()
    retired = _retired()
    if restore:
        d.pop(name, None)
        retired.discard(name)
    elif key:
        d[name] = key
        retired.discard(name)
    else:  # « Retirer » : la source n'est plus interrogée, même si une clé du projet existe
        d.pop(name, None)
        retired.add(name)
    d["retirees"] = sorted(retired)
    _write_keys(d)
    return {"base": name, "replaced": existed and bool(key)}


def _raw_keys() -> dict:
    try:
        with open(SRC_KEYS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_keys(d: dict):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = SRC_KEYS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, SRC_KEYS_FILE)  # écriture complète ou rien : le fichier des clés n'est jamais à moitié écrit
    try:
        os.chmod(SRC_KEYS_FILE, 0o600)
    except OSError:
        pass


def other_key_save(site: str, key: str) -> dict:
    """« Ajouter une autre clé ». Si le site est une base déjà branchée (Web of Science, Elsevier...), la nouvelle clé
    remplace l'ancienne clé de CETTE base. Sinon la clé est gardée pour plus tard ; le même site saisi une 2e fois est remplacé."""
    site, key = " ".join(str(site).split())[:40], key.strip()
    if not re.fullmatch(r"[\w .()'&-]{2,40}", site):
        raise ValueError("Nom de site invalide.")
    folded = " ".join(re.findall(r"[a-z0-9]+", _fold(site)))
    if folded in _NO_KEY:
        raise ValueError(_NO_KEY[folded] + " est déjà interrogé sans clé : rien à ajouter.")
    src = key_source_for(site)
    if src:
        if not key:
            raise ValueError("Pour retirer la clé de cette base, utilisez « Retirer » dans « Clés enregistrées ».")
        existed = bool(_src_keys().get(src) or (src in PROJECT_KEYS and src not in _retired()))
        src_keys_save(src, key)
        return {"base": src, "replaced": existed}
    if key and not re.fullmatch(r"\S{4,200}", key):
        raise ValueError("Cette clé n'a pas le bon format : copiez-la entièrement, sans espace.")
    d = _raw_keys()
    autres = d.get("autres") if isinstance(d.get("autres"), dict) else {}
    same = [k for k in autres if _fold(k).strip() == _fold(site).strip()]  # même site, même si les majuscules diffèrent
    for k in same:
        autres.pop(k)
    if key:
        autres[site] = key
    d["autres"] = autres
    _write_keys(d)
    return {"base": "", "replaced": bool(same) and bool(key)}


def src_status() -> dict:
    def mask(n, k):
        if n == "ebsco":
            return k.split("|")[0] if k else ""  # on montre le profil, jamais le mot de passe
        return (k[:4] + "…" + k[-3:]) if k else ""
    out = {n: mask(n, _src_key(n)) for n in KEYED_SOURCES}
    autres = _raw_keys().get("autres")
    out["autres"] = {k: mask(k, str(v)) for k, v in autres.items()} if isinstance(autres, dict) else {}
    out["retirees"] = sorted(_retired())          # clés retirées par l'utilisateur
    out["projet"] = sorted(PROJECT_KEYS)          # sources qui ont une clé fournie avec le projet (peut être remise)
    return out


def _default_sources() -> list:
    return ["openalex", "semantic", "arxiv", "hal"] + [n for n in ("scopus", "springer", "wos", "ebsco") if _src_key(n)]
VEILLE_FILE = os.path.join(DATA_DIR, "veille.json")
VEILLE_LOCK = threading.Lock()


def _fold(s: str) -> str:
    """minuscules sans accents"""
    return "".join(c for c in unicodedata.normalize("NFD", str(s).lower()) if unicodedata.category(c) != "Mn")


def _clean_doi(d) -> str:
    d = str(d or "").strip().lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    return d.removeprefix("doi:").strip()


def _http_json(url: str, params: dict | None = None, headers: dict | None = None, timeout: int = 25):
    if url.startswith(OPENALEX_URL) and _src_key("openalex"):
        params = dict(params or {}, api_key=_src_key("openalex"))   # OpenAlex exige une clé gratuite depuis février 2026
    r = requests.get(url, params=params, headers=dict(PAPER_HEADERS, **(headers or {})), timeout=timeout)
    if r.status_code == 429:
        raise RuntimeError("limite de requêtes atteinte" + (" (OpenAlex limite les requêtes sans clé), réessayez plus tard" if url.startswith(OPENALEX_URL) else ", réessayez dans une minute"))
    if r.status_code in (401, 403):
        raise RuntimeError("accès refusé par la source" + (" (OpenAlex demande une clé gratuite)" if url.startswith(OPENALEX_URL) else ""))
    r.raise_for_status()
    return r


def _paper(**kw) -> dict:
    base = {"title": "", "authors": [], "institutions": [], "year": None, "date": "", "venue": "", "citations": None,
            "doi": "", "url": "", "abstract": "", "oa_url": "", "wos_url": "", "wos_uid": "", "source": "", "oa_id": "", "rank": 0, "kind": "", "affil": ""}
    base.update(kw)
    f = _fold(" ".join(base["institutions"]) + " " + str(base.pop("affil_text", "")))
    base["_aff"] = " ".join(f.split())  # affiliations connues (servent à vérifier le filtre « Université »)
    base["affil"] = "EMINES" if ("emines" in f or "industrial management" in f) else ("UM6P" if ("um6p" in f or "mohammed vi polytechnic" in f or "polytechnique mohammed vi" in f) else "")
    base["title"] = re.sub(r"\s+", " ", str(base["title"] or "")).strip()
    base["abstract"] = re.sub(r"\s+", " ", str(base["abstract"] or "")).strip()
    if not base["url"] and base["doi"]:
        base["url"] = "https://doi.org/" + base["doi"]
    return base


# ---- Vérification des filtres « Université » et « Auteur » sur chaque article reçu ----
# Pour UM6P et EMINES, les bases écrivent le nom de plusieurs façons : on les reconnaît toutes.
_INST_GROUPS = [
    {"names": {"emines", "emines um6p", "emines-um6p", "emines - um6p", "school of industrial management", "ecole de management industriel",
               "emines school of industrial management", "emines - school of industrial management"},
     "server": "Mohammed VI Polytechnic University", "text_required": True,
     "variants": ["emines", "school of industrial management", "ecole de management industriel"]},
    {"names": {"um6p", "universite mohammed vi polytechnique", "mohammed vi polytechnic university", "universite mohammed 6 polytechnique",
               "mohammed 6 polytechnic university", "mohammed vi polytechnic", "universite polytechnique mohammed vi", "polytechnique mohammed vi"},
     "server": "Mohammed VI Polytechnic University", "text_required": False,
     "variants": ["um6p", "mohammed vi polytechnic", "mohammed 6 polytechnic", "mohammed vi polytech", "polytechnique mohammed vi",
                  "polytechnique mohammed 6", "universite mohammed vi polytechnique", "mohamed vi polytechnic", "emines"]},
]
_INST_GENERIC = {"universite", "university", "univ", "de", "du", "des", "of", "the", "la", "le", "l", "d", "et", "and", "ecole", "school",
                 "institut", "institute", "national", "nationale", "faculte", "faculty", "superieure", "superieur", "higher"}


def institution_info(name: str) -> dict:
    """Nom à envoyer aux bases + formes acceptées dans les affiliations des articles."""
    f = " ".join(re.findall(r"[a-z0-9]+", _fold(name)))
    for g in _INST_GROUPS:
        if f in {" ".join(re.findall(r"[a-z0-9]+", n)) for n in g["names"]}:
            return {"server": g["server"], "variants": g["variants"], "text_required": g["text_required"], "known": True}
    variants = [f] if f else []
    acr = re.findall(r"\(([^)]{2,15})\)", str(name))  # « Université Cadi Ayyad (UCA) » : le sigle compte aussi
    variants += [" ".join(re.findall(r"[a-z0-9]+", _fold(a))) for a in acr]
    return {"server": re.sub(r"\s*\([^)]*\)", "", str(name)).strip() or str(name), "variants": [v for v in variants if v],
            "text_required": False, "known": False}


def inst_match(aff: str, name: str) -> bool:
    """L'affiliation (texte déjà sans accents) correspond-elle à l'établissement demandé ?"""
    aff = " " + " ".join(re.findall(r"[a-z0-9]+", _fold(aff))) + " "
    if not aff.strip():
        return False
    info = institution_info(name)
    if any(f" {v} " in aff for v in info["variants"]):
        return True
    if info["known"]:
        return False
    toks = [t for t in re.findall(r"[a-z0-9]+", _fold(name)) if t not in _INST_GENERIC]
    return bool(toks) and all(f" {t} " in aff for t in toks)  # tous les mots distinctifs du nom, dans n'importe quel ordre


# Particules des noms (arabes, français, néerlandais…) : « El Firdoussi » = « Elfirdoussi » = « El-Firdoussi »
NAME_PARTICLES = {"el", "al", "ben", "bel", "ibn", "bin", "ait", "ou", "bou", "abou", "abu", "ould", "ag", "de", "da", "di", "du", "van", "von", "der", "del", "dos", "le", "la", "mc", "mac"}


def _squeeze(t: str) -> str:
    return re.sub(r"(.)\1+", r"\1", t)  # « Firdoussi » = « Firdousi », « Bennani » = « Benani »


def _name_tokens(s: str) -> list[str]:
    """Mots du nom, sans accents ; une particule est collée au mot suivant (« el firdoussi » -> « elfirdoussi »)."""
    words = re.findall(r"[a-z]+", _fold(s))
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w in NAME_PARTICLES and i + 1 < len(words) and len(words[i + 1]) > 1:
            out.append(w + words[i + 1])
            i += 2
            continue
        out.append(w)
        i += 1
    return out


def _lev1(a: str, b: str) -> bool:
    """Au plus une lettre de différence (faute de frappe, translittération)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(a == b[:k] + b[k + 1:] for k in range(len(b)))


def _same_word(q: str, a: str) -> bool:
    if q == a or _squeeze(q) == _squeeze(a):
        return True
    for p in NAME_PARTICLES:  # « Firdoussi » = « Elfirdoussi » (particule omise d'un côté)
        if (a.startswith(p) and _squeeze(a[len(p):]) == _squeeze(q)) or (q.startswith(p) and _squeeze(q[len(p):]) == _squeeze(a)):
            return True
    return False


def author_match(query: str, name: str) -> bool:
    """« Selwa El Firdoussi » correspond à « Elfirdoussi, Selwa », « S. El Firdousi » ou « EL FIRDOUSSI Selwa »
    (ordre, accents, particules, lettres doublées, initiales et une faute de frappe tolérés)."""
    q, a = _name_tokens(query), _name_tokens(name)
    if not q or not a:
        return False
    exact, loose, used = 0, 0, set()
    for t in q:
        hit = next((i for i, x in enumerate(a) if i not in used and len(t) > 1 and len(x) > 1 and _same_word(t, x)), None)
        if hit is not None:
            used.add(hit)
            exact += 1
            continue
        ini = next((i for i, x in enumerate(a) if i not in used and (len(x) == 1 or len(t) == 1) and x[0] == t[0]), None)
        if ini is not None:  # prénom donné en initiale d'un côté
            used.add(ini)
            continue
        near = next((i for i, x in enumerate(a) if i not in used and len(t) >= 5 and len(x) >= 5 and _lev1(_squeeze(t), _squeeze(x))), None)
        if near is not None:  # « Selwa » / « Salwa » : une lettre d'écart, toléré une seule fois
            used.add(near)
            loose += 1
            continue
        return False
    return exact >= 1 and loose <= 1


def name_variants(name: str) -> list[str]:
    """Formes du nom à chercher dans les bases : telle quelle, particule collée, particule détachée."""
    base = " ".join(str(name).split())
    words = base.split()
    out = [base]
    low = [w.lower() for w in words]
    joined, i = [], 0
    while i < len(words):
        if low[i] in NAME_PARTICLES and i + 1 < len(words):
            joined.append(words[i] + words[i + 1].lower())
            i += 2
        else:
            joined.append(words[i])
            i += 1
    out.append(" ".join(joined))
    split = []
    for w in words:  # « Elfirdoussi » -> « El Firdoussi »
        m = re.match(r"(?i)^(el|al|ben|ait|ibn|bou|ould)([a-zà-ÿ]{4,})$", w)
        split += [m.group(1), m.group(2)] if m else [w]
    out.append(" ".join(split))
    return list(dict.fromkeys(v for v in out if v))


# « Ajouter une autre clé » : si le site est une base que l'agent interroge déjà, la nouvelle clé REMPLACE l'ancienne
_KEY_ALIASES = {
    "scopus": ["scopus", "elsevier", "sciencedirect", "science direct", "elsevier scopus"],
    "springer": ["springer", "springer nature", "springernature", "springer link", "springerlink"],
    "wos": ["web of science", "wos", "clarivate", "webofscience", "web of science clarivate"],
    "ebsco": ["ebsco", "ebscohost", "ebsco host", "ebsco eit"],
    "semantic": ["semantic scholar", "semanticscholar", "s2"],
    "openalex": ["openalex", "open alex"],
}
_NO_KEY = {"hal": "HAL", "arxiv": "arXiv", "crossref": "Crossref", "google scholar": "Google Scholar"}


def key_source_for(site: str) -> str:
    f = " ".join(re.findall(r"[a-z0-9]+", _fold(site)))
    for src, names in _KEY_ALIASES.items():
        if f in names or f.replace(" ", "") in {n.replace(" ", "") for n in names}:
            return src
    return ""
