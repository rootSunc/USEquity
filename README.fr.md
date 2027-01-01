<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="Logo USEquity">

# USEquity

### L’alternative locale et open source à CRSP et Compustat.

**Données boursières américaines sans biais du survivant : titres radiés, changements de symbole, rendements de radiation type CRSP et fondamentaux SEC point-in-time en Parquet + DuckLake.**

<sub>`442M+ lignes` · `33 jeux de données` · `21 500+ titres radiés` · `SEC as_of exact` · `Python · DuckDB SQL · Web Studio · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-Essayer-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Documentation](https://rootsunc.github.io/USEquity/)** · **[Démarrage en 60 s](#essayez-en-60-secondes)** · **[Research Studio](#research-studio-local)** · **[IA / MCP](#agents-ia-et-mcp)** · **[33 Jeux de données](#33-jeux-de-données-en-un-coup-dœil)**

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | **Français** | [Deutsch](README.de.md) | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="Visite guidée de USEquity Research Studio : radiation SIVB −100%, lignée FB vers META sans collision, fondamentaux SEC point-in-time avec DuckDB SQL et carte de couverture de 442M de lignes.">

<br>

**Essayez immédiatement — sans clé API et sans cloner le dépôt :**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## Le biais du survivant sur données réelles : +34,8 points surestimés

Achetez à parts égales les **4 649 actions ordinaires** cotées aux États-Unis au premier jour de 2016 et conservez-les dix ans : **2 133 titres (45,9 %)** avaient quitté la cote fin 2025 (`SIVB`, `BBBY`, `TWTR`, `ATVI`, `SPLK`). Les ignorer fait passer le rendement de **+185,8 %** à **+220,7 %**, soit **+34,8 points** de rendement fantôme.

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#fr" width="960" alt="Biais du survivant réel 2016–2025 aux États-Unis : +185,8 % sur tout le marché contre +220,7 % pour les seuls survivants (+34,8 points surestimés).">
</p>

| Période | Titres achetés | Radiés avant la fin | Tout le marché | Survivants seuls | Surestimation |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4 649 | 1 387 (29,8 %) | +85,7 % | +89,8 % | **+4,2 pts** |
| **2021–2025** | 4 947 | 1 330 (26,9 %) | +40,2 % | +45,6 % | **+5,4 pts** |
| **2016–2025** | 4 649 | 2 133 (45,9 %) | **+185,8 %** | **+220,7 %** | **+34,8 pts** |

<sub>Les paiements de radiation sont réinvestis sur les titres restants. Reproductible via [`examples/survivorship_bias.py`](examples/survivorship_bias.py).</sub>

---

## Research Studio local

Lancez `useq serve --open` (ou `useq demo --open`) pour explorer les titres actifs et radiés, suivre les changements de ticker, consulter les états SEC point-in-time et exécuter DuckDB SQL en lecture seule.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png"><img src="docs/assets/console-delisting.png" alt="Titre radié SIVB avec −100 % de rendement de radiation"></a>
      <br><b>Titres radiés conservés (<code>SIVB −100 %</code>)</b><br>
      <sub>Historique complet jusqu’à la sortie avec <code>delisting_return</code> et <code>delisting_basis</code> type CRSP.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png"><img src="docs/assets/console-explore.png" alt="Lignée FB vers META sans collision de tickers réutilisés"></a>
      <br><b>Lignée de symboles sans collision (<code>FB → META</code>)</b><br>
      <sub>Un même <code>security_id</code> relie <code>FB</code> et <code>META</code> tout en isolant les ETF ayant réutilisé ces codes.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png"><img src="docs/assets/console-returns.png" alt="Fondamentaux SEC point-in-time et DuckDB SQL Studio"></a>
      <br><b>SEC Point-in-Time + DuckDB SQL</b><br>
      <sub>Consultez les 10-K/10-Q à la date exacte <code>as_of</code> et lancez des requêtes <code>SELECT</code> en quelques millisecondes.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png"><img src="docs/assets/console-overview.png" alt="Carte de couverture mensuelle sur 10 ans et 442M de lignes"></a>
      <br><b>442M lignes · Carte de couverture 10 ans</b><br>
      <sub>Visualisez la densité mensuelle, les lacunes et les instantanés DuckLake sur les 33 tables.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Aperçu du tableau de bord Opérations et contrôles qualité (<code>/ops</code>)</b></summary>
<br>
<p align="center"><img src="docs/assets/console-ops.png" width="900" alt="Tableau de bord Opérations USEquity"></p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| Fonctionnalité | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| Univers historiques sans biais (`listed_common`, `liquid_common`, `market_cap`) | ✅ | ❌ | ✅ |
| Rendements de radiation CRSP (`delisting_return`, `otc_settlements`) | ✅ | ❌ | ✅ |
| Suivi des changements et réutilisations de tickers (`FB` → `META`) | ✅ | ❌ | ✅ |
| Fondamentaux SEC point-in-time selon l’horodatage EDGAR (`as_of`) | ✅ | ❌ | ✅ |
| DuckDB SQL local + Polars + Web Research Studio | ✅ | ❌ | ❌ *(distant uniquement)* |
| Serveur MCP en lecture seule avec garde-fous anti-hallucination | ✅ | ❌ | ❌ |
| Instantanés reproductibles et vérifiables (`useq snapshot`) | ✅ | ❌ | ❌ |
| Coût | **Gratuit · Apache 2.0** | Gratuit *(non officiel)* | Licence entreprise |

---

## Essayez en 60 secondes

```sh
uvx --from usequity useq demo --open
```

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="Démonstration terminal de uvx --from usequity useq demo --open et DuckDB SQL">
</p>

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

<details>
<summary>Graphique du portefeuille simulé (+11,59 % vs −2,41 %) et détails</summary>

<p align="center"><img src="docs/assets/delisting-returns.svg#fr" width="860" alt="Portefeuille simulé de 10 000 $ : 11 159 $ au dernier cours contre 9 759 $ avec indemnités de radiation"></p>

- Changements de symbole : [FB et META](docs/assets/ticker-history.svg) · Publications après clôture : [16 h 05, heure de New York](docs/assets/earnings-timing.svg)
- Sans lac local : `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)` (Yahoo non officiel ; titres actifs uniquement)
- [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) · [Exemples](examples/README.md)

</details>

---

## Agents IA et MCP

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="Garde-fous MCP en lecture seule de USEquity">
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

<sub>Retirez <code>"--root", "sample-lake"</code> une fois votre lac complet initialisé dans <code>~/usequity</code>. Voir [le guide MCP et cotations](docs/en/query/integrations.md).</sub>

---

## 33 jeux de données en un coup d’œil

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="Architecture locale DuckLake de USEquity">
</p>

| Source | Données principales | Accès |
| --- | --- | --- |
| **SEC EDGAR** | États financiers, Form 4, 13F et FTD | Nom et e-mail (`SEC_USER_AGENT`) · **Sans clé** |
| **FINRA** | Ventes à découvert hors bourse et positions ouvertes | **Sans clé** |
| **Trésor US et FRED** | Courbe des taux, VIX, spread HY, taux FF | **Sans clé** |
| **Module Yahoo** ([`usequity-yahoo`](plugins/yahoo/README.md)) | Liste de valeurs quotidienne | **Sans clé** *(non officiel)* |
| **Alpaca** et **Massive** *(ex-Polygon.io)* | Marché complet depuis 2016 et historique des radiations | **Offres gratuites** *(clés API)* |

```sh
pip install usequity
useq init && useq doctor && useq sources
useq sync && useq serve --open
```

> **Sous Windows :** ne déplacez pas, ne renommez pas et ne copiez pas le répertoire du lac de données.

[Documentation](https://rootsunc.github.io/USEquity/) · [Méthodologie](docs/methodology.md) · [Configuration](docs/en/getting-started/configuration.md) · [OpenBB](plugins/openbb/README.md) · [CNEquity (actions A chinoises)](https://github.com/rootSunc/CNEquity) · [Développement](docs/en/development.md) · [Historique](CHANGELOG.md) · [Sécurité](SECURITY.md)

<sub>Code sous licence <a href="LICENSE">Apache 2.0</a>. Données soumises aux conditions de chaque fournisseur. Ce projet ne constitue pas un conseil en investissement.</sub>
