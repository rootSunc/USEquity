<div align="center">

# USEquity: datos de la bolsa de EE. UU. sin sesgo de supervivencia

**Base de datos local y de código abierto para backtesting. Una alternativa a CRSP y Compustat con Python, DuckDB SQL y agentes de IA (MCP).**

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=flat-square&color=0969da)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-0969da?style=flat-square)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-1a7f37?style=flat-square)](LICENSE)
[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-0a7a6a?style=flat-square)](https://rootsunc.github.io/USEquity/)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Documentación](https://rootsunc.github.io/USEquity/)** · **[Inicio rápido](docs/en/getting-started/quickstart.md)** · **[Python y SQL](docs/en/query/guide.md)** · **[Datos](docs/methodology.md)** · **[Notebook](examples/quickstart.ipynb)**

[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | **Español** | [Français](README.fr.md)

```sh
uvx --from usequity useq demo
```

<img src="docs/assets/useq-demo.gif" width="900" alt="Demostración en la terminal de uvx --from usequity useq demo y una consulta de rentabilidades por exclusión con DuckDB SQL.">

</div>

## El sesgo de supervivencia con datos reales

Imagina que compras a partes iguales las 4569 acciones ordinarias que cotizaban en EE. UU. en la primera sesión de 2016 y las mantienes diez años. A finales de 2025, 2059 ya no cotizaban en bolsa. Si solo cuentas las que siguen cotizando, la rentabilidad sube del **+185,6 %** al **+219,4 %**, unos 34 puntos porcentuales de más. Los pagos por exclusión se reinvierten en las demás acciones. Si se desconoce el importe, se usa el último cierre. [Script del cálculo](examples/survivorship_bias.py)

## Funciones principales

- **Selección histórica de acciones** — Con `universe="listed_common"` obtienes las acciones ordinarias que cotizaban en cada sesión, incluidas las que dejaron de cotizar después.
- **Cambios de símbolo** — Al consultar las cotizaciones diarias de `META` de junio de 2022, puedes recuperar los precios de [FB y META](docs/assets/ticker-history.svg) con el mismo `security_id`.
- **Información disponible al cierre** — Al consultar `fundamentals`, indica en `as_of` la hora de cierre con el desfase respecto a UTC. Se excluyen los informes y las correcciones que EDGAR aceptó después.
- **Resultados reproducibles** — Fija la versión de los datos con `snapshot`. Para estudios largos, [guarda los datos de entrada](docs/en/query/guide.md#reproduce-a-result) antes de que caduque la instantánea. Luego podrás verificarlos fila por fila.

## Inicio rápido

**1. Ejecuta la demo de sesgo de exclusión en un comando**

Sin clonar el repositorio y sin claves de API. Con Python 3.11+ y [uv](https://docs.astral.sh/uv/) (o `pip install usequity`):

```sh
uvx --from usequity useq demo
```

*(O `pip install usequity && useq demo --open` para abrir la consola web local, o pruébalo en [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb).)*

La cartera se reequilibra a partes iguales cada día. En enero de 2024, su rentabilidad fue del **+11,59 %** según el último cierre de cada acción. Al incluir los pagos por exclusión de bolsa, pasó al **−2,41 %**.

<p align="center">
<img src="docs/assets/delisting-returns.svg#es" width="900" alt="La cartera simulada empieza enero de 2024 con 10 000 USD. Termina con 11 159 USD al último cierre o 9759 USD si se incluye el pago de la adquisición del 12 de enero.">
</p>

**2. Identifica el origen de la diferencia con Python**

El 12 de enero, `DEAD` cerró con una subida cercana al 1 %, pero la empresa compradora solo pagó en efectivo la mitad del precio de cierre. Ejecuta `uv run python` para ver ambas rentabilidades y el criterio de valoración en un DataFrame de Polars.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

<details>
<summary>Comparar las dos exclusiones de bolsa con DuckDB SQL</summary>

```sh
uv run useq --root sample-lake query "
  SELECT symbol, trade_date, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

El pago en efectivo por `DEAD` supone una rentabilidad del −50 % al dejar de cotizar (`cash_merger`). Para `LATE`, el ejemplo estima un pago igual al último cierre (`last_close`), lo que da una rentabilidad del 0 % por la exclusión.

</details>

**3. Explora los datos en el navegador**

Vuelve a la terminal, ejecuta `uv run useq --root sample-lake serve --open` y abre la [tabla `returns`](docs/assets/console-returns.png) en **Overview**. Con los mismos datos puedes analizar [el momentum y la evolución del precio tras el anuncio de resultados](examples/README.md).

## Agentes de IA y MCP

USEquity incluye un servidor MCP de solo lectura (`useq mcp`) con salvaguardas financieras integradas: avisos de precios sin ajustar, corte obligatorio `as_of` para fundamentales de la SEC, paginación transparente y DuckDB SQL bloqueado a `SELECT`.

<p align="center">
<img src="docs/assets/mcp-guardrails.svg" width="900" alt="Agente de IA consultando USEquity mediante salvaguardas MCP de solo lectura.">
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

## Fuentes de datos y actualizaciones diarias

<p align="center">
<img src="docs/assets/data-flow.svg" width="900" alt="USEquity guarda cotizaciones, documentos de la SEC e indicadores económicos en archivos Parquet locales gestionados por DuckLake. Puedes consultarlos con Python, DuckDB SQL o el comando useq.">
</p>

USEquity ofrece [33 conjuntos de datos](docs/methodology.md). [Configura las fuentes](docs/en/getting-started/configuration.md) y crea un lago independiente para los datos de mercado. La ubicación predeterminada es `~/usequity`.

| Fuente | Datos principales | Acceso |
| --- | --- | --- |
| Alpaca y Massive *(antes Polygon.io)* | Precios diarios de todo el mercado desde 2016, cierres oficiales, desdoblamientos y dividendos | Planes gratuitos disponibles (claves de API) |
| SEC EDGAR | Estados financieros, operaciones de directivos (Form 4), 13F y FTD | Nombre y correo electrónico (sin clave) |
| FINRA | Volumen de ventas en corto fuera de bolsa y posiciones cortas abiertas | Sin clave |
| Tesoro de EE. UU. y FRED | Curva de rendimientos, VIX y tipo efectivo de los fondos federales | Sin clave |

Antes de sincronizar los datos de la SEC, indica tu nombre y correo de contacto en `SEC_USER_AGENT`. La primera descarga completa ocupa unos 3 GB. Ejecuta `init` una sola vez. Después, `sync` revisa las sesiones recientes y vuelve a solicitar los datos pendientes.

> **En Windows, no muevas, renombres ni copies el directorio del lago de datos.** La copia sigue apuntando a los archivos originales y al limpiarla podrías borrarlos.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[Precios históricos](docs/en/getting-started/quickstart.md#add-price-history) · [Actualizaciones programadas](docs/en/operations/runbook.md#schedule-a-daily-sync) · [Comprobar la cobertura](docs/en/operations/runbook.md)

## Preguntas frecuentes

**¿Puedo consultar precios sin crear un lago de datos?** Tras ejecutar `import usequity`, llama a `usequity.bars("AAPL", start="2024-01-01", lake=False)` para obtener precios diarios sin ajustar. La API no oficial de Yahoo Finance usa los símbolos actuales y omite las acciones que dejaron de cotizar. El [complemento de Yahoo](plugins/yahoo/README.md) también permite sincronizar una lista de seguimiento.

**¿Qué sesión se usa si los resultados se publican después del cierre?** En el ejemplo, `WIN` publica sus resultados [el 17 de enero a las 16:05, hora de Nueva York](docs/assets/earnings-timing.svg). El mercado ya había cerrado, por lo que `reaction_date` corresponde a la sesión siguiente, el 18 de enero.

**¿Puedo consultar el ejemplo con un asistente de IA?** Configura el cliente MCP para que ejecute `uv run useq --root sample-lake mcp` desde la raíz del repositorio. Tendrás acceso de solo lectura. Prueba a preguntar «¿Qué acción dejó de cotizar el 12 de enero y cuál fue su rentabilidad por exclusión?». [Configuración de MCP y OpenBB](docs/en/query/integrations.md)

## Documentación y comunidad

[Desarrollo](docs/en/development.md) · [Cómo contribuir](CONTRIBUTING.md) · [Cambios](CHANGELOG.md) · [Seguridad](SECURITY.md) · [CNEquity para las acciones A de China](https://github.com/rootSunc/CNEquity)

El código se distribuye bajo la licencia [Apache 2.0](LICENSE). Los datos están sujetos a las condiciones de cada proveedor. Este proyecto no ofrece asesoramiento de inversión.
