# U-Research : le code découpé par fonctionnalité

Le programme fait exactement la même chose qu'avant. Il est seulement rangé en un fichier par fonctionnalité.

**Lancer :** mettez tous les fichiers et le dossier `interface` dans le même dossier, puis lancez `python summarizer.py` (ou `Lancer.bat`).

## Comment les fichiers s'enchaînent

```
interface/page.html  (ce que voit l'utilisateur : boutons, champs, résultats)
        │  chaque clic envoie une demande  /api/...
        ▼
serveur_web.py  (reçoit la demande et appelle la bonne fonctionnalité)
        │
        ├─ analyse_theses.py ──► lecture_pdf.py  (texte du PDF)
        │        └──────────────► moteur_ia.py   (Llama 3.2 3B) ◄── prompts.py (consignes)
        ├─ recherche_articles.py ──► sources_articles.py ──► outils_recherche.py
        │        └──────────────► recherche_semantique.py (sens du sujet)
        ├─ veille.py, indicateurs.py, theses_emines.py, questions_auteurs.py, chat_ia.py
        └─ comptes_historique.py, taches_fond.py
```

## Les fichiers, un par un

| Fichier | À quoi il sert | Fonctions principales |
|---|---|---|
| `summarizer.py` | **Point de départ.** Ouvre l'interface, ou lance une tâche en ligne de commande. | bloc `if __name__ == "__main__"` |
| `parametres.py` | Dossier des données `U-Research`. Installe tout seul les bibliothèques manquantes. | `ensure_package` |
| `prompts.py` | Les **consignes données à l'IA** : une par tâche. | `FINAL_PROMPT`, `REVIEW_FINAL_PROMPT`, `LIT_FINAL_PROMPT`, `COMPARE_PROMPT` |
| `moteur_ia.py` | **L'IA** : Llama 3.2 3B tourne sur l'ordinateur grâce à Ollama, sans clé ni internet. Le bouton « Arrêter » coupe la connexion avec Llama : l'arrêt est immédiat. | `ensure_local_model`, `call_qwen`, `CANCEL` |
| `lecture_pdf.py` | Récupère le texte d'un PDF. Pour un PDF scanné (image), utilise l'OCR, dans un processus séparé pour qu'un plantage ne bloque jamais l'agent. | `extract_text_from_pdf`, `ocr_pages` |
| `analyse_theses.py` | **Fonctionnalités 1 à 4** : résumé, revue scientifique, revue de littérature, comparaison. | `summarize_thesis`, `review_thesis`, `literature_review_thesis`, `compare_theses` |
| `taches_fond.py` | Fait tourner une analyse en arrière-plan, pour que l'interface reste utilisable. | `_run_job` |
| `comptes_historique.py` | Comptes UM6P (fichier `comptes.json` dans `C:\\Users\\<nom>\\U-Research`), bibliothèque de documents, historique des conversations. | `_hash_password`, `_load_history` |
| `outils_recherche.py` | Clés des sites (Elsevier, Springer, Web of Science, EBSCO…) : ajouter, retirer ou remettre une clé (« Connexions »), et format commun d'un article. | `_src_key`, `src_keys_save`, `_http_json`, `_paper` |
| `recherche_semantique.py` | **Recherche par le sens** : garde les sujets composés entiers et classe les résultats par leur sens. | `concepts`, `boolean_query`, `rank_by_meaning` |
| `sources_articles.py` | **Une fonction par base scientifique** (OpenAlex, Semantic Scholar, arXiv, HAL, Scopus, Springer, Web of Science, EBSCO). | `_search_openalex`, `_search_wos`, `_search_ebsco`… |
| `recherche_articles.py` | Cherche **seulement dans les sources cochées**, fusionne les doublons, filtre et trie. | `search_papers`, `similar_papers` |
| `indicateurs.py` | h-index d'un chercheur, après vérification du nom. | `author_indicators` |
| `veille.py` | Synthèse d'articles par l'IA et suivi de sujets. | `papers_synthesis`, `veille_check` |
| `chat_ia.py` | Conversation avec l'IA, avec ou sans thèse jointe. Contient aussi les réponses fixes à « qui es-tu ? » et aux questions sur l'EMINES. | `chat_answer`, `IDENTITY_ANSWER`, `EMINES_ANSWER` |
| `theses_emines.py` | Index des thèses EMINES et vérification « cette piste existe-t-elle déjà ? ». | `thesis_search`, `emines_search`, `thesis_check` |
| `questions_auteurs.py` | Questions sur un chercheur : réponse tirée d'OpenAlex et HAL. | `author_lookup`, `web_context` |
| `serveur_web.py` | Serveur local (adresse 127.0.0.1) qui relie la page aux fonctionnalités. | classe `_Handler`, `run_web_interface` |
| `interface/page.html` | L'interface : HTML (structure), CSS (style) et JavaScript (clics). | |

