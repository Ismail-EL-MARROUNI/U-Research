"""Questions sur un chercheur ou un sujet : réponses vérifiées dans OpenAlex et HAL, jamais inventées."""

import re
import unicodedata

from outils_recherche import NAME_PARTICLES, OPENALEX_URL, _fold, _http_json, author_match, name_variants
from sources_articles import OA_SELECT, _oa_work, _search_hal
from recherche_articles import search_papers
from theses_emines import _GENERIC, _lead_keywords, _thesis_terms


# ---------- questions sur une personne / un auteur : réponse vérifiée dans OpenAlex et HAL (jamais inventée) ----------
_NAME_STOP = {"il", "elle", "a", "est", "fait", "dans", "sur", "pour", "et", "qui", "que", "ont", "sont", "avec", "en", "de", "du", "des", "la", "le", "les",
              "un", "une", "au", "aux", "ce", "cette", "ces", "mon", "ma", "notre", "son", "sa", "ses", "d", "l", "ecrit", "publie", "travaille", "enseigne",
              "etait", "etudie", "a-t-il", "est-il", "est-elle", "existe", "peut", "dit", "donne", "fin", "master", "licence", "doctorat", "stage",
              "projet", "cours", "etude", "etudes", "sujet", "theme", "type", "genre", "domaine", "annee", "cycle", "ecole", "universite", "mines"}
_TITLES = r"(?:pr\.?|prof\.?|professeur|professeure|dr\.?|docteur|chercheur|chercheuse|monsieur|madame|mr\.?|mme\.?)"
_NAME = r"([a-z][a-z'\-]+(?: [a-z][a-z'\-]+){0,4})"
_AUTHOR_PATTERNS = [
    r"\bqui (?:est|etait|sont) (?:le |la |l')?(?:" + _TITLES + r"\s+)?" + _NAME,
    r"\b(?:theses?|publications?|articles?|travaux|recherches?|livres?|ecrits?|memoires?) (?:de |d'|du |par |ecrits? par )(?:" + _TITLES + r"\s+)?" + _NAME,
    r"\b(?:connais[- ]tu|parle[- ]moi d[e']|informations? (?:sur|a propos d[e'])|que sais[- ]tu d[e']|renseigne[- ]moi sur) ?(?:" + _TITLES + r"\s+)?" + _NAME,
    r"\b(?:" + _TITLES + r")\s+" + _NAME,
    r"^" + _NAME + r" (?:il|elle) (?:fait|a|ecrit|publie|est|travaille)\b",
]


_NAME_PART = NAME_PARTICLES - {"de", "da", "di", "du", "le", "la", "der", "del", "dos", "mc", "mac"}  # el, ben, ait, ibn... (noms marocains)
_STRONG_PERSON = re.compile(r"\b(?:qui (?:est|etait)|connais[- ]tu|que sais[- ]tu (?:de|du|d')|parle[- ]moi (?:de|du|d')|renseigne[- ]moi sur|"
                            r"informations? (?:sur|a propos (?:de|du|d'))|(?:pr|prof|professeur|professeure|dr|docteur|monsieur|madame|mme)\.?\s)")


def is_strong_person_question(text: str) -> bool:
    """« qui est X », « Pr X », « connais-tu X » : on parle sûrement d'une personne."""
    return bool(_STRONG_PERSON.search(_fold(text)))


def looks_like_name(text: str, name: str) -> bool:
    """Le nom trouvé ressemble-t-il vraiment à un nom de personne ? (particule « el, ben… », majuscules, ou titre « Pr, Dr »)"""
    toks = name.split()
    if any(t in _NAME_PART for t in toks[:-1]):
        return True
    plain = unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode()
    if all(re.search(r"\b" + re.escape(t[:1].upper() + t[1:]) + r"\b", plain, re.I) and
           re.search(r"\b" + re.escape(t[:1].upper()) + re.escape(t[1:]) + r"\b", plain) for t in toks if len(t) >= 3):
        return True
    return bool(re.search(r"\b(pr|prof|professeur|professeure|dr|docteur|monsieur|madame|mme)\.?\s+" + re.escape(toks[0]), _fold(text)))


_PERSON_NOUN = (r"(?:economiste|universitaire|professeure?|chercheuse?|chercheur|enseignante?|ingenieure?|docteure?|medecin|scientifique|"
                r"specialiste|experte?|sociologue|historienne?|mathematicienne?|physicienne?|chimiste|biologiste|juriste|doctorante?)")
