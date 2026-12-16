"""Formules mathématiques : données seulement si on les demande, justes (recopiées d'une source : Wikipédia),
écrites en vraie notation mathématique (fractions, puissances, intégrales…) et jamais avec ^ ou / en texte brut."""

import re
import sys
from urllib.parse import quote

from parametres import requests
from outils_recherche import _fold

# ---- Quand des formules sont-elles demandées ? ----
_ASKS_FORMULA = re.compile(r"\b(formules?|equations?|calcul|calculs|calcule|calculer|calculez|integrales?|integral|derivees?|deriver|"
                           r"demontre|demontrer|demonstration|resou|resoudre|theoremes?|expression mathematique|loi de [a-z]+|"
                           r"primitives?|"
                           r"formula|equation|compute|derivative|proof)\b")
_MATH_SYM = re.compile(r"[∫∑∏√≤≥≠∂∞∩∪∈±×÷πσμλΔ²³]|\\(?:frac|int|sum|sqrt|cdot|times|prod|lim|infty|pi)|\^\s*[\d(a-z{]|\b[a-zA-Z]_\{?\w|\$")
_EQ = re.compile(r"(?:^|[\s(:])[A-Za-zα-ωΑ-Ω][\w()'’,∩∪|]*\s*(?:=|≈|≤|≥)\s*\S")
FORMULA_WARNING = ("⚠️ **Merci de vérifier ces formules** dans une source de référence (cours, manuel) avant de les utiliser. "
                   "Chaque formule n'est valable que sous les conditions indiquées avec elle.")
NO_FORMULA_NOTE = ("_Je n'affiche pas de formules mathématiques ici : demandez-les explicitement si vous en avez besoin "
                   "(elles seront données avec leurs conditions d'utilisation, à vérifier)._")
LATEX_RULE = ("\n\nÉCRITURE DES FORMULES : écris chaque formule en LaTeX, seule sur sa ligne, entre $$ et $$ (par exemple "
              "$$W_n = \\int_0^{\\pi/2} \\sin^n(x)\\,dx$$). N'écris JAMAIS une formule en texte simple avec ^ ou / . "
              "Juste avant chaque formule, écris en mots ses conditions de validité (pour quelles valeurs elle est vraie).")


def asks_formula(question: str) -> bool:
    return bool(_ASKS_FORMULA.search(_fold(question)))


def _is_formula_line(line: str) -> bool:
    t = line.strip().lstrip("-*•0123456789.) ").strip()
    if not t or t.startswith("|"):
        return False
    if t.startswith(("=", "≈")) and any(c.isdigit() or c.isalpha() for c in t):
        return True  # suite d'un calcul : « = 8/3 + 6 - 8 »
    return bool(_MATH_SYM.search(t) or (_EQ.search(t) and sum(c.isdigit() or c in "+-*/=()^" for c in t) >= 3))


# ---- Texte simple (« ∫(1/x^n) dx ») -> LaTeX (\int \frac{1}{x^{n}} \,\mathrm{d}x), affiché ensuite en vraie notation ----
_GREEK = {n: "\\" + n for n in ("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau upsilon "
                                 "phi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega").split()}
_UNI = {"α": "\\alpha", "β": "\\beta", "γ": "\\gamma", "δ": "\\delta", "ε": "\\varepsilon", "ζ": "\\zeta", "η": "\\eta", "θ": "\\theta",
        "λ": "\\lambda", "μ": "\\mu", "ν": "\\nu", "ξ": "\\xi", "π": "\\pi", "ρ": "\\rho", "σ": "\\sigma", "τ": "\\tau", "φ": "\\varphi",
        "ϕ": "\\phi", "χ": "\\chi", "ψ": "\\psi", "ω": "\\omega", "Γ": "\\Gamma", "Δ": "\\Delta", "Θ": "\\Theta", "Λ": "\\Lambda",
        "Π": "\\Pi", "Σ": "\\Sigma", "Φ": "\\Phi", "Ψ": "\\Psi", "Ω": "\\Omega", "∞": "\\infty", "∂": "\\partial", "∇": "\\nabla",
        "ℝ": "\\mathbb{R}", "ℕ": "\\mathbb{N}", "ℤ": "\\mathbb{Z}", "ℚ": "\\mathbb{Q}", "ℂ": "\\mathbb{C}", "∅": "\\emptyset",
        "∀": "\\forall", "∃": "\\exists", "…": "\\ldots", "ℓ": "\\ell"}
