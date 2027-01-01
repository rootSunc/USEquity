<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="Logotipo de USEquity">

# USEquity

### La alternativa local y de código abierto a CRSP y Compustat.

**Datos bursátiles de EE. UU. sin sesgo de supervivencia: acciones excluidas, cambios de símbolo, rentabilidades de salida tipo CRSP y fundamentales SEC point-in-time en Parquet + DuckLake.**

<sub>`442M+ filas` · `33 datasets` · `21,500+ acciones excluidas` · `SEC as_of exacto` · `Python · DuckDB SQL · Web Studio · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-Probar_ahora-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Documentación](https://rootsunc.github.io/USEquity/)** · **[Inicio en 60 s](#pruébalo-en-60-segundos)** · **[Research Studio](#research-studio-local)** · **[IA / MCP](#agentes-de-ia-y-mcp)** · **[33 Datasets](#33-datasets-y-arquitectura)**

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | **Español** | [Français](README.fr.md) | [Deutsch](README.de.md) | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="Recorrido interactivo de USEquity Research Studio: SIVB −100% sin valor, linaje FB a META sin colisiones, fundamentales SEC point-in-time con DuckDB SQL y mapa de cobertura de 442M de filas.">

<br>

**Pruébalo ahora sin claves de API ni clonar el repositorio:**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## El sesgo de supervivencia en datos reales: +34,8 pp inflados

Si compras a partes iguales las **4.649 acciones ordinarias** que cotizaban en EE. UU. al inicio de 2016 y las mantienes diez años, **2.133 (45,9%) dejaron de cotizar** antes de finales de 2025 (`SIVB`, `BBBY`, `TWTR`, `ATVI`, `SPLK`). Omitirlas infla el rendimiento acumulado de **+185,8%** a **+220,7%** (**+34,8 puntos porcentuales**).

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#es" width="960" alt="Sesgo de supervivencia real 2016–2025 en EE. UU.: +185,8% con todo el mercado frente a +220,7% solo con supervivientes (+34,8 pp inflados).">
</p>

| Periodo | Acciones iniciales | Excluidas antes del fin | Todo el mercado | Solo supervivientes | Sobreestimación |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4.649 | 1.387 (29,8%) | +85,7% | +89,8% | **+4,2 pp** |
| **2021–2025** | 4.947 | 1.330 (26,9%) | +40,2% | +45,6% | **+5,4 pp** |
| **2016–2025** | 4.649 | 2.133 (45,9%) | **+185,8%** | **+220,7%** | **+34,8 pp** |

<sub>Los pagos por exclusión se reinvierten en el resto de la cartera. Reproducible con [`examples/survivorship_bias.py`](examples/survivorship_bias.py).</sub>

---

## Research Studio local

Ejecuta `useq serve --open` (o `useq demo --open`) para abrir el estudio web local de solo lectura con búsqueda de acciones activas y excluidas, gráficos interactivos, fundamentales SEC `as_of` y consola DuckDB SQL.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png"><img src="docs/assets/console-delisting.png" alt="Acción excluida SIVB con −100% de rentabilidad de salida"></a>
      <br><b>Acciones excluidas conservadas (<code>SIVB −100%</code>)</b><br>
      <sub>Historial completo más <code>delisting_return</code> y <code>delisting_basis</code> estilo CRSP.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png"><img src="docs/assets/console-explore.png" alt="Linaje de símbolos FB a META sin colisiones"></a>
      <br><b>Linaje de símbolos sin colisiones (<code>FB → META</code>)</b><br>
      <sub>Un único <code>security_id</code> une <code>FB</code> y <code>META</code> aislando los ETF que reutilizaron los tickers.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png"><img src="docs/assets/console-returns.png" alt="Fundamentales SEC point-in-time y DuckDB SQL Studio"></a>
      <br><b>SEC Point-in-Time + DuckDB SQL</b><br>
      <sub>Consulta 10-K/10-Q por corte exacto <code>as_of</code> y ejecuta SQL <code>SELECT</code> en milisegundos.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png"><img src="docs/assets/console-overview.png" alt="Mapa de cobertura mensual de 10 años sobre 442M de filas"></a>
      <br><b>442M filas · Mapa de cobertura de 10 años</b><br>
      <sub>Supervisa cobertura mensual, huecos e instantáneas DuckLake en los 33 datasets.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Ver el panel de Operaciones diarias y verificaciones de calidad (<code>/ops</code>)</b></summary>
<br>
<p align="center"><img src="docs/assets/console-ops.png" width="900" alt="Panel de Operaciones de USEquity"></p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| Capacidad | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| Universos históricos sin sesgo (`listed_common`, `liquid_common`, `market_cap`) | ✅ | ❌ | ✅ |
| Rentabilidades por exclusión CRSP (`delisting_return`, `otc_settlements`) | ✅ | ❌ | ✅ |
| Seguimiento de cambios y reutilización de tickers (`FB` → `META`) | ✅ | ❌ | ✅ |
| Fundamentales SEC point-in-time por marca exacta EDGAR (`as_of`) | ✅ | ❌ | ✅ |
| DuckDB SQL local + Polars + Web Research Studio | ✅ | ❌ | ❌ *(solo remoto)* |
| Servidor MCP de solo lectura con salvaguardas anti-alucinación | ✅ | ❌ | ❌ |
| Instantáneas reproducibles y verificables (`useq snapshot`) | ✅ | ❌ | ❌ |
| Coste | **Gratis · Apache 2.0** | Gratis *(no oficial)* | Licencia empresarial |

---

## Pruébalo en 60 segundos

```sh
uvx --from usequity useq demo --open
```

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="Demostración en terminal de uvx --from usequity useq demo --open y DuckDB SQL">
</p>

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

<details>
<summary>Gráfico de la cartera de ejemplo (+11,59 % vs −2,41 %) y detalles</summary>

<p align="center"><img src="docs/assets/delisting-returns.svg#es" width="860" alt="Cartera simulada de 10 000 $: 11 159 $ al último cierre frente a 9 759 $ con pagos por exclusión"></p>

- Cambios de símbolo: [FB y META](docs/assets/ticker-history.svg) · Resultados tras el cierre: [16:05 hora de Nueva York](docs/assets/earnings-timing.svg)
- Sin crear un lago: `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)` (Yahoo no oficial; solo tickers activos)
- [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) · [Ejemplos](examples/README.md)

</details>

---

## Agentes de IA y MCP

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="Salvaguardas MCP de solo lectura de USEquity">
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

<sub>Retira <code>"--root", "sample-lake"</code> tras crear tu lago completo en <code>~/usequity</code>. Ver [guía MCP y cotizaciones](docs/en/query/integrations.md).</sub>

---

## 33 datasets y arquitectura

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="Arquitectura local DuckLake de USEquity">
</p>

| Fuente | Datos principales | Acceso |
| --- | --- | --- |
| **SEC EDGAR** | Estados financieros, Form 4, 13F y FTD | Nombre y correo (`SEC_USER_AGENT`) · **Sin clave** |
| **FINRA** | Ventas en corto diarias y posiciones abiertas | **Sin clave** |
| **Tesoro EE. UU. y FRED** | Curva de tipos, VIX, diferencial HY, fed funds | **Sin clave** |
| **Complemento Yahoo** ([`usequity-yahoo`](plugins/yahoo/README.md)) | Lista de seguimiento diaria | **Sin clave** *(no oficial)* |
| **Alpaca** y **Massive** *(antes Polygon.io)* | Mercado completo desde 2016 e historial de exclusiones | **Planes gratuitos** *(claves de API)* |

```sh
pip install usequity
useq init && useq doctor && useq sources
useq sync && useq serve --open
```

> **En Windows:** no muevas, renombres ni copies el directorio del lago de datos.

[Documentación](https://rootsunc.github.io/USEquity/) · [Metodología](docs/methodology.md) · [Configuración](docs/en/getting-started/configuration.md) · [OpenBB](plugins/openbb/README.md) · [CNEquity (China A-shares)](https://github.com/rootSunc/CNEquity) · [Desarrollo](docs/en/development.md) · [Cambios](CHANGELOG.md) · [Seguridad](SECURITY.md)

<sub>Código bajo licencia <a href="LICENSE">Apache 2.0</a>. Los datos están sujetos a las condiciones de cada proveedor. No constituye asesoramiento de inversión.</sub>
