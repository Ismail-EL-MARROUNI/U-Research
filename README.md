# U-Research

U-Research est une application locale d'aide à la recherche scientifique. Elle permet d'analyser des PDF, de rechercher des publications et de suivre des sujets depuis une interface web ouverte sur l'ordinateur de l'utilisateur.

## Fonctionnalités

- Résumé, revue scientifique, revue de littérature et comparaison de documents PDF.
- Recherche d'articles dans plusieurs sources scientifiques, avec filtres par établissement, année et auteur, dédoublonnage et classement sémantique.
- Bibliothèque de documents, historique des analyses et veille thématique.
- Exploration des thèses EMINES et consultation d'indicateurs bibliographiques.
- Assistant de recherche utilisant un modèle local via Ollama.

Certaines sources d'articles nécessitent une connexion Internet ou une clé API propre au fournisseur. Le modèle de génération de texte fonctionne localement avec Ollama.

## Prérequis

- Python 3.10 ou plus récent, avec `pip` disponible.
- [Ollama](https://ollama.com/download) pour les fonctions d'analyse et de génération de texte.
- Une connexion Internet au premier lancement pour installer les bibliothèques Python manquantes et télécharger le modèle local. La recherche d'articles en ligne nécessite également une connexion.

Le programme installe automatiquement les bibliothèques Python dont il a besoin lorsqu'elles manquent. Le modèle local par défaut est `llama3.2:3b` ; son téléchargement peut prendre du temps au premier usage.

## Démarrage

Depuis la racine du projet :

```powershell
python summarizer.py
```

Sous Windows, un double-clic sur `Lancer.bat` produit le même résultat. L'application démarre un serveur sur `127.0.0.1` et ouvre l'interface dans le navigateur. Le port initial est `8765` ; si celui-ci est occupé, un autre port proche est choisi.

## Utilisation en ligne de commande

```powershell
python summarizer.py --resume "chemin\vers\document.pdf"
python summarizer.py --revue "chemin\vers\document.pdf"
python summarizer.py --litterature "chemin\vers\document.pdf"
python summarizer.py --comparer "document1.pdf" "document2.pdf"
```

Utilisez `python summarizer.py --help` pour voir toutes les options, notamment `--complet` pour une lecture plus approfondie du PDF.

## Organisation du projet

| Chemin | Rôle |
| --- | --- |
| `summarizer.py` | Point d'entrée de l'application et interface en ligne de commande. |
| `serveur_web.py` et `interface/` | Serveur local et interface web. |
| `analyse_theses.py`, `lecture_pdf.py`, `prompts.py`, `moteur_ia.py` | Lecture des PDF et analyses avec le modèle local. |
| `recherche_articles.py`, `sources_articles.py`, `recherche_semantique.py` | Interrogation des sources scientifiques et classement des résultats. |
| `veille.py`, `indicateurs.py`, `theses_emines.py` | Veille, indicateurs et index documentaire. |
| `comptes_historique.py`, `taches_fond.py`, `parametres.py` | Données locales, tâches en arrière-plan et configuration. |

Les données de l'application sont enregistrées dans le dossier `U-Research` du répertoire personnel de l'utilisateur. Les clés de services et les données personnelles sont à configurer localement ; elles ne sont pas nécessaires dans le dépôt de code.