## Comment l'IA est utilisée (questions probables à la soutenance)

1. **Pourquoi une IA locale ?** Llama 3.2 3B tourne sur le PC via Ollama : pas de clé payante, pas d'envoi des thèses sur internet. Les réglages sont dans `_call_ollama` : `temperature 0.2`, pour des réponses stables et peu inventives, et un contexte de 8192 tokens.
2. **Une thèse est trop longue pour l'IA :** `split_text` la coupe en morceaux.
   - **Analyse rapide** (`select_chunks`) : l'IA lit le début, la fin et les passages les plus riches en mots-clés (méthode, résultats…).
   - **Analyse complète** (`summarize_text`) : l'IA prend des notes sur chaque morceau, puis fait la synthèse de ces notes. On appelle ça la méthode « map-reduce ».
3. **Les prompts** (`prompts.py`) imposent un plan et le français, et interdisent d'inventer.
4. **Contrôle des chiffres** (`check_numbers`) : le programme vérifie que chaque chiffre cité par l'IA existe dans la thèse. Sinon, il le signale.
5. **Questions sur une thèse jointe** (`best_excerpts`) : on donne à l'IA seulement les passages qui contiennent les mots de la question. Un mot rare compte davantage. C'est le principe du RAG : retrouver les bons passages, puis faire répondre l'IA.
6. **Thèses EMINES** (`theses_emines.py`) : classement des passages avec **BM25**, un score de pertinence classique des moteurs de recherche.
7. **Recherche par le sens** (`recherche_semantique.py`). Quand on cherche « machine learning », on ne veut pas les articles sur « machine » seule ni sur « learning » seul. Trois étapes :
   - **découper le sujet en notions** (`concepts`) : « machine learning for phosphate flotation » donne « machine learning » + « phosphate flotation ». Les petits mots comme « pour », « for » ou « avec » séparent deux notions. Les mots comme « de » ou « par » restent dans l'expression (« réseaux de neurones ») ;
   - **chercher les expressions entières** dans chaque base, entre guillemets : `"machine learning" AND "phosphate flotation"`. Pour OpenAlex, l'agent utilise d'abord sa recherche par le sens (`search.semantic`) ;
   - **reclasser par le sens** (`rank_by_meaning`) : un modèle d'embeddings (granite-embedding, multilingue, via Ollama) transforme le sujet et chaque article en vecteurs. On compare leurs sens par la similarité cosinus. Les articles qui ne contiennent aucune des expressions et dont le sens est éloigné sont écartés.
8. **Chiffres jamais inventés** : le h-index, les citations et les articles viennent des bases (OpenAlex, HAL, Web of Science…), pas de l'IA.
9. **Sécurité** :
   - les mots de passe sont hachés avec PBKDF2-SHA256 (200 000 tours) et un sel ;
   - le serveur n'est accessible que depuis l'ordinateur lui-même.

## Réponses fixes (pour que l'IA n'invente pas)

- **« Qui es-tu ? »** (`chat_ia.py`, `IDENTITY_ANSWER`) : le programme répond avec un texte écrit à l'avance, sans demander à l'IA.
- **« Quelles sont les thématiques de l'EMINES ? »** (`chat_ia.py`, `EMINES_ANSWER`) : réponse vérifiée à partir des sites de l'école et de l'UM6P. Pour les autres questions sur l'EMINES, l'IA reçoit ces faits vérifiés (`EMINES_FACTS`).

Raison : un petit modèle comme Llama 3.2 3B ne connaît pas l'EMINES et invente facilement. On lui donne donc les faits, au lieu de le laisser deviner.


## Recherche par le sens : ce qui garantit des résultats sur TOUT le sujet

