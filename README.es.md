# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · **Español** · [Français](README.fr.md)

**Base de datos local para probar estrategias con acciones de EE. UU.** Sigue una acción aunque cambie de símbolo, incluye los pagos al dejar de cotizar y consulta los documentos que la SEC había aceptado al cierre de cada sesión.

![USEquity guarda cotizaciones, documentos de la SEC e indicadores económicos en archivos Parquet locales gestionados por DuckLake. Puedes consultarlos con Python, DuckDB SQL o el comando useq.](docs/assets/data-flow.svg)

[Inicio rápido](docs/en/getting-started/quickstart.md) · [Python y SQL](docs/en/query/guide.md) · [Datos y metodología](docs/methodology.md) · [Ejemplos](examples/README.md) · [Operaciones](docs/en/operations/runbook.md)

## Probar el ejemplo

Usa Python 3.11 o posterior y [uv](https://docs.astral.sh/uv/) para crear `sample-lake/` con datos de cuatro acciones ficticias. No necesitas claves de API.

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

La [cartera](docs/assets/delisting-returns.svg) se reequilibra a partes iguales cada día. En enero de 2024, su rentabilidad fue del **+11,59 %** según el último cierre de cada acción. Al incluir los pagos por exclusión de bolsa, pasó al **−2,41 %**.

El 12 de enero, `DEAD` cerró con una subida del 1 %, pero la empresa compradora solo pagó en efectivo la mitad del precio de cierre. Ejecuta `uv run python` para ver ambas rentabilidades en un DataFrame de Polars.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load(
    "returns", symbols=["DEAD"],
    start="2024-01-12",
)
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

Vuelve a la terminal y ejecuta `uv run useq --root sample-lake serve --open` para ver la [tabla de rentabilidades](docs/assets/console-returns.png) en el navegador.

## Consultas históricas

| Parámetro o campo | Ejemplo |
| :--- | :--- |
| `universe` | Usa `listed_common` para seleccionar las acciones ordinarias que cotizaban en cada sesión, incluidas las que dejaron de cotizar después. |
| `security_id` | Al consultar `daily_bars` con `symbols=["META"]`, obtienes los precios de [FB y META](docs/assets/ticker-history.svg) con el mismo identificador. |
| `as_of` | En `fundamentals`, indica la fecha y hora de cierre con el desfase respecto a UTC. Se excluyen los documentos que EDGAR aceptó después. |
| `reaction_date` | En el ejemplo, `WIN` publicó resultados [tras el cierre del 17 de enero](docs/assets/earnings-timing.svg). El primer cierre que pudo reflejar la noticia fue el del día 18. |

[DuckLake](https://ducklake.select/) gestiona los archivos Parquet locales. Elige la versión de los datos con `snapshot`. Para reproducir el análisis después de que caduque la instantánea, [guarda los datos de entrada](docs/en/query/guide.md#reproduce-a-result).

## Sincronizar datos de mercado

[Configura las fuentes](docs/en/getting-started/configuration.md) y crea una base de datos independiente. La ubicación predeterminada es `~/usequity`.

- Para los **documentos de la SEC**, indica tu nombre y correo de contacto en `SEC_USER_AGENT`. La primera descarga completa ocupa unos 3 GB.
- Los **precios diarios de todo el mercado** se remontan a 2016 y requieren credenciales de Alpaca y Massive.

> **En Windows, no muevas, renombres ni copies el directorio de la base de datos.** La copia sigue apuntando a los archivos originales y al limpiarla podrías borrarlos.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[Precios históricos](docs/en/getting-started/quickstart.md#add-price-history) · [Actualizaciones programadas](docs/en/operations/runbook.md#schedule-a-daily-sync) · [MCP y OpenBB](docs/en/query/integrations.md) · [Listas de seguimiento de Yahoo](plugins/yahoo/README.md)

## Proyecto

[Cómo contribuir](CONTRIBUTING.md) · [Estructura del proyecto y comprobaciones](docs/en/development.md) · [Cambios](CHANGELOG.md) · [Seguridad](SECURITY.md) · [CNEquity para las acciones A de China](https://github.com/rootSunc/CNEquity)

El código se distribuye bajo la licencia [Apache 2.0](LICENSE). Los datos están sujetos a las condiciones de cada proveedor. Este proyecto no ofrece asesoramiento de inversión.