# une description de personne JUSTE APRÈS le nom : « X est une économiste », « X, qui est professeure », « X a travaillé à… »
_BIO_AFTER = re.compile(r"^[\s,]*(?:[a-z']+[\s,]+){0,6}?(?:qui\s+)?(?:(?:est|etait)\s+(?:un|une|l'un|l'une)\s+(?:des\s+|de\s+|d')?(?:[a-z]+\s+)?"
                        + _PERSON_NOUN + r"|(?:est|etait)\s+" + _PERSON_NOUN + r"\b|a\s+(?:travaille|enseigne|obtenu\s+son|soutenu\s+sa)\b|(?:nee?|originaire)\s+(?:a|en|de|le)\b)")


def invents_about(reply: str, name: str) -> bool:
    """Le modèle décrit-il une personne de ce nom (métier, université…) alors qu'aucune base ne la connaît ?
    Vérifié phrase par phrase : le nom (ou une forme proche) suivi d'une description de personne."""
    long = [t for t in re.findall(r"[a-z]+", _fold(name)) if len(t) >= 4 and t not in _NAME_PART]
    if not long:
        return False
    for sent in re.split(r"(?<=[.!?\n])\s+", _fold(reply)):
        for m in re.finditer(r"[a-z]+", sent):
            w = m.group(0)
            if any(w == t or w.endswith(t) or (len(w) >= 5 and _same_word_loose(w, t)) for t in long):
                if _BIO_AFTER.search(sent[m.end():m.end() + 160]):
                    return True
    return False


def _same_word_loose(a: str, b: str) -> bool:
    sq = lambda x: re.sub(r"(.)\1+", r"\1", x)
    a, b = sq(a), sq(b)
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(a == b[:k] + b[k + 1:] for k in range(len(b)))


def _author_query(text: str) -> str:
    f = _fold(text).strip()
    if not re.search(r"\b(these|theses|publi|article|livre|auteur|chercheu|prof|docteur|dr|pr|qui est|connais|parle[- ]moi|informations?|travaux|memoire|ecrit|"
                     r"sais[- ]tu|(?:il|elle) (?:fait|travaille|enseigne|publie|est))", f):
        return ""
    for pat in _AUTHOR_PATTERNS:
        m = re.search(pat, f)
        if not m:
            continue
        toks = []
        for t in m.group(1).split():
            if (t in _NAME_STOP and t not in _NAME_PART) or "'" in t:
                break
            toks.append(t)
        while toks and toks[-1] in _NAME_PART:  # un nom ne finit pas par une particule
            toks.pop()
        if not toks or toks[0] in _GENERIC or any(len(t) < 3 and t not in _NAME_PART for t in toks) \
                or not any(len(t) >= 3 and t not in _NAME_PART for t in toks):
            continue
        if len(toks) == 1:  # un seul mot : seulement s'il est écrit avec une majuscule dans la question
            if not re.search(r"\b" + re.escape(toks[0][:1].upper() + toks[0][1:]) + r"\b", unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode()):
                continue
        return " ".join(toks)
    return ""


def author_lookup(name: str) -> str:
    return author_lookup_result(name)[0]


