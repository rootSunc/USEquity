# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Español](README.es.md) · **Français**

**Une base de données locale pour tester des stratégies sur les actions américaines.** Suivez un titre malgré ses changements de symbole, intégrez les paiements à la radiation et consultez les documents acceptés par la SEC à la clôture de chaque séance.

![USEquity enregistre les cours, les documents de la SEC et les indicateurs économiques dans des fichiers Parquet locaux gérés par DuckLake. Interrogez-les avec Python, DuckDB SQL ou la commande useq.](docs/assets/data-flow.svg)

[Démarrage rapide](docs/en/getting-started/quickstart.md) · [Python et SQL](docs/en/query/guide.md) · [Données et méthodologie](docs/methodology.md) · [Exemples](examples/README.md) · [Exploitation](docs/en/operations/runbook.md)

## Essayer l’exemple

Avec Python 3.11 ou une version ultérieure et [uv](https://docs.astral.sh/uv/), créez `sample-lake/` avec les données de quatre actions fictives. Aucune clé d’API requise.

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

Le [portefeuille](docs/assets/delisting-returns.svg) est rééquilibré chaque jour à parts égales. En janvier 2024, son rendement atteint **+11,59 %** sur la base du dernier cours de clôture de chaque titre. Il passe à **−2,41 %** une fois les paiements à la radiation pris en compte.

Le 12 janvier, `DEAD` clôture en hausse de 1 %, mais l’acquéreur ne verse en espèces que la moitié du cours de clôture. Lancez `uv run python` pour examiner les deux rendements dans un DataFrame Polars.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load(
    "returns", symbols=["DEAD"],
    start="2024-01-12",
)
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

De retour dans le terminal, lancez `uv run useq --root sample-lake serve --open` pour consulter la [table des rendements](docs/assets/console-returns.png) dans le navigateur.

## Requêtes historiques

| Paramètre ou champ | Exemple |
| :--- | :--- |
| `universe` | Choisissez `listed_common` pour retrouver les actions ordinaires cotées à chaque séance, y compris celles radiées depuis. |
| `security_id` | Dans `daily_bars`, le filtre `symbols=["META"]` retrouve les cours de [FB et META](docs/assets/ticker-history.svg) sous un même identifiant. |
| `as_of` | Dans `fundamentals`, indiquez la date et l’heure de clôture avec le décalage UTC. La requête exclut les dépôts acceptés plus tard par EDGAR. |
| `reaction_date` | Dans l’exemple, `WIN` publie ses résultats [après la clôture du 17 janvier](docs/assets/earnings-timing.svg). Le premier cours de clôture susceptible d’en tenir compte est celui du 18 janvier. |

[DuckLake](https://ducklake.select/) gère les fichiers Parquet locaux. Le paramètre `snapshot` sélectionne une version des données. Pour reproduire une étude après l’expiration de l’instantané, [conservez les données d’entrée](docs/en/query/guide.md#reproduce-a-result).

## Synchroniser les données de marché

[Configurez les sources](docs/en/getting-started/configuration.md) et créez une base distincte. Son emplacement par défaut est `~/usequity`.

- Pour les **dépôts à la SEC**, renseignez votre nom et votre adresse électronique dans `SEC_USER_AGENT`. Le premier téléchargement complet représente environ 3 Go.
- Les **cours quotidiens de l’ensemble du marché** remontent à 2016 et nécessitent des identifiants Alpaca et Massive.

> **Sous Windows, ne déplacez pas, ne renommez pas et ne copiez pas le répertoire de la base.** La copie pointe toujours vers les fichiers d’origine et son nettoyage risque de les supprimer.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[Historique des cours](docs/en/getting-started/quickstart.md#add-price-history) · [Mises à jour planifiées](docs/en/operations/runbook.md#schedule-a-daily-sync) · [MCP et OpenBB](docs/en/query/integrations.md) · [Listes de suivi Yahoo](plugins/yahoo/README.md)

## Projet

[Contribuer](CONTRIBUTING.md) · [Structure du projet et vérifications](docs/en/development.md) · [Historique des versions](CHANGELOG.md) · [Sécurité](SECURITY.md) · [CNEquity pour les actions A chinoises](https://github.com/rootSunc/CNEquity)

Le code est sous licence [Apache 2.0](LICENSE). Les données restent soumises aux conditions de chaque fournisseur. Ce projet ne fournit pas de conseils en investissement.
