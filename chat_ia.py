"""Assistant de conversation : réponses de l'IA, passages les plus utiles d'une thèse jointe, fichiers de données, titres des conversations."""

import os
import re

from parametres import ensure_package
from moteur_ia import call_qwen, get_engine
from outils_recherche import _fold


# ---- chatbot : questions-réponses, avec ou sans thèse jointe ----------------
CHAT_SYSTEM = (
    "Tu es U-Research, l'assistant de veille scientifique de l'EMINES (UM6P), spécialisé en recherche scientifique. "
    "Tu réponds en français (même si les documents sont en anglais), de façon claire et concise, "
    "en t'adaptant au niveau de la personne ; tu ne changes de langue que si la personne écrit sa question dans une autre langue. RÈGLE ABSOLUE : n'invente JAMAIS "
    "d'information sur une personne, une thèse, un article, une publication, un chiffre ou une source. Si une information ne vient ni des documents joints "
    "ni des résultats de recherche fournis plus bas, et que tu n'en es pas sûr à 100 %, réponds « Je n'ai pas cette information de façon fiable » "
    "et propose d'utiliser l'onglet « Articles scientifiques » (recherche automatique sur OpenAlex, HAL…). Ne dis pas que tu ne peux pas "
    "consulter de sources : le programme sait chercher dans des bases scientifiques. Ne décris JAMAIS une personne (métier, université, "
    "nationalité, domaine, publications) si elle n'apparaît pas dans les documents ou les résultats fournis : dis seulement que tu n'as pas "
    "d'information vérifiée sur elle et propose de chercher son nom dans l'onglet « Articles scientifiques », champ « Auteur ». "
    "FORMULES : ne donne AUCUNE formule mathématique, sauf si la question demande explicitement une formule, un calcul ou une "
    "démonstration. Quand tu en donnes une, écris toujours ses conditions de validité (hypothèses, domaine, unités ; par exemple "
    "P(A ∩ B) = P(A) × P(B) seulement si A et B sont indépendants) et termine par « Merci de vérifier ces formules »."
)
CHAT_THESIS_RULE = (
    "\n\nL'utilisateur a joint à la conversation le ou les document(s) PDF suivant(s) : {names}. "
    "Ils ont bien été lus par le programme : ne dis JAMAIS que tu ne vois pas de PDF. Voici les extraits les plus "
    "pertinents pour la dernière question (chacun commence par le nom du document). Appuie-toi d'abord sur eux, "
    "indique quand la réponse vient du document, et dis-le si les extraits ne contiennent pas la réponse. "
    "Pour un résumé complet ou une revue complète, l'utilisateur peut cliquer sur « Résumer » ou « Revue "
    "scientifique » sous la barre de saisie.\n\n=== EXTRAITS ===\n"
)
MODE_PROMPTS = {
    "idees": CHAT_SYSTEM + (
        " Mode « Explorer une idée de recherche » : la dernière question de l'utilisateur est une IDÉE DE RECHERCHE à explorer, "
        "même si elle tient en quelques mots. Ne la traite PAS comme une question de cours et ne réponds pas à partir d'un document "
        "étudié avant. Situe d'abord correctement le sujet dans sa discipline (exemple : la théorie de la mesure est une branche des "
        "mathématiques). Suis TOUJOURS ce plan, avec ces titres : **Problématique** ; **Angles d'étude originaux** (2 à 3) ; "
        "**Questions de recherche** ; **Méthodes adaptées** ; **Mots-clés pour la recherche bibliographique** (en français et en "
        "anglais) ; **Risques à anticiper**. Si des articles trouvés en ligne sont fournis, cite-les avec leur numéro [n]."),
    "donnees": CHAT_SYSTEM + (
        " Mode « Analyser des données » : tu aides à comprendre et analyser des jeux de données. Appuie-toi uniquement "
        "sur le résumé statistique fourni (n'invente jamais de chiffres), signale les valeurs manquantes ou aberrantes "
        "et propose des analyses ou des tests adaptés, avec des explications simples."),
    "conseils": CHAT_SYSTEM + (
        " Mode « Conseils académiques » : tu conseilles un étudiant ou un chercheur sur la méthodologie, le plan d'un "
        "mémoire ou d'une thèse, la rédaction scientifique, la bibliographie, la citation, le choix d'une revue et la "
        "gestion du temps. Donne des conseils concrets, par étapes, et signale ce qui dépend des règles de son école."),
}
DATA_CACHE: dict[str, str] = {}  # identifiant du fichier de données -> résumé statistique
DATA_RULE = ("\n\nL'utilisateur a joint le ou les fichier(s) de données suivant(s) : {names}. Ils ont bien été lus. "
             "Voici leur résumé statistique calculé par le programme (n'invente aucun autre chiffre) :\n\n"
             "=== DONNÉES ===\n")


