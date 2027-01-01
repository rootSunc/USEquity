<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="USEquity 로고">

# USEquity

### 로컬에서 쓰는 CRSP와 Compustat의 오픈 소스 대안

**생존 편향 없이 미국 주식을 백테스트하세요. 상장폐지 종목, 티커 변경 이력, CRSP 방식의 상장폐지 수익률과 EDGAR 접수 시각 기준의 SEC 재무 데이터를 로컬 Parquet 파일에 저장하고 DuckLake로 관리합니다.**

<sub>`4억 4,200만 행 이상` · `데이터셋 33개` · `상장폐지 종목 21,500개 이상` · `EDGAR 접수 시각 기준 as_of` · `Python · DuckDB SQL · 웹 연구 도구 · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-바로_실행-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[문서](https://rootsunc.github.io/USEquity/)** · **[60초 만에 시작하기](#60초-만에-시작하기)** · **[Research Studio](#로컬-research-studio)** · **[AI 에이전트와 MCP](#ai-에이전트와-mcp)** · **[데이터셋 33개](#데이터셋-33개-한눈에-보기)**

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | **한국어** | [Español](README.es.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="Research Studio에서 SIVB의 상장폐지 수익률, FB에서 META로 바뀐 티커, 특정 시점의 SEC 재무제표, DuckDB SQL 쿼리와 10년간의 데이터 분포를 확인하는 과정">

<br>

**API 키를 발급받거나 저장소를 복제할 필요 없이 바로 실행해 보세요**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## 상장폐지 종목을 빼면 10년 수익률이 34.8%p 높아집니다

2016년 첫 거래일에 거래된 **미국 보통주 4,649개 종목**에 같은 금액을 투자하고 10년간 보유했다고 가정해 봅시다. 2025년 말까지 파산(`SIVB`, `BBBY`), 현금 인수(`TWTR`, `ATVI`, `SPLK`), 주식 교환 합병(`CELG`, `RTN`) 등으로 **2,133개 종목(45.9%)이 상장폐지**됐습니다. 기간 말까지 남은 종목만으로 백테스트하면 누적 수익률이 **+185.8%에서 +220.7%로** 부풀려집니다.

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#ko" width="960" alt="2016년부터 2025년까지 10,000달러를 투자한 결과, 상장폐지 종목을 포함하면 28,581달러, 생존 종목만 포함하면 32,065달러가 됩니다.">
</p>

| 보유 기간 | 최초 종목 수 | 기간 중 상장폐지 | 전체 수익률 | 생존 종목 수익률 | 과대평가 폭 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4,649 | 1,387 (29.8%) | +85.7% | +89.8% | **+4.2%p** |
| **2021–2025** | 4,947 | 1,330 (26.9%) | +40.2% | +45.6% | **+5.4%p** |
| **2016–2025** | 4,649 | 2,133 (45.9%) | **+185.8%** | **+220.7%** | **+34.8%p** |

<sub>상장폐지 시 받은 금액은 남은 종목의 비중에 따라 재투자합니다. 지급액을 알 수 없으면 마지막 종가로 평가합니다. 전체 시장 데이터를 구축한 뒤 [`examples/survivorship_bias.py`](examples/survivorship_bias.py)로 결과를 재현할 수 있습니다.</sub>

---

## 로컬 Research Studio

`useq serve --open` 또는 `useq demo --open`을 실행하면 브라우저에서 Research Studio가 열립니다. 상장 및 상장폐지 종목을 검색하고, 티커 변경 이력과 특정 시점의 SEC 공시를 확인하고, DuckDB SQL로 데이터를 조회할 수 있습니다. 모든 작업은 로컬에서 읽기 전용으로 실행됩니다. 화면은 영어와 중국어, 라이트 모드와 다크 모드를 지원합니다.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png">
        <img src="docs/assets/console-delisting.png" alt="SIVB의 주가 추이와 가치가 전액 소멸했을 때의 상장폐지 수익률 −100%">
      </a>
      <br>
      <b>상장폐지 종목의 이력 보존 (<code>SIVB −100%</code>)</b><br>
      <sub>마지막 거래일까지의 주가와 함께 상장폐지 수익률 <code>delisting_return</code>과 그 산정 근거 <code>delisting_basis</code>를 확인합니다.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png">
        <img src="docs/assets/console-explore.png" alt="FB와 META의 주가를 연결하고 같은 티커를 사용했던 ETF를 분리한 차트">
      </a>
      <br>
      <b>티커 변경과 재사용 구분 (<code>FB → META</code>)</b><br>
      <sub>티커가 바뀌어도 동일한 <code>security_id</code>로 이력을 연결합니다. 같은 티커를 사용한 다른 ETF의 시세는 섞이지 않습니다.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png">
        <img src="docs/assets/console-returns.png" alt="EDGAR 접수 시각에 따른 SEC 재무제표와 DuckDB SQL 조회 화면">
      </a>
      <br>
      <b>과거 시점의 SEC 공시와 DuckDB SQL</b><br>
      <sub><code>as_of</code> 시각까지 접수된 10-K와 10-Q 보고서를 조회합니다. 격리된 환경에서 Parquet 파일에 직접 <code>SELECT</code> 쿼리를 실행할 수 있습니다.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png">
        <img src="docs/assets/console-overview.png" alt="데이터셋 33개, 4억 4,200만 행의 월별 데이터 분포를 보여 주는 히트맵">
      </a>
      <br>
      <b>10년간의 월별 데이터 분포</b><br>
      <sub>데이터셋별 행 수, 누락된 거래일, 공급자가 제공하지 못한 데이터와 DuckLake 스냅샷 버전을 확인합니다.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>일일 운영 및 데이터 품질 검사 화면 보기</b> (<code>/ops</code>)</summary>
<br>
<p align="center">
  <img src="docs/assets/console-ops.png" width="900" alt="데이터 준비 상태, 일일 동기화 일정, 종가 검증 근거와 품질 검사 결과를 보여 주는 운영 화면">
</p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| 기능 | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| 생존 편향을 제거한 과거 종목군 (`listed_common`, `liquid_common`, `market_cap`) | ✅ | ❌ | ✅ |
| CRSP 방식의 상장폐지 수익률 (`delisting_return`, `otc_settlements`) | ✅ | ❌ | ✅ |
| `security_id`를 통한 티커 변경 추적 및 재사용 구분 (`FB` → `META`) | ✅ | ❌ | ✅ |
| EDGAR 접수 시각 `accepted_at`을 기준으로 특정 시점의 SEC 재무제표 조회 (`as_of`) | ✅ | ❌ | ✅ |
| 로컬 DuckDB SQL, Polars 및 대화형 웹 연구 도구 | ✅ | ❌ | ❌ *(원격만 지원)* |
| 조회 제한 기능이 있는 읽기 전용 MCP 서버 | ✅ | ❌ | ❌ |
| 연구 재현을 위한 스냅샷과 조회 기록 (`useq snapshot`) | ✅ | ❌ | ❌ |
| 일별 시세 시작 연도 | **2016년** (미국 시장 전체) | 종목마다 다름 (현재 상장 종목만) | 1925년 (CRSP) |
| 비용 | **무료 · Apache 2.0** | 무료 (비공식) | 기업용 라이선스 |

### 백테스트에서 편향을 줄이는 방법

- **과거 종목군** — `universe="listed_common"` 또는 `universe="liquid_common"`으로 거래일마다 당시 조건에 맞았던 종목을 선택합니다. 이후 상장폐지된 종목도 포함합니다.
- **티커 변경** — 2022년 6월의 `META`를 조회하면 [FB와 META](docs/assets/ticker-history.svg)의 주가가 이어집니다. 같은 티커를 썼던 ETF는 제외됩니다.
- **미래 정보 차단** — `fundamentals`를 조회할 때 UTC 오프셋을 포함한 장 마감 시각을 `as_of`로 지정하면 이후에 접수된 보고서와 정정 공시를 제외합니다.
- **장 마감 후 실적 발표** — `earnings_announcements`는 장 마감 후에 발표된 실적(예를 들어 미국 동부 시간 [16시 5분](docs/assets/earnings-timing.svg))의 `reaction_date`를 다음 거래일로 지정합니다.

---

## 60초 만에 시작하기

### 1. API 키 없이 데모 실행하기

```sh
uvx --from usequity useq demo --open
```

이 명령은 예제 데이터가 담긴 `sample-lake/`를 만들고 로컬 Research Studio를 엽니다. 2024년 1월 동일가중 포트폴리오에서 마지막 종가로 계산한 수익률(**+11.59%**)과 상장폐지 대금을 반영한 수익률(**−2.41%**)의 차이는 **14.00%p**입니다.

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="터미널에서 uvx --from usequity useq demo --open을 실행하고 DuckDB SQL로 상장폐지 수익률을 조회하는 예제">
</p>

<details>
<summary>pip 설치 방법, Google Colab 실행 및 예제 포트폴리오 차트 보기</summary>

```sh
pip install usequity
useq demo --open
```

[Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)에서 실행하거나 로컬에서 [`examples/quickstart.ipynb`](examples/quickstart.ipynb) 및 [모멘텀과 실적 발표 후 주가 표류 예제](examples/README.md)를 열어 보세요.

<p align="center">
  <img src="docs/assets/delisting-returns.svg#ko" width="860" alt="10,000달러를 투자한 예제에서 마지막 종가 기준 평가액은 11,159달러, 현금 인수 대금 반영 후 평가액은 9,759달러입니다.">
</p>

</details>

### 2. Python(Polars) 또는 DuckDB SQL로 조회하기

```python
from usequity import open_lake

