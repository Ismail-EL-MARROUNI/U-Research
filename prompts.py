"""Consignes (prompts) envoyées à l'IA pour chaque tâche : résumé, revue scientifique, revue de littérature, fiche, comparaison."""

import re



MIN_TEXT_CHARS = 200  # en dessous, on considère que le PDF est un scan (sans texte)

SYSTEM_PROMPT = (
    "Tu es un assistant de veille scientifique pour des chercheurs de l'EMINES. "
    "Tu résumes et analyses fidèlement des thèses et articles, sans inventer "
    "d'information absente du texte. Tu écris TOUJOURS en français, même si le document est rédigé en "
    "anglais ou dans une autre langue (tu peux garder entre parenthèses les termes techniques d'origine). "
    "Tu écris directement le résultat final, sans préambule, sans brouillon et sans expliquer ta démarche."
)
FR_REMINDER = "\n\n(Rédige directement le résultat final en français, même si le texte ci-dessus est en anglais : pas de brouillon ni de réflexion à voix haute.)"

FINAL_PROMPT = """Voici le texte (ou les résumés partiels) d'une thèse.
Rédige un résumé structuré en français avec exactement ces rubriques :
1. Problématique
2. Objectifs
3. Méthodologie
4. Principaux résultats
5. Contributions
6. Limites mentionnées
7. Mots-clés (5 à 8)

Si une rubrique n'apparaît pas dans le texte, écris « Non précisé ».

TEXTE :
{text}"""

PARTIAL_PROMPT = """Voici un extrait d'une thèse. Résume-le en français, en 200 mots maximum,
en conservant les éléments importants : problématique, méthodes, données, résultats chiffrés,
conclusions. N'invente rien.

EXTRAIT :
{text}"""


REVIEW_NOTES_PROMPT = """Voici un extrait d'une thèse. Remplis cette FICHE D'EXTRACTION en français, une ligne par
champ, avec UNIQUEMENT ce qui figure dans l'extrait. Si une information est absente, écris « Non précisé ».
Recopie les chiffres, noms et termes techniques exactement comme dans le texte. Ne donne ni note, ni score,
ni jugement chiffré.

Problématique :
Objectifs et hypothèses :
Travaux antérieurs cités et positionnement :
Méthode :
Données (nature et taille) :
Résultats (chiffres exacts) :
Discussion et conclusions :
Limites reconnues par l'auteur :
Clarté de la rédaction (un constat factuel) :

EXTRAIT :
{text}"""

IDENTITY_PROMPT = """Voici le début d'un document (page de garde et premières pages d'une thèse ou d'un article).
Recopie l'identité du document EXACTEMENT comme elle est écrite, sans la reformuler ni la corriger.
Réponds uniquement avec ces 5 lignes :

Titre :
Auteurs :
Établissement :
Année :
Type de document :

Règles : « Titre » = le titre complet de la thèse tel qu'il est écrit sur la page de garde (pas le nom de
l'université, pas « Thèse de doctorat »). « Auteurs » = la ou les personnes qui ont écrit la thèse
(pas le jury, pas les encadrants ; les directeurs de thèse ne sont pas des auteurs). « Établissement » =
université, école ou laboratoire. « Année » = année de soutenance ou de publication. « Type de document » =
thèse de doctorat, mémoire de master, article, etc. Si une information est vraiment absente, écris « Non précisé ».

DÉBUT DU DOCUMENT :
{text}"""

REVIEW_FINAL_PROMPT = """Voici le texte (ou les fiches d'extraction) d'une thèse ou d'un article.
Rédige sa REVUE SCIENTIFIQUE qualitative, en français, comme le ferait un relecteur attentif.
Tu analyses le document sans donner d'ordres à la personne qui lit et sans t'adresser aux auteurs
(jamais « vous devez », « je dois »). Parle à la troisième personne (« l'étude », « les auteurs »).

INTERDIT : aucune note, aucun score, aucune étoile, aucun pourcentage d'évaluation, aucun classement,
aucune moyenne, aucun « N/5 », « /10 » ou « /20 ». Tu décris et tu justifies, tu ne notes pas.

La fiche d'identité (titre, auteurs, établissement, année) est ajoutée automatiquement par le programme :
NE L'ÉCRIS PAS et ne répète nulle part le titre, les auteurs, l'établissement ou l'année.
Commence directement par « 2. Synthèse » et utilise exactement ces titres :

2. Synthèse (5 lignes maximum)
3. Analyse critique
Un paragraphe de 2 à 3 phrases pour chacun de ces aspects, avec à chaque fois la preuve tirée du texte
(un chiffre, un nom de méthode, une courte expression recopiée) :
- Pertinence et originalité du sujet
- Problématique et objectifs
- État de l'art
- Méthodologie et données
- Résultats
- Rédaction et structure
4. Points forts (3 à 5, factuels, chacun appuyé sur un élément du texte)
5. Points faibles et limites (3 à 5, factuels, chacun appuyé sur un élément du texte)
6. Pistes d'amélioration (3 à 5 phrases impersonnelles, par exemple « Une validation sur un autre
jeu de données renforcerait les conclusions. »)
7. Conclusion (une phrase neutre qui résume l'essentiel, sans note ni appréciation globale chiffrée)

Règles de précision : n'utilise que ce qui figure dans le texte ; si une information est absente, écris
« Non précisé » plutôt que de deviner ; ne cite que des travaux mentionnés dans le texte ; recopie les
chiffres tels quels et n'en invente aucun ; ne mélange pas les informations de deux passages différents.

TEXTE :
{text}"""


