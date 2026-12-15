"""Paramètres communs : dossier des données « U-Research », installation automatique des bibliothèques (requests, pypdf)."""
import argparse
import importlib
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# Données (clé API, comptes, historique, résultats) : dossier « U-Research » de votre session Windows,
# pour qu'elles ne se perdent pas si le fichier du programme change de place.
DATA_DIR = os.path.join(os.path.expanduser("~"), "U-Research")
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = HERE
KEY_FILE = os.path.join(DATA_DIR, "cle_api.txt")
for _name in ("cle_api.txt", "comptes.json", "historique.json"):  # reprise des fichiers de l'ancienne version
    _old, _new = os.path.join(HERE, _name), os.path.join(DATA_DIR, _name)
    try:
        if _old != _new and os.path.isfile(_old) and not os.path.isfile(_new):
            with open(_old, "rb") as _f, open(_new, "wb") as _g:
                _g.write(_f.read())
    except OSError:
        pass


# --------------------------------------------------------------------------
# 0. Installation automatique des bibliothèques manquantes
# --------------------------------------------------------------------------
def ensure_package(import_name: str, pip_name: str | None = None):
    """Importe un module ; s'il manque, l'installe automatiquement avec pip."""
    try:
        return importlib.import_module(import_name)
    except ImportError:
        pip_name = pip_name or import_name
        print(f"Installation de « {pip_name} » (une seule fois)...", file=sys.stderr)
        result = subprocess.run([sys.executable, "-m", "pip", "install", pip_name])
        if result.returncode != 0:
            sys.exit(
                f"Impossible d'installer « {pip_name} ». Vérifiez votre connexion internet "
                f"puis relancez le programme."
            )
        importlib.invalidate_caches()
        return importlib.import_module(import_name)


requests = ensure_package("requests")
pypdf = ensure_package("pypdf")

# --------------------------------------------------------------------------
# Configuration (valeurs par défaut ; on n'a normalement pas à y toucher)
# --------------------------------------------------------------------------
import re
import threading
import json
import time