_REL = {"=": "=", "≠": "\\neq", "!=": "\\neq", "≈": "\\approx", "≤": "\\leq", "<=": "\\leq", "≥": "\\geq", ">=": "\\geq", "<": "<",
        ">": ">", "→": "\\to", "->": "\\to", "⇒": "\\Rightarrow", "=>": "\\Rightarrow", "⇔": "\\Leftrightarrow", "<=>": "\\Leftrightarrow",
        "∈": "\\in", "∉": "\\notin", "⊂": "\\subset", "⊆": "\\subseteq", "≡": "\\equiv", "~": "\\sim", "∼": "\\sim", "∝": "\\propto",
        ":": ":", "|": "\\mid"}
_ADD = {"+": "+", "-": "-", "−": "-", "±": "\\pm", "∓": "\\mp", "∩": "\\cap", "∪": "\\cup"}
_FUNCS = {"sin", "cos", "tan", "cot", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "ln", "log", "exp", "lim", "max", "min",
          "sup", "inf", "det", "gcd", "deg", "arg"}
_WORDS = {"et", "ou", "si", "de", "du", "la", "le", "les", "des", "est", "sont", "avec", "pour", "dans", "sur", "par", "où", "alors",
          "donc", "soit", "tout", "tous", "quand", "lorsque", "car", "mais", "entre", "and", "or", "if", "for", "with"}
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁺⁻", "0123456789n+-")
_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_BIG = re.compile(r"^\\(int|sum|prod|lim)(_\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|\^\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})*$")
_TOK = re.compile(r"\s*(<=>|<=|>=|!=|->|=>|\*\*|\.\.\.|\d+(?:[.,]\d+)?|[A-Za-zÀ-ÿα-ωΑ-Ω]+|[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁺⁻]+|[₀₁₂₃₄₅₆₇₈₉]+|\S)")


