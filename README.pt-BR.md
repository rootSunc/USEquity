<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="Logotipo do USEquity">

# USEquity

### Uma alternativa local e de código aberto ao CRSP e ao Compustat

**Teste estratégias com ações dos EUA sem viés de sobrevivência. O USEquity preserva o histórico de ações que saíram da bolsa, mudanças de código, retornos de deslistagem no padrão CRSP e dados financeiros da SEC por horário de recebimento no EDGAR. Os dados ficam em arquivos Parquet locais gerenciados pelo DuckLake.**

<sub>`Mais de 442 milhões de linhas` · `33 conjuntos de dados` · `Mais de 21.500 ações deslistadas` · `Corte no EDGAR com as_of` · `Python · DuckDB SQL · Web Studio · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-Experimentar-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Documentação](https://rootsunc.github.io/USEquity/)** · **[Início rápido](#experimente-em-60-segundos)** · **[Research Studio](#research-studio-local)** · **[IA e MCP](#agentes-de-ia-e-mcp)** · **[33 conjuntos de dados](#visão-geral-dos-33-conjuntos-de-dados)**

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | **Português (Brasil)**

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="Demonstração do Research Studio com a perda total de SIVB, a mudança de FB para META, demonstrações financeiras da SEC, consultas SQL no DuckDB e dez anos de cobertura.">

<br>

**Experimente agora, sem chave de API e sem clonar o repositório**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## O viés de sobrevivência inflou o retorno em 34,8 pontos percentuais

Imagine investir o mesmo valor em cada uma das **4.649 ações ordinárias** negociadas nos EUA no primeiro pregão de 2016 e manter a carteira por dez anos. Até o fim de 2025, **2.133 ações (45,9%) saíram da bolsa** por motivos como falências (`SIVB`, `BBBY`), aquisições em dinheiro (`TWTR`, `ATVI`, `SPLK`) e fusões com troca de ações (`CELG`, `RTN`). Ao considerar apenas as ações que continuavam listadas no fim do período, o retorno acumulado no teste sobe de **+185,8%** para **+220,7%**.

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#pt-BR" width="960" alt="De 2016 a 2025, uma carteira de US$ 10.000 chegou a US$ 28.581 com todas as ações e a US$ 32.065 apenas com as que permaneceram na bolsa.">
</p>

| Período | Ações no início | Saídas da bolsa | Todas as ações | Só as que permaneceram | Superestimação |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4.649 | 1.387 (29,8%) | +85,7% | +89,8% | **+4,2 p.p.** |
| **2021–2025** | 4.947 | 1.330 (26,9%) | +40,2% | +45,6% | **+5,4 p.p.** |
| **2016–2025** | 4.649 | 2.133 (45,9%) | **+185,8%** | **+220,7%** | **+34,8 p.p.** |

<sub>Os valores recebidos na saída da bolsa são reinvestidos proporcionalmente nas demais ações. Quando o valor é desconhecido, usamos o último fechamento. Reproduza a análise no seu próprio data lake com [`examples/survivorship_bias.py`](examples/survivorship_bias.py).</sub>

---

## Research Studio local

Execute `useq serve --open` ou `useq demo --open` para abrir o Research Studio no navegador. Pesquise ações listadas e deslistadas, acompanhe mudanças de código, consulte documentos disponíveis na SEC em uma data específica e execute consultas SQL no DuckDB. A interface funciona localmente, em modo somente leitura, com temas claro e escuro e opções em inglês e chinês.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png">
        <img src="docs/assets/console-delisting.png" alt="Histórico de preços de SIVB e retorno de −100% na saída da bolsa.">
      </a>
      <br>
      <b>Histórico até a saída da bolsa (<code>SIVB −100%</code>)</b><br>
      <sub>Consulte os preços, o retorno de deslistagem <code>delisting_return</code> e a base de cálculo <code>delisting_basis</code>, como perda total, pagamento em dinheiro ou troca de ações.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png">
        <img src="docs/assets/console-explore.png" alt="Série de preços de FB e META sem os ETFs que reutilizaram esses códigos.">
      </a>
      <br>
      <b>Mudança de código (<code>FB → META</code>)</b><br>
      <sub>O identificador <code>security_id</code> liga as cotações antes e depois da mudança e separa os ETFs que usaram os mesmos códigos.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png">
        <img src="docs/assets/console-returns.png" alt="Demonstrações financeiras da SEC por horário de recebimento e consultas SQL no DuckDB.">
      </a>
      <br>
      <b>Documentos da SEC e SQL no DuckDB</b><br>
      <sub>O parâmetro <code>as_of</code> limita os relatórios 10-K e 10-Q aos recebidos até o horário escolhido. Execute consultas <code>SELECT</code> diretamente nos arquivos Parquet em um ambiente isolado.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png">
        <img src="docs/assets/console-overview.png" alt="Mapa de calor com a cobertura mensal de 442 milhões de linhas em 33 conjuntos de dados.">
      </a>
      <br>
      <b>Dez anos de cobertura por mês</b><br>
      <sub>Verifique o número de linhas, os pregões ausentes, as lacunas conhecidas dos provedores e as versões dos snapshots do DuckLake nos 33 conjuntos de dados.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Ver o painel de operações diárias e verificações de qualidade</b> (<code>/ops</code>)</summary>
<br>
<p align="center">
  <img src="docs/assets/console-ops.png" width="900" alt="Painel com disponibilidade dos dados, agenda de sincronização, fontes para conferência dos preços de fechamento e testes de qualidade.">
</p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| Recurso | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| Universos históricos sem viés de sobrevivência (`listed_common`, `liquid_common`, `market_cap`) | ✅ | ❌ | ✅ |
| Retornos de deslistagem no padrão CRSP (`delisting_return`, `otc_settlements`) | ✅ | ❌ | ✅ |
| Identificação de mudanças e reutilizações de códigos via `security_id` (`FB` → `META`) | ✅ | ❌ | ✅ |
| Dados financeiros da SEC disponíveis em `as_of` pelo horário de recebimento `accepted_at` no EDGAR | ✅ | ❌ | ✅ |
| DuckDB SQL, Polars e Research Studio interativo em ambiente local | ✅ | ❌ | ❌ *(apenas acesso remoto)* |
| Servidor MCP somente leitura com controles para evitar erros de interpretação | ✅ | ❌ | ❌ |
| Snapshots e registros de consulta para reproduzir estudos (`useq snapshot`) | ✅ | ❌ | ❌ |
| Início das cotações diárias | **2016** (todo o mercado dos EUA) | Varia (só ações ainda listadas) | 1925 (CRSP) |
| Custo | **Gratuito · Apache 2.0** | Gratuito (não oficial) | Licença empresarial |

### Como evitar distorções nos testes

- **Universo histórico** — Use `universe="listed_common"` ou `universe="liquid_common"` para selecionar as ações que atendiam aos critérios em cada pregão, inclusive as que saíram da bolsa mais tarde.
- **Mudanças de código** — Ao consultar `META` em junho de 2022, a série reúne [FB e META](docs/assets/ticker-history.svg) e exclui ETFs que usaram os mesmos códigos.
- **Dados disponíveis no fechamento** — Ao consultar `fundamentals`, informe em `as_of` o horário de fechamento com o deslocamento em relação ao UTC. Assim, relatórios e retificações recebidos depois desse horário ficam de fora.
- **Resultados após o fechamento** — Para divulgações após o pregão, como às [16h05 de Nova York](docs/assets/earnings-timing.svg), `earnings_announcements` define o próximo pregão como `reaction_date`.

---

## Experimente em 60 segundos

### 1. Execute a demonstração sem chave de API

```sh
uvx --from usequity useq demo --open
```

O comando cria uma base de exemplo em `sample-lake/` e abre o Research Studio local. Em janeiro de 2024, a carteira com pesos iguais rendeu **+11,59%** pelo último fechamento. Ao considerar o valor recebido na saída da bolsa, o retorno cai para **−2,41%**, uma diferença de **14,00 pontos percentuais**.

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="O terminal executa uvx --from usequity useq demo --open e consulta os retornos de deslistagem com SQL no DuckDB.">
</p>

<details>
<summary>Instale com pip, execute no Google Colab ou veja o gráfico da carteira de exemplo</summary>

```sh
pip install usequity
useq demo --open
```

Execute o notebook no [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) ou abra localmente [`examples/quickstart.ipynb`](examples/quickstart.ipynb) e os [exemplos de momentum e de reação tardia à divulgação de resultados](examples/README.md).

<p align="center">
  <img src="docs/assets/delisting-returns.svg#pt-BR" width="860" alt="Na simulação de US$ 10.000, a carteira termina com US$ 11.159 pelo último fechamento e US$ 9.759 com o pagamento da aquisição em dinheiro.">
</p>

</details>

### 2. Consulte os dados com Python (Polars) ou DuckDB SQL

```python
from usequity import open_lake

