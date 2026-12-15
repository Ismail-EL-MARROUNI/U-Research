"""Lecture des PDF : choix des fichiers, extraction du texte, OCR pour les PDF scannés."""

import json
import os
import subprocess
import sys

from parametres import ensure_package, pypdf
from prompts import MAX_THESES, MIN_TEXT_CHARS


# 2. Obtenir le texte de la thèse (deux sources possibles)
# --------------------------------------------------------------------------
def choose_pdf_file() -> str | None:
    """Ouvre la fenêtre de l'explorateur de fichiers pour choisir un PDF.

    Si la fenêtre est impossible (pas d'écran, tkinter absent),
    on demande le chemin dans le terminal.
    """
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        start_dir = os.path.join(os.path.expanduser("~"), "Documents")
        if not os.path.isdir(start_dir):
            start_dir = os.path.expanduser("~")
        path = filedialog.askopenfilename(
            title="Choisir le PDF de la thèse",
            initialdir=start_dir,
            filetypes=[("Fichiers PDF", "*.pdf")],
        )
        root.destroy()
        return path or None
    except Exception:
        path = input("Chemin du fichier PDF : ").strip().strip('"')
        return path or None


def choose_pdf_files() -> list[str]:
    """Choisit 2 à 6 PDF, UN PAR UN : après chaque choix, le programme demande s'il faut en ajouter un autre
    (on peut aussi en sélectionner plusieurs d'un coup avec Ctrl + clic)."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = os.path.join(os.path.expanduser("~"), "Documents")
        if not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        paths: list[str] = []
        while len(paths) < MAX_THESES:
            new = filedialog.askopenfilenames(
                parent=root,
                title=f"Choisir la thèse n°{len(paths) + 1} (PDF)",
                initialdir=folder,
                filetypes=[("Fichiers PDF", "*.pdf")],
            )
            if not new:  # fenêtre fermée ou « Annuler »
                break
            paths += [p for p in new if p not in paths]
            folder = os.path.dirname(paths[-1])  # on reste dans le même dossier
            if len(paths) >= 2 and not messagebox.askyesno(
                "Comparer des thèses",
                f"{len(paths)} thèses choisies.\n\nVoulez-vous en ajouter une autre ?",
                parent=root,
            ):
                break
        root.destroy()
        return paths
    except Exception:
        raw = input("Chemins des PDF, séparés par un point-virgule ( ; ) : ")
        return [p.strip().strip('"') for p in raw.split(";") if p.strip()]


OCR_MIN_CHARS_PER_PAGE = 100  # en dessous, la page est considérée comme une image (scan)
SHORT_DOC_LETTERS = 40        # un document qui contient au moins 40 lettres de vrai texte est lu, même s'il est très court
_text_cache: dict = {}  # (chemin, taille, date) -> texte déjà extrait (évite de refaire l'OCR)


def _find_tesseract() -> str | None:
    """Tesseract (meilleur OCR pour le français) s'il est installé sur l'ordinateur."""
    import shutil
    found = shutil.which("tesseract")
    if found:
        return found
    for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
              os.path.expanduser(r"~\AppData\Local\Programs\Tesseract-OCR\tesseract.exe")):
        if os.path.isfile(p):
            return p
    return None


def _make_tesseract_engine(exe: str):
    import tempfile
    langs = subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stdout.split()
    lang = "fra+eng" if "fra" in langs and "eng" in langs else ("fra" if "fra" in langs else "eng")

    def run(image) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            png = os.path.join(tmp, "page.png")
            image.convert("L").save(png)
            res = subprocess.run([exe, png, "stdout", "-l", lang, "--psm", "3"], capture_output=True)
            return res.stdout.decode("utf-8", errors="replace")

    return run


# Le lecteur de scans RapidOCR utilise la bibliothèque « onnxruntime ». Sur certains ordinateurs (Anaconda + une 2e copie
# d'onnxruntime installée ailleurs), son chargement fait PLANTER tout Python (« Windows fatal exception: access violation »).
# On le fait donc tourner dans un PROCESSUS SÉPARÉ : s'il plante, seul ce processus s'arrête, jamais l'interface.
_OCR_CHILD = r"""
import sys, json
pdf, pages = sys.argv[1], json.loads(sys.argv[2])
import numpy as np, pypdfium2 as pdfium, rapidocr
try:
    engine = rapidocr.RapidOCR(params={"Rec.lang_type": rapidocr.LangRec.LATIN, "Rec.ocr_version": rapidocr.OCRVersion.PPOCRV5})