class _Parser:
    """Petit analyseur d'expressions : respecte les priorités (puissance, fraction, produit, somme, relation)."""

    def __init__(self, text: str):
        found = list(_TOK.finditer(text))
        self.t = [m.group(1) for m in found]
        self.sp = [m.group(0)[:1].isspace() for m in found]   # un espace avant le mot ? (« f(x) » : fonction ; « x (1+x) » : produit)
        self.i = 0

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else None

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self) -> str:
        out = [self.relation()]
        while self.peek() is not None:   # reste inattendu : gardé tel quel, sans jamais échouer
            tok = self.take()
            if tok in (",", ";"):
                out.append(tok + "\\ " + self.relation())
            else:
                out.append("\\text{" + tok + "}" if tok.isalpha() else tok)
                out.append(self.relation())
        return " ".join(x for x in out if x).strip()

    def relation(self, stop=()):
        left = self.additive(stop)
        while self.peek() in _REL and self.peek() not in stop:
            op = _REL[self.take()]
            left += " " + op + " " + self.additive(stop)
        return left

    def additive(self, stop=()):
        out = ""
        if self.peek() in _ADD:
            out = _ADD[self.take()] + " "
        out += self.term(stop)
        while self.peek() in _ADD and self.peek() not in stop:
            out += " " + _ADD[self.take()] + " " + self.term(stop)
        return out

    def _starts_factor(self, tok, stop):
        if tok is None or tok in stop or tok in _REL or tok in _ADD or tok in (")", "]", "}", ",", ";", "|", "/", "÷", "*", "×", "·", "^", "_", "!", "**"):
            return False
        return True

    def term(self, stop=()):
        prefix, parts = "", []   # facteurs depuis le dernier grand opérateur (∫, ∑) : ce sont eux qui forment un numérateur

        def add(f):
            nonlocal prefix, parts
            if _BIG.match(f):
                prefix += " ".join(parts + [f]) + " "
                parts = []
            elif f:
                parts.append(f)
        add(self.power(stop))
        while True:
            tok = self.peek()
            if tok in ("*", "×", "·"):
                self.take()
                parts.append("\\times" if tok != "·" else "\\cdot")
                add(self.power(stop))
            elif tok in ("/", "÷"):
                self.take()
                den = self._strip(self.power(stop))
                num = self._strip(" ".join(parts)) if parts else "1"
                parts = ["\\frac{" + num + "}{" + den + "}"]
            elif self._starts_factor(tok, stop):
                add(self.power(stop))
            else:
                break
        return (prefix + " ".join(parts)).strip()

    @staticmethod
    def _strip(s: str) -> str:
        """(n-1) en numérateur, dénominateur ou exposant : les parenthèses sont inutiles."""
        s = s.strip()
        if s.startswith("(") and s.endswith(")"):
            depth = 0
            for k, ch in enumerate(s):
                depth += 1 if ch == "(" else -1 if ch == ")" else 0
                if depth == 0 and k < len(s) - 1:
                    return s   # « (a+b)(c+d) » : deux groupes, on garde tout
            return s[1:-1].strip()
        if s.startswith("\\left(") and s.endswith("\\right)"):
            inner, depth = s[6:-7], 0
            for m in re.finditer(r"\\left|\\right", inner):
                depth += 1 if m.group(0) == "\\left" else -1
                if depth < 0:
                    return s
            return inner.strip() if depth == 0 else s
        return s

    def script(self, stop=()):
        """Exposant ou indice : un élément (parenthèses retirées), éventuellement précédé d'un signe."""
        sign = ""
        if self.peek() in ("-", "−", "+"):
            sign = "-" if self.take() != "+" else "+"
        return sign + self._strip(self.primary(stop, apply=False))

    def power(self, stop=()):
        base = self.primary(stop)
        while True:
            tok = self.peek()
            if tok in ("^", "**"):
                self.take()
                base += "^{" + self.script(stop) + "}"
            elif tok == "_":
                self.take()
                base += "_{" + self.script(stop) + "}"
            elif tok and tok[0] in "⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁺⁻":
                base += "^{" + self.take().translate(_SUP) + "}"
            elif tok and tok[0] in "₀₁₂₃₄₅₆₇₈₉":
                base += "_{" + self.take().translate(_SUB) + "}"
            elif tok == "!":
                self.take()
                base += "!"
            elif tok in ("'", "’"):
                self.take()
                base += "'"
            else:
                return base

    def group(self, close):
        inner = self.relation(stop=(close,))
        while self.peek() in (",", ";"):
            inner += self.take() + "\\ " + self.relation(stop=(close,))
        if self.peek() == close:
            self.take()
        return inner

    def primary(self, stop=(), apply=True):
        tok = self.take()
        if tok is None:
            return ""
        if tok == "(":
            inner = self.group(")")   # grandes parenthèses seulement autour d'une fraction, d'une somme…
            big = re.search(r"\\(frac|sum|int|prod|sqrt)|\^\{", inner)
            return ("\\left(" + inner + "\\right)") if big else "(" + inner + ")"
        if tok == "[":
            return "\\left[" + self.group("]") + "\\right]"
        if tok == "{":
            return "\\{" + self.group("}") + "\\}"
        if tok == "|":
            return "\\left|" + self.relation(stop=("|",)) + ("\\right|" if self.take() == "|" else "\\right.")
        if tok in ("√",) or tok.lower() == "sqrt":
            return "\\sqrt{" + self._strip(self.primary(stop)) + "}"
        if tok in ("∫", "∑", "Σ", "∏"):
            op = {"∫": "\\int", "∑": "\\sum", "Σ": "\\sum", "∏": "\\prod"}[tok]
            while self.peek() in ("_", "^"):
                op += ("_" if self.take() == "_" else "^") + "{" + self.script(stop) + "}"
            return op
        if tok[0].isdigit():
            return tok.replace(",", "{,}")
        if tok in _UNI:
            return _UNI[tok]
        if tok.isalpha():
            low = tok.lower()
            if low in _FUNCS:
                cmd = "\\" + low
                if low == "lim" and self.peek() == "(":
                    self.take()
                    return "\\lim_{" + self.group(")") + "}"
                if self.peek() in ("^", "_"):   # sin^n(x)
                    while self.peek() in ("^", "_"):
                        cmd += ("^" if self.take() == "^" else "_") + "{" + self.script(stop) + "}"
                if self.peek() == "(":
                    return cmd + self.primary(stop)
                arg = self.power(stop) if self._starts_factor(self.peek(), stop) else ""
                return (cmd + " " + arg).strip()
            if tok in _GREEK:
                return _GREEK[tok]
            if low in ("infini", "infty", "inf"):
                return "\\infty"
            if re.fullmatch(r"d[a-zA-Zθ]", tok) and self.i >= 2:   # dx, dt : élément différentiel
                return "\\,\\mathrm{d}" + tok[1:]
            if low in _WORDS or len(tok) > 3:
                return "\\text{ " + tok + " }"
            if apply and len(tok) == 1 and self.peek() == "(" and not self.sp[self.i]:
                return tok + self.primary(stop)   # f(x), P(A) : une fonction et son argument vont ensemble
            return " ".join(_UNI.get(c, c) for c in tok)   # « ac » dans « 4ac », « iπ » : produit de lettres
        if tok in _ADD or tok in _REL:   # signe isolé
            return _ADD.get(tok) or _REL.get(tok)
        return {"×": "\\times", "·": "\\cdot", "*": "\\times", "%": "\\%", "∞": "\\infty", "…": "\\ldots", "...": "\\ldots"}.get(tok, tok)


