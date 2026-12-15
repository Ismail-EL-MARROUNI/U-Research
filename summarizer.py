"""
U-Research - Agent IA de veille scientifique (EMINES / UM6P).

FICHIER À LANCER : python summarizer.py (ou double-clic sur Lancer.bat).
Sans option, l'interface s'ouvre dans le navigateur. Au premier lancement, ce qui manque s'installe tout seul.

Le programme est découpé en un fichier par fonctionnalité (voir LISEZ-MOI.md) :
    parametres.py          dossier des données, installation des bibliothèques
    prompts.py             consignes données à l'IA
    moteur_ia.py           Llama 3.2 3B sur l'ordinateur (Ollama)
    lecture_pdf.py         texte des PDF (+ OCR des scans)
    analyse_theses.py      résumé, revue scientifique, revue de littérature, comparaison
    comptes_historique.py  comptes, bibliothèque, historique
    taches_fond.py         analyses en arrière-plan
    outils_recherche.py    clés des sites et outils communs de la recherche d'articles
    recherche_semantique.py  recherche par le sens : expressions gardées entières, classement par le sens
    sources_articles.py    une fonction par base : OpenAlex, Semantic Scholar, arXiv, HAL, Scopus, Springer, Web of Science, EBSCO
    recherche_articles.py  recherche dans les sources cochées, fusion des doublons, tri
    indicateurs.py         h-index d'un chercheur
    veille.py              synthèse et suivi de sujets
    chat_ia.py             conversation avec l'IA
    theses_emines.py       index des thèses EMINES, « cette piste existe-t-elle déjà ? »
    questions_auteurs.py   questions sur un chercheur, sources vérifiées
    serveur_web.py         serveur local qui relie l'interface aux fonctionnalités
    interface/page.html    l'interface (HTML, CSS, JavaScript) ; interface/images : logos, photo, vidéo
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # pour trouver les autres fichiers du dossier

import analyse_theses
from analyse_theses import TASKS, choose_task, compare_theses
from lecture_pdf import choose_pdf_file, choose_pdf_files
from moteur_ia import describe_key, get_api_key
from serveur_web import run_web_interface


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Résumé / revue scientifique / revue de littérature de thèse (Llama 3.2 3B).")
    parser.add_argument("pdf", nargs="?", help="chemin du PDF (sinon une fenêtre s'ouvre)")
    parser.add_argument("--resume", action="store_true", help="faire le résumé (fonctionnalité 1)")
    parser.add_argument("--revue", action="store_true", help="faire la revue scientifique (fonctionnalité 2)")
    parser.add_argument("--litterature", action="store_true", help="faire la revue de littérature (fonctionnalité 3)")
    parser.add_argument("--comparer", nargs="+", metavar="PDF", help="comparer plusieurs thèses (fonctionnalité 4)")
    parser.add_argument("--complet", action="store_true", help="lire la thèse en entier (beaucoup plus long)")
    parser.add_argument("--fenetres", action="store_true", help="utiliser de petites fenêtres au lieu de l'interface web")
    parser.add_argument("--db", metavar="ID", help="identifiant d'une thèse de la base EMINES")
    args = parser.parse_args()

    analyse_theses.FULL_MODE = args.complet
    # Sans option : on ouvre l'interface U-Research dans le navigateur
    if not (args.pdf or args.db or args.resume or args.revue or args.litterature or args.comparer
            or args.fenetres):
        run_web_interface()
        raise SystemExit(0)

    try:
        api_key = get_api_key()  # demandée en premier si elle n'est pas encore enregistrée
    except RuntimeError as e:
        sys.exit(f"Erreur : {e}")
    print(f"Moteur utilisé : {describe_key(api_key)}")

    task_name = ("comparaison" if args.comparer else "litterature" if args.litterature
                 else "revue" if args.revue else "resume" if args.resume else choose_task())
    if task_name not in TASKS:
        sys.exit("Aucun choix effectué.")
    task = TASKS[task_name]

    if task_name == "comparaison":  # plusieurs PDF : traité à part
        paths = args.comparer or choose_pdf_files()
        try:
            result = compare_theses(paths)
        except (ValueError, RuntimeError, NotImplementedError, OSError) as e:
            sys.exit(f"Erreur : {e}")
        print("\n" + "=" * 60 + "\n" + task["title"] + "\n" + "=" * 60 + "\n")
        print(result)
        names = "_".join(os.path.splitext(os.path.basename(p))[0][:20] for p in paths[:3])
        out_path = os.path.join(os.path.dirname(os.path.abspath(paths[0])), "comparaison_" + names + ".txt")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(result)
        print(f"\nEnregistré dans : {out_path}")
        sys.exit(0)

    if not args.pdf and not args.db:
        args.pdf = choose_pdf_file()
        if not args.pdf:
            sys.exit("Aucun fichier choisi.")

    try:
        result = task["function"](pdf_path=args.pdf, thesis_id=args.db)
    except (ValueError, RuntimeError, NotImplementedError, OSError) as e:
        sys.exit(f"Erreur : {e}")

    print("\n" + "=" * 60 + "\n" + task["title"] + "\n" + "=" * 60 + "\n")
    print(result)

    if args.pdf:  # on garde aussi le résultat dans un fichier texte à côté du PDF
        out_path = os.path.splitext(args.pdf)[0] + task["suffix"]
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(result)
        print(f"\nEnregistré dans : {out_path}")