lake = open_lake("sample-lake")

# Consulte o retorno diário, o retorno de deslistagem e a base de cálculo.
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

> **Precisa de preços ajustados por desdobramentos sem criar um data lake?** Use `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)`. A consulta usa uma interface não oficial do Yahoo e abrange apenas códigos ativos. No data lake, `adjust` aceita `"split"` (`"qfq"`), `"backward"` (`"hfq"`), `"split_only"` e `"total_return"`.

---

## Agentes de IA e MCP

`useq mcp` inicia um servidor **Model Context Protocol (MCP)** somente leitura. Ele explica como os preços são ajustados, exige um horário de corte para os dados financeiros e informa o total de resultados e se a resposta foi truncada. No ambiente SQL isolado, só são permitidas consultas `SELECT`.

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="Controles do MCP para ajustes de preços, horário de corte as_of, paginação e consultas SQL somente leitura no DuckDB.">
</p>

Adicione a configuração abaixo ao **Claude Desktop**, **Cursor**, **Claude Code** ou a outro cliente MCP.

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

<sub>Depois de inicializar seu data lake em <code>~/usequity</code>, remova <code>"--root", "sample-lake"</code>. Consulte o <a href="docs/en/query/integrations.md">guia de MCP e cotações em tempo real</a>.</sub>