def author_lookup_result(name: str) -> tuple[str, bool]:
    """Profil d'un chercheur + ses thèses, d'après OpenAlex et HAL. Aucun texte n'est généré par l'IA.
    Renvoie (réponse, trouvé). Le nom est cherché sous plusieurs formes (« El Firdoussi », « Elfirdoussi »)."""
    errors, authors, theses = {}, [], []
    seen_ids = set()
    for form in name_variants(name):
        try:
            r = _http_json(f"{OPENALEX_URL}/authors", {"search": form, "per-page": 10,
                           "select": "id,display_name,display_name_alternatives,works_count,cited_by_count,last_known_institutions,topics"}).json()
            for a in r.get("results", []):
                names = [a.get("display_name", "")] + list(a.get("display_name_alternatives") or [])
                if a.get("id") not in seen_ids and any(author_match(name, n) for n in names):  # nom vérifié (ordre, accents, particules, initiales)
                    seen_ids.add(a.get("id"))
                    authors.append(a)
        except Exception as e:
            errors["OpenAlex"] = str(e)[:100] or e.__class__.__name__
    authors = sorted(authors, key=lambda a: -(a.get("works_count") or 0))[:3]
    details = {}
    for a in authors:
        aid = str(a.get("id", "")).rsplit("/", 1)[-1]
        try:
            w = _http_json(f"{OPENALEX_URL}/works", {"filter": "authorships.author.id:" + aid, "sort": "cited_by_count:desc", "per-page": 4, "select": OA_SELECT}).json()
            details[aid] = [_oa_work(x) for x in w.get("results", [])]
        except Exception as e:
            errors["OpenAlex (travaux)"] = str(e)[:100]
    try:
        hal = _search_hal({"query": "", "author": name, "institution": "", "doc_type": "these", "year_from": 0, "year_to": 0, "sort": "relevance", "limit": 10})
        theses = [pp for pp in hal if any(author_match(name, x) for x in pp["authors"])]
    except Exception as e:
        errors["HAL"] = str(e)[:100] or e.__class__.__name__
    aids = [str(a.get("id", "")).rsplit("/", 1)[-1] for a in authors]
    if aids:  # thèses référencées par OpenAlex (type « dissertation »)
        try:
            w = _http_json(f"{OPENALEX_URL}/works", {"filter": "authorships.author.id:" + "|".join(aids) + ",type:dissertation", "per-page": 10, "select": OA_SELECT}).json()
            seen = {_fold(t["title"]) for t in theses}
            for x in w.get("results", []):
                pp = _oa_work(x)
                if _fold(pp["title"]) not in seen and any(author_match(name, a) for a in pp["authors"]):
                    pp["source"] = "OpenAlex"
                    theses.append(pp)
                    seen.add(_fold(pp["title"]))
        except Exception as e:
            errors["OpenAlex (thèses)"] = str(e)[:100]
    if not authors and not theses:
        if len(errors) >= 2:
            return ("Je n'ai pas pu joindre les bases scientifiques (" + "; ".join(f"{k} : {v}" for k, v in errors.items()) + "). Vérifiez la connexion internet puis réessayez.", False)
        return (f"Je n'ai trouvé aucun chercheur nommé « {name.title()} » dans OpenAlex ni HAL (thèses), même en essayant les variantes "
                f"d'écriture du nom ({', '.join(name_variants(name))}). Je ne donne donc aucune information sur cette personne : je n'invente rien. "
                "Vérifiez l'orthographe, ou cherchez son nom dans l'rubrique « Recherche scientifique », champ « Auteur » (Web of Science, EBSCO…).", False)
    out = [f"Voici ce que j'ai trouvé dans les bases scientifiques pour « {name} » (aucune information n'est inventée) :"]
    srcs = []
    for a in authors:
        aid = str(a.get("id", "")).rsplit("/", 1)[-1]
        inst = ", ".join(i.get("display_name", "") for i in (a.get("last_known_institutions") or [])[:2] if i.get("display_name")) or "institution non précisée"
        topics = ", ".join(t.get("display_name", "") for t in (a.get("topics") or [])[:4] if t.get("display_name"))
        out.append(f"\n**{a.get('display_name')}** — {inst}\n{a.get('works_count', '?')} travaux référencés, {a.get('cited_by_count', '?')} citations" + (f" · thèmes : {topics}" if topics else ""))
        for pp in details.get(aid, []):
            out.append(f"- {pp['title'][:120]} ({pp['year'] or 's.d.'}{', ' + pp['venue'] if pp['venue'] else ''}{', thèse' if pp['kind'] else ''})")
        srcs.append(f"OpenAlex : https://openalex.org/{aid}")
    if theses:
        out.append("\n**Thèses trouvées (HAL, OpenAlex) :**")
        for pp in theses[:6]:
            out.append(f"- {pp['title'][:120]} ({pp['year'] or 's.d.'}) — {', '.join(pp['authors'][:2])} — site : {pp['source']}")
            if pp["url"]:
                srcs.append(pp["source"] + " : " + pp["url"])
    elif authors:
        out.append("\nAucune thèse écrite par cette personne n'a été trouvée dans HAL ni dans OpenAlex (elle peut en avoir encadré, ou sa thèse n'est pas déposée en ligne).")
    if len(authors) > 1:
        out.append("\nPlusieurs chercheurs portent ce nom : vérifiez l'institution pour savoir lequel vous intéresse.")
    out.append("\n**Sources :**\n" + "\n".join("- " + x for x in srcs))
    for k, v in errors.items():
        out.append(f"({k} indisponible : {v})")
    return "\n".join(out), True


