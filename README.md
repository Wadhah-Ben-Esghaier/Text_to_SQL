# Text-to-SQL vérifié

Projet TDLOG. La commande `ask` transmet une question et le schéma de Chinook à un modèle local via Ollama. Le SQL proposé est affiché, analysé par le parser maison, vérifié contre le schéma puis exécuté en lecture seule. Les commandes `parse` et `run` permettent toujours de partir d'une requête SQL écrite à la main. Le contrôle de syntaxe et de noms ne garantit pas que le modèle a correctement compris la question.

## Fichiers du projet

| Fichier | Rôle |
| --- | --- |
| [`Design.md`](Design.md) | Grammaire EBNF du sous-ensemble SQL visé. |
| [`src/Lexer.py`](src/Lexer.py) | Produit des jetons typés avec leur ligne et leur colonne. |
| [`src/parser.py`](src/parser.py) | Analyse les jetons par descente récursive. `parse_sql(sql)` renvoie un `SelectQuery`. |
| [`src/sql_ast.py`](src/sql_ast.py) | Définit les dataclasses de l’AST pour les colonnes, les tables et les clauses SQL. |
| [`src/checker.py`](src/checker.py) | Vérifie les tables, colonnes et alias de l'AST à partir du schéma, sans ouvrir la base. |
| [`src/render.py`](src/render.py) | Réécrit un AST en SQL ; sert aux propriétés hypothesis (aller-retour, test différentiel). |
| [`src/db.py`](src/db.py) | Ouvre Chinook en lecture seule, exécute les requêtes acceptées par le parser et le vérificateur, et lit le schéma (`read_schema`). |
| [`tests/t2s.py`](tests/t2s.py) | Fournit les commandes `parse`, `run` et `ask`. |
| [`tests/cli_display.py`](tests/cli_display.py) | Met en forme l'AST et les résultats de la démonstration. |
| [`data/Chinook_Sqlite.sqlite`](data/Chinook_Sqlite.sqlite) | Base d’exemple SQLite fournie avec le projet. |
| [`tests/test_text_to_sql.py`](tests/test_text_to_sql.py) | Tests automatisés du lexer, du parser, de SQLite et de la ligne de commande. |
| [`tests/test_grammar_extensions.py`](tests/test_grammar_extensions.py) | Les 12 requêtes de l'atelier et les tests de `JOIN`, `AVG` et `SELECT DISTINCT`. |
| [`tests/test_checker.py`](tests/test_checker.py) | Tests du vérificateur (noms et agrégats mal placés) avec un petit schéma écrit à la main. |
| [`tests/test_edges.py`](tests/test_edges.py) | Cas limites de la garde trouvés en séance 8 : Unicode, `\x0b`, borne de `LIMIT`, NUL, agrégats. |
| [`tests/test_properties.py`](tests/test_properties.py) | Propriétés hypothesis : aller-retour AST → SQL → AST, « la garde accepte ⇒ SQLite exécute », positions des erreurs. |
| [`requirements-dev.txt`](requirements-dev.txt) | Outils de test : pytest, pytest-cov, hypothesis. |
| [`src/llm.py`](src/llm.py) | Contrat `LLMClient.to_sql(question, schema)` et erreurs du modèle. |
| [`src/ollama_client.py`](src/ollama_client.py) | Prompt SQL et appel HTTP local à Ollama, avec délai maximal. |
| [`src/pipeline.py`](src/pipeline.py) | Génération, contrôles et appel de l'exécuteur fourni par l'appelant. |
| [`tests/fake_llm.py`](tests/fake_llm.py) | Faux modèle utilisé dans les tests : une réponse fixe, ou une liste de réponses rendues dans l'ordre. |
| [Workflow GitHub Actions](.github/workflows/tests.yml) | Lance la suite de tests à chaque push et pull request. |
| [`docs/tdlog-text-to-sql.html`](docs/tdlog-text-to-sql.html#marche) | Consigne du jalon et exemples de démonstration. |

## Poser une question avec Ollama (partie B)

Prérequis : Python 3.10 ou supérieur, [Ollama](https://ollama.com/download) installé et ouvert.
Aucune dépendance Python supplémentaire : le client utilise `urllib.request`.

Télécharger le petit modèle employé dans l'atelier :

```sh
ollama pull qwen2.5:0.5b
```

Depuis la racine du dépôt :

```sh
python tests/t2s.py ask "How many customers are there?" --pretty
python tests/t2s.py ask "Which customers live in France? Give first and last names." --pretty
python tests/t2s.py ask "List the names of all genres." --model qwen2.5:0.5b --timeout 180
```

`ask` affiche le SQL proposé avant de le contrôler, puis les lignes ou la raison du refus.
`--pretty` affiche un tableau avec les noms de colonnes, même pour un résultat vide.
`--model` choisit un modèle déjà téléchargé ; `--timeout` fixe le délai maximal en secondes
(120 par défaut). Le serveur est local : `http://localhost:11434`.
Si aucun serveur ne répond, ouvrir Ollama ; sur une installation sans application,
lancer `ollama serve` dans un autre terminal. Ne pas lancer un second serveur si
Ollama écoute déjà sur ce port.

Le modèle peut se tromper ou utiliser une construction SQL hors grammaire :
un refus expliqué fait partie du comportement prévu. Quand la garde refuse le SQL
proposé, `ask` renvoie au modèle la requête refusée et la raison du refus, puis
affiche le nouveau SQL proposé : c'est la réparation. `--attempts` fixe le nombre
d'appels au modèle (2 par défaut, donc une réparation ; `--attempts 1` la désactive).
Une erreur d'Ollama ou de SQLite n'est pas renvoyée au modèle.

### Vérifier B sans modèle installé

```sh
python -m pytest -q tests/test_pipeline.py tests/test_ask_cli.py tests/test_ollama_client.py
```

Ces tests utilisent un `FakeLLM`, une petite base temporaire ou Chinook et un
transport HTTP simulé. Ils n'appellent aucun modèle réel.
Le faux modèle n'est pas proposé comme mode utilisateur de `ask` :
une démonstration avec un faux doit être présentée comme un test.

### Essai réel facultatif sous PowerShell

Après ouverture d'Ollama et téléchargement du modèle :

```powershell
$env:T2S_TEST_OLLAMA = "1"
$env:T2S_OLLAMA_MODEL = "qwen2.5:0.5b"
python -m pytest -q tests/test_ollama_live.py
Remove-Item Env:T2S_TEST_OLLAMA
Remove-Item Env:T2S_OLLAMA_MODEL
```

Cet essai pose une question au vrai modèle et compare sa réponse au SQL de référence.
Il peut échouer si le modèle se trompe ; il est exclu des tests ordinaires par défaut.
Validation locale sous Windows avec Python 3.12 et 3.14 : 117 tests réussis
(167 sous-cas) et 1 test Ollama ignoré. Le test réel reste à exécuter sur une machine
avec Ollama et le modèle installés.

## Tester une requête avec `t2s.py`

Depuis la racine du dépôt, entre dans le dossier `tests/` et passe la requête SQL entre guillemets.

```sh
cd tests
python t2s.py parse "SELECT FirstName FROM Customer"
python t2s.py run "SELECT FirstName FROM Customer ORDER BY CustomerId LIMIT 3"
```

- `parse` vérifie la syntaxe selon la grammaire du projet et affiche l'arbre syntaxique (AST). Si le parser rencontre une erreur, il indique la ligne et la colonne du jeton en cause.
- `run` vérifie d'abord la requête avec le parser, puis ses tables et colonnes avec le vérificateur, et l'exécute sur Chinook en lecture seule si elle est acceptée. L'exemple affiche les prénoms des trois premiers clients par identifiant.

Ajoute `--pretty` à la fin de la commande pour afficher un AST par clause, un tableau de résultats ou un repère sous le jeton en cause. Depuis la racine du dépôt, utilise `python tests/t2s.py` à la place de `python t2s.py`.

## Lancer la démonstration

Depuis la racine du dépôt, avec Python 3.10 ou supérieur. La démonstration a été vérifiée sous Python 3.12 et utilise uniquement la bibliothèque standard.

```sh
python tests/t2s.py parse "SELECT FirstName, LastName FROM Customer LIMIT 5" --pretty
python tests/t2s.py parse "SELECT FROM Customer" --pretty
python tests/t2s.py run "SELECT FirstName FROM Customer WHERE Country = 'France' ORDER BY CustomerId LIMIT 3" --pretty
python tests/t2s.py run "DELETE FROM Customer" --pretty
```

| Exemple | Résultat attendu |
| --- | --- |
| `parse` avec les deux colonnes | Une vue de l'AST avec les clauses `SELECT`, `FROM` et `LIMIT`. |
| `parse` sans colonne | Une erreur de syntaxe avec un `^` sous `FROM`, à la ligne 1, colonne 8. |
| `run` avec `Country = 'France'` | Un tableau avec la colonne `FirstName` et les trois prénoms Camille, Dominique et Marc. |
| `run` avec `DELETE` | Un refus avant exécution avec un `^` sous `DELETE`, à la ligne 1, colonne 1. |

Le lexer découpe la requête en jetons. Le parser vérifie leur ordre et construit un arbre qui représente les clauses de la requête. Dans `SELECT FROM Customer`, il attend une colonne après `SELECT`, donc il signale `FROM`. Une requête acceptée peut être exécutée sur Chinook en lecture seule. `DELETE`, lui, est rejeté avant même l’ouverture de la base.

L'option `--pretty` met en forme la sortie pour la démonstration. Les erreurs sont affichées sur la sortie d'erreur et renvoient le code de sortie `1`. `run` appelle le parser avant d'ouvrir SQLite. La connexion est ouverte avec `mode=ro` et `PRAGMA query_only = ON`.

## Lancer les tests

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m pytest -q --cov=src --cov-branch    # avec la couverture de branches
```

Cette commande lance les tests sans appeler Ollama (le test réel est ignoré par défaut), dont des cas paramétrés pour les 16 requêtes valides et les 5 invalides du parser initial, ainsi que les 12 références de l'atelier. La suite vérifie aussi la forme d'un AST, les positions du lexer et les deux barrières contre `DELETE`. Le test SQLite envoie le `DELETE` directement à une connexion ouverte sur une copie temporaire de Chinook. Les propriétés hypothesis (`tests/test_properties.py`, 300 exemples chacune) comparent la garde à SQLite ; `--hypothesis-seed=0` rejoue une exécution. GitHub Actions lance `python -m pytest` avec la couverture de branches. La stratégie de test est décrite à la fin de [`Design.md`](Design.md#testing-strategy).

## Sous-ensemble SQL

Le périmètre minimal du jalon couvre `SELECT … FROM …`, une comparaison facultative dans `WHERE` et une clause facultative `LIMIT`. Le parser accepte aussi une jointure `INNER JOIN` ou `JOIN`, les alias, `COUNT`, `SUM`, `AVG`, `SELECT DISTINCT`, `AND`, `IS [NOT] NULL`, `GROUP BY`, `HAVING` et `ORDER BY`. Le parser ne vérifie que la syntaxe. Avec `run`, le vérificateur contrôle ensuite les noms de tables, de colonnes et d'alias, et la place des agrégats (`HAVING` sans `GROUP BY`, agrégat dans `ORDER BY` d'une requête non agrégée, alias d'agrégat dans `WHERE` ou `GROUP BY`). Hors des chaînes, seuls les caractères ASCII sont acceptés, et `LIMIT` est borné à 2⁶³ − 1, comme dans SQLite.

## Partie A de l'atelier : élargir la grammaire

- `JOIN` et `INNER JOIN` produisent le même `JoinClause`.
- `AVG(colonne)` produit un `Aggregate`, comme `SUM`, dans `SELECT`, `HAVING` et `ORDER BY`.
- `SELECT DISTINCT` active `SelectQuery.distinct` : les doublons sont retirés sur la ligne de résultat entière. `COUNT(DISTINCT colonne)` reste hors du sous-ensemble.

Les 12 requêtes de référence sont acceptées et exécutées sur Chinook. Des tests supplémentaires couvrent `DISTINCT`, absent de ces 12 requêtes, et le refus des jointures non prises en charge, de `AVG(*)`, des sous-requêtes et des instructions multiples.

```sh
python tests/t2s.py parse "SELECT DISTINCT Country FROM Customer" --pretty
python tests/t2s.py run "SELECT AVG(Milliseconds) AS moyenne FROM Track" --pretty
python tests/t2s.py run "SELECT a.Title FROM Album a JOIN Artist ar ON a.ArtistId = ar.ArtistId WHERE ar.Name = 'AC/DC'" --pretty
```

## Jalon du 23 novembre

- [x] Base Chinook présente dans `data/`, lexer positionné, parser maison et AST en dataclasses.
- [x] Les 16 exemples valides sont parsés et les 5 invalides sont rejetés avec une position.
- [x] **Exécution et démo**. Les commandes `parse` et `run` couvrent les quatre cas de la consigne. `run` valide la requête et ouvre Chinook en lecture seule.
- [x] **Tests automatisés et CI**. La suite passe localement. Le workflow est configuré pour la lancer sur GitHub.
- [x] **Identifiants avec chiffres**. Le lexer accepte des identifiants comme `T1` en un seul jeton.
- [ ] **Documentation**. Les règles `aggregate_expr` et `string_char`, les exemples et les critères de validation de A sont dans `Design.md`. Il reste à documenter l'architecture complète et la répartition du travail, à remplir `AGENTS.md` avec les consignes de l'équipe (parser maison, `sqlglot` réservé aux tests) et à confirmer l'accès de l'encadrant au dépôt GitHub.
- [ ] **Présentation de cinq minutes**. Expliquer la chaîne du Text-to-SQL et le rôle du lexer, du parser et de l’AST. Faire la démo, montrer les tests et présenter les difficultés ou questions. Chaque membre doit pouvoir expliquer le code de l’équipe.