def ascii_to_latex(expr: str) -> str:
    if "\\" in expr:   # déjà écrit en LaTeX (\frac, \int…) : gardé tel quel
        return expr.strip()
    try:
        return re.sub(r"\s*[,;]\\ \s*$", "", re.sub(r"\s+", " ", _Parser(expr.strip()).parse())).strip()
    except Exception as e:   # (sécurité) on n'empêche jamais l'affichage de la réponse
        print(f"[formules] conversion impossible : {e}", file=sys.stderr)
        return expr


def _texty(word: str) -> bool:
    """Mot de texte (« seulement », « intégrer ») et non morceau de formule (« sin(x) », « dx », « π/2 »)."""
    core = word.strip(".,;:!?«»\"'’")
    if re.search(r"[=^_/∫√∑+()\[\]<>≤≥≠≈²³*×·|\\{}]", core):
        return False
    return any(len(w) >= 3 and w.lower() not in _FUNCS and w not in _GREEK and w.lower() not in ("sqrt", "infini")
               for w in re.findall(r"[A-Za-zÀ-ÿ]+", core))


_MATHY = re.compile(r"[\^_/=∫√∑∏≤≥≠≈∞²³⁰¹⁴⁵⁶⁷⁸⁹ⁿ]|\*\*")


def latexify(text: str) -> str:
    """Toutes les formules écrites en texte simple deviennent du LaTeX ($$…$$ seule sur sa ligne, $…$ dans une phrase)."""
    out, in_block = [], False
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("$$") or s.startswith("\\["):
            in_block = not (s.endswith("$$") and len(s) > 4 or s.endswith("\\]"))
            out.append(line)
            continue
        if in_block:
            in_block = not (s.endswith("$$") or s.endswith("\\]"))
            out.append(line)
            continue
        calc = re.search(r"=", s) and re.search(r"\d\s*/\s*\(?\d|\^", s)   # « 8/3 + 6 - 8 = 2/3 »
        if "$" in s or "\\(" in s or s.startswith("|") or not (_is_formula_line(s) or calc or re.search(r"\\[a-zA-Z]{2,}", s)):
            out.append(line)
            continue
        m = re.match(r"^(\s*(?:[-*•]|\d+[.)])\s+)?(.*)$", line)
        bullet, body = m.group(1) or "", m.group(2)
        spans = []   # morceaux de formule = suites de mots qui ne sont pas du texte
        for w in body.split(" "):
            kind = "t" if _texty(w) else "m"
            if spans and spans[-1][0] == kind:
                spans[-1][1].append(w)
            else:
                spans.append((kind, [w]))
        fixed = []   # « et », « si »… au bord d'une formule : c'est du texte
        for kind, ws in spans:
            lead, trail = [], []
            if kind == "m":
                while ws and re.fullmatch(r"[A-Za-zÀ-ÿ]+[,.;]?", ws[0]) and ws[0].strip(",.;").lower() in _WORDS:
                    lead.append(ws.pop(0))
                while ws and re.fullmatch(r"[A-Za-zÀ-ÿ]+[,.;]?", ws[-1]) and ws[-1].strip(",.;").lower() in _WORDS:
                    trail.insert(0, ws.pop())
            if lead:
                fixed.append(("t", lead))
            if ws:
                fixed.append((kind, ws))
            if trail:
                fixed.append(("t", trail))
        spans = [(k, ws) for k, ws in fixed if ws]
        is_math = [k == "m" and bool(_MATHY.search(" ".join(ws))) for k, ws in spans]
        if len(spans) == 1 and is_math[0]:   # la ligne entière est une formule
            out.append("$$" + ascii_to_latex(body.strip().rstrip(" .;")) + "$$")
            continue
        if spans and is_math[-1]:   # « … sous la forme : W_n = … » : texte, puis la formule seule sur sa ligne
            ws = list(spans[-1][1])
            head = " ".join(" ".join(x) for _, x in spans[:-1]).rstrip()
            if ws and ws[0] == ":":
                ws.pop(0)
                head += " :"
            if head.endswith(":") and ws and not any(is_math[:-1]):
                out.append(bullet + head)
                out.append("$$" + ascii_to_latex(" ".join(ws).strip().rstrip(" .;")) + "$$")
                continue
        parts = []
        for (kind, ws), mathy in zip(spans, is_math):
            chunk = " ".join(ws)
            if not mathy:
                parts.append(chunk)
                continue
            lead = re.match(r"^[«\"]*", chunk).group(0)
            trail = "" if chunk.endswith("...") else re.search(r"[.,;:!?»\"]*$", chunk[len(lead):]).group(0)
            core = chunk[len(lead):len(chunk) - len(trail)]
            parts.append(lead + "$" + ascii_to_latex(core) + "$" + trail)
        out.append(bullet + " ".join(parts))
    return "\n".join(out)