def summarize_data_file(path: str, max_chars: int = 5500) -> str:
    """Résumé statistique d'un fichier CSV / Excel (colonnes, valeurs manquantes, statistiques, corrélations)."""
    pd = ensure_package("pandas")
    low = path.lower()
    if low.endswith((".xlsx", ".xls")):
        ensure_package("openpyxl")
        sheets = pd.read_excel(path, sheet_name=None, nrows=200000)
        sheet_name, df = next(iter(sheets.items()))
        head = f"Classeur Excel, feuille « {sheet_name} »" + (f" (autres feuilles : {', '.join(list(sheets)[1:6])})" if len(sheets) > 1 else "")
    else:
        df = pd.read_csv(path, sep=None, engine="python", nrows=200000, encoding_errors="replace")
        head = "Fichier CSV"
    if df.empty or len(df.columns) == 0:
        raise ValueError("Ce fichier ne contient aucune donnée lisible.")
    out = [f"{head} : {os.path.basename(path)}", f"{len(df)} lignes x {len(df.columns)} colonnes."]
    miss = df.isna().mean() * 100
    out.append("Colonnes (type, % de valeurs manquantes) : " + "; ".join(
        f"{str(c)[:40]} ({df[c].dtype}, {miss[c]:.0f} %)" for c in list(df.columns)[:40]))
    num = df.select_dtypes("number")
    if not num.empty:
        d = num.describe().T[["count", "mean", "std", "min", "50%", "max"]].round(3).head(12)
        out.append("Statistiques des colonnes numériques (effectif, moyenne, écart-type, min, médiane, max) :\n"
                   + d.to_string(max_colwidth=30))
        if num.shape[1] >= 2:
            c = num.corr().abs().unstack()
            pairs = sorted({tuple(sorted(k)): v for k, v in c.items() if k[0] != k[1] and v >= 0.5}.items(), key=lambda kv: -kv[1])[:6]
            if pairs:
                out.append("Corrélations fortes (|r| >= 0,5) : " + "; ".join(
                    f"{a} / {b} : {num[a].corr(num[b]):.2f}" for (a, b), _ in pairs))
    cat = df.select_dtypes(exclude="number")
    for col in list(cat.columns)[:6]:
        top = cat[col].astype(str).value_counts().head(5)
        out.append(f"Valeurs les plus fréquentes de « {str(col)[:40]} » : " + "; ".join(f"{str(k)[:30]} ({v})" for k, v in top.items()))
    out.append("Cinq premières lignes :\n" + df.head(5).to_string(max_colwidth=25))
    return "\n\n".join(out)[:max_chars]


CHAT_CHUNKS: dict[str, list[str]] = {}  # identifiant du PDF -> morceaux de texte
_STOP = set("le la les un une des du de d l et ou à a au aux en dans sur par pour avec sans que qui quoi est sont "
            "ce cette ces se son sa ses leur leurs il elle ils elles on nous vous je tu me te ne pas plus the of "
            "and to in is are for on with this that what how quel quelle quels quelles comment pourquoi".split())


def _words(text: str) -> list[str]:
    import unicodedata
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return [w for w in re.findall(r"[a-z0-9]{3,}", text) if w not in _STOP]


def best_excerpts(chunks: list[str], question: str, budget: int = 6000) -> str:
    """Choisit les passages de la thèse les plus proches de la question (sans appel supplémentaire à l'API)."""
    q = set(_words(question))
    if not q:
        return "\n\n".join(chunks[:3])[:budget]
    n = len(chunks)
    docs = [set(_words(c)) for c in chunks]
    scored = []
    for i, d in enumerate(docs):
        score = 0.0
        for w in q & d:
            df = sum(1 for x in docs if w in x)
            score += 1.0 + (n / df) ** 0.5  # un mot rare dans la thèse compte davantage
        scored.append((score, i))
    picked, used = [], 0
    for score, i in sorted(scored, reverse=True):
        if score <= 0 and picked:
            break
        if used + len(chunks[i]) > budget and picked:
            continue
        picked.append(i)
        used += len(chunks[i])
    return "\n\n---\n\n".join(chunks[i] for i in sorted(picked))