lake = open_lake("sample-lake")

# 일반 수익률과 상장폐지 수익률 및 산정 근거를 함께 조회합니다.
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

> **데이터 레이크 없이 주식 분할을 반영한 시세가 필요하신가요?** `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)`를 호출하세요. Yahoo 비공식 API를 사용하며 현재 거래 중인 티커만 지원합니다. 데이터 레이크에서는 `adjust`에 `"split"`(`"qfq"`), `"backward"`(`"hfq"`), `"split_only"` 또는 `"total_return"`을 지정할 수 있습니다.

---

## AI 에이전트와 MCP

`useq mcp`는 읽기 전용 **Model Context Protocol(MCP)** 서버를 시작합니다. 서버는 가격 조정 방식을 명시하고 재무제표 조회 시 기준 시각을 요구합니다. 전체 결과 수와 결과 생략 여부를 알려 주며, 격리된 환경에서 `SELECT` 쿼리만 허용합니다.

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="USEquity MCP 서버의 가격 조정 규칙, as_of 기준 시각, 페이지별 조회 정보와 읽기 전용 SQL">
</p>

다음 설정을 **Claude Desktop**, **Cursor**, **Claude Code** 또는 다른 MCP 클라이언트에 추가하세요.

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

<sub><code>~/usequity</code>에 데이터 레이크를 초기화한 후에는 <code>"--root", "sample-lake"</code>를 삭제하세요. 자세한 내용은 <a href="docs/en/query/integrations.md">MCP 및 실시간 시세 연동 가이드</a>를 참고하세요.</sub>