- Le sujet est découpé en notions entières (`concepts`) : « machine learning supply chain » → « machine learning » + « supply chain ».
- Chaque base reçoit toutes les notions à la fois. HAL les cherche dans le titre, le résumé et les mots-clés (`_hal_clause`), pas dans le texte intégral, qui ramenait des documents hors sujet.
- `rank_by_meaning` garde seulement les articles qui traitent tout le sujet : toutes les notions dans le titre ou le résumé, ou trouvées ainsi par la base (`par_champs`), ou très proches par le sens (embeddings d'Ollama). Un article qui ne parle que d'une des notions est écarté.
- Ajouter ou retirer une clé, une thèse EMINES, une conversation ou un sujet de veille ne change pas la recherche : c'est vérifié par un test automatique (même requête et mêmes résultats après chaque modification).

## Filtres Université, Années et Auteur (version W)

- **Université** : chaque base reçoit le filtre dans son propre champ (OpenAlex : fiche de l'établissement vérifiée par son nom ; HAL : `structName_t` ; Scopus : `AFFIL` ; Web of Science : `OG=` ; Springer : `orgname` ; EBSCO : `AF`). Ensuite, `inst_match` vérifie l'affiliation de chaque article. UM6P et EMINES sont reconnus sous toutes leurs formes (`institution_info`). Pour EMINES, l'affiliation doit citer EMINES.
- **Années** : envoyées à chaque base, puis vérifiées article par article. Un article sans année est écarté.
- **Auteur** : `author_match` vérifie le nom (ordre, accents et initiales tolérés). Semantic Scholar passe par la fiche de l'auteur. Les **thèses de l'auteur** (OpenAlex, HAL) sont cherchées en plus et affichées à part.
- **Clés** : une nouvelle clé remplace l'ancienne, même saisie dans « Ajouter une autre clé » sous le nom de la base (`key_source_for`).
- **Thèses EMINES en PDF** : deux boutons, « Ajouter des thèses » et « Ajouter des articles » (voir version Y pour le rangement).

## Version Y (15 décembre 2026)

- **Université + années (« Articles scientifiques »)** : plus aucune base n'est crue sur parole. Chaque article dont l'affiliation, l'auteur ou l'année n'est pas connu est vérifié sur sa fiche OpenAlex (`_verify_with_openalex` dans `recherche_articles.py` : par DOI, sinon par titre identique). S'il n'est pas confirmé, il est écarté. Si OpenAlex ne répond pas, seuls les articles certains sont affichés et un message prévient l'utilisateur.
- **Demande d'articles écrite dans le chat** (« articles de l'UM6P en 2006 ») : `article_request` reconnaît l'université, les années et le sujet ; `article_reply` lance la vraie recherche filtrée et affiche la liste vérifiée. L'IA n'écrit rien elle-même : aucun article inventé.
- **Thèses et articles EMINES** : rangés dans deux dossiers (`Theses_EMINES` et `Theses_EMINES/Articles`). Deux icônes, « Thèses » et « Articles », ouvrent chacune un tableau avec « Voir » (ouvre le PDF) et « Retirer ». Les anciens articles de la version W sont déplacés automatiquement (`_migrate_kinds`).
- **Lecture des PDF** (`lecture_pdf.py`) : deux lecteurs de texte (pypdf et pdfium), puis quatre lecteurs de scans, essayés l'un après l'autre : tesseract, rapidocr, la lecture de texte intégrée à Windows, et rapidocr installé à part. Si rien ne marche, le message est simple et en rouge (scan, mot de passe, fichier abîmé), sans mot technique.
- **Formules** : données seulement si on les demande, avec leurs conditions et « Merci de vérifier ces formules » (`apply_formula_policy` dans `chat_ia.py`).
- **Explorer une idée de recherche** : changer de mode ouvre un nouveau contexte. Les documents et réponses d'avant ne sont plus envoyés. La question est traitée comme une idée, avec les six rubriques. Si la méthode n'est pas suivie, l'agent redemande une fois tout seul ; sinon, il affiche un message à l'écran.
- **Bouton « Relancer (nouvelle réponse) »** sous la dernière réponse : redemande la même question sans le contexte précédent (comme après un redémarrage du programme).
- **Accueil** : « Articles scientifiques » en haut à la place de « Résumer un article » (le résumé reste dans les outils). **Historique** : la case de recherche ne chevauche plus la liste.