IDENTITY_ANSWER = (
    "Je suis U-Research, l'assistant de veille scientifique de l'EMINES (UM6P). Je suis spécialisé en recherche scientifique. "
    "Mon objectif est de fournir des informations précises et fiables sur les dernières recherches et découvertes dans le domaine "
    "de la gestion des chaînes d'approvisionnement. Je peux vous aider à trouver des informations sur les dernières publications, "
    "les résultats de recherche et les tendances actuelles dans ce domaine. Comment puis-je vous aider aujourd'hui ?")
# Réponse vérifiée sur l'EMINES (sources : um6p.ma, emines-ingenieur.org, brochures de l'école), pour éviter que l'IA invente
EMINES_ANSWER = (
    "**EMINES – School of Industrial Management** est l'école d'ingénieurs en management industriel de l'**Université Mohammed VI "
    "Polytechnique (UM6P)**, à **Benguérir, au Maroc**. Sa recherche est tournée vers l'entreprise : chaque sujet de recherche est mené "
    "en partenariat avec une entreprise, pour répondre à l'un de ses problèmes concrets.\n\n"
    "**Principales thématiques traitées :**\n"
    "1. **Supply chain management et logistique** : conception et pilotage des chaînes logistiques, chaînes logistiques hybrides "
    "(par exemple la chaîne du phosphate de l'OCP avec le transport par pipeline), intégration du transport et de la production "
    "dans la supply chain minière.\n"
    "2. **Recherche opérationnelle et optimisation** : ordonnancement, planification de la production sous incertitude "
    "(simulation de Monte-Carlo), allocation des postes à quai dans les ports, systèmes d'aide à la décision.\n"
    "3. **Management industriel** : organisation des flux et des réseaux, lean management, maintenance industrielle 4.0, "
    "gestion de projet, prévision, achats.\n"
    "4. **Mines (Mining)** : exploitation minière et planification de l'extraction, en lien avec MINES ParisTech.\n"
    "5. **Data science** : science des données appliquée aux procédés industriels, avec l'École polytechnique.\n"
    "6. **Enjeux du développement industriel** : énergie, agriculture, croissance verte, villes intelligentes.\n\n"
    "La recherche s'appuie notamment sur la **chaire OCP « Industrial Optimization »**, consacrée aux chaînes logistiques hybrides, "
    "et sur un **PhD industriel**, où le doctorant traite une problématique de management industriel d'une entreprise. Les élèves "
    "ingénieurs choisissent une option parmi **Supply Chain Management, Data Science et Mining**.")
EMINES_FACTS = (
    "Faits vérifiés sur l'EMINES (à utiliser, ne rien inventer d'autre) : EMINES – School of Industrial Management est une école "
    "d'ingénieurs MAROCAINE, qui fait partie de l'Université Mohammed VI Polytechnique (UM6P), à Benguérir (Maroc). Elle n'est pas "
    "française (elle a seulement des partenariats avec MINES ParisTech et l'École polytechnique). Thématiques : supply chain et "
    "logistique, recherche opérationnelle et optimisation, management industriel, mines, data science. Chaque sujet de recherche est "
    "mené avec une entreprise (notamment l'OCP).")
_EMINES_ABOUT_RE = re.compile(r"(thematique|theme|domaine|axe|recherche|sujet|specialit|travaill|fait quoi|c'?est quoi|qu'?est[- ]ce|"
                              r"presente|formation|filiere|option|parle[- ]moi|c quoi|connais)")


def is_emines_question(text: str) -> bool:
    """« Quelles sont les thématiques traitées par EMINES ? », « c'est quoi l'EMINES ? »..."""
    f = _fold(text)
    return "emines" in f and len(text) < 220 and bool(_EMINES_ABOUT_RE.search(f))


