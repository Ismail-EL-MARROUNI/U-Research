# U-Research

U-Research est une application locale d'aide à la recherche scientifique. Elle permet d'analyser des PDF, de rechercher des publications et de suivre des sujets depuis une interface web ouverte sur l'ordinateur de l'utilisateur.

## Comment l'utiliser

Suivez les étapes ci-dessous dans l’ordre. Les installations ne sont à faire qu’une seule fois sur chaque ordinateur.

### 1. Installer Python

Python est le logiciel nécessaire pour lancer U-Research.

1. Ouvrez la [page officielle de téléchargement de Python pour Windows](https://www.python.org/downloads/windows/).
2. Téléchargez une version de **Python 3.10 ou plus récente**.
3. Ouvrez le fichier téléchargé pour lancer l’installation.
4. Si l’option **Add python.exe to PATH** apparaît, cochez-la avant de cliquer sur **Install**.
5. Attendez la fin de l’installation.

Pour vérifier que Python fonctionne, ouvrez le menu **Démarrer**, recherchez **PowerShell**, puis ouvrez-le. Saisissez cette commande et appuyez sur **Entrée** :

```powershell
python --version
```

PowerShell doit afficher un numéro de version, par exemple `Python 3.13.x`.

### 2. Vérifier pip

`pip` permet à Python d’installer les bibliothèques dont U-Research a besoin.

Dans la même fenêtre PowerShell, saisissez :

```powershell
python -m pip --version
```

Si un numéro de version s’affiche, passez à l’étape suivante. Si `pip` est absent, saisissez :

```powershell
python -m ensurepip --upgrade
```

Puis vérifiez de nouveau avec `python -m pip --version`.

### 3. Installer Ollama

Ollama est le logiciel qui fait fonctionner le modèle d’intelligence artificielle sur votre ordinateur.

Dans PowerShell, copiez la commande d’installation officielle pour Windows, puis appuyez sur **Entrée** :

```powershell
irm https://ollama.com/install.ps1 | iex
```

Attendez la fin de l’installation. Fermez ensuite PowerShell, ouvrez-le de nouveau et vérifiez qu’Ollama est disponible :

```powershell
ollama --version
```

### 4. Télécharger le modèle d’intelligence artificielle

Dans PowerShell, saisissez :

```powershell
ollama pull llama3.2:3b
```

Cette commande télécharge **Llama 3.2 3B**, le modèle utilisé par U-Research. Le téléchargement représente environ 2 Go et peut prendre plusieurs minutes selon votre connexion Internet.

Attendez que la commande soit terminée avant de passer à l’étape suivante.

### 5. Télécharger U-Research

1. Ouvrez le [dépôt GitHub U-Research](https://github.com/Ismail-EL-MARROUNI/U-Research).
2. Cliquez sur le bouton vert **Code**.
3. Cliquez sur **Download ZIP**.
4. Une fois le téléchargement terminé, retrouvez le fichier ZIP dans votre dossier **Téléchargements**.
5. Faites un clic droit sur le fichier ZIP, puis choisissez **Extraire tout**.
6. Ouvrez le dossier obtenu. Vous devez y voir le fichier `Lancer.bat`.

### 6. Lancer l’application

Double-cliquez sur `Lancer.bat`.

Une fenêtre de commande s’ouvre. Au premier lancement, U-Research peut installer automatiquement des bibliothèques Python manquantes. Laissez la fenêtre ouverte et attendez la fin de l’installation.

L’interface s’ouvre ensuite dans votre navigateur par défaut : Microsoft Edge, Google Chrome ou un autre navigateur installé sur votre ordinateur. **Gardez la fenêtre de commande ouverte pendant que vous utilisez U-Research.**

 Si le message `Cliquer sur une touche du clavier pour continuer` apparait pendant le premier lancement, il faut cliquer sur une touche de clavier, Powershell se ferme, relancer le fichier `Lancer.bat`, l'installation continuera normalement et l'interface Web du projet s'ouvre.

Les prochains lancements se font de la même manière : ouvrez le dossier du projet et double-cliquez sur `Lancer.bat`.

### 7. Quitter l'application

Pendant que vous utilisez U-Research dans votre navigateur, la fenêtre de commande (Powershell) ouverte par `Lancer.bat` reste active.

Pour arrêter l’application :

1. Revenez à cette fenêtre de commande.
2. Appuyez sur **Ctrl + C**.
3. Windows demande une confirmation, tapez **O** pour « Oui », puis appuyez sur **Entrée**.

U-Research s’arrête. Vous pouvez ensuite fermer son onglet dans le navigateur.

> **Remarque :** fermer uniquement l’onglet U-Research ne suffit pas à arrêter l’application. La fenêtre de commande et le serveur local restent actifs tant que vous ne les arrêtez pas dans Powershell par Ctrl + C.

## Fonctionnalités

- Résumé, revue scientifique, revue de littérature et comparaison de documents PDF.
- Recherche d'articles dans plusieurs sources scientifiques, avec filtres par établissement, année et auteur, dédoublonnage et classement sémantique.
- Bibliothèque de documents, historique des analyses et veille thématique.
- Exploration des thèses EMINES et consultation d'indicateurs bibliographiques.
- Assistant de recherche utilisant un modèle local via Ollama.

Certaines sources d'articles nécessitent une connexion Internet ou une clé API propre au fournisseur. Le modèle de génération de texte fonctionne localement avec Ollama.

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