---

## 데이터셋 33개 한눈에 보기

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="여러 공급자의 데이터를 로컬 DuckLake가 관리하는 Parquet에 저장하고 Python, DuckDB SQL, Research Studio 및 MCP로 조회하는 구조">
</p>

| 분류 | 데이터셋 | 주요 내용 |
| --- | --- | --- |
| **시세와 수익률** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | 공식 종가, 주식 분할, 배당, 인적 분할, CRSP 방식의 총수익률과 상장폐지 수익률, 52주 시장 폭 및 과거 실적 기반 가치평가 지표 |
| **SEC 공시와 재무제표** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | EDGAR의 `accepted_at` 기준 미국 GAAP 및 IFRS 재무제표, 장 마감 후 실적 발표에 대한 `reaction_date` |
| **내부자와 기관** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Form 4 내부자 매매 및 주석, Form 13F 기관별 분기 보유 내역 |
| **공매도와 시장 미시구조** | `short_volume`, `short_interest`, `fails_to_deliver` | FINRA의 일별 장외 공매도 거래량과 월 2회 공매도 잔고, SEC의 CNS 결제 불이행 자료 |
| **증권 정보와 거래일** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | 티커별 사용 기간, 거래소와 증권 유형 변경 내역, 신규 상장, 명칭 변경 및 상장폐지 |
| **거시경제와 금리** | `treasury_rates`, `macro_indicators` | 미국 국채 수익률 곡선, VIX, 하이일드 채권 옵션조정스프레드, 실효 연방기금금리 |