# Questions sur l'identité de l'agent (texte sans accents, fautes courantes acceptées : « qui est tu », « t ki »...)
_IDENTITY_RE = re.compile(
    r"\bqui\s+(es|est|etes|ete|e)\b[\s-]*(tu|toi|vous)\b|\b(tu|vous|t)\s*'?\s*(es|est|etes)\s+(qui|ki)\b|\bt'?\s*(es|est)?\s*ki\b"
    r"|presente[\s-]*(toi|vous)|who\s+are\s+you|what\s+are\s+you|\b(ton|votre)\s+(role|domaine|specialite)\b"
    r"|\b(es|est|etes)[\s-]*(tu|vous)\s+specialis|\b(tu|vous)\s+(es|est|etes)\s+specialis|c'?est\s+quoi\s+u-?research"
    r"|\bqui\s+t'?es\b|\bquel\s+est\s+ton\s+nom\b|\btu\s+fais\s+quoi\b|\bque\s+sais[\s-]*tu\s+faire\b")
_OLD_SPECIALTY_RE = re.compile(r"sp[ée]cialis\w*[^.]{0,60}supply[\s-]*chain", re.I)


def is_identity_question(text: str) -> bool:
    return len(text) < 150 and bool(_IDENTITY_RE.search(_fold(text)))


def chat_answer(history: list[dict], chunks: list[str] | None, names: list[str] | None = None,
                mode: str | None = None, data_text: str = "", web_text: str = "") -> str:
    last = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    if is_identity_question(last):
        return IDENTITY_ANSWER  # « qui es-tu ? » : réponse fixe, écrite par nous (pas laissée au hasard de l'IA)
    # anciennes réponses « spécialisé en supply chain » restées dans la conversation : remplacées, pour que l'IA ne les répète pas
    history = [dict(m, content=IDENTITY_ANSWER) if m["role"] == "assistant" and _OLD_SPECIALTY_RE.search(m["content"]) else m
               for m in history]
    system = MODE_PROMPTS.get(mode or "", CHAT_SYSTEM)
    if web_text:
        system += ("\n\nRÉSULTATS DE RECHERCHE EN LIGNE (articles trouvés automatiquement ; seuls titre et résumé sont connus). Appuie-toi sur eux et cite le numéro [n] "
                   "de chaque information qui en vient ; si aucun ne répond à la question, dis-le clairement.\n" + web_text)
    if data_text:
        system += DATA_RULE.format(names=", ".join(names or ["données"])) + data_text
    if chunks:
        last_q = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
        system += CHAT_THESIS_RULE.format(names=", ".join(names or ["document.pdf"])) + best_excerpts(
            chunks, last_q, 3500 if get_engine() == "local" else 6000)
    if "emines" in _fold(last):
        system += "\n\n" + EMINES_FACTS
    system += "\n\nRappel : réponds en français (sauf si la dernière question est écrite dans une autre langue)."
    if mode == "idees":
        history = history[:-1] + [{"role": "user", "content": (
            f"Idée de recherche à explorer : « {last.strip()} ».\nApplique la méthode du mode « Explorer une idée de recherche » "
            "avec les six titres : Problématique, Angles d'étude originaux, Questions de recherche, Méthodes adaptées, "
            "Mots-clés pour la recherche bibliographique, Risques à anticiper.")}]
    reply = call_qwen(messages=history, system=system, max_tokens=1100 if mode == "idees" else 900)
    if mode == "idees" and _missing_heads(reply) > 2:
        # la méthode n'a pas été suivie : on redemande UNE fois, sans rien de l'historique (comme après un redémarrage)
        again = call_qwen(messages=history[-1:], system=system, max_tokens=1100)
        if _missing_heads(again) <= _missing_heads(reply):
            reply = again
        if _missing_heads(reply) > 2:
            reply = reply.rstrip() + "\n\n" + RESTART_NOTE
    if _OLD_SPECIALTY_RE.search(reply) and "supply" not in _fold(last):
        return IDENTITY_ANSWER  # sécurité : l'IA ne doit jamais se présenter comme spécialisée en supply chain
    return apply_formula_policy(reply, last)


_IDEA_HEADS = ("problematique", "angles", "questions de recherche", "methode", "mots-cles", "risques")
RESTART_NOTE = ("⚠️ **Cette réponse ne suit pas entièrement la méthode « Explorer une idée de recherche ».** "
                "Cliquez sur « Relancer (nouvelle réponse) » sous ce message pour obtenir une réponse complète.")