_RESEARCH_RE = re.compile(r"\b(article|articles|publication|publications|etude|etudes|litterature|travaux sur|recherche sur|recherches sur|etat de l'art|state of the art|revue de|auteurs?|chercheurs?|deja (ete )?(etudie|traite))")


def web_context(question: str) -> tuple[str, list]:
    """Quelques articles trouvés en ligne pour ancrer la réponse (OpenAlex, HAL)."""
    kws = _lead_keywords(question, 6)
    if not kws:
        return "", []
    res = search_papers({"query": " ".join(kws), "limit": 6, "sources": ["openalex", "hal"], "strict": False})
    docs = [d for d in res.get("papers", []) if len({w for w in kws} & set(_thesis_terms(d["title"] + " " + d["abstract"]))) >= min(2, len(kws))][:5]
    if not docs:
        return "", []
    txt = "\n".join(f"[{i}] ({d['source']}, {d['year'] or 's.d.'}) {d['title'][:160]} — {(d['abstract'] or 'résumé non disponible')[:420]}" for i, d in enumerate(docs, 1))
    refs = [f"[{i}] {d['title'][:110]} ({d['year'] or 's.d.'}) — site : {d['source']}" + (f" — {d['url']}" if d.get("url") else "") for i, d in enumerate(docs, 1)]
    return txt, refs


def _wants_thesis_check(text: str) -> bool:
    f = _fold(text)
    ask = bool(re.search(r"\b(piste|existe|deja (traite|etudie|trouve)|a deja ete|similaire|comme celle|trouve dans|travaux)", f))
    if "emines" in f:
        return ask or "these" in f
    return ("these" in f or "memoire" in f) and ask and bool(re.search(r"\b(mines?|ecole)\b", f))


def format_thesis_reply(res: dict) -> str:
    out = res["verdict"].strip()
    if res.get("docs") and "**Sources (" not in out:
        out += "\n\n**Travaux EMINES / UM6P les plus proches :**\n" + "\n".join(
            f"- {d['title'][:110]} ({d['kind'] or 'article'}, {d['year'] or 's.d.'}, {d['source']})" + (f" — {d['url']}" if d.get("url") else "") for d in res["docs"][:5])
    if res.get("hits") and "**Sources (" not in out:
        out += "\n\n**Thèses EMINES les plus proches :**\n" + "\n".join(f"- {h['title'][:110]} ({'article' if h.get('kind') == 'article' else 'thèse'}) — fichier : {h.get('file', h['name'])}" for h in res["hits"][:3])
    if res.get("errors"):
        out += "\n\n(Sources indisponibles : " + ", ".join(res["errors"]) + ".)"
    return out


# ---- Demande d'articles AVEC filtres dans le chat (« articles de l'UM6P publiés en 2021 ») ----
# On ne laisse pas le modèle de langage citer des articles : la vraie recherche filtrée est lancée, et sa liste est affichée telle quelle.
_ART_TRIGGER = re.compile(r"\b(articles?|publications?|papiers?|papers?|travaux|theses?|documents? scientifiques?|recherches? publiees?)\b")
_YEAR = r"((?:19|20)\d{2})"
_INST_WORDS = r"(?:universite|university|univ|ecole|institut|institute|faculte|faculty|laboratoire|centre)"
_STOP_TOPIC = set("""les des de du d la le l un une et ou a au aux en dans sur pour par avec qui que quels quelles quel quelle donne donnez moi
me trouve trouvez cherche cherchez liste listez affiche affichez montre montrez veux voudrais publie publies publiee publiees paru parus
ecrits ecrit scientifiques scientifique recents recent recentes anciens articles article publications publication papiers papier travaux these theses
universite university ecole institut faculte entre depuis avant apres annee annees stp svp merci tous toutes""".split())