# ---- Source des formules : Wikipédia en français (formules exactes, avec leur phrase d'introduction) ----
WIKI_API = "https://fr.wikipedia.org/w/api.php"
_WIKI_HEADERS = {"User-Agent": "U-Research/1.0 (EMINES-UM6P; assistant de veille scientifique)"}
_TOPIC_STOP = set("""donne donnez donner moi quelle quelles quel quels est sont c cest quoi la le les des du de d l un une formule formules
expression expressions equation equations calcul calcule calculer calculez explique expliquez expliquer peux tu pouvez vous stp svp
definition definir demontre demontrer demonstration sur propos qu que quest ce ecris ecrire mathematique mathematiques math maths et
avec son sa ses leur leurs comment pour dans je veux voudrais aimerais savoir connaitre rappel rappelle rappeler generale donc the of
what is formula me give please a an en au aux on nous il y fait faire trouver trouve exemple exemples propriete proprietes""".split())
_SKIP_SECTIONS = {"notes et references", "references", "voir aussi", "bibliographie", "liens externes", "articles connexes", "notes",
                  "annexes", "source", "sources", "liens internes"}


def _topic(question: str) -> str:
    words = re.findall(r"[A-Za-zÀ-ÿ0-9]+", re.sub(r"\b[ldjcsnmqt]['’]", " ", question, flags=re.I))
    return " ".join(w for w in words if _fold(w) not in _TOPIC_STOP)[:120]


def _wiki_get(params: dict) -> dict:
    r = requests.get(WIKI_API, params=dict(params, format="json", formatversion=2), headers=_WIKI_HEADERS, timeout=10)
    r.raise_for_status()
    return r.json()


def _strip_templates(s: str) -> str:
    """Modèles {{…}} retirés (en gardant les formules qu'ils contiennent : {{Centrer|<math>…</math>}})."""
    pat = re.compile(r"\{\{([^{}]*)\}\}")
    for _ in range(12):
        new = pat.sub(lambda m: " ".join(re.findall(r"\x00\d+\x00", m.group(1))), s)
        if new == s:
            break
        s = new
    return s