except Exception:
    try:
        engine = rapidocr.RapidOCR(params={"Rec.lang_type": rapidocr.LangRec.LATIN})
    except Exception:
        engine = rapidocr.RapidOCR()
doc = pdfium.PdfDocument(pdf)
out = {}
for k, n in enumerate(pages, 1):
    print(f"  lecture OCR : page {k}/{len(pages)}", file=sys.stderr, flush=True)
    r = engine(np.array(doc[n].render(scale=200 / 72).to_pil().convert("RGB")))
    txt = "\n".join(x[1] for x in (r[0] or [])) if isinstance(r, tuple) else "\n".join(getattr(r, "txts", None) or [])
    out[n] = txt.strip()
doc.close()
print("@@OCR@@" + json.dumps(out))
"""
_OCR_STATE = {"broken": set(), "works": ""}   # lecteurs de scans qui ont échoué / celui qui marche sur ce PC


class PdfUnreadable(ValueError):
    """Document impossible à lire : le message est écrit pour l'utilisateur (sans mots techniques)."""


MSG_DAMAGED = "Ce fichier est abîmé ou ce n'est pas un vrai PDF : il ne peut pas être lu."
MSG_PASSWORD = "Ce document est protégé par un mot de passe : il ne peut pas être lu."
MSG_SCAN_PC = ("On ne peut pas lire ce document car il s'agit d'un scan (des photos de pages), et la lecture des scans "
               "ne fonctionne pas sur cet ordinateur.")
MSG_SCAN_BAD = "On ne peut pas lire ce document : c'est un scan trop flou, ou ses pages ne contiennent pas de texte."


def _install_without_import(module: str, pip_name: str | None = None):
    """Installe un paquet s'il manque, SANS le charger dans ce programme (pour onnxruntime)."""
    import importlib.util
    if importlib.util.find_spec(module) is None:
        print(f"Installation de « {pip_name or module} » (une seule fois)...", file=sys.stderr)
        if subprocess.run([sys.executable, "-m", "pip", "install", pip_name or module]).returncode != 0:
            raise RuntimeError(f"installation de « {pip_name or module} » impossible (connexion internet ?)")


def _run_ocr_child(pdf_path: str, page_numbers: list[int], env: dict | None = None, isolated: bool = False) -> dict[int, str]:
    cmd = [sys.executable] + (["-s"] if isolated else []) + ["-c", _OCR_CHILD, pdf_path, json.dumps(page_numbers)]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=3600, env=env,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    line = next((l for l in res.stdout.splitlines() if l.startswith("@@OCR@@")), "")
    if res.returncode != 0 or not line:
        raise RuntimeError("le lecteur de scans s'est arrêté")
    return {int(k): v for k, v in json.loads(line[len("@@OCR@@"):]).items()}


def _ocr_rapid(pdf_path: str, page_numbers: list[int]) -> dict[int, str]:
    """RapidOCR dans un processus séparé : s'il plante, seul ce processus s'arrête, jamais l'interface."""
    for mod in ("numpy", "onnxruntime", "rapidocr", "pypdfium2"):
        _install_without_import(mod)
    return _run_ocr_child(pdf_path, page_numbers)


def _ocr_rapid_isolated(pdf_path: str, page_numbers: list[int]) -> dict[int, str]:
    """RapidOCR avec SES PROPRES bibliothèques, dans un dossier à part : évite le conflit avec une 2e copie d'onnxruntime
    ou de numpy installée dans le dossier Windows de l'utilisateur (cause du plantage « access violation »)."""
    from parametres import DATA_DIR
    libs = os.path.join(DATA_DIR, "lecteur_scans")
    env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONPATH=libs)
    if not os.path.isfile(os.path.join(libs, ".pret")):
        print("Préparation du lecteur de scans dans un dossier séparé (une seule fois, quelques minutes)...", file=sys.stderr)
        r = subprocess.run([sys.executable, "-s", "-m", "pip", "install", "--upgrade", "--target", libs,
                            "rapidocr", "onnxruntime", "pypdfium2", "numpy"], env=dict(os.environ, PYTHONNOUSERSITE="1"))
        if r.returncode != 0:
            raise RuntimeError("préparation du lecteur de scans impossible (connexion internet ?)")
        with open(os.path.join(libs, ".pret"), "w") as f:
            f.write("ok")
    return _run_ocr_child(pdf_path, page_numbers, env=env, isolated=True)