def article_request(text: str) -> dict | None:
    """Reconnaît une demande d'articles avec une université et/ou des années. Renvoie les filtres, sinon None."""
    f = _fold(text)
    if not _ART_TRIGGER.search(f):
        return None
    y_from = y_to = 0
    m = re.search(r"\b(?:entre|de|from)\s+" + _YEAR + r"\s+(?:et|a|-|to|au)\s+" + _YEAR, f) or re.search(_YEAR + r"\s*[-–/]\s*" + _YEAR, f)
    if m:
        y_from, y_to = sorted((int(m.group(1)), int(m.group(2))))
    else:
        a = re.search(r"\b(?:depuis|apres|a partir de|since|after|plus recents? que)\s+(?:l'annee\s+)?" + _YEAR, f)
        b = re.search(r"\b(?:avant|jusqu'?en|jusqu'a|before|until)\s+(?:l'annee\s+)?" + _YEAR, f)
        if a:
            y_from = int(a.group(1)) + (1 if re.search(r"\b(?:apres|after)\s", a.group(0)) else 0)
        if b:
            y_to = int(b.group(1)) - (1 if re.search(r"\b(?:avant|before)\s", b.group(0)) else 0)
        if not (a or b):
            one = re.findall(r"\b" + _YEAR + r"\b", f)
            if one:
                y_from = y_to = int(one[0])
    inst = ""
    for key, name in (("emines", "EMINES"), ("um6p", "UM6P"), ("mohammed vi polytechnic", "UM6P"), ("mohammed 6 polytechnic", "UM6P"),
                      ("polytechnique mohammed vi", "UM6P"), ("universite mohammed vi polytechnique", "UM6P")):
        if re.search(r"\b" + re.escape(key) + r"\b", f):
            inst = name
            break
    if not inst:
        m = re.search(_INST_WORDS + r"\s+(?:de\s+|d'|du\s+)?([a-z0-9' -]{3,60}?)(?=\s+(?:en|sur|depuis|entre|avant|apres|publi|de\s+(?:19|20)|\d{4})\b|[,.?!]|$)", f)
        if m:
            inst = (re.search(_INST_WORDS, m.group(0)).group(0) + " " + m.group(1).strip()).strip().title().replace("Universite", "Université")
    if not (inst or y_from or y_to):
        return None  # pas de filtre : la réponse normale (avec les articles trouvés en ligne) suffit
    return {"query": _topic_of(f, inst), "institution": inst, "year_from": y_from, "year_to": y_to}


def _topic_of(f: str, inst: str = "") -> str:
    """Sujet d'une demande d'articles : ce qui suit « sur », « concernant »…, sans les filtres ni les mots de liaison."""
    topic = ""
    m = re.search(r"\b(?:sur|about|concernant|portant sur|traitant de|dans le domaine (?:de|du|des)|en matiere de|on)\s+(?:le |la |les |l')?(.+)$", f)
    if m:
        topic = m.group(1)
        topic = re.split(r"\b(?:en|depuis|entre|avant|apres|publi\w*|de l'|a l'|chez|par)\b\s*(?:" + _YEAR + r"|l'|universite|um6p|emines|" + _INST_WORDS + r")", topic)[0]
    return " ".join(w for w in re.findall(r"[a-z0-9-]+", topic) if w not in _STOP_TOPIC and not re.fullmatch(r"(?:19|20)\d{2}", w)
                    and w not in _fold(inst).split())


_LIST_OBJ = re.compile(r"\b(?:des|quelques|les|plusieurs|meilleurs?|derniers?|nouveaux|\d+)\s+(?:\w+\s+)?(?:articles?|publications?|papiers?|papers?|travaux|references?|theses?)\b"
                       r"|\b(?:articles?|publications?|papiers?|papers?|references?|theses?|travaux)\s+(?:scientifiques?\s+|recents?\s+)?"
                       r"(?:sur|concernant|a propos|portant|traitant|dans le domaine|en lien|lies?|de l'universite|de l'um6p|publies?|parus?)\b")


def wants_article_list(text: str) -> bool:
    """Le message demande une LISTE d'articles (« donne-moi des articles sur l'hydrogène vert »)."""
    f = _fold(text)
    if "emines" in f and re.search(r"\btheses?\b", f):
        return False   # « thèses EMINES sur… » : vérification de piste, traitée ailleurs
    if re.search(r"\b(?:cet|ce|cette|mon|ma|mes|ces)\s+(?:article|document|pdf|these|fichier)s?\b", f):
        return False   # question sur un document joint
    return bool(_LIST_OBJ.search(f) or article_request(text))


