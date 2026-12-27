# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Español](README.es.md) · **Français**

**USEquity est une base locale de données boursières américaines pour tester des stratégies avec les informations disponibles à chaque date.** Suivez un titre malgré un changement de symbole, intégrez les radiations de la cote et filtrez les dépôts auprès de la SEC selon leur heure d’acceptation.

[DuckLake](https://ducklake.select/) gère les fichiers Parquet locaux qui contiennent les cours quotidiens, les opérations sur titres et les documents déposés auprès de la SEC. Interrogez-les avec Python, SQL ou la commande `useq`.

[Essayer la démo](#essayer-la-démo) · [Configurer les sources](#configurer-les-sources) · [Requêtes historiques](#requêtes-historiques) · [Couverture](#couverture) · [Exploitation](docs/en/operations/runbook.md)

## Essayer la démo

En janvier 2024, un portefeuille de **10 000 USD** est réparti à parts égales entre quatre actions fictives et rééquilibré chaque jour de bourse. En retenant le dernier cours de clôture de chaque titre, sa valeur finale atteint **11 159 USD** (+11,59 %). En intégrant les montants reçus lors des radiations, elle tombe à **9 759 USD** (−2,41 %).

![Le 12 janvier, DEAD est racheté à la moitié de son dernier cours de clôture. Les valeurs finales des deux portefeuilles diffèrent d’environ 1 400 USD.](docs/assets/delisting-returns.svg)

Pour reproduire ces rendements, utilisez Python 3.11 ou une version ultérieure et [uv](https://docs.astral.sh/uv/). Aucun compte ni clé d’API ne sont nécessaires.

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

### D’où vient l’écart de 1 400 USD ?

Le script crée ou réutilise `sample-lake/`. Lancez `uv run useq --root sample-lake serve --open`, ouvrez **returns** et réglez les deux dates sur le **12 janvier 2024**. La première ligne montre que `DEAD` a gagné 1 % à la clôture, mais que le prix de rachat en espèces représentait la moitié de ce cours.

![Le 12 janvier, la ligne DEAD affiche 0,01 pour ret, −0,5 pour delisting_return et cash_merger pour delisting_basis.](docs/assets/console-returns.png)

L’échantillon ne couvre qu’un mois passé. Les avertissements sur le calendrier ou les données manquantes sont donc attendus. Fermez la console avec Ctrl+C et examinez les deux radiations avec DuckDB SQL.

```sh
uv run useq --root sample-lake query "
  SELECT trade_date, symbol,
         delisting_return,
         delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

| Titre | Rendement à la radiation | Valorisation |
| --- | ---: | --- |
| `DEAD` | −50 % | Le 12 janvier, le rachat en espèces se fait à la moitié du dernier cours de clôture. |
| `LATE` | 0 % | Le 24 janvier, le dernier cours de clôture sert à estimer le montant reçu. |

### Quand le marché a-t-il pu réagir aux résultats ?

`WIN` publie ses résultats le **17 janvier à 16 h 05**, heure de New York, cinq minutes après la clôture. Le premier cours de clôture susceptible de refléter cette nouvelle est celui du 18 janvier.

![Clôture le 17 janvier à 16 h, publication à 16 h 05 et première clôture après la publication le 18 janvier.](docs/assets/earnings-timing.svg)

Lancez `uv run python` dans le même répertoire pour consulter `reaction_date` dans un DataFrame Polars.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
events = lake.load(
    "earnings_announcements",
    columns=[
        "event_date",
        "timing",
        "reaction_date",
    ],
)
print(events)
```

Les mêmes données permettent de tester les [exemples de dérive après publication des résultats et de momentum](examples/README.md).

## Configurer les sources

Créez une base distincte pour les données réelles. Définissez les variables d’environnement ou utilisez un [fichier d’identifiants](docs/en/getting-started/configuration.md) hors du dépôt.

| Données | Sources et configuration |
| --- | --- |
| Documents de la SEC et données financières | Indiquez votre nom et votre adresse électronique dans `SEC_USER_AGENT`. |
| Cours et opérations sur titres de tout le marché | Définissez `APCA_API_KEY_ID` et `APCA_API_SECRET_KEY` pour [Alpaca](https://alpaca.markets/), ainsi que `MASSIVE_API_KEY` pour [Massive](https://massive.com/). |
| Liste de suivi | Configurez le [module Yahoo non officiel](plugins/yahoo/README.md) dans `lake.toml`. Il fonctionne sans clé et ne couvre pas les titres radiés. |

Le répertoire par défaut est `~/usequity`. Pour le changer, définissez `USEQUITY_ROOT` avant l’initialisation.

> **Sous Windows, ne déplacez pas, ne renommez pas et ne copiez pas le répertoire de la base.** Le déplacer ou le renommer rompt les liens vers les fichiers. Une copie pointe toujours vers les originaux et son nettoyage peut les supprimer.

```sh
uv run useq init      # Une seule fois
uv run useq doctor    # Vérifier la configuration
uv run useq sources   # Voir les sources
uv run useq sync      # Premier chargement SEC ~3 Go
uv run useq status    # Vérifier la couverture
```

Une fois Alpaca et Massive configurés, vérifiez avec `status` que `security_attributes` contient des lignes. Récupérez les cours quotidiens du mois où FB est devenu META, puis les cours de clôture officiels.

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
```

Pour charger en arrière-plan les cours depuis 2016, lancez `uv run useq sync --start 2016-01-01 --detach`. La commande `uv run useq schedule install` programme la [mise à jour quotidienne](docs/en/operations/runbook.md) à 6 h 30, heure de New York.

## Requêtes historiques

**Suivre un changement de symbole.** Une requête sur `META` en juin 2022 renvoie les lignes sous le symbole `FB`, puis sous `META`, avec le même `security_id`.

![Le titre porte le symbole FB les 7 et 8 juin 2022, puis META les 9 et 10 juin. Son identifiant reste le même.](docs/assets/ticker-history.svg)

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load(
    "daily_bars",
    symbols=["META"],
    start="2022-06-01",
    end="2022-06-30",
    adjust="total_return",
)
prices = bars.select(
    "trade_date", "security_id",
    "symbol", "close", "adj_close",
)
print(prices)
```

**Limiter les données à un instant donné.** Après avoir chargé les données de la SEC, utilisez `as_of` pour ne retenir que les documents acceptés par EDGAR à la clôture du 2 mai 2024 à New York ou avant celle-ci.

```python
from usequity import open_lake

facts = open_lake().load(
    "fundamentals",
    symbols=["AAPL"],
    as_of="2024-05-02T16:00:00-04:00",
)
print(facts.head())
```

**Reproduire un résultat.** `snapshot` sélectionne la version enregistrée, tandis que `as_of` limite les informations disponibles à la date choisie. Pour une étude longue, [conservez les données de la requête](docs/en/query/guide.md#reproduce-a-result) avant que le nettoyage automatique ne supprime cette version.

## Couverture

| Domaine | Données disponibles |
| --- | --- |
| Cours et rendements | Séances ordinaires depuis 2016, clôtures officielles, divisions d’actions, dividendes, facteurs d’ajustement et rendements à la radiation |
| Historique des titres | Admissions à la cote, changements de symbole, radiations et codes sectoriels |
| Finances | Dépôts auprès de la SEC, données XBRL, sélection de postes US GAAP et IFRS, nombre d’actions et dates des résultats |
| Actionnariat | Transactions des initiés (formulaires 3, 4 et 5) et positions institutionnelles (13F) |
| Ventes à découvert | Volumes hors bourse, positions courtes et défauts de livraison |
| Ampleur du marché et valorisation | `market_breadth` compte les hausses, les baisses et les plus hauts et plus bas sur 52 semaines, dividendes compris. `valuation_metrics` donne la capitalisation et les ratios cours/bénéfice, cours/valeur comptable et cours/chiffre d’affaires |
| Taux et macroéconomie | Courbe quotidienne du Trésor américain et séries FRED dans `macro_indicators` (VIX, écart de rendement des obligations à haut rendement et taux effectif des fonds fédéraux) |

FRED fournit les trois dernières années de l’écart de rendement. Utilisez `end` pour filtrer les dates d’observation. Les CSV ne précisent ni l’heure de publication ni l’historique des révisions. La table `macro_indicators` refuse donc `as_of`.

Les cours couvrent les actions cotées, les ADR, les ETF et les fonds fermés. Les titres de gré à gré, les options et les transactions hors séance sont exclus.

Avant de calculer les rendements, recherchez les valeurs nulles de `security_id`. Dans `returns.flags`, `delisting_return_estimated` signale une estimation au dernier cours de clôture. Si `delisting_return_missing` est présent, le montant reçu est inconnu et doit rester manquant.

[Méthodologie et limites](docs/methodology.md) · [Tables et colonnes](contracts/v1.0.0.json) · [Python et SQL](docs/en/query/guide.md)

## Ressources

- **Installation et maintenance** · [Démarrage rapide](docs/en/getting-started/quickstart.md) · [Exploitation quotidienne](docs/en/operations/runbook.md)
- **Intégrations** · [Serveur MCP en lecture seule](docs/en/query/integrations.md#mcp) · [OpenBB](plugins/openbb/README.md) · [Cotations Alpaca](docs/en/query/integrations.md#quotes)
- **Projet** · [Historique des versions](CHANGELOG.md) · [Sécurité](SECURITY.md) · [CNEquity pour les actions A chinoises](https://github.com/rootSunc/CNEquity)

Le code est sous licence [Apache 2.0](LICENSE). Consultez les conditions de chaque fournisseur avant de partager les données ou d’en faire un usage commercial. Ce projet ne fournit pas de conseils en investissement.
