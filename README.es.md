# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · **Español** · [Français](README.fr.md)

**USEquity guarda datos bursátiles de EE. UU. en tu equipo para que puedas probar estrategias con la información disponible en cada fecha.** Sigue una acción aunque cambie de símbolo, incluye la rentabilidad de las exclusiones de bolsa y consulta los documentos de la SEC según su hora de aceptación.

[DuckLake](https://ducklake.select/) gestiona los archivos Parquet locales con precios diarios, operaciones societarias y documentos de la SEC. Puedes consultarlos con Python, SQL o el comando `useq`.

[Probar el ejemplo](#probar-el-ejemplo) · [Conectar fuentes](#conectar-fuentes) · [Consultas históricas](#consultas-históricas) · [Cobertura](#cobertura) · [Operaciones](docs/en/operations/runbook.md)

## Probar el ejemplo

En enero de 2024, una cartera de **10.000 USD** reparte su capital a partes iguales entre cuatro acciones ficticias y se reequilibra a diario. Si se usa el último cierre de cada acción, termina el mes con **11.159 USD** (+11,59 %). Al incluir el importe recibido al salir de bolsa, quedan **9.759 USD** (−2,41 %).

![El 12 de enero, DEAD sale de bolsa por la mitad de su último cierre. La diferencia entre ambas valoraciones alcanza unos 1.400 USD a fin de mes.](docs/assets/delisting-returns.svg)

Reproduce el cálculo con Python 3.11 o posterior y [uv](https://docs.astral.sh/uv/). No necesitas cuenta ni claves de API.

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

### ¿De dónde salen los 1.400 USD de diferencia?

El programa crea o reutiliza `sample-lake/`. Ejecuta `uv run useq --root sample-lake serve --open`, abre **returns** y selecciona el **12 de enero de 2024** como fecha inicial y final. La primera fila muestra que `DEAD` subió un 1 % al cierre, pero la adquisición se liquidó en efectivo a la mitad de ese precio.

![La fila de DEAD del 12 de enero muestra un ret de 0,01, un delisting_return de −0,5 y cash_merger como motivo.](docs/assets/console-returns.png)

La muestra abarca un único mes histórico, así que pueden aparecer avisos de cobertura y calendario. Cierra la consola con Ctrl+C y consulta ambas exclusiones con DuckDB SQL.

```sh
uv run useq --root sample-lake query "
  SELECT trade_date, symbol,
         delisting_return,
         delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

| Acción | Rentabilidad al salir de bolsa | Valoración |
| --- | ---: | --- |
| `DEAD` | −50 % | El 12 de enero se paga en efectivo la mitad del último cierre. |
| `LATE` | 0 % | El 24 de enero se usa el último cierre para estimar el importe. |

### ¿Cuándo pudo reaccionar el mercado a los resultados?

`WIN` publica sus resultados el **17 de enero a las 16:05**, hora de Nueva York, cinco minutos después del cierre. El primer cierre que puede reflejar la noticia es el del 18 de enero.

![El mercado cierra a las 16:00 del 17 de enero. WIN publica resultados a las 16:05. El primer cierre posterior es el del día 18.](docs/assets/earnings-timing.svg)

Ejecuta `uv run python` en el mismo directorio y consulta `reaction_date` en el DataFrame de Polars.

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

Prueba también los [ejemplos de deriva posterior al anuncio de resultados y de momentum](examples/README.md) con los mismos datos.

## Conectar fuentes

Usa otra base para los datos reales. Define las variables de entorno o guarda las claves en un [archivo de credenciales](docs/en/getting-started/configuration.md) fuera del repositorio.

| Datos | Fuente y configuración |
| --- | --- |
| Documentos de la SEC y datos financieros | Indica tu nombre y correo de contacto en `SEC_USER_AGENT`. |
| Precios de todo el mercado y operaciones societarias | Configura `APCA_API_KEY_ID` y `APCA_API_SECRET_KEY` para [Alpaca](https://alpaca.markets/) y `MASSIVE_API_KEY` para [Massive](https://massive.com/). |
| Lista de seguimiento | Configura el [complemento no oficial de Yahoo](plugins/yahoo/README.md) en `lake.toml`. No requiere clave y omite las acciones excluidas de bolsa. |

La ruta predeterminada es `~/usequity`. Para cambiarla, define `USEQUITY_ROOT` antes de inicializar la base.

> **En Windows, no muevas, renombres ni copies el directorio de la base de datos.** Si lo mueves o renombras, se rompen las referencias a los archivos. Una copia sigue apuntando a los originales y limpiarla puede borrarlos.

```sh
uv run useq init      # Solo una vez
uv run useq doctor    # Comprobar el entorno
uv run useq sources   # Ver las fuentes
uv run useq sync      # SEC inicial ~3 GB
uv run useq status    # Ver la cobertura
```

Con Alpaca y Massive configurados, comprueba en `status` que haya filas en `security_attributes`. Descarga los precios diarios del mes en que FB pasó a llamarse META y después los cierres oficiales.

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
```

Para descargar el histórico diario desde 2016 en segundo plano, ejecuta `uv run useq sync --start 2016-01-01 --detach`. El comando `uv run useq schedule install` programa la [actualización diaria](docs/en/operations/runbook.md) a las 06:30, hora de Nueva York.

## Consultas históricas

**Seguir un cambio de símbolo.** Al consultar `META` en junio de 2022, las primeras filas muestran `FB` y las siguientes `META`. Todas comparten el mismo `security_id`.

![Las sesiones del 7 y el 8 de junio de 2022 figuran como FB y las del 9 y el 10 como META. El identificador se mantiene.](docs/assets/ticker-history.svg)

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

**Limitar la información disponible.** Tras cargar los datos de la SEC, usa `as_of` para incluir solo los documentos que EDGAR había aceptado al cierre del 2 de mayo de 2024 en Nueva York.

```python
from usequity import open_lake

facts = open_lake().load(
    "fundamentals",
    symbols=["AAPL"],
    as_of="2024-05-02T16:00:00-04:00",
)
print(facts.head())
```

**Reproducir un resultado.** `snapshot` selecciona la versión almacenada y `as_of` limita la información visible en ese momento. Para estudios largos, [guarda los datos de la consulta](docs/en/query/guide.md#reproduce-a-result) antes de que la limpieza automática elimine la versión.

## Cobertura

| Área | Datos disponibles |
| --- | --- |
| Precios y rentabilidad | Sesiones regulares desde 2016, cierres oficiales, desdoblamientos, dividendos, factores de ajuste y rentabilidad de las exclusiones |
| Historial de valores | Admisiones, cambios de símbolo, exclusiones y códigos sectoriales |
| Finanzas | Documentos de la SEC, datos XBRL, partidas seleccionadas de US GAAP y NIIF (IFRS), acciones en circulación y fechas de resultados |
| Propiedad | Operaciones de personas con información privilegiada (formularios 3, 4 y 5) y posiciones institucionales (13F) |
| Ventas en corto | Volumen fuera de bolsa, posiciones cortas y fallos de entrega |
| Amplitud y valoración | `market_breadth` cuenta subidas, bajadas y máximos y mínimos de 52 semanas con dividendos. `valuation_metrics` ofrece capitalización y ratios de precio sobre beneficios, valor contable y ventas |
| Tipos y macroeconomía | Curva diaria del Tesoro de EE. UU. y series de FRED en `macro_indicators` (VIX, diferencial de bonos de alto rendimiento y tipo efectivo de los fondos federales) |

FRED ofrece los últimos tres años del diferencial de alto rendimiento. Usa `end` para filtrar por fecha de observación. Los CSV carecen de hora de publicación e historial de revisiones, por lo que `macro_indicators` rechaza `as_of`.

Los precios cubren acciones cotizadas en bolsa, ADR, ETF y fondos cerrados. Se excluyen los valores OTC, las opciones y las operaciones fuera del horario regular.

Antes de calcular rentabilidades, comprueba si hay valores nulos en `security_id`. En `returns.flags`, `delisting_return_estimated` indica una estimación basada en el último cierre y `delisting_return_missing` indica que se desconoce el importe. Trata este último caso como un dato ausente.

[Metodología y limitaciones](docs/methodology.md) · [Tablas y columnas](contracts/v1.0.0.json) · [Python y SQL](docs/en/query/guide.md)

## Recursos

- **Instalación y mantenimiento** · [Inicio rápido](docs/en/getting-started/quickstart.md) · [Operaciones diarias](docs/en/operations/runbook.md)
- **Integraciones** · [Servidor MCP de solo lectura](docs/en/query/integrations.md#mcp) · [OpenBB](plugins/openbb/README.md) · [Cotizaciones de Alpaca](docs/en/query/integrations.md#quotes)
- **Proyecto** · [Cambios](CHANGELOG.md) · [Seguridad](SECURITY.md) · [CNEquity para las acciones A de China](https://github.com/rootSunc/CNEquity)

El código se distribuye bajo la licencia [Apache 2.0](LICENSE). Consulta las condiciones de cada proveedor antes de compartir los datos o utilizarlos con fines comerciales. Este proyecto no ofrece asesoramiento de inversión.