# Lecteur de texte intégré à Windows 10 et 11 (Windows.Media.Ocr) : rien à installer.
_WIN_OCR_PS1 = r"""
param([string]$listFile)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$engine = $null
foreach ($tag in @('fr-FR', 'fr', 'en-US')) { if ($engine -eq $null) { try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($tag)) } catch {} } }
if ($engine -eq $null) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if ($engine -eq $null) { Write-Output '@@NOENGINE@@'; exit 3 }
foreach ($p in Get-Content -LiteralPath $listFile -Encoding UTF8) {
  if (-not $p) { continue }
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  Write-Output ('@@PAGE@@' + [System.IO.Path]::GetFileNameWithoutExtension($p))
  foreach ($l in $res.Lines) { Write-Output $l.Text }
  $stream.Dispose()
}
Write-Output '@@END@@'
"""


def _render_pages_png(pdf_path: str, page_numbers: list[int], folder: str, max_side: int = 2400) -> list[str]:
    pdfium = ensure_package("pypdfium2")
    doc = pdfium.PdfDocument(pdf_path)
    paths = []
    try:
        for n in page_numbers:
            page = doc[n]
            w, h = page.get_size()
            scale = min(200 / 72, max_side / max(w, h, 1))
            p = os.path.join(folder, f"{n}.png")
            page.render(scale=scale).to_pil().convert("RGB").save(p)
            paths.append(p)
    finally:
        doc.close()
    return paths


def _ocr_windows(pdf_path: str, page_numbers: list[int]) -> dict[int, str]:
    if os.name != "nt":
        raise RuntimeError("lecteur Windows indisponible")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pngs = _render_pages_png(pdf_path, page_numbers, tmp)
        lst, ps1 = os.path.join(tmp, "pages.txt"), os.path.join(tmp, "ocr.ps1")
        with open(lst, "w", encoding="utf-8-sig") as f:
            f.write("\n".join(pngs))
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write(_WIN_OCR_PS1)
        res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1, lst],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                             timeout=3600, creationflags=0x08000000)
    if "@@END@@" not in res.stdout:
        raise RuntimeError("lecteur Windows indisponible")
    out, cur = {}, None
    for line in res.stdout.splitlines():
        if line.startswith("@@PAGE@@"):
            cur = int(line[len("@@PAGE@@"):].strip())
            out[cur] = []
        elif line.startswith("@@END@@"):
            break
        elif cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def _ocr_tesseract(pdf_path: str, page_numbers: list[int]) -> dict[int, str]:
    exe = _find_tesseract()
    if not exe:
        raise RuntimeError("Tesseract absent")
    pdfium = ensure_package("pypdfium2")
    run = _make_tesseract_engine(exe)
    doc = pdfium.PdfDocument(pdf_path)
    texts = {}
    try:
        for k, n in enumerate(page_numbers, 1):
            print(f"  lecture OCR : page {k}/{len(page_numbers)}", file=sys.stderr)
            texts[n] = run(doc[n].render(scale=200 / 72).to_pil()).strip()
    finally:
        doc.close()
    return texts


_OCR_ENGINES = [("tesseract", _ocr_tesseract), ("rapidocr", _ocr_rapid), ("windows", _ocr_windows), ("rapidocr-isole", _ocr_rapid_isolated)]


def ocr_pages(pdf_path: str, page_numbers: list[int]) -> dict[int, str]:
    """Lit par OCR les pages demandées (numéros à partir de 0). Essaie plusieurs lecteurs de scans, du plus rapide au plus sûr,
    et retient celui qui marche sur cet ordinateur. Lève PdfUnreadable (message simple) si aucun ne marche."""
    order = sorted(_OCR_ENGINES, key=lambda e: e[0] != _OCR_STATE["works"])
    for name, fn in order:
        if name in _OCR_STATE["broken"]:
            continue
        try:
            texts = fn(pdf_path, page_numbers)
            _OCR_STATE["works"] = name
            return texts
        except Exception as e:
            print(f"[lecture] lecteur de scans « {name} » indisponible : {e}", file=sys.stderr)
            if name != "tesseract":
                _OCR_STATE["broken"].add(name)  # on ne le réessaie plus pendant cette session
    raise PdfUnreadable(MSG_SCAN_PC)


def _looks_like_text(t: str) -> bool:
    """Vrai texte ? (et pas des codes « (cid:12) » ou des symboles sans lettres, signes d'une page-image)."""
    if not t or "(cid:" in t:
        return False
    letters = sum(c.isalpha() for c in t)
    return letters >= 0.4 * len(t.replace(" ", "").replace("\n", "")) if t.strip() else False


