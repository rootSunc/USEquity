<div align="center">

# USEquity : données boursières américaines sans biais du survivant

**Base de données locale et open source pour le backtesting. Une alternative à CRSP et Compustat avec Python, DuckDB SQL et les agents IA (MCP).**

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=flat-square&color=0969da)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-0969da?style=flat-square)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-1a7f37?style=flat-square)](LICENSE)
[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-0a7a6a?style=flat-square)](https://rootsunc.github.io/USEquity/)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Documentation](https://rootsunc.github.io/USEquity/)** · **[Guide](docs/en/getting-started/quickstart.md)** · **[Python et SQL](docs/en/query/guide.md)** · **[Données](docs/methodology.md)** · **[Notebook](examples/quickstart.ipynb)**

[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [Español](README.es.md) | **Français**

```sh
uvx --from usequity useq demo
```

<img src="docs/assets/useq-demo.gif" width="900" alt="Démonstration dans le terminal de uvx --from usequity useq demo et d’une requête DuckDB SQL sur les rendements à la radiation.">

</div>

## Le biais du survivant sur des données réelles

Supposons que vous achetiez à parts égales les 4 569 actions ordinaires cotées aux États-Unis à la première séance de 2016, puis que vous les conserviez dix ans. Fin 2025, 2 059 d’entre elles avaient quitté la cote. En ne gardant que les titres encore cotés, le rendement passe de **+185,6 %** à **+219,4 %**, soit environ 34 points de trop. Les paiements à la radiation sont réinvestis dans les autres titres. Si le montant est inconnu, le dernier cours de clôture est retenu. [Script du calcul](examples/survivorship_bias.py)

## Points forts

- **Univers historique** — Avec `universe="listed_common"`, retrouvez les actions ordinaires cotées à chaque séance, y compris celles radiées par la suite.
- **Changements de symbole** — En demandant les cours de `META` pour juin 2022, vous pouvez obtenir les cours de [FB et de META](docs/assets/ticker-history.svg) sous un même `security_id`.
- **Informations disponibles à la clôture** — Pour interroger `fundamentals`, indiquez dans `as_of` l’heure de clôture avec le décalage UTC. La requête exclut les documents et rectificatifs acceptés plus tard par EDGAR.
- **Résultats reproductibles** — Fixez la version des données avec `snapshot`. Pour une étude de longue durée, [conservez les données d’entrée](docs/en/query/guide.md#reproduce-a-result) avant l’expiration de l’instantané afin de pouvoir les vérifier ligne par ligne.

## Démarrage rapide

**1. Lancez la démonstration du biais de radiation en une commande**

Sans cloner le dépôt et sans clé d’API. Avec Python 3.11+ et [uv](https://docs.astral.sh/uv/) (ou `pip install usequity`) :

```sh
uvx --from usequity useq demo
```

*(Ou `pip install usequity && useq demo --open` pour ouvrir la console web locale, ou essayez directement dans [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb).)*

Le portefeuille est rééquilibré chaque jour à parts égales. En janvier 2024, son rendement atteint **+11,59 %** sur la base du dernier cours de clôture de chaque titre. Il passe à **−2,41 %** une fois les paiements à la radiation pris en compte.

<p align="center">
<img src="docs/assets/delisting-returns.svg#fr" width="900" alt="Le portefeuille fictif débute janvier 2024 à 10 000 $. Sa valeur finale atteint 11 159 $ au dernier cours ou 9 759 $ en tenant compte du prix de rachat du 12 janvier.">
</p>

**2. Retrouvez l’origine de l’écart avec Python**

Le 12 janvier, `DEAD` clôture en hausse d’environ 1 %, mais l’acquéreur ne verse en espèces que la moitié du cours de clôture. Lancez `uv run python` pour examiner les deux rendements et la méthode de valorisation dans un DataFrame de Polars.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

<details>
<summary>Comparer les deux radiations avec DuckDB SQL</summary>

```sh
uv run useq --root sample-lake query "
  SELECT symbol, trade_date, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

Pour `DEAD`, le paiement en espèces (`cash_merger`) se traduit par un rendement de −50 % à la radiation. Pour `LATE`, le montant est estimé au dernier cours de clôture (`last_close`), soit un rendement de 0 % à la radiation.

</details>

**3. Explorez les données dans votre navigateur**

De retour dans le terminal, lancez `uv run useq --root sample-lake serve --open` et ouvrez la [table `returns`](docs/assets/console-returns.png) dans **Overview**. Les mêmes données permettent d’étudier [le momentum et l’évolution des cours après l’annonce des résultats](examples/README.md).

## Agents IA et MCP

USEquity intègre un serveur MCP en lecture seule (`useq mcp`) doté de garde-fous financiers : avertissement sur les cours non ajustés, paramètre `as_of` obligatoire pour les fondamentaux SEC, pagination transparente et SQL DuckDB limité à `SELECT`.

<p align="center">
<img src="docs/assets/mcp-guardrails.svg" width="900" alt="Agent IA interrogeant USEquity via les garde-fous MCP en lecture seule.">
</p>

```json
{
  "mcpServers": {
    "usequity": {
      "command": "uvx",
      "args": ["--from", "usequity", "useq", "--root", "sample-lake", "mcp"]
    }
  }
}
```

## Sources et mises à jour quotidiennes

<p align="center">
<img src="docs/assets/data-flow.svg" width="900" alt="USEquity enregistre les cours, les documents de la SEC et les indicateurs économiques dans des fichiers Parquet locaux gérés par DuckLake. Interrogez-les avec Python, DuckDB SQL ou la commande useq.">
</p>

USEquity propose [33 jeux de données](docs/methodology.md). [Configurez les sources](docs/en/getting-started/configuration.md), puis créez un lac distinct pour les données de marché. Son emplacement par défaut est `~/usequity`.

| Source | Données principales | Accès |
| --- | --- | --- |
| Alpaca et Massive *(ex-Polygon.io)* | Cours quotidiens de l’ensemble du marché depuis 2016, clôtures officielles, divisions d’actions et dividendes | Offres gratuites disponibles (clés d’API) |
| SEC EDGAR | États financiers, transactions d’initiés (Form 4), 13F et FTD | Nom et adresse électronique (sans clé) |
| FINRA | Volume des ventes à découvert hors bourse et positions courtes ouvertes | Sans clé |
| Trésor américain et FRED | Courbe des taux, VIX et taux effectif des fonds fédéraux | Sans clé |

Avant de synchroniser les données de la SEC, indiquez votre nom et votre adresse électronique dans `SEC_USER_AGENT`. Le premier téléchargement complet représente environ 3 Go. Exécutez `init` une seule fois. Ensuite, `sync` vérifie les séances récentes et tente à nouveau de récupérer les données manquantes.

> **Sous Windows, ne déplacez pas, ne renommez pas et ne copiez pas le répertoire du lac de données.** La copie pointe toujours vers les fichiers d’origine. Son nettoyage risque de les supprimer.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[Historique des cours](docs/en/getting-started/quickstart.md#add-price-history) · [Mises à jour planifiées](docs/en/operations/runbook.md#schedule-a-daily-sync) · [Vérifier la couverture](docs/en/operations/runbook.md)

## Questions fréquentes

**Peut-on consulter les cours sans créer de lac de données ?** Après `import usequity`, appelez `usequity.bars("AAPL", start="2024-01-01", lake=False)` pour obtenir les cours quotidiens non ajustés. L’API non officielle de Yahoo Finance utilise les symboles actuels et omet les titres radiés. Le [module Yahoo](plugins/yahoo/README.md) permet aussi de synchroniser une liste de valeurs.

**Quelle séance retenir pour des résultats publiés après la clôture ?** Dans l’exemple, `WIN` publie ses résultats [le 17 janvier à 16 h 05, heure de New York](docs/assets/earnings-timing.svg). Le marché a déjà fermé. Le champ `reaction_date` indique donc la séance suivante, le 18 janvier.

**Peut-on interroger l’échantillon avec un assistant IA ?** Configurez votre client MCP pour lancer `uv run useq --root sample-lake mcp` à la racine du dépôt. Vous aurez accès aux données en lecture seule. Essayez de demander « Quel titre a été radié le 12 janvier et quel a été son rendement à la radiation ? » [Configuration de MCP et d’OpenBB](docs/en/query/integrations.md)

## Documentation et communauté

[Développement](docs/en/development.md) · [Contribuer](CONTRIBUTING.md) · [Historique des versions](CHANGELOG.md) · [Sécurité](SECURITY.md) · [CNEquity pour les actions A chinoises](https://github.com/rootSunc/CNEquity)

Le code est sous licence [Apache 2.0](LICENSE). Les données restent soumises aux conditions de chaque fournisseur. Ce projet ne fournit pas de conseils en investissement.