def article_redirect(text: str) -> tuple[str, dict]:
    """Demande d'articles dans le chat : on oriente vers « Recherche scientifique » (vraie recherche vérifiée), sans aucune liste
    écrite par le modèle. Renvoie (message, champs à pré-remplir)."""
    f = _fold(text)
    req = dict(article_request(text) or {"query": _topic_of(f), "institution": "", "year_from": 0, "year_to": 0})
    keep = set(req["query"].split())   # le sujet avec ses accents, tel que l'utilisateur l'a écrit (« hydrogène vert »)
    words = [w for w in re.findall(r"[0-9A-Za-zÀ-ÿ-]+", re.sub(r"\b[ldjcsnmqt]['’]", " ", text, flags=re.I)) if _fold(w) in keep]
    req["query"] = " ".join(dict.fromkeys(words)) or req["query"]
    sujet = f" « {req['query']} »" if req["query"] else ""
    lines = ["Pour obtenir des articles **vérifiés**, allez dans la rubrique **Recherche scientifique** (menu à gauche) :", "",
             f"- tapez le sujet{sujet} dans le champ « Sujet » ;"]
    if req["institution"] or req["year_from"] or req["year_to"]:
        filt = [x for x in (req["institution"], f"années {req['year_from'] or '…'} à {req['year_to'] or '…'}" if (req["year_from"] or req["year_to"]) else "") if x]
        lines.append("- ajoutez les filtres : " + ", ".join(filt) + " ;")
    lines += ["- choisissez les sources (OpenAlex, HAL, Web of Science, EBSCO…) ;", "- cliquez sur « Rechercher ».", "",
              "Je ne donne pas de liste d'articles dans le chat : ainsi, aucun article n'est inventé. "
              "Le bouton ci-dessous ouvre la rubrique avec le sujet déjà écrit."]
    return "\n".join(lines), {"query": req["query"], "institution": req["institution"], "year_from": req["year_from"] or "", "year_to": req["year_to"] or ""}


def article_reply(req: dict) -> str:
    """Lance la VRAIE recherche filtrée et affiche la liste vérifiée (aucun texte inventé par le modèle)."""
    res = search_papers({"query": req["query"], "institution": req["institution"], "year_from": req["year_from"] or "",
                         "year_to": req["year_to"] or "", "limit": 15})
    flt = []
    if req["institution"]:
        flt.append(f"université « {req['institution']} »")
    if req["year_from"] and req["year_to"]:
        flt.append(f"année {req['year_from']}" if req["year_from"] == req["year_to"] else f"années {req['year_from']} à {req['year_to']}")
    elif req["year_from"]:
        flt.append(f"depuis {req['year_from']}")
    elif req["year_to"]:
        flt.append(f"jusqu'en {req['year_to']}")
    if req["query"]:
        flt.append(f"sujet « {req['query']} »")
    papers = res.get("papers", [])[:10]
    head = "**Recherche d'articles** — filtres : " + ", ".join(flt) + "."
    if res.get("error"):   # nom d'université incorrect (ou inconnu) : on le dit, sans aucun résultat
        return head + "\n\n⚠️ " + res["error"] + "\n\nAucun article n'est affiché : je n'en invente aucun."
    if not papers:
        return (head + ("\n\n" + "\n".join("_" + n + "_" for n in res.get("notes", [])) if res.get("notes") else "") + "\n\nAucun article vérifié ne correspond à ces filtres dans les bases interrogées (" + ", ".join(res.get("sources", [])) + "). "
                "Je n'en invente aucun. Essayez une période plus large, ou l'rubrique « Recherche scientifique » pour choisir d'autres bases.")
    out = [head, "Chaque article ci-dessous a été vérifié un par un : " + " et ".join(
        x for x in ("son affiliation correspond à l'université" if req["institution"] else "",
                    "son année est dans la période demandée" if (req["year_from"] or req["year_to"]) else "") if x) + ".", ""]
    for i, p in enumerate(papers, 1):
        link = ("https://doi.org/" + p["doi"]) if p.get("doi") else (p.get("url") or "")
        auth = ", ".join(p["authors"][:3]) + (" et al." if len(p["authors"]) > 3 else "")
        out.append(f"{i}. **{p['title']}** ({p['year'] or 's.d.'}) — {auth or 'auteurs non précisés'} — site : {p['source']}" + (f" — {link}" if link else ""))
    out += ["", *("_" + n + "_" for n in res.get("notes", []))] if res.get("notes") else []
    out.append("\nPour trier ces résultats ou en voir plus : rubrique « Recherche scientifique ».")
    return "\n".join(out)