def _pages_pypdf(pdf_path: str) -> list[str]:
    reader = pypdf.PdfReader(pdf_path, strict=False)
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise PdfUnreadable(MSG_PASSWORD)
        except PdfUnreadable:
            raise
        except Exception:
            raise PdfUnreadable(MSG_PASSWORD) from None
    out = []
    for page in reader.pages:
        try:
            out.append((page.extract_text() or "").strip())
        except Exception:
            out.append("")  # page abîmée : on essaie une autre méthode ensuite
    return out


def _pages_pdfium(pdf_path: str) -> list[str]:
    pdfium = ensure_package("pypdfium2")
    doc = pdfium.PdfDocument(pdf_path)
    try:
        out = []
        for i in range(len(doc)):
            tp = doc[i].get_textpage()
            out.append((tp.get_text_range() or "").replace("\r\n", "\n").strip())
            tp.close()
        return out
    finally:
        doc.close()


def extract_text_from_pdf(pdf_path: str) -> str:
    """Texte d'un PDF : deux lecteurs de texte (pypdf, pdfium), puis lecture des scans (OCR) pour les pages-images.
    En cas d'échec, lève PdfUnreadable avec un message simple (abîmé, mot de passe, scan illisible...)."""
    st = os.stat(pdf_path)
    cache_key = (os.path.abspath(pdf_path), st.st_size, st.st_mtime)
    if cache_key in _text_cache:
        return _text_cache[cache_key]
    with open(pdf_path, "rb") as f:
        head = f.read(1024)
    if b"%PDF" not in head:
        raise PdfUnreadable(MSG_DAMAGED)
    pages_a, pages_b, err = [], [], None
    try:
        pages_a = _pages_pypdf(pdf_path)
    except PdfUnreadable:
        raise
    except Exception as e:
        err = e
    try:
        pages_b = _pages_pdfium(pdf_path)
    except Exception as e:
        if not pages_a:
            msg = str(e).lower()
            raise PdfUnreadable(MSG_PASSWORD if "password" in msg else MSG_DAMAGED) from None
    n = max(len(pages_a), len(pages_b))
    if n == 0:
        raise PdfUnreadable(MSG_DAMAGED) from err
    pages = []
    for i in range(n):  # pour chaque page, la meilleure des deux lectures
        a = pages_a[i] if i < len(pages_a) else ""
        b = pages_b[i] if i < len(pages_b) else ""
        good = [t for t in (a, b) if _looks_like_text(t)]
        pages.append(max(good, key=len) if good else "")
    todo = [i for i, t in enumerate(pages) if len(t) < OCR_MIN_CHARS_PER_PAGE]  # pages sans texte (images)
    text = "\n\n".join(p for p in pages if p).strip()
    if todo and (len(text) < MIN_TEXT_CHARS or len(todo) > 0.3 * n):  # scan complet, ou beaucoup de pages-images
        print(f"Ce PDF est un scan (ou en contient) : lecture automatique de {len(todo)} page(s). Cela peut prendre quelques minutes...",
              file=sys.stderr)
        ocr_failed = None
        try:
            for i, t in ocr_pages(pdf_path, todo).items():
                if len(t) > len(pages[i]):
                    pages[i] = t
        except PdfUnreadable as e:
            ocr_failed = e
            print("[lecture] pages scannées non lues : seules les pages de texte sont utilisées.", file=sys.stderr)
        text = "\n\n".join(p for p in pages if p).strip()
        if sum(c.isalpha() for c in text) < SHORT_DOC_LETTERS:
            raise ocr_failed or PdfUnreadable(MSG_SCAN_BAD)
    if sum(c.isalpha() for c in text) < SHORT_DOC_LETTERS:  # un document court mais avec du vrai texte est lu quand même
        raise PdfUnreadable(MSG_SCAN_BAD)
    _text_cache[cache_key] = text
    return text


def fetch_thesis_from_database(thesis_id: str) -> str:
    """Source B : thèse trouvée dans la base de données EMINES.

    >>> À COMPLÉTER quand l'API des sites de thèses sera fournie. <<<
    Cette fonction doit renvoyer le TEXTE de la thèse. Deux cas possibles :
      - l'API renvoie le texte directement -> le renvoyer tel quel ;
      - l'API renvoie un lien/fichier PDF -> le télécharger puis appeler
        extract_text_from_pdf(chemin_local).
    """
    raise NotImplementedError(
        "L'API de la base de données n'est pas encore branchée "
        "(fetch_thesis_from_database dans summarizer.py)."
    )