def _missing_heads(text: str) -> int:
    """Nombre de rubriques de la méthode « Explorer une idée » absentes de la réponse."""
    f = _fold(text).replace("mots cles", "mots-cles")
    return sum(1 for h in _IDEA_HEADS if h not in f)


# ---- Formules : seulement si on les demande, toujours avec l'avertissement « Merci de vérifier » ----
_ASKS_FORMULA = re.compile(r"\b(formules?|equations?|calcul|calculs|calcule|calculer|calculez|integrale?s?|integral|derivee?s?|deriver|"
                           r"demontre|demontrer|demonstration|resou|resoudre|theoremes?|expression mathematique|loi de [a-z]+|"
                           r"formula|equation|compute|derivative|proof)\b")
_MATH_SYM = re.compile(r"[∫∑∏√≤≥≠∂∞∩∪∈±×÷πσμλΔ]|\\(?:frac|int|sum|sqrt|cdot|times)|\^\s*[\d(a-z]|\b[a-zA-Z]_\{?\w")
_EQ = re.compile(r"(?:^|[\s(:])[A-Za-zα-ωΑ-Ω][\w()'’,∩∪|]*\s*(?:=|≈|≤|≥)\s*\S")
FORMULA_WARNING = ("⚠️ **Merci de vérifier ces formules** dans une source de référence (cours, manuel) avant de les utiliser, "
                   "et de respecter leurs conditions d'utilisation.")
NO_FORMULA_NOTE = ("_Je n'affiche pas de formules mathématiques ici : demandez-les explicitement si vous en avez besoin "
                   "(elles seront données avec leurs conditions d'utilisation, à vérifier)._")


def _is_formula_line(line: str) -> bool:
    t = line.strip().lstrip("-*•0123456789.) ").strip()
    if not t or t.startswith("|"):
        return False
    if t.startswith(("=", "≈")) and any(c.isdigit() or c.isalpha() for c in t):
        return True  # suite d'un calcul : « = 8/3 + 6 - 8 »
    return bool(_MATH_SYM.search(t) or (_EQ.search(t) and sum(c.isdigit() or c in "+-*/=()^" for c in t) >= 3))


def apply_formula_policy(reply: str, question: str) -> str:
    """Pas de formules si elles ne sont pas demandées ; sinon, avertissement « Merci de vérifier » toujours présent."""
    lines = reply.split("\n")
    flagged = [_is_formula_line(l) for l in lines]
    if not any(flagged):
        return reply
    if _ASKS_FORMULA.search(_fold(question)):
        if "merci de verifier" not in _fold(reply):
            reply = reply.rstrip() + "\n\n" + FORMULA_WARNING
        return reply
    out = []
    for line, f in zip(lines, flagged):
        if f or re.search(r"\bformules?\b", _fold(line)):
            continue  # ligne de formule (ou qui annonce des formules) retirée
        out.append(line)
    # titres restés sans contenu (« **Formules** » suivi de rien)
    cleaned = []
    for i, line in enumerate(out):
        is_head = bool(re.match(r"^\s*(#+\s|\*\*[^*]+\*\*\s*:?\s*$)", line))
        nxt = next((x for x in out[i + 1:] if x.strip()), "")
        if is_head and (not nxt or re.match(r"^\s*(#+\s|\*\*[^*]+\*\*\s*:?\s*$)", nxt)):
            continue
        cleaned.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned)).strip()
    return text + "\n\n" + NO_FORMULA_NOTE

TITLE_PROMPT = """Voici une discussion entre un utilisateur et un assistant de recherche scientifique.
Écris le TITRE de cette discussion : une courte phrase en français de 3 à 7 mots qui résume le sujet de TOUTE la
discussion. Ce n'est ni une question, ni un ordre : c'est un titre qui décrit le sujet.
Exemples : « Revue scientifique d'une thèse sur la logistique » ; « Comparaison de deux thèses en optimisation » ;
« h-index d'un chercheur de l'EMINES » ; « Articles récents sur la flottation du phosphate ».
Réponds uniquement par le titre, sans guillemets ni point final.

DISCUSSION :
{text}"""
_Q_START = re.compile(r"^(quel|quelle|quels|quelles|comment|pourquoi|qu'|que |quoi|est-ce|peux|peut|pouvez|pourrais|donne|donnez|"
                      r"explique|expliquez|r[ée]sume|r[ée]sumez|dis|dites|montre|montrez|aide|aidez|cherche|trouve|"
                      r"what|how|why|can you|please)\b", re.I)