---

## Visão geral dos 33 conjuntos de dados

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="O USEquity sincroniza os dados dos provedores em arquivos Parquet locais gerenciados pelo DuckLake para consultas via Python, DuckDB SQL, Research Studio e MCP.">
</p>

| Categoria | Conjuntos de dados | Aplicações |
| --- | --- | --- |
| **Preços e retornos** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | Fechamentos oficiais, desdobramentos, dividendos, cisões, retornos totais e de deslistagem no padrão CRSP, amplitude de mercado em 52 semanas e múltiplos de avaliação |
| **Documentos e dados financeiros da SEC** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | Demonstrações em US GAAP e IFRS pelo horário `accepted_at` do EDGAR e `reaction_date` para resultados após o fechamento |
| **Pessoas ligadas à empresa e instituições** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Operações de insiders com notas explicativas no Form 4 e posições trimestrais de investidores institucionais no Form 13F |
| **Vendas a descoberto e microestrutura** | `short_volume`, `short_interest`, `fails_to_deliver` | Volume diário de vendas a descoberto fora de bolsa, posições vendidas em aberto divulgadas duas vezes por mês pela FINRA e falhas de entrega no sistema CNS divulgadas pela SEC |
| **Cadastro de ativos e calendário** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | Vigência dos códigos, mudanças de bolsa e de tipo de ativo, listagens, alterações de nome e saídas da bolsa |
| **Macroeconomia e juros** | `treasury_rates`, `macro_indicators` | Curva de juros dos títulos do Tesouro dos EUA, VIX, spread de títulos de alto rendimento ajustado por opções e taxa efetiva dos fundos federais |

