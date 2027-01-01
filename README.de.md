<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="USEquity-Logo">

# USEquity

### Die lokale Open-Source-Alternative zu CRSP und Compustat

**US-Aktien ohne Survivorship Bias analysieren. USEquity speichert Kurse ausgeschiedener Aktien, Symbolwechsel, Delisting-Renditen nach CRSP-Vorbild und SEC-Finanzdaten nach dem genauen EDGAR-Eingangszeitpunkt lokal in Parquet und DuckLake.**

<sub>`Über 442 Mio. Zeilen` · `33 Datensätze` · `Über 21.500 delistete Aktien` · `EDGAR-Stichtag mit as_of` · `Python · DuckDB SQL · Web Studio · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-Ausprobieren-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Dokumentation](https://rootsunc.github.io/USEquity/)** · **[Schnellstart](#in-60-sekunden-loslegen)** · **[Research Studio](#lokales-research-studio)** · **[KI und MCP](#ki-agenten-und-mcp)** · **[33 Datensätze](#33-datensätze-im-überblick)**

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Français](README.fr.md) | **Deutsch** | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="Rundgang durch das Research Studio mit dem Totalverlust bei SIVB, dem Symbolwechsel von FB zu META, historischen SEC-Berichten, DuckDB SQL und der Datenabdeckung über zehn Jahre.">

<br>

**Direkt ausprobieren, ohne API-Schlüssel und ohne das Repository zu klonen**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## Wie der Survivorship Bias die Rendite um 34,8 Prozentpunkte verzerrt

Am ersten Handelstag 2016 investieren wir in jede der **4.649 gehandelten US-Stammaktien** denselben Betrag. Zehn Jahre später, Ende 2025, sind **2.133 Aktien (45,9 %) nicht mehr notiert**. Gründe waren unter anderem Insolvenzen (`SIVB`, `BBBY`), Übernahmen gegen Barzahlung (`TWTR`, `ATVI`, `SPLK`) und Fusionen mit Aktientausch (`CELG`, `RTN`). Berücksichtigt der Backtest nur die am Ende noch notierten Aktien, steigt die ausgewiesene Gesamtrendite von **+185,8 %** auf **+220,7 %**.

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#de" width="960" alt="Aus 10.000 US-Dollar wurden von 2016 bis 2025 mit allen Aktien 28.581 US-Dollar. Nur mit den am Ende noch notierten Aktien wären es 32.065 US-Dollar gewesen.">
</p>

| Haltedauer | Aktien zu Beginn | Davon delistet | Alle Aktien | Nur am Ende noch notierte Aktien | Überschätzung |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4.649 | 1.387 (29,8 %) | +85,7 % | +89,8 % | **+4,2 Pp.** |
| **2021–2025** | 4.947 | 1.330 (26,9 %) | +40,2 % | +45,6 % | **+5,4 Pp.** |
| **2016–2025** | 4.649 | 2.133 (45,9 %) | **+185,8 %** | **+220,7 %** | **+34,8 Pp.** |

<sub>Erlöse aus Delistings werden anteilig in die verbleibenden Aktien reinvestiert. Ist der Erlös unbekannt, gilt der letzte Schlusskurs. Mit [`examples/survivorship_bias.py`](examples/survivorship_bias.py) lässt sich die Auswertung im eigenen Data Lake wiederholen.</sub>

---

## Lokales Research Studio

`useq serve --open` oder `useq demo --open` öffnet das Research Studio im Browser. Suchen Sie nach aktuellen und früheren Börsensymbolen, lesen Sie SEC-Berichte zum gewählten Zeitpunkt oder fragen Sie Daten mit DuckDB SQL ab. Die Oberfläche läuft lokal mit reinem Lesezugriff und bietet einen hellen und einen dunklen Modus auf Englisch und Chinesisch.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png">
        <img src="docs/assets/console-delisting.png" alt="Kursverlauf von SIVB bis zum Totalverlust mit einer Delisting-Rendite von −100 %.">
      </a>
      <br>
      <b>Kurse bis zum Delisting (<code>SIVB −100 %</code>)</b><br>
      <sub>Neben dem Kursverlauf sehen Sie die Delisting-Rendite <code>delisting_return</code> und ihre Berechnungsgrundlage <code>delisting_basis</code>, etwa Totalverlust, Barabfindung oder Aktientausch.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png">
        <img src="docs/assets/console-explore.png" alt="Durchgehender Kursverlauf von FB bis META ohne ETFs, die dieselben Symbole verwendeten.">
      </a>
      <br>
      <b>Wechsel des Börsensymbols (<code>FB → META</code>)</b><br>
      <sub>Die stabile <code>security_id</code> verbindet die Kurse vor und nach der Umbenennung. ETFs mit demselben Symbol bleiben getrennt.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png">
        <img src="docs/assets/console-returns.png" alt="SEC-Berichte zum gewählten Zeitpunkt und DuckDB-SQL-Abfragen im Browser.">
      </a>
      <br>
      <b>Historische SEC-Berichte und DuckDB SQL</b><br>
      <sub>Mit <code>as_of</code> sehen Sie nur die bis dahin eingegangenen 10-K- und 10-Q-Berichte. In einer isolierten Umgebung können Sie Parquet-Dateien direkt per <code>SELECT</code> abfragen.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png">
        <img src="docs/assets/console-overview.png" alt="Monatliche Abdeckung von 33 Datensätzen mit 442 Millionen Zeilen über zehn Jahre.">
      </a>
      <br>
      <b>Zehn Jahre Datenabdeckung als Heatmap</b><br>
      <sub>Prüfen Sie für alle 33 Datensätze die Zeilenzahl, fehlende Handelstage, bekannte Lücken der Anbieter und die Versionen der DuckLake-Snapshots.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Dashboard für den täglichen Betrieb und die Qualitätskontrolle anzeigen</b> (<code>/ops</code>)</summary>
<br>
<p align="center">
  <img src="docs/assets/console-ops.png" width="900" alt="Betriebsübersicht mit Datenverfügbarkeit, Zeitplan für die Synchronisierung, Belegen für Schlusskurse und Qualitätsprüfungen.">
</p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| Funktion | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| Historische Aktienauswahl ohne Survivorship Bias (`listed_common`, `liquid_common`, `market_cap`) | ✅ | ❌ | ✅ |
| Delisting-Renditen nach CRSP-Vorbild (`delisting_return`, `otc_settlements`) | ✅ | ❌ | ✅ |
| Symbolwechsel und Wiederverwendung über `security_id` unterscheiden (`FB` → `META`) | ✅ | ❌ | ✅ |
| SEC-Finanzdaten zum Stichtag `as_of` nach EDGAR-Eingangszeit `accepted_at` | ✅ | ❌ | ✅ |
| DuckDB SQL, Polars und interaktives Research Studio auf dem eigenen Rechner | ✅ | ❌ | ❌ *(nur Fernzugriff)* |
| MCP-Server mit Lesezugriff und Schutz vor unvollständigen Abfragen | ✅ | ❌ | ❌ |
| Reproduzierbare Analysen mit Snapshots und Abfragebelegen (`useq snapshot`) | ✅ | ❌ | ❌ |
| Beginn der Tageskurse | **2016** (gesamter US-Markt) | Variiert (nur noch notierte Aktien) | 1925 (CRSP) |
| Kosten | **Kostenlos · Apache 2.0** | Kostenlos (inoffiziell) | Unternehmenslizenz |

### So vermeiden Sie Verzerrungen im Backtest

- **Historische Aktienauswahl** — `universe="listed_common"` oder `universe="liquid_common"` wählt für jeden Handelstag die damals passenden Aktien aus. Auch später delistete Titel bleiben enthalten.
- **Symbolwechsel** — Eine Abfrage für `META` im Juni 2022 verbindet [FB und META](docs/assets/ticker-history.svg), ohne Kurse gleichnamiger ETFs einzubeziehen.
- **Informationsstand bei Börsenschluss** — Übergeben Sie der Abfrage für `fundamentals` die Schlusszeit mit UTC-Offset als `as_of`. Später eingegangene Berichte und Korrekturen bleiben ausgeschlossen.
- **Zahlen nach Börsenschluss** — Bei einer Veröffentlichung etwa um [16:05 Uhr New Yorker Zeit](docs/assets/earnings-timing.svg) setzt `earnings_announcements` das Feld `reaction_date` auf den nächsten Handelstag.

---

## In 60 Sekunden loslegen

### 1. Demo ohne API-Schlüssel starten

```sh
uvx --from usequity useq demo --open
```

Der Befehl legt ein eigenständiges `sample-lake/` an und öffnet das lokale Research Studio. Das gleichgewichtete Beispielportfolio erzielt im Januar 2024 auf Basis der letzten Schlusskurse **+11,59 %**. Mit der tatsächlichen Auszahlung beim Delisting sind es **−2,41 %**, also **14,00 Prozentpunkte** weniger.

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="Im Terminal startet uvx --from usequity useq demo --open die Demo. Eine DuckDB-SQL-Abfrage zeigt die Delisting-Renditen.">
</p>

<details>
<summary>Installation mit pip, Ausführung in Google Colab und Grafik zum Beispielportfolio</summary>

```sh
pip install usequity
useq demo --open
```

Starten Sie das Notebook in [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) oder öffnen Sie lokal [`examples/quickstart.ipynb`](examples/quickstart.ipynb) und die [Beispiele zu Momentum und Kursdrift nach Ergebnisankündigungen](examples/README.md).

<p align="center">
  <img src="docs/assets/delisting-returns.svg#de" width="860" alt="Bei 10.000 US-Dollar Startkapital beträgt der Endwert nach dem letzten Schlusskurs 11.159 US-Dollar und mit der Barabfindung 9.759 US-Dollar.">
</p>

</details>

### 2. Daten mit Python (Polars) oder DuckDB SQL abfragen

```python
from usequity import open_lake

