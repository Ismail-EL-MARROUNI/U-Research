"""Fonctionnalités 1 à 4 : résumé, revue scientifique, revue de littérature et comparaison de thèses (découpage du texte + appels à l'IA)."""

import os
import re
import sys

from prompts import (
    COMPARE_PROMPT, FICHE_FIELDS, FICHE_PROMPT, FINAL_PROMPT, IDENTITY_PROMPT, LIMITES_PROMPT,
    LIT_FINAL_PROMPT, LIT_NOTES_PROMPT, MAX_THESES, PARTIAL_PROMPT, REVIEW_FINAL_PROMPT, REVIEW_NOTES_PROMPT,
    SUJET_PROMPT, strip_grades,
)
from moteur_ia import _check_cancel, call_qwen, chunk_chars, get_engine
from lecture_pdf import extract_text_from_pdf, fetch_thesis_from_database


# --------------------------------------------------------------------------
# 4. Résumé (avec découpage pour les longues thèses)
# --------------------------------------------------------------------------
def split_text(text: str, max_chars: int) -> list[str]:
    """Découpe en morceaux d'au plus max_chars, en coupant aux fins de paragraphes."""
    chunks, current = [], ""
    for para in text.split("\n"):
        while len(para) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(para[:max_chars])
            para = para[max_chars:]
        if len(current) + len(para) + 1 > max_chars and current:
            chunks.append(current)
            current = ""
        current += para + "\n"
    if current.strip():
        chunks.append(current)
    return chunks


FULL_MODE = False  # True = lire la thèse en entier (beaucoup plus long) ; False = analyse rapide
FAST_CHUNKS = int(os.getenv("QWEN_FAST_CHUNKS", "5") or 5)  # nombre de passages lus en analyse rapide
_fast_info: list = []  # (passages lus, passages au total) quand une sélection a été faite

_KEYWORDS = {
    "resume": ["resume", "abstract", "introduction", "problematique", "objectif", "methodolog", "methode",
               "resultat", "discussion", "conclusion", "contribution", "limite", "perspective", "hypothese"],
    "litterature": ["etat de l'art", "revue de la litterature", "litterature", "et al", "selon", "auteurs",
                    "travaux", "etude de", "cadre theorique", "bibliographie", "references"],
}
_KEYWORDS["revue"] = _KEYWORDS["resume"] + ["limite", "validite", "echantillon", "donnees", "modele", "simulation"]