<sub>Veja as definições dos campos e os métodos de cálculo em [`docs/methodology.md`](docs/methodology.md) e [`contracts/v1.3.0.json`](contracts/v1.3.0.json).</sub>

---

## Crie um data lake para todo o mercado dos EUA

Comece sem chaves de API com dados do SEC EDGAR, da FINRA, do Tesouro dos EUA e do FRED. O plugin opcional [`usequity-yahoo`](plugins/yahoo/README.md) acompanha sua lista de ações. Para obter cotações de todo o mercado desde 2016, inclusive das ações deslistadas, configure as **chaves dos planos gratuitos da Alpaca e da Massive**.

| Fonte | Dados disponíveis | Acesso |
| --- | --- | --- |
| **SEC EDGAR** | Demonstrações financeiras, operações de insiders (Form 4), posições institucionais (13F) e falhas de entrega | Nome e e-mail (`SEC_USER_AGENT`) · **Sem chave** |
| **FINRA** | Volume de vendas a descoberto fora de bolsa e posições vendidas em aberto | **Sem chave** |
| **Tesouro dos EUA e FRED** | Curva de juros, VIX, spread de alto rendimento e taxa dos fundos federais | **Sem chave** |
| **Plugin do Yahoo** ([`usequity-yahoo`](plugins/yahoo/README.md)) | Cotações diárias, desdobramentos e dividendos das ações ativas na lista de acompanhamento | **Sem chave** (não oficial) |
| **Alpaca** e **Massive** (antiga Polygon.io) | Cotações diárias desde 2016, fechamentos oficiais, desdobramentos, dividendos e histórico de deslistagens de todo o mercado | **Planos gratuitos disponíveis** (exigem chaves de API) |

```sh
pip install usequity          # ou uv tool install usequity
useq init                     # cria ~/usequity na primeira execução
useq doctor && useq sources   # verifica as extensões do DuckDB e as fontes ativas
useq sync                     # sincroniza as novidades e tenta preencher lacunas
useq serve --open             # abre o Research Studio local e o painel de operações
```

- **Histórico de todo o mercado** — [Configure as chaves da Alpaca e da Massive](docs/en/getting-started/configuration.md) e [carregue o histórico desde 2016](docs/en/getting-started/quickstart.md#add-price-history).
- **Para evitar o download inicial de cerca de 3 GB da SEC**, verifique uma cópia pronta com `useq sec verify <path-or-url>` e importe-a com `useq sec import <path-or-url>`.

> **Atenção no Windows** — Mantenha o data lake na pasta original. Mover, renomear ou copiar a pasta pode invalidar as referências do DuckLake. Ao limpar uma cópia, você pode apagar os arquivos originais.

---

## Integrações e comunidade

- **OpenBB Platform** — Consulte os dados locais do USEquity diretamente no OpenBB com [`openbb-usequity`](plugins/openbb/README.md).
- **Cotações em tempo real e intradiárias** — Use `useq quote AAPL MSFT`, `useq quote --board nasdaq --top 20` ou `usequity.bars("AAPL", adjust="split", include_now=True)`.
- **Ações classe A da China** — O [CNEquity](https://github.com/rootSunc/CNEquity) usa o mesmo mecanismo DuckLake e a mesma interface MCP.

[Documentação](https://rootsunc.github.io/USEquity/) · [Manual de operações](docs/en/operations/runbook.md) · [Desenvolvimento](docs/en/development.md) · [Como contribuir](CONTRIBUTING.md) · [Histórico de alterações](CHANGELOG.md) · [Segurança](SECURITY.md)

<sub>O código segue a licença <a href="LICENSE">Apache 2.0</a>. Os dados de mercado estão sujeitos aos termos de cada provedor. Este projeto não oferece recomendações de investimento.</sub>