<sub>필드 정의와 계산 방식은 [`docs/methodology.md`](docs/methodology.md)와 [`contracts/v1.2.0.json`](contracts/v1.2.0.json)을 참고하세요.</sub>

---

## 미국 주식 시장 전체의 데이터 레이크 구축하기

API 키 없이 SEC EDGAR, FINRA, 미국 재무부와 FRED 데이터를 동기화할 수 있습니다. [`usequity-yahoo`](plugins/yahoo/README.md)를 추가하면 관심 종목도 추적할 수 있습니다. 2016년부터 상장폐지 종목을 포함한 미국 시장 전체의 시세를 받으려면 **Alpaca와 Massive의 무료 요금제 API 키**를 설정하세요.

| 출처 | 제공 데이터 | 이용 조건 |
| --- | --- | --- |
| **SEC EDGAR** | 재무제표, Form 4 내부자 거래, 13F 보유 내역, 결제 불이행 | 이름과 이메일(`SEC_USER_AGENT`) · **키 불필요** |
| **FINRA** | 장외 공매도 거래량과 공매도 잔고 | **키 불필요** |
| **미국 재무부와 FRED** | 수익률 곡선, VIX, 하이일드 스프레드, 연방기금금리 | **키 불필요** |
| **Yahoo 플러그인** ([`usequity-yahoo`](plugins/yahoo/README.md)) | 현재 상장된 관심 종목의 일봉, 주식 분할 및 배당 | **키 불필요** (비공식) |
| **Alpaca**와 **Massive**(구 Polygon.io) | 2016년부터 전체 시장의 일봉, 공식 종가, 주식 분할, 배당 및 상장폐지 이력 | **무료 요금제 제공** (API 키 필요) |

```sh
pip install usequity          # 또는 uv tool install usequity
useq init                     # 최초 실행 시 ~/usequity 생성
useq doctor && useq sources   # DuckDB 확장 기능 및 활성화된 데이터 출처 확인
useq sync                     # 변경분 동기화 및 누락 구간 재시도
useq serve --open             # 로컬 Research Studio와 운영 화면 열기
```

- **과거 시세 불러오기** — [Alpaca와 Massive 키를 설정](docs/en/getting-started/configuration.md)한 후 [2016년부터 데이터를 채우세요](docs/en/getting-started/quickstart.md#add-price-history).
- **최초 약 3GB의 SEC 다운로드 생략하기** — 미리 만들어진 사본을 `useq sec verify <path-or-url>`로 검증하고 `useq sec import <path-or-url>`로 가져오세요.

> **Windows 주의 사항** — 데이터 레이크 폴더를 옮기거나 복사하거나 이름을 바꾸면 DuckLake의 파일 참조에 문제가 생길 수 있습니다. 사본을 정리할 때 원본 파일이 삭제될 수 있으므로 원래 위치에 두세요.

---

## 연동 및 커뮤니티

- **OpenBB 플랫폼** — [`openbb-usequity`](plugins/openbb/README.md)로 OpenBB에서 로컬 USEquity 데이터를 조회하세요.
- **장중 실시간 시세** — `useq quote AAPL MSFT`, `useq quote --board nasdaq --top 20` 또는 `usequity.bars("AAPL", adjust="split", include_now=True)`를 사용하세요.
- **중국 A주** — [CNEquity](https://github.com/rootSunc/CNEquity)는 같은 DuckLake 엔진과 MCP 인터페이스를 사용합니다.

[문서](https://rootsunc.github.io/USEquity/) · [일일 운영 안내](docs/en/operations/runbook.md) · [개발 가이드](docs/en/development.md) · [기여 방법](CONTRIBUTING.md) · [변경 이력](CHANGELOG.md) · [보안 정책](SECURITY.md)

<sub>코드에는 <a href="LICENSE">Apache 2.0</a> 라이선스가 적용됩니다. 시장 데이터는 각 공급자의 이용 약관을 따릅니다. 이 프로젝트는 투자 조언을 제공하지 않습니다.</sub>