def _plain(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def strip_references(text: str) -> str:
    """Retire la bibliographie finale (inutile pour résumer, et elle consomme beaucoup de temps)."""
    cut = None
    for m in re.finditer(r"\n[ \t]*(bibliographie|r[ée]f[ée]rences( bibliographiques)?|references|bibliography)[ \t]*\n",
                         text, flags=re.I):
        if m.start() > 0.6 * len(text):
            cut = m.start()
    return text[:cut] if cut else text


def select_chunks(text: str, kind: str) -> list[str]:
    """Analyse rapide : début + fin + les passages les plus riches (méthode, résultats, conclusion...)."""
    max_chars = chunk_chars()
    if kind != "litterature":
        text = strip_references(text)
    chunks = split_text(text, max_chars)
    n_keep = min(FAST_CHUNKS, 4) if get_engine() == "local" else FAST_CHUNKS
    if FULL_MODE or len(chunks) <= n_keep:
        return chunks
    words = _KEYWORDS.get(kind, _KEYWORDS["resume"])
    scores = []
    for i, c in enumerate(chunks[1:-1], 1):
        p = _plain(c)
        scores.append((sum(p.count(w) for w in words) / max(len(c), 1), -i, i))
    best = [i for _, _, i in sorted(scores, reverse=True)[: max(n_keep - 2, 0)]]
    picked = sorted({0, len(chunks) - 1, *best})
    _fast_info.append((len(picked), len(chunks)))
    print(f"Analyse rapide : {len(picked)} passages clés lus sur {len(chunks)} "
          f"(pour tout lire, demandez l'analyse complète).", file=sys.stderr)
    return [chunks[i] for i in picked]


def _fast_note() -> str:
    """Phrase ajoutée en bas du résultat quand seule une partie du texte a été lue."""
    if not _fast_info:
        return ""
    _fast_info.clear()
    return ""  # plus de commentaire sur la lecture rapide en bas des résultats


def summarize_text(text: str, partial_prompt: str = PARTIAL_PROMPT,
                   final_prompt: str = FINAL_PROMPT, _depth: int = 0, kind: str = "resume") -> str:
    """Texte court : un seul appel. Texte long : notes sur chaque morceau, puis synthèse finale."""
    max_chars = chunk_chars()
    chunks = select_chunks(text, kind) if _depth == 0 else split_text(text, max_chars)
    if len(chunks) == 1:
        return call_qwen(final_prompt.format(text=chunks[0]))
    if get_engine() == "local" and not FULL_MODE and _depth == 0:
        # Modèle sur l'ordinateur : UN SEUL appel sur les passages clés (au lieu d'un appel par morceau + une synthèse).
        # C'est 3 à 4 fois plus rapide ; l'analyse complète garde la lecture morceau par morceau.
        budget = 5500  # moins de texte à lire = moins d'attente sur un PC
        per = max(budget // len(chunks), 1500)
        print(f"Mode rapide sur ordinateur : lecture de {len(chunks)} passages clés en une seule fois...", file=sys.stderr)
        words = {"resume": 300, "revue": 420, "litterature": 350}.get(kind, 300)
        return call_qwen(final_prompt.format(text="\n\n[...]\n\n".join(c[:per] for c in chunks))
                         + f"\n\n(Sois concis : {words} mots au maximum.)", max_tokens=int(words * 2.2))

    print(f"Thèse longue : {len(chunks)} morceaux à analyser (patience)...", file=sys.stderr)
    partials = []
    for i, chunk in enumerate(chunks, 1):
        _check_cancel()
        print(f"  morceau {i}/{len(chunks)}", file=sys.stderr)
        partials.append(call_qwen(partial_prompt.format(text=chunk), max_tokens=450))

    combined = "\n\n".join(partials)
    if len(combined) > max_chars and _depth < 4 and len(combined) < len(text):
        # les notes sont encore trop longues : on les condense un niveau de plus
        return summarize_text(combined, partial_prompt, final_prompt, _depth + 1, kind)
    return call_qwen(final_prompt.format(text=combined[: max_chars * 2]))


def load_thesis_text(pdf_path: str | None = None, thesis_id: str | None = None) -> str:
    """Texte de la thèse, quelle que soit la source (PDF de l'utilisateur ou base EMINES)."""
    if pdf_path:
        return extract_text_from_pdf(pdf_path)
    if thesis_id:
        return fetch_thesis_from_database(thesis_id)
    raise ValueError("Fournir un PDF ou un identifiant de thèse.")


def summarize_thesis(pdf_path: str | None = None, thesis_id: str | None = None) -> str:
    """Fonctionnalité 1 : résumé structuré de la thèse."""
    _fast_info.clear()
    return summarize_text(load_thesis_text(pdf_path, thesis_id), kind="resume") + _fast_note()


def check_numbers(answer: str, source: str) -> str:
    """Vérifie que les chiffres cités dans la revue figurent bien dans la thèse (contrôle fait par le programme)."""
    src = re.sub(r"[\s\u00a0\u202f]", "", source).replace(",", ".")
    bad = []
    for m in re.finditer(r"(?<![\w/.])\d[\d\s\u00a0.,]*\d(?:\s?%)?|(?<![\w/.])\d(?:\s?%)", answer):
        tok = re.sub(r"[\s\u00a0\u202f%]", "", m.group(0)).replace(",", ".").strip(".")
        if not tok or len(tok) < 2 or re.fullmatch(r"(19|20)\d\d", tok) or tok in ("10", "100"):
            continue  # années et nombres triviaux : non contrôlés
        if tok not in src and tok not in bad:
            bad.append(tok)
    if not bad:
        return ""
    return ("\n\n---\nContrôle des chiffres : " + ", ".join(bad[:8]) + " ne se retrouve pas tel quel dans le texte lu "
            "(il peut venir d'un passage non lu ou d'une reformulation) : à vérifier dans la thèse avant de l'utiliser.")


_ID_FIELDS = ["Titre", "Auteurs", "Établissement", "Année", "Type de document"]


def thesis_identity(text: str) -> dict:
    """Identité du document lue sur la page de garde : le modèle recopie, le programme vérifie que tout figure bien dans le texte."""
    head = re.sub(r"[ \t\u00a0]+", " ", text[:4500])
    head = re.sub(r"\n\s*\n+", "\n", head).strip()
    raw = ""
    try:
        raw = call_qwen(IDENTITY_PROMPT.format(text=head), max_tokens=200)
    except Exception as e:
        if "annul" in str(e).lower():
            raise
    pat = re.compile(r"^[\s>*#\-•\d.)]*\**\s*(" + "|".join(map(re.escape, _ID_FIELDS)) + r")\s*\**\s*:\s*\**\s*(.*)$", re.I)
    got = {}
    for line in raw.splitlines():
        m = pat.match(line)
        if m:
            key = next(k for k in _ID_FIELDS if k.lower() == m.group(1).lower())
            got[key] = m.group(2).strip(" *\"«»")
    norm = lambda t: re.sub(r"[^a-z0-9 ]", " ", re.sub(r"[àâä]", "a", re.sub(r"[éèêë]", "e", re.sub(r"[îï]", "i", re.sub(r"[ôö]", "o", re.sub(r"[ùûü]", "u", t.lower()))))))
    nh = " " + norm(head) + " "
    out = {}
    for k in _ID_FIELDS:
        v = got.get(k, "")
        if not v or v.lower().rstrip(".") in ("non précisé", "non precise", "n/a", "-"):
            out[k] = ""
            continue
        if k == "Type de document":
            out[k] = v
            continue
        words = [w for w in norm(v).split() if len(w) >= 3]
        found = sum(1 for w in words if " " + w + " " in nh or w in nh)
        out[k] = v if words and found / len(words) >= 0.7 else ""   # absent du texte : on n'invente pas
    if not out["Année"]:
        years = re.findall(r"(?<!\d)(19[89]\d|20[0-4]\d)(?!\d)", head)
        if years:
            out["Année"] = max(set(years), key=lambda y: (years.count(y), y))
    if not out["Type de document"]:
        m = re.search(r"th[èe]se de doctorat|th[èe]se|m[ée]moire de (?:master|fin d.[ée]tudes)|projet de fin d.[ée]tudes|article", head, re.I)
        if m:
            out["Type de document"] = m.group(0).capitalize()
    if not out["Établissement"]:
        m = re.search(r"(?:universit[ée]|[ée]cole|facult[ée]|institut)[^\n]{3,80}", head, re.I)
        if m:
            out["Établissement"] = m.group(0).strip(" ,.-")
    return {k: (v or "Non précisé") for k, v in out.items()}


def identity_block(ident: dict) -> str:
    return "\n".join(f"- {k} : {ident.get(k, 'Non précisé')}" for k in _ID_FIELDS)


_ID_LINE = re.compile(r"^[\s>*#\-•]*\**\s*(?:titre|auteurs?|établissement|etablissement|année|annee|type de document)\s*\**\s*:", re.I)


def apply_identity(review: str, ident: dict) -> str:
    """Une seule fiche d'identité, en tête : on retire toute fiche ou ligne d'identité écrite par le modèle, puis on ajoute la bonne."""
    out, skipping = [], False
    for line in review.splitlines():
        if re.search(r"fiche d.identit", line, re.I):
            skipping = True            # titre de la rubrique écrite par le modèle : on saute tout son contenu
            continue
        if skipping and line.strip() and not _ID_LINE.match(line):
            skipping = False           # première ligne qui n'est plus une ligne d'identité : la rubrique suivante commence
        if (skipping and not line.strip()) or _ID_LINE.match(line):
            continue
        out.append(line)
    body = re.sub(r"^\s*\n+", "", "\n".join(out)).rstrip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    return "1. Fiche d'identité\n" + identity_block(ident) + "\n\n" + body


def review_thesis(pdf_path: str | None = None, thesis_id: str | None = None) -> str:
    """Fonctionnalité 2 : revue scientifique qualitative (fiches d'extraction par passage, puis synthèse), sans aucune note."""
    _fast_info.clear()
    text = load_thesis_text(pdf_path, thesis_id)
    ident = thesis_identity(text)
    idb = identity_block(ident)
    chunks = select_chunks(text, "revue")
    if len(chunks) == 1:
        review = call_qwen(REVIEW_FINAL_PROMPT.format(text=chunks[0][:7000]), max_tokens=950)
    else:
        print(f"Revue scientifique : lecture de {len(chunks)} passages clés, un par un...", file=sys.stderr)
        fiches = []
        for i, chunk in enumerate(chunks, 1):
            _check_cancel()
            print(f"  passage {i}/{len(chunks)}", file=sys.stderr)
            fiches.append(f"[Passage {i}]\n" + call_qwen(REVIEW_NOTES_PROMPT.format(text=chunk[:4500]), max_tokens=260))
        review = call_qwen(REVIEW_FINAL_PROMPT.format(text="\n\n".join(fiches)), max_tokens=950)
    review = apply_identity(strip_grades(review), ident)
    return review + check_numbers(review, text) + _fast_note()


def literature_review_thesis(pdf_path: str | None = None, thesis_id: str | None = None) -> str:
    """Fonctionnalité 3 : revue de littérature construite à partir des travaux cités dans la thèse."""
    _fast_info.clear()
    return summarize_text(load_thesis_text(pdf_path, thesis_id), LIT_NOTES_PROMPT, LIT_FINAL_PROMPT,
                          kind="litterature") + _fast_note()


_LIMIT_WORDS = re.compile(r"limit(?:e|es|ation|ations|é|ée|és)\b|limitations?\b|limits? of|perspectives?\b|travaux futurs|recherches futures|future work|"
                          r"pistes? (?:de|d.)\s*(?:recherche|am[ée]lioration)|difficult[ée]s?\b|n.a pas pu|ne permet pas|hypoth[èe]ses? simplificatrices?|"
                          r"restreint|manque de donn[ée]es|cas d.[ée]tude unique", re.I)


def thesis_subject(text: str, ident: dict) -> str:
    """Sujet précis : une phrase tirée de la page de garde, du résumé et de l'introduction (et non d'un passage au hasard)."""
    head = re.sub(r"\n\s*\n+", "\n", text[:6500]).strip()
    try:
        out = call_qwen(SUJET_PROMPT.format(text=head), max_tokens=110)
    except Exception as e:
        if "annul" in str(e).lower() or "arrêtée" in str(e).lower():
            raise
        out = ""
    out = re.sub(r"\s+", " ", out).strip(" *\"«»-•")
    out = re.sub(r"^(?:sujet|phrase)\s*:\s*", "", out, flags=re.I)
    if len(out.split()) < 5:                  # repli : le titre lu sur la page de garde
        t = ident.get("Titre", "")
        return t if t and t != "Non précisé" else ""
    return out


def thesis_limits(text: str) -> str:
    """Limites reconnues par l'auteur : on cherche les passages qui en parlent (conclusion, perspectives), puis on les résume."""
    body = strip_references(text)
    spots, last = [], -10_000
    for m in _LIMIT_WORDS.finditer(body):
        if m.start() - last > 900:
            spots.append(m.start()); last = m.start()
    if not spots:
        return "Non mentionnées explicitement par l'auteur"
    spots = sorted(spots, key=lambda p: -p)[:4][::-1]    # de préférence près de la fin (conclusion, perspectives)
    passages = "\n---\n".join(body[max(0, p - 350): p + 750].strip() for p in spots)
    try:
        out = call_qwen(LIMITES_PROMPT.format(text=passages[:4200]), max_tokens=130)
    except Exception as e:
        if "annul" in str(e).lower() or "arrêtée" in str(e).lower():
            raise
        return "Non mentionnées explicitement par l'auteur"
    out = re.sub(r"\s+", " ", out).strip(" *\"«»-•")
    out = re.sub(r"^(?:limites?)\s*:\s*", "", out, flags=re.I)
    return out if len(out.split()) >= 3 else "Non mentionnées explicitement par l'auteur"


def parse_fiche(text: str) -> dict:
    """Découpe une fiche « Intitulé : valeur » en champs (tolère le gras, les puces et les numéros)."""
    names = [k for k, _ in FICHE_FIELDS]
    pat = re.compile(r"^[\s>*#\-•\d.)]*\**\s*(" + "|".join(map(re.escape, names)) + r")\s*\**\s*:\s*\**\s*(.*)$", re.I)
    out, cur = {}, None
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            cur = next(k for k in names if k.lower() == m.group(1).lower())
            out[cur] = m.group(2).strip()
        elif cur and line.strip():
            out[cur] += " " + line.strip()
    return out


def _cell(value: str, limit: int = 260) -> str:
    value = re.sub(r"\s+", " ", (value or "").replace("|", "/")).strip(" *")
    if not value or value.lower().rstrip(".") in ("non précisé", "non precise", "n/a", "-"):
        return "Non précisé"
    return value if len(value) <= limit else value[:limit].rsplit(" ", 1)[0] + "…"


def _short_name(name: str, limit: int = 34) -> str:
    name = re.sub(r"[_\-]+", " ", name).strip()
    return name if len(name) <= limit else name[:limit].rsplit(" ", 1)[0] + "…"


def comparison_table(names: list[str], fiches: list[dict], idents: list[dict] | None = None) -> str:
    """Tableau Markdown : une ligne par critère, une colonne par thèse (construit par le programme, donc toujours bien rangé)."""
    head = "| Critère | " + " | ".join(f"**Thèse {i}** — {_short_name(n)}" for i, n in enumerate(names, 1)) + " |"
    sep = "|---|" + "---|" * len(names)
    rows = [head, sep]
    if idents:
        for key, label in (("Titre", "Titre"), ("Auteurs", "Auteur(s)"), ("Établissement", "Établissement"), ("Année", "Année")):
            rows.append(f"| **{label}** | " + " | ".join(_cell(i.get(key, "")) for i in idents) + " |")
    for key, label in FICHE_FIELDS:
        rows.append(f"| **{label}** | " + " | ".join(_cell(f.get(key, "")) for f in fiches) + " |")
    return "\n".join(rows)


def common_keywords(fiches: list[dict]) -> list[str]:
    sets = []
    for f in fiches:
        words = {_plain(w).strip(" .;:*") for w in re.split(r"[,;]", f.get("Mots-clés", "")) if len(w.strip()) > 2}
        sets.append(words - {"non precise"})
    if not sets or any(not s for s in sets):
        return []
    return sorted(set.intersection(*sets))


def compare_theses(pdf_paths: list[str]) -> str:
    """Fonctionnalité 4 : compare plusieurs thèses (tableau comparatif bien rangé + analyse courte)."""
    if len(pdf_paths) < 2:
        raise ValueError("Il faut choisir au moins 2 thèses pour les comparer.")
    if len(pdf_paths) > MAX_THESES:
        raise ValueError(f"Maximum {MAX_THESES} thèses à la fois.")
    names, raws, fiches, idents = [], [], [], []
    for i, path in enumerate(pdf_paths, 1):
        name = os.path.splitext(os.path.basename(path))[0]
        print(f"Lecture de la thèse {i}/{len(pdf_paths)} : {name}", file=sys.stderr)
        try:
            full = extract_text_from_pdf(path)
        except ValueError as e:  # message simple (scan, mot de passe, fichier abîmé) : on précise quel document
            raise ValueError(f"« {name} » : {e}") from None
        idents.append(thesis_identity(full))
        raw = summarize_text(full, PARTIAL_PROMPT, FICHE_PROMPT)
        _fast_info.clear()
        fiche = parse_fiche(raw)
        if len(fiche) < 3:  # le modèle n'a pas respecté le format : on garde son texte tel quel dans la case « Problématique »
            fiche = {"Problématique": re.sub(r"\s+", " ", raw).strip()}
        print("  sujet et limites de cette thèse...", file=sys.stderr)
        _check_cancel()
        sujet = thesis_subject(full, idents[-1])
        if sujet:
            fiche["Sujet"] = sujet
        _check_cancel()
        fiche["Limites"] = thesis_limits(full)
        names.append(name)
        raws.append(raw)
        fiches.append(fiche)
    table = comparison_table(names, fiches, idents)
    common = common_keywords(fiches)
    kw = (", ".join(common) if common else "aucun mot-clé identique n'apparaît dans toutes les fiches")
    print("Rédaction de l'analyse comparative...", file=sys.stderr)
    fiche_txt = "\n\n".join(f"### Thèse {i} : {_short_name(n)}\n" + "\n".join(f"{k} : {_cell(f.get(k, ''), 400)}" for k, _ in FICHE_FIELDS)
                             for i, (n, f) in enumerate(zip(names, fiches), 1))
    analysis = strip_grades(call_qwen(COMPARE_PROMPT.format(n=len(names), fiches=fiche_txt), max_tokens=520))
    return (f"# Comparaison de {len(names)} thèses\n\n## Tableau comparatif\n\n{table}\n\n"
            f"**Mots-clés communs :** {kw}\n\n## Analyse comparative\n\n{analysis}")


TASKS = {
    "resume": {"function": summarize_thesis, "title": "RÉSUMÉ", "suffix": "_resume.txt"},
    "revue": {"function": review_thesis, "title": "REVUE SCIENTIFIQUE", "suffix": "_revue.txt"},
    "litterature": {"function": literature_review_thesis, "title": "REVUE DE LITTÉRATURE",
                    "suffix": "_revue_litterature.txt"},
    "comparaison": {"function": None, "title": "COMPARAISON DE THÈSES", "suffix": "_comparaison.txt"},
}


def choose_task() -> str | None:
    """Fenêtre avec deux boutons : résumé ou revue scientifique (repli : question au terminal)."""
    try:
        import tkinter as tk

        choice = {"value": None}
        root = tk.Tk()
        root.title("Agent de veille scientifique EMINES")
        root.attributes("-topmost", True)

        def pick(value):
            choice["value"] = value
            root.destroy()

        tk.Label(root, text="Que voulez-vous faire ?", font=("Arial", 13), padx=30, pady=15).pack()
        tk.Button(root, text="1 - Résumer une thèse", width=44, pady=8,
                  command=lambda: pick("resume")).pack(padx=30, pady=5)
        tk.Button(root, text="2 - Rédiger la revue scientifique d'une thèse", width=44, pady=8,
                  command=lambda: pick("revue")).pack(padx=30, pady=5)
        tk.Button(root, text="3 - Rédiger la revue de littérature (travaux cités)", width=44, pady=8,
                  command=lambda: pick("litterature")).pack(padx=30, pady=5)
        tk.Button(root, text="4 - Comparer plusieurs thèses", width=44, pady=8,
                  command=lambda: pick("comparaison")).pack(padx=30, pady=(5, 20))
        root.mainloop()
        return choice["value"]
    except Exception:
        answer = input("Que faire ?  1 = résumé, 2 = revue scientifique, 3 = revue de littérature, "
                       "4 = comparaison : ").strip()
        return {"1": "resume", "2": "revue", "3": "litterature", "4": "comparaison"}.get(answer)