def _clean_inline(s: str) -> str:
    s = re.sub(r"\[\[(?:Fichier|File|Image):[^\[\]]*(?:\[\[[^\]]*\]\][^\[\]]*)*\]\]", " ", s, flags=re.I)
    s = re.sub(r"\[\[([^|\]]*)\|([^\]]*)\]\]", r"\2", s)
    s = re.sub(r"\[\[([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\s([^\]]*)\]", r"\1", s)
    s = re.sub(r"'{2,}", "", s)
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>\x00]+>", "", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def wiki_extract(wikitext: str) -> tuple[list[tuple[str, str]], str]:
    """Formules mises en valeur (centrées) avec la phrase qui les introduit, et un extrait lisible de l'article."""
    maths = []

    def keep(m):
        maths.append(m.group(1).strip())
        return f"\x00{len(maths) - 1}\x00"
    s = re.sub(r"<!--.*?-->", "", wikitext, flags=re.S)
    s = re.sub(r"<ref[^>]*/>", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<math[^>]*>(.*?)</math>", keep, s, flags=re.S)
    s = _strip_templates(s)
    s = re.sub(r"\{\|.*?\|\}", "", s, flags=re.S)   # tableaux
    formulas, excerpt, section, prev = [], [], "", ""
    for raw in s.split("\n"):
        line = raw.strip()
        h = re.match(r"^(=+)\s*(.*?)\s*=+$", line)
        if h:
            section = _fold(_clean_inline(h.group(2)))
            if section not in _SKIP_SECTIONS:
                excerpt.append("\n" + _clean_inline(h.group(2)) + " :")
            prev = ""
            continue
        if section in _SKIP_SECTIONS or not line:
            continue
        body = _clean_inline(line.lstrip(":*#; "))
        lead = re.match(r"^(?:\x00\d+\x00[\s,.;]*)+", body) if line.startswith(":") else None
        if lead and lead.group(0) != body:   # « :<math>…</math>, ou de façon équivalente : » → la formule, puis la phrase
            for n in re.findall(r"\x00(\d+)\x00", lead.group(0)):
                tex = re.sub(r"(\\[,;!]|\\quad|\s|[.,;])+$", "", maths[int(n)])
                if 3 <= len(tex) <= 500:
                    ctx = re.split(r"(?<=[.!?])\s+", prev)[-1] if prev else ""
                    formulas.append((ctx[-260:], tex))
                    prev = ""
                excerpt.append("$$" + tex + "$$")
            body = body[len(lead.group(0)):].lstrip(" ,;")
        if body and re.fullmatch(r"(?:\x00\d+\x00[\s,.;]*)+", body):   # formule seule sur sa ligne (mise en valeur)
            for n in re.findall(r"\x00(\d+)\x00", body):
                tex = re.sub(r"(\\[,;!]|\\quad|\s|[.,;])+$", "", maths[int(n)])
                if 3 <= len(tex) <= 500:
                    ctx = re.split(r"(?<=[.!?])\s+", prev)[-1] if prev else ""
                    formulas.append((ctx[-260:], tex))
                    prev = ""   # formule suivante : même phrase d'introduction, pas répétée
                excerpt.append("$$" + tex + "$$")
            continue
        text = re.sub(r"\x00(\d+)\x00", lambda m: "$" + re.sub(r"(\\[,;!]|\s|[.,;])+$", "", maths[int(m.group(1))]) + "$", body)
        excerpt.append(text)
        prev = text
    return formulas, "\n".join(excerpt).strip()


def wiki_math_source(question: str) -> dict | None:
    """Article Wikipédia qui correspond à la question, ses formules exactes et un extrait. None si rien de sûr."""
    topic = _topic(question)
    if len(topic) < 3:
        return None
    try:
        hits = _wiki_get({"action": "query", "list": "search", "srsearch": topic, "srlimit": 5, "srnamespace": 0}).get("query", {}).get("search", [])
        keys = {_fold(w)[:5] for w in topic.split() if len(w) >= 4}

        def score(h):   # nombre de mots du sujet présents dans le titre (« Intégrale de Wallis » plutôt que « John Wallis »)
            return len(keys & {_fold(w)[:5] for w in re.findall(r"[A-Za-zÀ-ÿ]+", h["title"])})
        best = max(hits, key=score, default=None)
        title = best["title"] if best and score(best) >= max(1, (len(keys) + 1) // 2) else None
        if not title:
            return None
        wt = _wiki_get({"action": "parse", "page": title, "prop": "wikitext", "redirects": 1}).get("parse", {}).get("wikitext", "")
    except Exception as e:
        print(f"[formules] Wikipédia indisponible : {e}", file=sys.stderr)
        return None
    if isinstance(wt, dict):
        wt = wt.get("*", "")
    formulas, excerpt = wiki_extract(wt or "")
    if not formulas:
        return None
    return {"title": title, "url": "https://fr.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
            "formulas": formulas[:6], "excerpt": excerpt[:3000]}


def source_rule(src: dict) -> str:
    return (f"\n\nSOURCE (extrait de l'article Wikipédia « {src['title']} ») :\n{src['excerpt'][:2500]}\n\n"
            "Explique le sujet en t'appuyant sur cette source. N'écris AUCUNE formule toi-même : les formules exactes de la source "
            "seront ajoutées automatiquement après ta réponse. Dis en mots à quoi elles servent et pour quelles valeurs elles sont vraies.")


# ---- Réponse finale ----
def _mostly_text(line: str) -> bool:
    """Phrase qui cite seulement un symbole (« Elles servent à calculer π. ») : ce n'est pas une formule, on la garde."""
    return sum(_texty(w) for w in line.split()) >= 3 and not re.search(r"[=≈≤≥^$∫∑√]|\\[a-zA-Z]|\d\s*/\s*\d", line)


def _strip_formulas(lines: list[str]) -> list[str]:
    out, in_block = [], False
    for line in lines:
        s = line.strip()
        if in_block:
            in_block = not (s.endswith("$$") or s.endswith("\\]"))
            continue
        if s.startswith(("$$", "\\[")):
            in_block = not ((s.endswith("$$") and len(s) > 4) or s.endswith("\\]"))
            continue
        if (_is_formula_line(line) and not _mostly_text(line)) or re.search(r"\bformules?\b|merci de verifier", _fold(line)):
            while out and not out[-1].strip():
                out.pop()
            if out and out[-1].rstrip().endswith(":"):
                out.pop()   # phrase qui annonçait la formule retirée (« … sous la forme : »)
            continue   # ligne de formule (ou qui annonce des formules) retirée
        out.append(line)
    cleaned = []   # titres restés sans contenu (« **Formules** » suivi de rien)
    for i, line in enumerate(out):
        is_head = bool(re.match(r"^\s*(#+\s|\*\*[^*]+\*\*\s*:?\s*$)", line))
        nxt = next((x for x in out[i + 1:] if x.strip()), "")
        if is_head and (not nxt or re.match(r"^\s*(#+\s|\*\*[^*]+\*\*\s*:?\s*$)", nxt)):
            continue
        cleaned.append(line)
    return cleaned


def apply_formula_policy(reply: str, question: str, src: dict | None = None) -> str:
    """Pas de formules si elles ne sont pas demandées. Demandées : formules de la source (Wikipédia) si elle existe, sinon celles
    du modèle ; toujours en vraie notation mathématique, avec leurs conditions et « Merci de vérifier »."""
    lines = reply.split("\n")
    has = any(_is_formula_line(l) or l.strip().startswith(("$$", "\\[")) for l in lines)
    if not asks_formula(question):
        if not has:
            return reply
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(_strip_formulas(lines))).strip()
        return text + "\n\n" + NO_FORMULA_NOTE
    if src and src.get("formulas"):
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(_strip_formulas(lines))).strip()
        block = [f"**Formules** (recopiées de Wikipédia, article « {src['title']} ») :", ""]
        for ctx, tex in src["formulas"]:
            block += ([("- " + ctx)] if ctx else []) + ["$$" + tex + "$$", ""]
        block.append("Source : " + src["url"])
        return (text + "\n\n" if text else "") + "\n".join(block) + "\n\n" + FORMULA_WARNING
    if not has:
        return reply
    kept = [l for l in lines if "merci de verifier" not in _fold(l)]   # notre avertissement remplace celui du modèle
    return latexify("\n".join(kept)).rstrip() + "\n\n" + FORMULA_WARNING