lake = open_lake("sample-lake")

# Tagesrendite, Delisting-Rendite und Berechnungsgrundlage zusammen abfragen
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

```sh
useq --root sample-lake query "
  SELECT symbol, trade_date, ret, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

> **Splitbereinigte Kurse ohne Data Lake** erhalten Sie mit `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)` über die inoffizielle Yahoo-Schnittstelle für aktuelle Börsensymbole. Im Data Lake unterstützt `adjust` die Werte `"split"` (`"qfq"`), `"backward"` (`"hfq"`), `"split_only"` und `"total_return"`.

---

## KI-Agenten und MCP

`useq mcp` startet einen Server für das **Model Context Protocol (MCP)** mit reinem Lesezugriff. Er gibt die Regeln zur Kursbereinigung vor, verlangt einen Stichtag für Finanzdaten und meldet die Gesamtzahl der Treffer sowie eine mögliche Kürzung der Ergebnisse. In der isolierten SQL-Umgebung ist nur `SELECT` zulässig.

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="Der MCP-Server prüft Kursbereinigung und as_of, kennzeichnet gekürzte Ergebnisse und beschränkt DuckDB SQL auf Lesezugriffe.">
</p>

Fügen Sie die folgende Konfiguration in **Claude Desktop**, **Cursor**, **Claude Code** oder einen anderen MCP-Client ein.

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

<sub>Sobald Sie Ihren Data Lake unter <code>~/usequity</code> eingerichtet haben, entfernen Sie <code>"--root", "sample-lake"</code>. Weitere Informationen finden Sie im <a href="docs/en/query/integrations.md">Leitfaden zu MCP und Echtzeitkursen</a>.</sub>

---

## 33 Datensätze im Überblick

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="USEquity synchronisiert die Daten der Anbieter in lokale Parquet-Dateien unter DuckLake. Python, DuckDB SQL, Research Studio und MCP greifen darauf zu.">
</p>

| Kategorie | Datensätze | Inhalt |
| --- | --- | --- |
| **Kurse und Renditen** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | Offizielle Schlusskurse, Splits, Dividenden, Abspaltungen, Gesamt- und Delisting-Renditen nach CRSP-Vorbild, Marktbreite über 52 Wochen und Bewertungskennzahlen |
| **SEC-Berichte und Fundamentaldaten** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | US-GAAP- und IFRS-Abschlüsse nach EDGAR-Eingangszeit `accepted_at` sowie `reaction_date` für Zahlen nach Börsenschluss |
| **Insider und Institutionen** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Insidergeschäfte mit Fußnoten aus Form 4 und quartalsweise gemeldete Bestände institutioneller Anleger aus Form 13F |
| **Leerverkäufe und Marktstruktur** | `short_volume`, `short_interest`, `fails_to_deliver` | Tägliches außerbörsliches Leerverkaufsvolumen, zweimal monatlich erfasste offene Shortpositionen der FINRA und von der SEC gemeldete Lieferausfälle im CNS-System |
| **Wertpapierstammdaten und Kalender** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | Gültigkeit von Börsensymbolen, Wechsel der Börse oder Wertpapierart, Erstnotierungen, Umbenennungen und Delistings |
| **Konjunktur und Zinsen** | `treasury_rates`, `macro_indicators` | Zinskurve der US-Staatsanleihen, VIX, optionsbereinigter Spread von Hochzinsanleihen und effektiver US-Tagesgeldsatz |

<sub>Die Felddefinitionen und Berechnungen finden Sie in [`docs/methodology.md`](docs/methodology.md) und [`contracts/v1.2.0.json`](contracts/v1.2.0.json).</sub>

---

## Einen Data Lake für den gesamten US-Markt aufbauen

SEC EDGAR, FINRA, das US-Finanzministerium und FRED lassen sich ohne API-Schlüssel nutzen. Optional synchronisiert [`usequity-yahoo`](plugins/yahoo/README.md) Ihre Watchlist. Für den gesamten US-Markt ab 2016 einschließlich später delisteter Aktien richten Sie die **API-Schlüssel der kostenlosen Tarife von Alpaca und Massive** ein.

| Quelle | Daten | Zugang |
| --- | --- | --- |
| **SEC EDGAR** | Finanzberichte, Insidergeschäfte (Form 4), Bestände (13F) und Lieferausfälle | Name und E-Mail-Adresse (`SEC_USER_AGENT`) · **Kein Schlüssel** |
| **FINRA** | Außerbörsliches Leerverkaufsvolumen und offene Shortpositionen | **Kein Schlüssel** |
| **US-Finanzministerium und FRED** | Zinskurve, VIX, Hochzinsaufschlag und Federal Funds Rate | **Kein Schlüssel** |
| **Yahoo-Plugin** ([`usequity-yahoo`](plugins/yahoo/README.md)) | Tageskurse, Splits und Dividenden aktuell notierter Aktien der Watchlist | **Kein Schlüssel** (inoffiziell) |
| **Alpaca** und **Massive** (früher Polygon.io) | Tageskurse ab 2016, offizielle Schlusskurse, Splits, Dividenden und Delistings für den gesamten Markt | **Kostenlose Tarife verfügbar** (API-Schlüssel nötig) |

```sh
pip install usequity          # alternativ uv tool install usequity
useq init                     # einmalig ~/usequity anlegen
useq doctor && useq sources   # DuckDB-Erweiterungen und aktive Quellen prüfen
useq sync                     # Änderungen abrufen und Datenlücken erneut prüfen
useq serve --open             # lokales Research Studio und Betriebsübersicht öffnen
```

- **Historische Kurse laden** — [Schlüssel für Alpaca und Massive einrichten](docs/en/getting-started/configuration.md) und [Daten ab 2016 nachladen](docs/en/getting-started/quickstart.md#add-price-history).
- **Den ersten SEC-Download von rund 3 GB überspringen** — Prüfen Sie eine vorgefertigte Kopie mit `useq sec verify <path-or-url>` und importieren Sie sie mit `useq sec import <path-or-url>`.

> **Hinweis für Windows** — Belassen Sie den Data Lake im ursprünglichen Ordner. Verschieben, Umbenennen oder Kopieren kann die Dateiverweise in DuckLake beschädigen. Beim Bereinigen einer Kopie können Originaldateien gelöscht werden.

---

## Integrationen und Community

- **OpenBB Platform** — Lesen Sie lokale Daten über [`openbb-usequity`](plugins/openbb/README.md) direkt in OpenBB.
- **Echtzeit- und Intradaykurse** — Nutzen Sie `useq quote AAPL MSFT`, `useq quote --board nasdaq --top 20` oder `usequity.bars("AAPL", adjust="split", include_now=True)`.
- **Chinesische A-Aktien** — [CNEquity](https://github.com/rootSunc/CNEquity) verwendet dieselbe DuckLake-Engine und dieselbe MCP-Schnittstelle.

[Dokumentation](https://rootsunc.github.io/USEquity/) · [Betriebshandbuch](docs/en/operations/runbook.md) · [Entwicklung](docs/en/development.md) · [Mitwirken](CONTRIBUTING.md) · [Änderungsprotokoll](CHANGELOG.md) · [Sicherheit](SECURITY.md)

<sub>Der Code steht unter der <a href="LICENSE">Apache-Lizenz 2.0</a>. Für Marktdaten gelten die Bedingungen der jeweiligen Anbieter. Dieses Projekt bietet keine Anlageberatung.</sub>