_GRADE_TOKEN = re.compile(r"(?:(?<=:)|(?<=\()|(?<=—)|(?<=–)|(?<=\bnote ))\s*\d+(?:[.,]\d+)?\s*/\s*(?:5|10|20|100)\b(?!\s*/\s*\d)\)?\s*[—–:-]?\s*", re.I)


def score_review(text: str) -> str:
    """Aucune note globale n'est calculée : l'agent ne note rien."""
    return ""


def strip_grades(text: str) -> str:
    """Filet de sécurité : retire toute note (« 4/5 », « note globale », étoiles, « N/A ») qui aurait échappé au modèle."""
    out = []
    for line in text.splitlines():
        if re.search(r"note globale|moyenne des crit|évaluation chiffrée|evaluation chiffree", line, re.I):
            continue
        line = re.sub(r"\(\s*\d+(?:[.,]\d+)?\s*/\s*(?:5|10|20|100)\s*\)", "", line)
        line = _GRADE_TOKEN.sub(" ", line)
        line = re.sub(r"[★☆⭐]+", "", line)
        if re.fullmatch(r"\W*(?:note|score|total)\s*:?\s*", line, re.I):
            continue
        line = re.sub(r"(:\s*)N/A\s*[—–-]?\s*", r"\1", line)
        out.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


LIT_NOTES_PROMPT = """Voici un extrait d'une thèse. Prends des notes en français (250 mots maximum)
pour préparer une REVUE DE LITTÉRATURE. Relève uniquement ce qui figure dans l'extrait : les
travaux, auteurs, années et courants théoriques cités, ce que chacun apporte, les définitions
et concepts utilisés, les points d'accord ou de désaccord entre travaux, et les manques
(lacunes) que l'auteur identifie. N'invente aucun auteur, aucune année, aucune référence.

EXTRAIT :
{text}"""

LIT_FINAL_PROMPT = """Voici le texte (ou les notes de lecture) d'une thèse.
Rédige une REVUE DE LITTÉRATURE sur le sujet de cette thèse, en français, dans un style académique
clair, en paragraphes rédigés (800 à 1200 mots), à partir UNIQUEMENT des travaux et courants
cités dans le texte, avec ces titres :

1. Introduction (sujet et enjeux)
2. Concepts et définitions clés
3. Principaux courants et travaux, regroupés par thème
4. Comparaison : points de convergence et de divergence
5. Lacunes et questions ouvertes
6. Conclusion et pistes de recherche

Règles : cite un auteur ou une année seulement s'ils figurent dans le texte ; n'invente aucune
référence ; si le texte cite peu de travaux, dis-le clairement ; écris « Non précisé » quand
l'information manque. Termine par la liste des références effectivement citées dans le texte.

TEXTE :
{text}"""


FICHE_PROMPT = """Voici le texte (ou des notes) d'une thèse. Remplis sa FICHE en français : une ligne par champ,
30 mots maximum par champ, avec UNIQUEMENT ce qui figure dans le texte (écris « Non précisé » si l'information
est absente). Respecte exactement ces intitulés, sans rien ajouter avant ni après :

Sujet :
Problématique :
Méthode :
Données :
Résultats :
Limites :
Mots-clés : (5 à 8 mots séparés par des virgules)

TEXTE :
{text}"""

COMPARE_PROMPT = """Voici les fiches de {n} thèses (le tableau comparatif est déjà établi, ne le refais pas).
Rédige en français une courte ANALYSE COMPARATIVE (250 mots maximum) en trois rubriques, avec des puces
courtes, et exactement ces titres :

Points communs
Différences principales
Complémentarités ou contradictions

Règles : n'utilise que les informations des fiches ; n'invente rien ; si les thèses traitent de sujets
très différents, dis-le clairement au lieu de forcer des points communs ; désigne chaque thèse par son
nom tel qu'il apparaît dans les fiches ; aucune note, aucun classement.

FICHES :
{fiches}"""

SUJET_PROMPT = """Voici le début d'une thèse (page de garde, résumé, introduction).
Écris UNE phrase précise (40 mots maximum) qui dit de quoi parle la thèse : l'objet étudié, le contexte
ou le terrain, et le but. Appuie-toi sur le titre et le résumé. Utilise les termes techniques du texte,
sans être vague (évite « étude de », « analyse de » seuls). Commence par « Étude de », « Conception de »,
« Modélisation de », « Évaluation de »... suivi de l'objet précis. N'invente rien.

DÉBUT DE LA THÈSE :
{text}

Réponds uniquement avec la phrase."""

LIMITES_PROMPT = """Voici des passages d'une thèse où l'auteur parle des limites, des perspectives ou des difficultés.
Résume en UNE à DEUX phrases (45 mots maximum) les limites que l'auteur RECONNAÎT explicitement
(données restreintes, hypothèses simplificatrices, cas d'étude unique, méthode non généralisée...).
Si les passages ne donnent aucune limite claire, réponds exactement : Non mentionnées explicitement par l'auteur.
N'invente aucune limite.

PASSAGES :
{text}

Réponds uniquement avec le résumé des limites."""

FICHE_FIELDS = [("Sujet", "Sujet"), ("Problématique", "Problématique"), ("Méthode", "Méthodologie"),
                ("Données", "Données"), ("Résultats", "Résultats principaux"), ("Limites", "Limites"),
                ("Mots-clés", "Mots-clés")]

MAX_THESES = 6  # au-delà, la comparaison dépasserait les limites du plan gratuit