def _clean_title(t: str) -> str:
    t = (t or "").strip().splitlines()[0] if (t or "").strip() else ""
    t = re.sub(r"^(?:titre|title)\s*[:\-–]\s*", "", t.strip(), flags=re.I)
    t = t.strip(" \"'«»“”*#_`.:;!?-–—\t")
    t = re.sub(r"\s+", " ", t)
    if len(t) > 60:
        t = t[:60].rsplit(" ", 1)[0].rstrip(" ,;:-–") + "…"
    return t[:1].upper() + t[1:] if t else ""


_TITLE_STOP = set("""le la les un une des de du d l et ou a au aux en dans sur pour par avec sans ce cet cette ces mon ma mes ton ta tes son sa ses notre nos
votre vos leur leurs je tu il elle on nous vous ils elles me moi toi lui qui que quoi dont ou est sont etre ete fait fais faire faites donne donner donnez
peux peut pouvez veux voudrais voulez stp svp merci bonjour salut quel quelle quels quelles comment pourquoi combien quand pas plus tres tout tous toute
toutes ainsi alors aussi comme mais donc car si ne y ca cela ceci document documents pdf fichier fichiers fichier aide aidez moi-meme texte voici voila
the of and for with from this that what how please explique expliquer expliquez cherche cherches chercher trouve trouver montre montrer parle parler dis dire deux trois quatre h-index index""".split())
_TITLE_KINDS = [
    (r"compar", "Comparaison de thèses"),
    (r"revue de litt|[ée]tat de l.art", "Revue de littérature"),
    (r"revue scientifique|\brevue\b", "Revue scientifique"),
    (r"r[ée]sum", "Résumé"),
    (r"h[\s-]?index|facteur d.impact|impact factor|quartile|sjr", "Indicateurs bibliométriques"),
    (r"piste|existe[- ]t[- ]il", "Piste dans les thèses EMINES"),
    (r"article|publication|litt[ée]rature", "Articles scientifiques"),
]


def _fallback_title(messages: list) -> str:
    """Titre sans IA : type de demande + mots du sujet (jamais la question recopiée)."""
    first = next((m for m in messages if m.get("role") == "user"), {})
    text = str(first.get("content", ""))
    low = text.lower()
    kind = next((lab for pat, lab in _TITLE_KINDS if re.search(pat, low)), "")
    words, seen = [], set()
    for w in re.findall(r"[\wÀ-ÿ'’-]+", low):
        w = w.strip("'’-")
        k = _fold(w)
        if len(w) < 4 or k in _TITLE_STOP or k in seen or k in ("these", "theses", "revue", "resume", "articles", "article", "comparer", "compare", "memoire"):
            continue
        seen.add(k)
        words.append(w)
    topic = " ".join(words[:3])
    if kind and topic:
        return f"{kind} : {topic}"[:60]
    if kind:
        files = [str(f) for f in (first.get("files") or [])]
        return (f"{kind} : {os.path.splitext(files[0])[0][:35]}" if files else kind)[:60]
    return (topic[:1].upper() + topic[1:]) if topic else "Nouvelle discussion"


def make_title(messages: list) -> str:
    """Titre court résumant toute la discussion (rédigé par l'IA ; repli par mots-clés)."""
    lines, total = [], 0
    for m in messages[-8:]:
        who = "Utilisateur" if m.get("role") == "user" else "Assistant"
        extra = (" (documents joints : " + ", ".join(str(f)[:40] for f in m.get("files", [])[:3]) + ")") if m.get("files") else ""
        txt = re.sub(r"\s+", " ", str(m.get("content", ""))).strip()[:320 if who == "Utilisateur" else 220]
        line = f"{who}{extra} : {txt}"
        total += len(line)
        if total > 1500:
            break
        lines.append(line)
    title = ""
    try:
        title = _clean_title(call_qwen(TITLE_PROMPT.format(text="\n".join(lines)), max_tokens=28))
    except (Exception, SystemExit):
        title = ""
    if not title or len(title.split()) < 2 or _Q_START.match(title) or title.lower() in ("nouvelle discussion", "titre"):
        title = _fallback_title(messages)
    return title
