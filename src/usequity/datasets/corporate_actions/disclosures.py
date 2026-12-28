"""Closed transactions and listing handovers from issuer reports.

Each accession identifies a filing in EDGAR. The old security and final bar
must both match. Units are per outgoing share and already include any
consolidation at the handover. For an existing class changing its ticker,
the effective date is the first trading day in the new line. A new class
issued in a bankruptcy is never assumed to go to the old shareholders.
"""

from datetime import date
from typing import NamedTuple


class Receipt(NamedTuple):
    security_id: str
    symbol: str
    last_trade: date
    effective: date
    accession: str
    basis: str
    recipient_id: str | None = None
    recipient: str | None = None
    units: float | None = None
    cash: float | None = None
    quote_from: date | None = None
    # A separate distribution to outgoing holders after the last bar.
    distribution: float = 0.0
    # The recipient's ticker as a vendor gives it, where no bars are under that one.
    reported: str | None = None


D = date.fromisoformat

# fmt: off
RECEIPTS = (
    # Old shares cancelled with no recovery.
    Receipt("US41C4A7CDEC", "PVA", D("2016-01-12"), D("2016-09-12"), "0001193125-16-709890", "worthless"),
    Receipt("US6CCBE92A12", "SFXE", D("2016-02-09"), D("2016-12-02"), "0001571049-16-020410", "worthless"),
    Receipt("BBG0038N0YP2", "FWM", D("2016-05-13"), D("2016-07-03"), "0001104659-16-130912", "worthless"),
    Receipt("BBG0035B5G39", "LNCO", D("2016-05-23"), D("2017-02-28"), "0001193125-17-069980", "worthless"),
    Receipt("USA863C8A9C2", "WRES", D("2016-06-07"), D("2016-10-05"), "0001193125-16-736556", "worthless"),
    Receipt("US97D2F6BC71", "VMEM", D("2016-10-27"), D("2017-04-21"), "0001193125-17-132483", "worthless"),
    Receipt("US3B588A46FD", "FES", D("2016-11-18"), D("2017-04-13"), "0001193125-17-127494", "worthless"),
    Receipt("US83165A5597", "BTU", D("2017-04-03"), D("2017-04-03"), "0001064728-17-000036", "worthless"),
    Receipt("BBG001SSG631", "TVIA", D("2017-08-10"), D("2018-01-26"), "0001193125-18-036976", "worthless"),
    Receipt("BBG001SJX286", "REXX", D("2018-04-11"), D("2018-11-14"), "0001193125-18-326289", "worthless"),
    Receipt("BBG001T3DHC4", "CLD", D("2019-03-26"), D("2019-12-17"), "0000950103-19-017538", "worthless"),
    Receipt("USBEFCC08CFD", "FSNN", D("2019-04-24"), D("2020-01-14"), "0001654954-20-000397", "worthless"),
    Receipt("BBG001S70T34", "FRED", D("2019-09-17"), D("2020-06-19"), "0001193125-20-174633", "worthless"),
    Receipt("BBG0025F8230", "MLNT", D("2020-01-10"), D("2020-04-20"), "0001461993-20-000019", "worthless"),
    Receipt("BBG001S5V6Y0", "PIR", D("2020-02-14"), D("2020-10-09"), "0001564590-20-046418", "worthless"),
    Receipt("BBG009R0DZR9", "QHC", D("2020-04-06"), D("2020-07-07"), "0001193125-20-188872", "worthless"),
    Receipt("BBG001S5SG63", "JCP", D("2020-05-18"), D("2021-01-30"), "0001193125-21-023867", "worthless"),
    Receipt("BBG00C0B4TN5", "TLRD", D("2020-07-31"), D("2020-12-01"), "0001104659-20-131532", "worthless"),
    Receipt("BBG001S5QDP1", "ASNA", D("2020-08-03"), D("2021-03-05"), "0001104659-21-032859", "worthless"),
    Receipt("BBG001SGHHZ7", "TEUM", D("2020-11-11"), D("2022-10-21"), "0001193125-22-314752", "worthless"),
    Receipt("BBG001T6WMM4", "FRAN", D("2020-12-14"), D("2021-07-30"), "0001104659-21-098907", "worthless"),
    Receipt("USDCE94404C1", "GPOR", D("2021-05-17"), D("2021-05-17"), "0001213900-21-027082", "worthless"),
    Receipt("BBG009XW3410", "SQBG", D("2021-09-08"), D("2022-03-03"), "0001104659-22-032047", "worthless"),
    Receipt("BBG005WX31M0", "PRTY", D("2023-01-17"), D("2023-10-12"), "0000950142-23-002592", "worthless"),
    Receipt("BBG001S5W3B1", "SIVB", D("2023-03-09"), D("2024-11-07"), "0001193125-24-254186", "worthless"),
    Receipt("BBG00ZMYL456", "VORB", D("2023-04-12"), D("2023-08-02"), "0001628280-23-026782", "worthless"),
    Receipt("BBG001S720V4", "BBBY", D("2023-05-02"), D("2023-09-29"), "0001193125-23-247428", "worthless"),
    Receipt("BBG00XXXPQV9", "SUNL", D("2023-09-26"), D("2023-12-06"), "0001104659-23-124299", "worthless"),
    Receipt("BBG005DJFD52", "NVTA", D("2024-02-07"), D("2024-08-07"), "0001193125-24-196195", "worthless"),
    Receipt("BBG00L2X8YN0", "CMLS", D("2025-05-02"), D("2026-10-16"), "0001104659-26-116470", "worthless"),
    Receipt("BBG001SR0LS0", "QVCGB", D("2025-05-28"), D("2026-08-06"), "0001104659-26-092423", "worthless"),
    Receipt("US96DE2D51F3", "OPI", D("2026-06-17"), D("2026-06-17"), "0001104659-26-076652", "worthless"),
    # A merger that gave the ticker to another company the next session.
    # Pinnacle's holders also got 0.85 share of GLPI, at its close of $32.79 that day.
    Receipt("USACFE48494E", "PNK", D("2016-04-28"), D("2016-04-29"), "0001193125-16-564256", "stock_merger", "BBG007HJ3457", "PNK", 1.0, distribution=27.8715),
    Receipt("US1BCEB6A060", "ETP", D("2017-04-28"), D("2017-05-01"), "0001193125-17-148980", "stock_merger", "USDCA0AB4BFD", "ETP", 1.5),
    Receipt("USEA204539A5", "GOLD", D("2018-12-31"), D("2019-01-02"), "0001193125-18-294727", "stock_merger", "US95E5BE1CD7", "GOLD", 6.128, distribution=2.69),
    Receipt("US1BC5474A77", "WES", D("2019-02-27"), D("2019-02-28"), "0001193125-19-058073", "stock_merger", "BBG003M3V2V9", "WES", 1.525),
    Receipt("US1062E05D51", "AM", D("2019-03-12"), D("2019-03-13"), "0001104659-19-014276", "stock_merger", "BBG00GBNZ4N9", "AM", 1.635, cash=3.415),
    Receipt("US78D20DE420", "GRUB", D("2021-06-14"), D("2021-06-15"), "0001140361-21-016935", "stock_merger", "BBG010R8CF04", "GRUB", 3.355, reported="JETKD"),
    Receipt("US2B74FDDF3B", "SAFE", D("2023-03-30"), D("2023-03-31"), "0001104659-23-041210", "stock_merger", "BBG001SDG572", "SAFE", 1.0),
    # Cash per ordinary share in USD.
    Receipt("US590AA17545", "TFCF", D("2019-03-19"), D("2019-03-20"), "0000950157-19-000308", "cash_merger", cash=51.572626),
    Receipt("US3E460F390E", "TFCFA", D("2019-03-19"), D("2019-03-20"), "0000950157-19-000308", "cash_merger", cash=51.572626),
    Receipt("USFD0C17920B", "PRE", D("2016-03-17"), D("2016-03-18"), "0000911421-16-000117", "cash_merger", cash=140.5),
    Receipt("BBG001T3LHR9", "HTWR", D("2016-08-22"), D("2016-08-23"), "0001193125-16-688166", "cash_merger", cash=58.0),
    Receipt("USCB55179003", "AXLL", D("2016-08-30"), D("2016-08-31"), "0001193125-16-697967", "cash_merger", cash=33.0),
    Receipt("BBG001S6P3R0", "PLCM", D("2016-09-26"), D("2016-09-27"), "0001193125-16-721547", "cash_merger", cash=12.5),
    Receipt("USFA2F1DC4B1", "WCIC", D("2017-02-10"), D("2017-02-10"), "0001193125-17-038403", "cash_merger", cash=23.5),
    Receipt("BBG001T37G60", "CCN", D("2017-07-05"), D("2017-07-06"), "0001193125-17-223123", "cash_merger", cash=15.0),
    Receipt("BBG0080TJWV3", "DMTX", D("2017-11-06"), D("2017-11-07"), "0001193125-17-335270", "cash_merger", cash=6.0),
    Receipt("BBG00CMSFZY6", "COTV", D("2018-08-24"), D("2018-08-27"), "0001558370-18-007234", "cash_merger", cash=44.75),
    Receipt("BBG001S5WH39", "SVU", D("2018-10-19"), D("2018-10-22"), "0001104659-18-063194", "cash_merger", cash=32.5),
    Receipt("BBG001S5X4R1", "ESND", D("2019-01-30"), D("2019-01-31"), "0001193125-19-024044", "cash_merger", cash=12.8),
    Receipt("BBG00BBHBMG7", "VSM", D("2019-10-04"), D("2019-10-07"), "0001193125-19-263471", "cash_merger", cash=53.0),
    Receipt("BBG001V1SM10", "ENFC", D("2019-12-31"), D("2019-12-31"), "0001552781-20-000005", "cash_merger", cash=30.18),
    # Stock exchanges, including a fixed cash component where applicable.
    Receipt("US7604E46102", "PMCS", D("2016-01-14"), D("2016-01-15"), "0001571049-16-010967", "stock_merger", "BBG001S5TCW2", "MSCC", 0.0771, cash=9.22),
    Receipt("BBG001T27RH6", "TRIV", D("2016-02-03"), D("2016-02-03"), "0001193125-16-449440", "stock_merger", "BBG001SD3362", "ELGX", 0.631, cash=0.34),
    Receipt("BBG001SF8246", "POZN", D("2016-02-05"), D("2016-02-05"), "0001104659-16-094245", "stock_merger", "US2B6A3D826E", "ARLZ", 1.0),
    Receipt("BBG001S88BD2", "METR", D("2016-02-12"), D("2016-02-12"), "0001193125-16-470037", "stock_merger", "BBG001S5R1Q5", "FNB", 2.373),
    Receipt("BBG001SFSBG1", "NGLS", D("2016-02-16"), D("2016-02-17"), "0001193125-16-469012", "stock_merger", "BBG001TC94B9", "TRGP", 0.62),
    Receipt("BBG001SFV2R5", "DMND", D("2016-02-26"), D("2016-02-29"), "0000930413-16-005791", "stock_merger", "BBG001S5STW6", "LNCE", 0.775, cash=12.5),
    Receipt("BBG001S9ZK86", "SIRO", D("2016-02-26"), D("2016-02-29"), "0001571049-16-012273", "stock_merger", "BBG001S5XLV8", "XRAY", 1.8142),
    Receipt("USA04C53BEC0", "ARPI", D("2016-02-29"), D("2016-02-29"), "0001104659-16-102553", "stock_merger", "BBG003NXJNJ4", "AMH", 1.135),
    Receipt("BBG001S81711", "FRM", D("2016-02-29"), D("2016-03-01"), "0000054441-16-000156", "stock_merger", "BBG001S5WRW5", "TISI", 0.215),
    Receipt("BBG001S9DCV2", "RIVR", D("2016-02-29"), D("2016-02-29"), "0000908834-16-000531", "stock_merger", "BBG001S7BHR2", "GABC", 0.77, cash=9.9),
    Receipt("BBG001S76R50", "HNT", D("2016-03-23"), D("2016-03-24"), "0001193125-16-516129", "stock_merger", "BBG001S6T7Q8", "CNC", 0.622, cash=28.25),
    Receipt("USB20D25367E", "RNF", D("2016-03-31"), D("2016-04-01"), "0001193125-16-533911", "stock_merger", "BBG001TWQXN9", "UAN", 1.04, cash=2.57),
    Receipt("BBG001S6F4K6", "ATML", D("2016-04-04"), D("2016-04-04"), "0001571049-16-013629", "stock_merger", "BBG001S787B5", "MCHP", 0.0237, cash=7.0),
    Receipt("BBG001SKNQM5", "JAH", D("2016-04-15"), D("2016-04-15"), "0001193125-16-543023", "stock_merger", "BBG001S5TSW7", "NWL", 0.862, cash=21.0),
    Receipt("BBG001SMBLJ9", "HPY", D("2016-04-22"), D("2016-04-22"), "0001144354-16-000150", "stock_merger", "BBG001SGS2Z8", "GPN", 0.6687, cash=53.28),
    Receipt("BBG001SMYXK6", "CBNJ", D("2016-04-29"), D("2016-05-02"), "0001193125-16-572720", "stock_merger", "BBG001S92JX7", "OCFC", 0.6375, cash=2.25),
    Receipt("US5C5CB1A599", "SNDK", D("2016-05-11"), D("2016-05-12"), "0001193125-16-588382", "stock_merger", "BBG001S5XD28", "WDC", 0.2387, cash=67.5),
    Receipt("BBG001SRP8P5", "RKUS", D("2016-05-26"), D("2016-05-27"), "0001193125-16-606399", "stock_merger", "BBG001S987M9", "BRCD", 0.75, cash=6.45),
    Receipt("BBG001S5S727", "FSYS", D("2016-06-01"), D("2016-06-01"), "0001193125-16-611505", "stock_merger", "BBG001S5PTW9", "WPRT", 2.4755),
    Receipt("US26BF988044", "BXLT", D("2016-06-02"), D("2016-06-03"), "0001193125-16-426680", "stock_merger", "BBG001S80G49", "SHPG", 0.1482, cash=18.0),
    Receipt("US882D9FE80C", "CSCD", D("2016-06-24"), D("2016-06-24"), "0001193125-16-634813", "stock_merger", "BBG001SFT2R8", "FORM", 0.6534, cash=16.0),
    Receipt("USE3483C4D2F", "AVNU", D("2016-06-30"), D("2016-07-01"), "0001193125-16-643494", "stock_merger", "BBG01Z7V4M93", "PNFP", 0.36, cash=2.0),
    Receipt("US2237E37D83", "BNK", D("2016-07-21"), D("2016-07-21"), "0000950103-16-014933", "stock_merger", "US31C2182186", "OZRK", 0.6283),
    Receipt("BBG001SD4JS2", "FNFG", D("2016-07-29"), D("2016-08-01"), "0001193125-16-665708", "stock_merger", "BBG001S5SKV6", "KEY", 0.68, cash=2.3),
    Receipt("BBG001S5XJS7", "WIBC", D("2016-07-29"), D("2016-07-29"), "0001104659-16-135783", "stock_merger", "BBG001S8F2H0", "HOPE", 0.7034),
    Receipt("BBG001S704N7", "FMER", D("2016-08-15"), D("2016-08-16"), "0001193125-16-682686", "stock_merger", "BBG001S5RSZ6", "HBAN", 1.72, cash=5.0),
    Receipt("BBG001S7R6N3", "QLGC", D("2016-08-15"), D("2016-08-16"), "0001193125-16-682624", "stock_merger", "BBG001SJ3NN6", "CAVM", 0.098, cash=11.0),
    Receipt("BBG005YVRMD0", "TLMR", D("2016-08-31"), D("2016-08-31"), "0000905729-16-000662", "stock_merger", "BBG001S5PRJ8", "CHFC", 0.4725, cash=1.61),
    Receipt("BBG001S8G5B8", "ROVI", D("2016-09-07"), D("2016-09-07"), "0001193125-16-704222", "stock_merger", "BBG00D1WLVJ7", "TIVO", 1.0, quote_from=D("2016-09-08")),
    Receipt("BBG001S8GSZ2", "YCB", D("2016-09-09"), D("2016-09-09"), "0001104659-16-144029", "stock_merger", "BBG001S5XJR8", "WSBC", 0.964, cash=7.7),
    Receipt("BBG0069FL5M4", "MRD", D("2016-09-15"), D("2016-09-16"), "0001193125-16-711718", "stock_merger", "BBG001SBZNN8", "RRC", 0.375),
    Receipt("BBG001S5RZJ8", "HOT", D("2016-09-22"), D("2016-09-23"), "0001193125-16-718027", "stock_merger", "BBG001S78K44", "MAR", 0.8, cash=21.0),
    Receipt("USE56543757A", "RRMS", D("2016-09-29"), D("2016-09-30"), "0001193125-16-727574", "stock_merger", "BBG001T69WW7", "SEMG", 0.8136),
    Receipt("BBG001SMPM93", "ITC", D("2016-10-13"), D("2016-10-14"), "0001104659-16-150305", "stock_merger", "BBG001S5YVM5", "FTS", 0.752, cash=22.57),
    # Paid to closing holders. Its separate dividend ex-date followed the last bar.
    Receipt("BBG001T8L8R8", "FULL", D("2016-11-03"), D("2016-11-03"), "0001144204-16-131516", "stock_merger", "BBG00D6RSP63", "GECC", 0.2219, distribution=0.24),
    Receipt("USEB77DB29AB", "SCTY", D("2016-11-18"), D("2016-11-21"), "0001193125-16-773728", "stock_merger", "BBG001SQKGD7", "TSLA", 0.11),
    Receipt("BBG001S7DM71", "PPS", D("2016-11-30"), D("2016-12-01"), "0001193125-16-782687", "stock_merger", "BBG001S7HZ69", "MAA", 0.71),
    Receipt("BBG006PWM5W7", "RIGP", D("2016-12-08"), D("2016-12-09"), "0001558370-16-010484", "stock_merger", "BBG001S7B678", "RIG", 1.2),
    Receipt("BBG001S98PB1", "STJ", D("2017-01-04"), D("2017-01-04"), "0001104659-17-000936", "stock_merger", "BBG001S5N9M6", "ABT", 0.8708, cash=46.75),
    Receipt("BBG001S8Z4M8", "AMCC", D("2017-01-26"), D("2017-01-26"), "0001193125-17-019941", "stock_merger", "BBG001T4BB37", "MTSI", 0.1089, cash=3.25),
    Receipt("BBG009HXXX82", "AFCO", D("2017-02-01"), D("2017-02-02"), "0001104659-17-006458", "stock_merger", "BBG005TNS0R6", "FPI", 0.7417),
    Receipt("BBG001S5STJ1", "LLTC", D("2017-03-10"), D("2017-03-10"), "0001193125-16-658273", "stock_merger", "BBG001S5ND38", "ADI", 0.2321, cash=46.0),
    Receipt("BBG001S76MR7", "YDKN", D("2017-03-10"), D("2017-03-10"), "0001193125-17-080461", "stock_merger", "BBG001S5R1Q5", "FNB", 2.16),
    Receipt("US1340ACCF98", "CSC", D("2017-03-31"), D("2017-03-31"), "0001193125-17-113607", "stock_merger", "BBG00FN64XV6", "DXC", 1.0),
    Receipt("BBG001SHPZF8", "MBRG", D("2017-03-31"), D("2017-04-01"), "0001002105-17-000016", "stock_merger", "BBG001SHNWT2", "ANCX", 1.3314),
    Receipt("BBG001S5WFQ8", "SCNB", D("2017-03-31"), D("2017-03-31"), "0001193125-17-107564", "stock_merger", "BBG001S5V144", "PBCT", 2.225),
    Receipt("BBG001S939G7", "CEB", D("2017-04-04"), D("2017-04-05"), "0000930413-17-001492", "stock_merger", "BBG001S5SD60", "IT", 0.2284, cash=54.0),
    Receipt("BBG001S6JVB2", "BEAV", D("2017-04-12"), D("2017-04-13"), "0000947871-17-000307", "stock_merger", "BBG001S95KB5", "COL", 0.3101, cash=34.1),
    Receipt("BBG001S5ND29", "ADGE", D("2017-05-18"), D("2017-05-18"), "0001378706-17-000036", "stock_merger", "BBG002CLQ5R6", "TGEN", 0.092),
    Receipt("BBG001SFHQ16", "JNS", D("2017-05-26"), D("2017-05-30"), "0001104659-17-036203", "stock_merger", "BBG00GSNPMQ9", "JHG", 0.4719),
    Receipt("BBG001S7F2C7", "UTEK", D("2017-05-26"), D("2017-05-26"), "0001104659-17-035498", "stock_merger", "BBG001S5X6T4", "VECO", 0.2675, cash=21.75),
    Receipt("BBG001SBTRV7", "BNCN", D("2017-06-15"), D("2017-06-16"), "0001193125-17-206010", "stock_merger", "BBG01Z7V4M93", "PNFP", 0.5235),
    Receipt("BBG001SCQDH5", "PVTB", D("2017-06-22"), D("2017-06-23"), "0001104659-17-041191", "stock_merger", "BBG001S5YBB1", "CM", 0.4176, cash=27.2),
    Receipt("BBG001SNYP12", "ALJ", D("2017-06-30"), D("2017-07-01"), "0001325955-17-000049", "stock_merger", "BBG00FZYFVD4", "DK", 0.504),
    Receipt("BBG001S7G2D5", "OKS", D("2017-06-30"), D("2017-06-30"), "0001193125-17-220988", "stock_merger", "BBG024TZWVS6", "OKE", 0.985),
    Receipt("BBG001V085Q4", "FRP", D("2017-07-03"), D("2017-07-03"), "0000895813-17-000056", "stock_merger", "BBG001S5PL29", "CNSL", 0.73),
    Receipt("BBG001S5VQ12", "RAI", D("2017-07-24"), D("2017-07-25"), "0001193125-17-010969", "stock_merger", "BBG001S6VV46", "BTI", 0.526, cash=29.44),
    Receipt("BBG004DSLV30", "UCP", D("2017-08-03"), D("2017-08-04"), "0001193125-17-248728", "stock_merger", "BBG006G413H4", "CCS", 0.2309, cash=5.32),
    Receipt("BBG008G5SGM3", "CCP", D("2017-08-16"), D("2017-08-17"), "0001104659-17-052481", "stock_merger", "BBG001SGNMK5", "SBRA", 1.123),
    Receipt("BBG001S5R2N6", "FCH", D("2017-08-31"), D("2017-08-31"), "0001104659-17-055052", "stock_merger", "BBG001V0BJV4", "RLJ", 0.362),
    Receipt("BBG001SVCGW4", "DFT", D("2017-09-13"), D("2017-09-14"), "0001193125-17-285088", "stock_merger", "BBG001SM0K30", "DLR", 0.545),
    Receipt("BBG001S6MJT6", "AF", D("2017-09-29"), D("2017-10-02"), "0001144204-17-050819", "stock_merger", "BBG001SC87X0", "STL", 0.875),
    Receipt("US7F3B081A05", "DGI", D("2017-10-04"), D("2017-10-05"), "0001104659-17-061357", "stock_merger", "BBG00MT6CG16", "MAXR", 0.3132, cash=17.5),
    Receipt("BBG001S5NYS5", "ATW", D("2017-10-05"), D("2017-10-06"), "0001104659-17-061339", "stock_merger", "USEF1CB5CE47", "ESV", 1.6),
    Receipt("BBG001S95W38", "CUNB", D("2017-10-20"), D("2017-10-20"), "0001104659-17-063201", "stock_merger", "BBG001SFDBF8", "PACW", 0.5308, cash=12.0),
    Receipt("BBG004X07X68", "WNRL", D("2017-10-30"), D("2017-10-30"), "0001193125-17-325356", "stock_merger", "BBG001V03WX2", "ANDX", 0.5233),
    Receipt("BBG001SB9JJ1", "PCBK", D("2017-10-31"), D("2017-11-01"), "0001193125-17-329580", "stock_merger", "BBG001S72GJ3", "COLB", 0.643),
    Receipt("BBG001SJLHP7", "CBMX", D("2017-11-14"), D("2017-11-14"), "0001193125-17-343256", "stock_merger", "BBG005DJFD52", "NVTA", 0.8692),
    Receipt("BBG001SK1TG0", "PSTB", D("2017-11-30"), D("2017-11-30"), "0001104659-17-071280", "stock_merger", "BBG001S9J7Z3", "SSB", 0.14),
    Receipt("USBB37F1B1FC", "NMRX", D("2017-12-06"), D("2017-12-07"), "0001193125-17-364672", "stock_merger", "BBG001S824W3", "SWIR", 0.18),
    Receipt("BBG006K934Z4", "SBCP", D("2017-12-29"), D("2018-01-01"), "0000943374-18-000002", "stock_merger", "BBG001S6KGT4", "CSFL", 0.89),
    Receipt("BBG001SBHLF1", "WFBI", D("2017-12-29"), D("2018-01-01"), "0001144204-18-000259", "stock_merger", "BBG001S6Y0J5", "SASR", 0.8713),
    Receipt("BBG001S9NYL4", "XBKS", D("2017-12-29"), D("2018-01-01"), "0001144204-18-000171", "stock_merger", "US5916B8AC9E", "UBSH", 0.9354),
    Receipt("BBG001SBGH61", "BKMU", D("2018-01-31"), D("2018-02-01"), "0001144204-18-005018", "stock_merger", "BBG001S5NVZ3", "ASB", 0.422),
    Receipt("BBG001SG8F09", "DEL", D("2018-02-20"), D("2018-02-20"), "0001193125-18-055951", "stock_merger", "BBG001S5V215", "PCH", 1.8),
    Receipt("BBG004JKTFJ1", "STRP", D("2018-02-27"), D("2018-02-28"), "0001213900-18-002359", "stock_merger", "BBG001S67QY1", "VZ", 3.7969),
    Receipt("BBG001SD4744", "MSFG", D("2018-03-29"), D("2018-04-01"), "0001104659-18-021622", "stock_merger", "BBG001S5R4C4", "FFBC", 1.3875),
    Receipt("BBG001SR8R81", "APLP", D("2018-04-26"), D("2018-04-26"), "0001104659-18-027237", "stock_merger", "BBG001SVDK72", "AROC", 1.4),
    Receipt("BBG001V0D4Q1", "MULE", D("2018-05-01"), D("2018-05-02"), "0001193125-18-147738", "stock_merger", "BBG001SDLP09", "CRM", 0.0711, cash=36.0),
    Receipt("BBG001S5PJH8", "CBI", D("2018-05-10"), D("2018-05-10"), "0001193125-18-159577", "stock_merger", "BBG001S5T2K7", "MDR", 0.82407),
    Receipt("BBG001SB3C66", "ACFC", D("2018-05-25"), D("2018-05-25"), "0001144204-18-031218", "stock_merger", "BBG001S80PX7", "ABCB", 0.17, cash=1.39),
    Receipt("BBG001SH4RT4", "AHGP", D("2018-05-31"), D("2018-05-31"), "0001104659-18-038597", "stock_merger", "BBG001SD52Y1", "ARLP", 1.4782),
    Receipt("BBG0071D60W2", "FMSA", D("2018-05-31"), D("2018-06-01"), "0001193125-18-185726", "stock_merger", "US62A0D96D5C", "CVIA", 0.2),
    Receipt("BBG001SJLQC1", "GXP", D("2018-06-04"), D("2018-06-04"), "0001193125-18-182966", "stock_merger", "BBG00H433CS1", "EVRG", 0.5981),
    Receipt("US83CF115E9F", "GNRT", D("2018-06-11"), D("2018-06-12"), "0001104659-18-039613", "stock_merger", "USECDEA29439", "EURN", 0.7272),
    Receipt("BBG001S71CK1", "LAYN", D("2018-06-14"), D("2018-06-14"), "0001193125-18-193071", "stock_merger", "BBG001S8WD96", "GVA", 0.27),
    Receipt("BBG001SJ3NN6", "CAVM", D("2018-07-05"), D("2018-07-06"), "0001193125-18-213483", "stock_merger", "BBG00ZXBJ162", "MRVL", 2.1757, cash=40.0),
    Receipt("BBG005KSWVX4", "RSPP", D("2018-07-18"), D("2018-07-19"), "0001193125-18-221512", "stock_merger", "BBG001ST88V3", "CXO", 0.32),
    Receipt("USD94EDA0690", "RMP", D("2018-07-20"), D("2018-07-23"), "0001104659-18-046517", "stock_merger", "BBG002N85DS8", "EQM", 0.3319),
    Receipt("BBG001SNHDX3", "CPLA", D("2018-07-31"), D("2018-08-01"), "0001193125-18-233999", "stock_merger", "BBG001S90RW2", "STRA", 0.875),
    Receipt("BBG001ST7YL8", "CYS", D("2018-07-31"), D("2018-07-31"), "0001193125-18-232852", "stock_merger", "BBG001T4RH00", "TWO", 0.468, cash=0.0965),
    Receipt("BBG001S5R4T6", "FFKT", D("2018-08-20"), D("2018-08-20"), "0001193125-18-253050", "stock_merger", "BBG001S5XJR8", "WSBC", 1.053, cash=5.0),
    Receipt("BBG001SHT0L4", "CHFN", D("2018-08-31"), D("2018-09-01"), "0001478726-18-000048", "stock_merger", "BBG001S6KGT4", "CSFL", 0.738, cash=2.3),
    Receipt("BBG001S9BX20", "COBZ", D("2018-09-28"), D("2018-10-01"), "0001028734-18-000117", "stock_merger", "BBG001S6VBZ6", "BOKF", 0.17, cash=5.7),
    Receipt("BBG001S5SWT3", "XCRA", D("2018-09-28"), D("2018-10-01"), "0001193125-18-288716", "stock_merger", "BBG001S87LQ7", "COHU", 0.2109, cash=9.0),
    Receipt("US63EC52223B", "FBNK", D("2018-10-01"), D("2018-10-01"), "0001193125-18-289519", "stock_merger", "BBG001S5V144", "PBCT", 1.725),
    Receipt("BBG001S5QB39", "CVG", D("2018-10-04"), D("2018-10-05"), "0001140361-18-040187", "stock_merger", "BBG001SFQWB2", "SNX", 0.1263, cash=13.25),
    Receipt("BBG007HJ3457", "PNK", D("2018-10-12"), D("2018-10-15"), "0001193125-18-298904", "stock_merger", "BBG001S80PY6", "PENN", 0.42, cash=20.0),
    Receipt("BBG003QPR9Q2", "PF", D("2018-10-25"), D("2018-10-26"), "0001193125-18-308612", "stock_merger", "BBG001S5PGY5", "CAG", 0.6494, cash=43.11),
    Receipt("BBG001S9DDP7", "KMG", D("2018-11-14"), D("2018-11-15"), "0001104659-18-068865", "stock_merger", "BBG001SDS5G9", "CCMP", 0.2, cash=55.65),
    Receipt("BBG001S95KB5", "COL", D("2018-11-26"), D("2018-11-26"), "0001193125-18-334170", "stock_merger", "BBG001S5X5Q9", "UTX", 0.37525, cash=93.33),
    Receipt("BBG001S5QSZ7", "EGN", D("2018-11-29"), D("2018-11-29"), "0001193125-18-339277", "stock_merger", "BBG002PHSZN7", "FANG", 0.6442),
    Receipt("BBG001SKCQ92", "OCLR", D("2018-12-07"), D("2018-12-10"), "0001193125-18-346220", "stock_merger", "BBG0073F9RS8", "LITE", 0.0636, cash=5.6),
    Receipt("BBG001SFBJ18", "KERX", D("2018-12-12"), D("2018-12-12"), "0001193125-18-348249", "stock_merger", "BBG001T922S9", "AKBA", 0.37433),
    Receipt("BBG001ST1K07", "SEP", D("2018-12-14"), D("2018-12-17"), "0001193125-18-351138", "stock_merger", "BBG001S6Q6D7", "ENB", 1.111),
    Receipt("BBG001SKM7K0", "EEQ", D("2018-12-19"), D("2018-12-20"), "0001193125-18-354618", "stock_merger", "BBG001S6Q6D7", "ENB", 0.335),
    Receipt("US8ED407FA61", "ESRX", D("2018-12-20"), D("2018-12-20"), "0001047469-19-000792", "stock_merger", "BBG00KXRCDQ9", "CI", 0.2434, cash=48.75),
    Receipt("BBG001T6NJY8", "FCB", D("2018-12-31"), D("2018-12-31"), "0001140361-19-000011", "stock_merger", "BBG001S5S3G1", "SNV", 1.055),
    Receipt("BBG001S6T010", "GBNK", D("2018-12-31"), D("2019-01-02"), "0001324410-19-000002", "stock_merger", "BBG003981NT3", "IBTX", 0.45),
    Receipt("BBG001S5VX99", "SCG", D("2018-12-31"), D("2019-01-01"), "0001193125-19-000643", "stock_merger", "BBG001S5QCP3", "D", 0.669),
    Receipt("BBG001V8K4K2", "HDP", D("2019-01-02"), D("2019-01-03"), "0001628280-19-000078", "stock_merger", "BBG001T1XG38", "CLDR", 1.305),
    Receipt("BBG001TRHQK8", "EGL", D("2019-01-11"), D("2019-01-14"), "0001140361-19-000990", "stock_merger", "BBG003BW05L5", "SAIC", 0.45),
    Receipt("BBG001SJBW39", "ENLK", D("2019-01-25"), D("2019-01-25"), "0001104659-19-003829", "stock_merger", "BBG001SGNNQ7", "ENLC", 1.15),
    Receipt("BBG001SHNWT2", "ANCX", D("2019-01-31"), D("2019-02-01"), "0001144204-19-004222", "stock_merger", "US5916B8AC9E", "UBSH", 0.75),
    Receipt("BBG001T8K1K1", "SEND", D("2019-01-31"), D("2019-02-01"), "0001104659-19-005112", "stock_merger", "BBG0029ZX859", "TWLO", 0.485),
    Receipt("BBG001S8QJ18", "IPAS", D("2019-02-12"), D("2019-02-12"), "0001144204-19-008915", "stock_merger", "BBG001SGHHZ7", "TEUM", 1.17),
    Receipt("BBG001SGMJF9", "BNCL", D("2019-02-28"), D("2019-03-01"), "0001104659-19-011959", "stock_merger", "BBG001S5XJX1", "WSFS", 0.3013, cash=2.93),
    Receipt("BBG006XPLTN2", "NXEO", D("2019-02-28"), D("2019-03-01"), "0001193125-19-059190", "stock_merger", "BBG001T99J05", "UNVR", 0.305, cash=3.02),
    Receipt("BBG006TB4M98", "AST", D("2019-03-07"), D("2019-03-08"), "0001493152-19-003027", "stock_merger", "BBG001SCW8V3", "BTX", 0.71),
    Receipt("BBG001SFGVN2", "NTRI", D("2019-03-07"), D("2019-03-08"), "0001193125-19-069309", "stock_merger", "BBG001S68TW6", "TVTY", 0.2141, cash=38.75),
    Receipt("BBG001SCJCY6", "MBFI", D("2019-03-21"), D("2019-03-22"), "0001193125-19-082653", "stock_merger", "BBG001S5R6S2", "FITB", 1.45, cash=5.54),
    Receipt("BBG004S68F05", "ORM", D("2019-03-28"), D("2019-03-29"), "0001556364-19-000026", "stock_merger", "BBG003TCRSD0", "RC", 1.441),
    Receipt("BBG001V1QT26", "BLMT", D("2019-03-29"), D("2019-04-01"), "0001193125-19-093760", "stock_merger", "BBG001S5V144", "PBCT", 2.0),
    Receipt("BBG001SQNYH1", "HMTA", D("2019-03-29"), D("2019-04-01"), "0001193125-19-097896", "stock_merger", "BBG001S7NGV6", "AMNB", 0.415),
    Receipt("BBG007V9F4D1", "NCOM", D("2019-03-29"), D("2019-04-01"), "0001437749-19-006083", "stock_merger", "BBG001S6KGT4", "CSFL", 1.65),
    Receipt("BBG001T4SF49", "PGLC", D("2019-04-03"), D("2019-04-03"), "0001144204-19-018903", "stock_merger", "BBG001SCXBR0", "USAS", 0.715),
    Receipt("BBG001S5TH33", "MXWL", D("2019-05-15"), D("2019-05-16"), "0000319815-19-000056", "stock_merger", "BBG001SQKGD7", "TSLA", 0.0193),
    Receipt("BBG0038W56S5", "SXCP", D("2019-06-27"), D("2019-06-28"), "0001193125-19-185419", "stock_merger", "BBG001T90D25", "SXC", 1.4),
    Receipt("BBG009NMJJK2", "FDC", D("2019-07-26"), D("2019-07-29"), "0000798354-20-000024", "stock_merger", "BBG001S5R6Q4", "FISV", 0.303),
    Receipt("BBG0029BK2H6", "DATA", D("2019-07-31"), D("2019-08-01"), "0001193125-19-209946", "stock_merger", "BBG001SDLP09", "CRM", 1.103),
    Receipt("BBG001SBMH82", "MBTF", D("2019-08-30"), D("2019-09-01"), "0001437749-19-017748", "stock_merger", "BBG001S5NNS9", "FRME", 0.275),
    Receipt("BBG001T5PB02", "CHSP", D("2019-09-17"), D("2019-09-18"), "0001193125-19-248357", "stock_merger", "BBG00FGXCKN3", "PK", 0.628, cash=11.0),
    Receipt("BBG001S67P00", "TSS", D("2019-09-17"), D("2019-09-17"), "0001193125-19-250774", "stock_merger", "BBG001SGS2Z8", "GPN", 0.8101),
    Receipt("BBG001S5TD69", "MSL", D("2019-09-20"), D("2019-09-21"), "0001193125-19-251349", "stock_merger", "BBG001S6S985", "HWC", 0.2952),
    Receipt("BBG001SD2LL6", "RTEC", D("2019-10-25"), D("2019-10-25"), "0001193125-19-275424", "stock_merger", "BBG001S5THX0", "ONTO", 0.8042),
    Receipt("BBG001SQW4T4", "LTXB", D("2019-10-31"), D("2019-11-01"), "0001193125-19-282225", "stock_merger", "BBG001S7SL77", "PB", 0.528, cash=6.28),
    Receipt("BBG00GTXWNB2", "NRCG", D("2019-10-31"), D("2019-11-01"), "0001213900-19-021711", "stock_merger", "BBG00PKQGVN3", "ECOL", 0.196),
    Receipt("BBG001SLFXR2", "UBNK", D("2019-10-31"), D("2019-11-01"), "0001193125-19-281296", "stock_merger", "BBG001S5V144", "PBCT", 0.875),
    Receipt("BBG001SDKK47", "GHDX", D("2019-11-07"), D("2019-11-08"), "0001104659-19-061746", "stock_merger", "BBG001SGCLB9", "EXAS", 0.45043, cash=27.5),
    Receipt("BBG008G54RM5", "MCRN", D("2019-11-20"), D("2019-11-21"), "0001193125-19-297624", "stock_merger", "BBG001STH2P3", "HI", 0.1612, cash=11.8),
    Receipt("BBG001S7XPV5", "DNBF", D("2019-11-29"), D("2019-11-30"), "0001140361-19-021760", "stock_merger", "BBG001S68QG0", "STBA", 1.22),
    Receipt("BBG001SMLHV3", "VIAB", D("2019-12-04"), D("2019-12-04"), "0001193125-19-306335", "stock_merger", "USC504E0B5E0", "VIAC", 0.59625, quote_from=D("2019-12-05")),
    Receipt("BBG001SB4HT9", "CRZO", D("2019-12-20"), D("2019-12-20"), "0001193125-19-321118", "stock_merger", "BBG001SB5DH0", "CPE", 1.75),
    Receipt("BBG00FLZ1D41", "JAG", D("2020-01-09"), D("2020-01-10"), "0001193125-20-005402", "stock_merger", "BBG006BFYZQ7", "PE", 0.447),
    Receipt("BBG001SF76D8", "WCG", D("2020-01-23"), D("2020-01-23"), "0001140361-20-001340", "stock_merger", "BBG001S6T7Q8", "CNC", 3.38, cash=120.0),
    Receipt("BBG001S99QJ0", "UCFC", D("2020-01-31"), D("2020-01-31"), "0001193125-20-022208", "stock_merger", "BBG001S7DV08", "FDEF", 0.3715),
    Receipt("BBG003QD78P4", "WLH", D("2020-02-05"), D("2020-02-06"), "0001193125-20-026783", "stock_merger", "BBG003PGJJF2", "TMHC", 0.8, cash=2.5),
    Receipt("BBG0022FSWQ0", "TLRA", D("2020-03-31"), D("2020-04-01"), "0001104659-20-041467", "stock_merger", "BBG001T5LB97", "RUBI", 1.082),
    Receipt("BBG001SKNV80", "KNL", D("2021-07-19"), D("2021-07-19"), "0001104659-21-094029", "stock_merger", "BBG001S5T771", "MLHR", 0.32, cash=11.0),
    Receipt("BBG00XKM18K5", "MAAC", D("2021-09-30"), D("2021-09-30"), "0001104659-21-121429", "stock_merger", "BBG007STW2C7", "ROIV", 1, quote_from=D("2021-10-01")),
    Receipt("BBG001S6C0L6", "CMO", D("2021-10-18"), D("2021-10-19"), "0001193125-21-301992", "stock_merger", "BBG013173BC4", "FBRT", 0.3288, cash=0.94),
    Receipt("BBG00YR19VZ7", "KURI", D("2021-10-21"), D("2021-10-21"), "0001104659-21-128086", "stock_merger", "US27D31CD306", "BBLN", 1, quote_from=D("2021-10-22")),
    Receipt("BBG00PC99X36", "GNOG", D("2022-05-04"), D("2022-05-05"), "0001104659-22-056127", "stock_merger", "BBG0134WCMB3", "DKNG", 0.365),
    Receipt("BBG001T24RN2", "ZNGA", D("2022-05-20"), D("2022-05-23"), "0001193125-22-156900", "stock_merger", "BBG001S9TN41", "TTWO", 0.0406, cash=3.5),
    Receipt("BBG00YRKDC91", "OCDX", D("2022-05-26"), D("2022-05-27"), "0001193125-22-161807", "stock_merger", "BBG017TGV7N1", "QDEL", 0.1055, cash=7.14),
    Receipt("BBG005CHGKN0", "CTT", D("2022-09-14"), D("2022-09-14"), "0001193125-22-244897", "stock_merger", "BBG001S5V215", "PCH", 0.23),
    # TYME received post-consolidation SYRS shares after the Friday close.
    Receipt("BBG002H2VCQ3", "TYME", D("2022-09-16"), D("2022-09-16"), "0001193125-22-246379", "stock_merger", "BBG004FFTL85", "SYRS", 0.04382, quote_from=D("2022-09-19")),
    Receipt("BBG001SQHRC8", "ABTX", D("2022-09-30"), D("2022-10-01"), "0001642081-22-000068", "stock_merger", "BBG00HZ69LD0", "STEL", 1.4184, quote_from=D("2022-10-03")),
    Receipt("BBG00NQ6RP57", "RMO", D("2022-10-14"), D("2022-10-14"), "0001193125-22-263661", "stock_merger", "BBG00L4CWQW4", "NKLA", 0.1186),
    Receipt("BBG00Z3VW9Z7", "FLAC", D("2022-11-22"), D("2022-11-22"), "0001193125-22-292061", "stock_merger", "BBG01BNNTQP2", "NAMS", 1, quote_from=D("2022-11-23")),
    Receipt("BBG00N36CWF2", "LOTZ", D("2022-12-08"), D("2022-12-09"), "0001213900-22-078786", "stock_merger", "BBG00NHVHB45", "SFT", 0.705241),
    Receipt("BBG00NNGLWS4", "MNRL", D("2022-12-28"), D("2022-12-29"), "0001193125-22-314817", "stock_merger", "BBG01C36Y873", "STR", 1.133),
    Receipt("BBG00ZWX88Q0", "DCRD", D("2023-02-24"), D("2023-02-23"), "0001193125-23-049537", "stock_merger", "BBG01FN269F3", "HHRS", 1, quote_from=D("2023-02-27")),
    Receipt("BBG001S7F2Q2", "UBA", D("2023-08-17"), D("2023-08-18"), "0001193125-23-217007", "stock_merger", "BBG001S7H752", "REG", 0.347),
    Receipt("BBG006Q52QW1", "CYBR", D("2026-02-10"), D("2026-02-11"), "0001104659-26-013062", "stock_merger", "BBG001T9NWN5", "PANW", 2.2005, cash=45.0),
    Receipt("BBG001SG8WT1", "CUK", D("2026-05-06"), D("2026-05-07"), "0001104659-26-057200", "stock_merger", "BBG001S5PL01", "CCL", 1.0),
    # Existing owners continued in a new trading line.
    Receipt("USE3344983D0", "MELA", D("2016-01-04"), D("2016-01-05"), "0001051514-16-000026", "continuation", "BBG001SHBV08", "SSKN", 1.0),
    Receipt("US3D3D8439B9", "WSH", D("2016-01-04"), D("2016-01-05"), "0001193125-16-420642", "continuation", "BBG001SHY2Q9", "WLTW", 1 / 2.649),
    Receipt("US7718754788", "VGGL", D("2016-01-27"), D("2016-01-28"), "0001354488-16-006013", "continuation", "US9087BA2778", "DDAY", 1.0),
    Receipt("USFA3E3F696A", "JOEZ", D("2016-01-28"), D("2016-01-29"), "0001104659-16-092330", "continuation", "USE53BB4AF94", "DFBG", 1 / 30),
    Receipt("US56D4AA5B3F", "MIL", D("2016-02-12"), D("2016-02-16"), "0001567619-16-001757", "continuation", "USC09D90526A", "MFCB", 1.0),
    Receipt("USCBBA05C1BF", "SLTD", D("2016-02-29"), D("2016-03-01"), "0001185185-16-003802", "continuation", "BBG001SQBJT4", "SUNW", 1.0),
    Receipt("US0C3AC5D8D5", "CLDN", D("2016-03-22"), D("2016-03-23"), "0001193125-16-514051", "continuation", "BBG0026ZCTH6", "EIGR", 1 / 15),
    Receipt("US47A34AC80A", "VRNG", D("2016-05-06"), D("2016-05-09"), "0001144204-16-099228", "continuation", "US2BC573E096", "FH", 1.0),
    Receipt("US3FDDD1F763", "AAVL", D("2016-05-11"), D("2016-05-12"), "0001193125-16-588027", "continuation", "BBG006D9MR26", "ADVM", 1.0),
    Receipt("US0055C1C67F", "ONTY", D("2016-06-08"), D("2016-06-09"), "0001193125-16-617398", "continuation", "BBG001S77SK0", "CASC", 1.0),
    Receipt("USB83134729C", "WLRH", D("2016-06-09"), D("2016-06-10"), "0001104659-16-127383", "continuation", "BBG006XPLTN2", "NXEO", 1.0),
    Receipt("US9087BA2778", "DDAY", D("2016-06-10"), D("2016-06-13"), "0000725876-16-000097", "continuation", "BBG001S5RR51", "FNCX", 1.0),
    Receipt("US6FD51BB88E", "TPUB", D("2016-06-17"), D("2016-06-20"), "0001104659-16-128331", "continuation", "US9659BED6E3", "TRNC", 1.0),
    Receipt("US6174D34547", "OXGN", D("2016-06-17"), D("2016-06-20"), "0001193125-16-624954", "continuation", "BBG001S7F0V0", "MATN", 1.0),
    Receipt("USCE3B8714BE", "CRDC", D("2016-06-21"), D("2016-06-22"), "0001437749-16-034180", "continuation", "BBG001SP1KF9", "DXTR", 1.0),
    Receipt("US8CFED2D939", "SNTA", D("2016-07-22"), D("2016-07-25"), "0001104659-16-133914", "continuation", "BBG001SNKQ42", "MDGL", 1 / 35),
    Receipt("US5B8EA8B323", "NCQ", D("2016-09-07"), D("2016-09-08"), "0001279569-16-004324", "continuation", "BBG0028693Q9", "TMQ", 1.0),
    Receipt("US2C04C52DBA", "ZHNE", D("2016-09-09"), D("2016-09-12"), "0001101680-16-000105", "continuation", "BBG001S80PR4", "DZSI", 1.0),
    Receipt("US8E858E93BC", "SRAQ", D("2016-10-11"), D("2016-10-12"), "0001104659-16-149621", "continuation", "BBG00D61Y2G3", "CDEV", 1.0),
    Receipt("US12EDD4457C", "ETAK", D("2016-11-02"), D("2016-11-03"), "0001144204-16-131435", "continuation", "BBG001SGHHZ7", "TEUM", 1.0),
    Receipt("US0B8F957D64", "BIOD", D("2016-11-03"), D("2016-11-04"), "0001193125-16-760300", "continuation", "BBG001SS3WV7", "ALBO", 1 / 30),
    Receipt("US97E66A6514", "DMD", D("2016-11-08"), D("2016-11-09"), "0001104659-16-156906", "continuation", "BBG001SR08M5", "LFGR", 1.0),
    Receipt("BBG001S6T591", "MIFI", D("2016-11-08"), D("2016-11-09"), "0001022652-16-000117", "continuation", "BBG00DWX7QM4", "INSG", 1),
    Receipt("USB63E4E08C0", "DHRM", D("2016-11-18"), D("2016-11-21"), "0001144204-16-135287", "continuation", "BBG001T615Y2", "LLIT", 1.0),
    Receipt("USE51D61D058", "APPY", D("2016-12-09"), D("2016-12-12"), "0001079973-16-001341", "continuation", "US1A53A854D7", "BIOP", 1.0),
    Receipt("US19338834D2", "LPTN", D("2016-12-29"), D("2016-12-30"), "0001104659-16-164641", "continuation", "BBG001SJHD44", "APEN", 1 / 5.5),
    Receipt("USCD89FE487B", "DW", D("2016-12-30"), D("2017-01-03"), "0000763744-16-000658", "continuation", "BBG001S8G4D9", "LCII", 1.0),
    Receipt("US6FEE017772", "LEI", D("2017-01-04"), D("2017-01-05"), "0001144204-17-000901", "continuation", "BBG001SMB2L8", "CEI", 1),
    Receipt("US52A7BDD4B0", "MBLX", D("2017-01-06"), D("2017-01-09"), "0001121702-17-000006", "continuation", "BBG001SHY788", "YTEN", 1.0),
    Receipt("USDFAF974892", "DNAI", D("2017-01-09"), D("2017-01-10"), "0001193125-17-007472", "continuation", "BBG0026ZD5Z7", "SRRA", 1.0),
    Receipt("BBG00BFHDCT9", "LMCA", D("2017-01-24"), D("2017-01-25"), "0001560385-17-000008", "continuation", "BBG01HLMB8V5", "FWONA", 1),
    Receipt("USB61713919B", "MPET", D("2017-02-09"), D("2017-02-10"), "0001193125-17-037094", "continuation", "BBG001S5TB09", "TELL", 1.0),
    Receipt("USE941B2B1A3", "SGNL", D("2017-02-13"), D("2017-02-14"), "0001193125-17-040701", "continuation", "BBG002H24301", "MGEN", 1.0),
    Receipt("US914E38CF75", "IMN", D("2017-02-21"), D("2017-02-22"), "0001144204-17-010193", "continuation", "USEE2819202F", "GLA", 1 / 10),
    Receipt("US82A4C14FF2", "SYRX", D("2017-02-28"), D("2017-03-01"), "0001213900-17-001883", "continuation", "BBG001S7VTW8", "INPX", 1 / 15),
    Receipt("US3BEAED0339", "MFS", D("2017-03-03"), D("2017-03-06"), "0001193125-17-076834", "continuation", "BBG0081JXTS9", "WBT", 1.0),
    Receipt("US622D45F546", "SYRG", D("2017-03-03"), D("2017-03-06"), "0001413507-17-000031", "continuation", "BBG001S6PDW2", "SRCI", 1),
    Receipt("USBD9DC6E5FE", "DPRX", D("2017-04-19"), D("2017-04-20"), "0001144204-17-021105", "continuation", "BBG004RKBK55", "PLXP", 1 / 8),
    Receipt("US388A9DA642", "TKAI", D("2017-05-10"), D("2017-05-11"), "0001193125-17-170677", "continuation", "BBG00241S579", "NVUS", 1 / 9),
    Receipt("USD73B47A833", "SLW", D("2017-05-15"), D("2017-05-16"), "0000950142-17-001001", "continuation", "BBG001S6DSP0", "WPM", 1),
    Receipt("USC2D1D6C6B6", "SSH", D("2017-05-23"), D("2017-05-24"), "0001104659-17-034447", "continuation", "BBG001SNT6T0", "CHFS", 1.0),
    Receipt("USB8C44FDCE3", "SPP", D("2017-06-02"), D("2017-06-05"), "0001362705-17-000015", "continuation", "BBG001SPWJZ6", "SNMP", 1.0),
    Receipt("USB29C403668", "WILN", D("2017-06-02"), D("2017-06-05"), "0001564590-17-012499", "continuation", "BBG001S7VLH2", "QTRH", 1),
    Receipt("US8339336878", "SPU", D("2017-06-09"), D("2017-06-12"), "0001213900-17-006308", "continuation", "BBG001SKV6G7", "FTFT", 1.0),
    Receipt("US9669E36BD5", "LBIO", D("2017-06-27"), D("2017-06-28"), "0001144204-17-034350", "continuation", "BBG001T2PM32", "IOVA", 1.0),
    Receipt("USA23DE637F5", "PWE", D("2017-06-28"), D("2017-06-29"), "0001193125-17-214544", "continuation", "BBG001S603F0", "OBE", 1),
    Receipt("US65F83E0994", "CERU", D("2017-07-19"), D("2017-07-20"), "0001193125-17-231706", "continuation", "BBG001V0GDP9", "DARE", 1 / 10),
    Receipt("US26A5E7A1A7", "HRMN", D("2017-07-24"), D("2017-07-25"), "0001213900-17-008018", "continuation", "BBG008GC7WN5", "NEXT", 1.0),
    Receipt("USE185D2A51F", "NVLS", D("2017-07-24"), D("2017-07-25"), "0001193125-17-234393", "continuation", "BBG001V0G8Y0", "ALPN", 1 / 4),
    Receipt("US528DB770F4", "TLLP", D("2017-07-31"), D("2017-08-01"), "0001507615-17-000068", "continuation", "BBG001V03WX2", "ANDX", 1),
    Receipt("US9CE0AC5060", "TSO", D("2017-07-31"), D("2017-08-01"), "0000050104-17-000185", "continuation", "BBG001S5WWY2", "ANDV", 1),
    Receipt("US61CB22E2DF", "THLD", D("2017-08-01"), D("2017-08-02"), "0001193125-17-249879", "continuation", "BBG001SKWPZ3", "MTEM", 1 / 11),
    Receipt("US2B7FECA6A5", "OGXI", D("2017-08-02"), D("2017-08-03"), "0001193125-17-245915", "continuation", "BBG001S8JF14", "ACHV", 1 / 11),
    Receipt("US38763AACF2", "SSRI", D("2017-08-02"), D("2017-08-03"), "0000921638-17-000061", "continuation", "BBG001S6JSX5", "SSRM", 1),
    Receipt("US72DF385799", "FHCO", D("2017-08-04"), D("2017-08-07"), "0000863894-17-000019", "continuation", "BBG001SCF2T8", "VERU", 1),
    Receipt("USF508F4D6EE", "BDE", D("2017-08-11"), D("2017-08-14"), "0001144204-17-045223", "continuation", "BBG001SBNNC3", "CLAR", 1.0),
    Receipt("US710173DC25", "URRE", D("2017-08-18"), D("2017-08-21"), "0001052918-17-000422", "continuation", "BBG001S61BN2", "WWR", 1.0),
    Receipt("USE3D49DB268", "MIRN", D("2017-08-25"), D("2017-08-28"), "0001193125-17-270395", "continuation", "BBG001T92245", "SYBX", 1 / 7),
    Receipt("USA32A6A5E8B", "IFMI", D("2017-09-01"), D("2017-09-05"), "0001104659-17-055240", "continuation", "BBG001S9Q071", "COHN", 1 / 10),
    Receipt("USEC4CB2885C", "AUXO", D("2017-09-07"), D("2017-09-08"), "0001445866-17-001307", "continuation", "BBG001SK7K19", "CTEK", 1.0),
    Receipt("USAFDE51FE99", "OPXA", D("2017-09-20"), D("2017-09-21"), "0001654954-17-008629", "continuation", "BBG001S7Q351", "ACER", 1 / 10.355527),
    Receipt("USF6F507248A", "ABTL", D("2017-10-06"), D("2017-10-09"), "0001654954-17-009238", "continuation", "BBG001S9K4R7", "AUTO", 1.0),
    Receipt("US1A53A854D7", "BIOP", D("2017-10-18"), D("2017-10-19"), "0001079973-17-000595", "continuation", "BBG001SDW128", "RIOT", 1),
    Receipt("US1238C1CBAC", "COH", D("2017-10-30"), D("2017-10-31"), "0001157523-17-002906", "continuation", "BBG001SFH7D5", "TPR", 1.0),
    Receipt("US97D0A34B89", "SCSS", D("2017-10-31"), D("2017-11-01"), "0000827187-17-000057", "continuation", "BBG001SD3530", "SNBR", 1.0),
    Receipt("USA2EF6372C4", "ABY", D("2017-11-13"), D("2017-11-14"), "0001140361-17-041934", "continuation", "BBG0068Q7725", "AY", 1.0),
    Receipt("US7075CC460B", "SONS", D("2017-11-28"), D("2017-11-29"), "0001104659-17-070729", "continuation", "BBG00HW4CSH5", "RBBN", 1.0),
    Receipt("USEE262CB694", "SYMX", D("2017-12-01"), D("2017-12-04"), "0001171843-17-007380", "continuation", "BBG001SG5KF5", "SES", 1 / 8),
    Receipt("BBG01MVJT440", "GALE", D("2017-12-29"), D("2018-01-02"), "0001193125-18-008997", "continuation", "BBG001T223C9", "SLS", 1 / 30),
    Receipt("US53646C08D4", "CNNX", D("2018-01-03"), D("2018-01-04"), "0001193125-18-001776", "continuation", "BBG007631WJ9", "CNXM", 1.0),
    Receipt("US0C674D1447", "ITEK", D("2018-01-04"), D("2018-01-05"), "0001193125-18-004435", "continuation", "BBG001T92156", "RCKT", 1 / 4),
    Receipt("USCF2939AB34", "CLNT", D("2018-01-05"), D("2018-01-08"), "0001213900-18-000212", "continuation", "BBG001S6X2G5", "SEII", 1.0),
    Receipt("US2BC573E096", "FH", D("2018-01-05"), D("2018-01-08"), "0001144204-18-001213", "continuation", "BBG001T90NF9", "XSPA", 1.0),
    Receipt("USE3E2AF55D0", "PPHM", D("2018-01-05"), D("2018-01-08"), "0001683168-18-000074", "continuation", "BBG001SD4YL6", "CDMO", 1.0),
    Receipt("USEC7C968939", "NEOT", D("2018-01-17"), D("2018-01-18"), "0001193125-18-012243", "continuation", "BBG0026ZG469", "EVFM", 1 / 6),
    Receipt("US236519CBCC", "WPCS", D("2018-01-30"), D("2018-01-31"), "0001144204-18-005700", "continuation", "BBG001SKMRS8", "DCAR", 1 / 4),
    Receipt("US7774B5306E", "SRUN", D("2018-02-09"), D("2018-02-12"), "0001193125-18-038241", "continuation", "BBG00G52XGZ4", "AMR", 1.0),
    Receipt("US5D24F28DEB", "EXXI", D("2018-03-20"), D("2018-03-21"), "0001144204-18-015111", "continuation", "BBG001T8VXR2", "EGC", 1),
    Receipt("USE3E1756A8D", "TICC", D("2018-03-22"), D("2018-03-23"), "0001615774-18-001990", "continuation", "BBG001SBTC31", "OXSQ", 1),
    Receipt("US13BE0DB178", "ENRJ", D("2018-03-26"), D("2018-03-27"), "0001144204-18-017647", "continuation", "BBG001SDGR01", "UAVS", 1 / 25),
    Receipt("US4F90A3C518", "MIII", D("2018-03-27"), D("2018-03-28"), "0001104659-18-021312", "continuation", "BBG00D2PQFP4", "IEA", 1.0),
    Receipt("USB4B2D760DC", "PSDV", D("2018-03-29"), D("2018-04-02"), "0001193125-18-104855", "continuation", "BBG001SNLCD2", "EYPT", 1.0),
    Receipt("USC4A939EC60", "AHP", D("2018-04-23"), D("2018-04-24"), "0001574085-18-000033", "continuation", "BBG004PW8567", "BHR", 1),
    Receipt("USE75D7808BA", "EBIO", D("2018-05-16"), D("2018-05-17"), "0001485003-18-000071", "continuation", "BBG001V0GC35", "SESN", 1.0),
    Receipt("USD65A2323DC", "LUK", D("2018-05-23"), D("2018-05-24"), "0001193125-18-172047", "continuation", "BBG001S5SX02", "JEF", 1.0),
    Receipt("USDD87CC7E6F", "RSO", D("2018-05-25"), D("2018-05-29"), "0001332551-18-000022", "continuation", "BBG001SP6Y91", "XAN", 1.0),
    Receipt("US64179E485D", "OAKS", D("2018-05-25"), D("2018-05-29"), "0001144204-18-031134", "continuation", "BBG003QPMHS7", "HCFT", 1),
    Receipt("US38990EAA37", "CNIT", D("2018-06-01"), D("2018-06-04"), "0001493152-18-007900", "continuation", "USC91A1D2737", "TAOP", 1.0),
    Receipt("USD8291101A5", "VDSI", D("2018-06-01"), D("2018-06-04"), "0001558370-18-005094", "continuation", "BBG001S7T321", "OSPN", 1),
    Receipt("US43F20130E6", "RWC", D("2018-06-04"), D("2018-06-05"), "0001654954-18-006262", "continuation", "BBG00NKSM4P5", "BKTI", 1.0),
    Receipt("US8EAB64DDA2", "PBIB", D("2018-06-18"), D("2018-06-19"), "0001157523-18-001293", "continuation", "BBG001SMN2X2", "LMST", 1),
    Receipt("US8BDD45581A", "CLNS", D("2018-06-22"), D("2018-06-25"), "0001679688-18-000036", "continuation", "BBG00D30HGN8", "CLNY", 1.0),
    Receipt("US79D2A4CF41", "CCCR", D("2018-07-12"), D("2018-07-13"), "0001213900-18-009116", "continuation", "BBG004P486V9", "GLG", 1.0),
    Receipt("US0732629853", "FNTE", D("2018-07-26"), D("2018-07-27"), "0001140361-18-034799", "continuation", "BBG00G6D5NH5", "IMXI", 1.0),
    Receipt("US672285ECFB", "BWINB", D("2018-07-31"), D("2018-08-01"), "0000009346-18-000071", "continuation", "BBG001S5PFT3", "PTVCB", 1.0),
    Receipt("US2D60543911", "ONP", D("2018-07-31"), D("2018-08-01"), "0001213900-18-010037", "continuation", "BBG001SPK277", "ITP", 1.0),
    Receipt("US8401594234", "TPGE", D("2018-07-31"), D("2018-08-01"), "0001193125-18-239706", "continuation", "BBG00GNC8DM1", "MGY", 1.0),
    Receipt("US0357368C1C", "AOI", D("2018-09-11"), D("2018-09-12"), "0001193125-18-271259", "continuation", "BBG001S73KL0", "PYX", 1.0),
    Receipt("US118877285F", "XSPL", D("2018-09-12"), D("2018-09-13"), "0001144204-18-049226", "continuation", "BBG00KP45MK3", "EDNT", 1.0),
    Receipt("US66C1C83CB9", "NDRO", D("2018-09-13"), D("2018-09-14"), "0001104659-18-056914", "continuation", "BBG001YTXM83", "PVL", 1.0),
    Receipt("US9C1F081B28", "NYLD.A", D("2018-09-14"), D("2018-09-17"), "0001104659-18-055334", "continuation", "BBG008LJ4TG2", "CWEN.A", 1.0),
    Receipt("USF12121722B", "ITUS", D("2018-09-28"), D("2018-10-01"), "0001513162-18-000247", "continuation", "BBG001S5Q1P7", "ANIX", 1.0),
    Receipt("US2C19A4DFE9", "SLD", D("2018-09-28"), D("2018-10-01"), "0001104659-18-058764", "continuation", "BBG003TCRSD0", "RC", 1.0),
    Receipt("US9659BED6E3", "TRNC", D("2018-10-09"), D("2018-10-10"), "0001104659-18-061105", "continuation", "BBG004TCGFP5", "TPCO", 1.0),
    Receipt("US43122F7ED2", "WMIH", D("2018-10-10"), D("2018-10-11"), "0001157523-18-002024", "continuation", "BBG002V09956", "COOP", 1 / 12),
    Receipt("USF323974DFF", "VSAR", D("2018-10-15"), D("2018-10-16"), "0001193125-18-300336", "continuation", "BBG001T922D5", "ARAV", 1 / 6),
    Receipt("US819770D4E6", "GSHT", D("2018-10-17"), D("2018-10-18"), "0001564590-18-024644", "continuation", "BBG00G4XQBP7", "VRRM", 1.0),
    Receipt("USFF590C0E4D", "TPIV", D("2018-10-17"), D("2018-10-18"), "0001144204-18-055613", "continuation", "BBG001SKLLN7", "MRKR", 1.0),
    Receipt("USE53BB4AF94", "DFBG", D("2018-11-01"), D("2018-11-02"), "0001144204-18-057097", "continuation", "US83388449F9", "CTRC", 1.0),
    Receipt("US92595A0AA7", "KAAC", D("2018-11-09"), D("2018-11-12"), "0001193125-18-324997", "continuation", "BBG00GCLZ7C7", "ALTM", 1.0),
    Receipt("US019BEE0D0A", "RXII", D("2018-11-16"), D("2018-11-19"), "0001683168-18-003505", "continuation", "BBG0024FKDB4", "PHIO", 1.0),
    Receipt("USB5AC3241AA", "ONS", D("2018-12-03"), D("2018-12-04"), "0001571049-18-000565", "continuation", "BBG00469JRM1", "OTLK", 1),
    Receipt("US24AC0D626A", "OVAS", D("2018-12-07"), D("2018-12-10"), "0001104659-18-072810", "continuation", "BBG002NDK348", "MLND", 1 / 15),
    Receipt("USB75603699B", "KORS", D("2018-12-31"), D("2019-01-02"), "0001193125-18-362322", "continuation", "BBG0029SNS07", "CPRI", 1.0),
    Receipt("US59639A0BAF", "IMMY", D("2018-12-31"), D("2019-01-02"), "0001493152-18-018103", "continuation", "BBG001SSTRN9", "HROW", 1.0),
    Receipt("US7BC183E5DD", "BVX", D("2018-12-31"), D("2019-01-02"), "0000719135-18-000082", "continuation", "BBG001S9F304", "APYX", 1.0),
    Receipt("BBG01L7LQJG1", "APRI", D("2019-01-23"), D("2019-01-24"), "0001140361-19-001465", "continuation", "BBG001S7J019", "SEEL", 1 / 30),
    Receipt("USF698120836", "PAH", D("2019-01-31"), D("2019-02-01"), "0001144204-19-005055", "continuation", "BBG004KDL523", "ESI", 1.0),
    Receipt("US37442BE693", "XGTI", D("2019-03-04"), D("2019-03-05"), "0001493152-19-002857", "continuation", "BBG001V197X9", "VISL", 1.0),
    Receipt("US1E9C96EC3D", "PTIE", D("2019-03-27"), D("2019-03-28"), "0001069530-19-000016", "continuation", "BBG001SCKXX9", "SAVA", 1.0),
    Receipt("USD5B0ADE7C7", "OPHT", D("2019-04-16"), D("2019-04-17"), "0001410939-19-000021", "continuation", "BBG001TG36J3", "ISEE", 1.0),
    Receipt("US6DA762BB23", "TPNL", D("2019-04-26"), D("2019-04-29"), "0001683168-19-001227", "continuation", "BBG001S9Q7Q5", "PAYS", 1.0),
    Receipt("US3D8CADACB7", "NVMM", D("2019-04-29"), D("2019-04-30"), "0001654954-19-005692", "continuation", "BBG00GX2L937", "REKR", 1.0),
    Receipt("US9B9826B95F", "LEVB", D("2019-04-30"), D("2019-05-01"), "0001654954-19-006060", "continuation", "BBG00J3H4LJ6", "YCBD", 1.0),
    Receipt("US942E273C97", "APHB", D("2019-05-09"), D("2019-05-10"), "0001144204-19-025762", "continuation", "BBG001S5WNR0", "ARMP", 1 / 14),
    Receipt("US5916B8AC9E", "UBSH", D("2019-05-17"), D("2019-05-20"), "0001144204-19-027192", "continuation", "BBG001S7GJV8", "AUB", 1.0),
    Receipt("US36F54EFA46", "NCS", D("2019-05-23"), D("2019-05-24"), "0001144204-19-029342", "continuation", "BBG001SBY380", "CNR", 1.0),
    Receipt("USD6CEEA2134", "OMAD", D("2019-05-31"), D("2019-06-03"), "0001213900-19-010240", "continuation", "BBG00JRXX6Z8", "PACK", 1.0),
    Receipt("USAEB77845DF", "NAO", D("2019-06-06"), D("2019-06-07"), "0000919574-19-004037", "continuation", "USA8DBBCB3E1", "PSV", 1.0),
    Receipt("US1C81FA08DE", "SBOT", D("2019-06-07"), D("2019-06-10"), "0001144204-19-031709", "continuation", "BBG001SPM284", "EDSA", 1 / 6),
    Receipt("US99B31840EF", "GTXI", D("2019-06-07"), D("2019-06-10"), "0001193125-19-177524", "continuation", "BBG001SCTS61", "ONCT", 1 / 7),
    Receipt("US56A776E52B", "SNHY", D("2019-06-14"), D("2019-06-17"), "0001564590-19-022721", "continuation", "BBG001S99DF3", "HLIO", 1.0),
    Receipt("US233AAABE54", "CHKE", D("2019-06-26"), D("2019-06-27"), "0001564590-19-023782", "continuation", "US7094FB5568", "APEX", 1),
    Receipt("USEF1CB5CE47", "ESV", D("2019-07-30"), D("2019-07-31"), "0000314808-19-000139", "continuation", "USA84945A114", "VAL", 1.0),
    Receipt("BBG00Z6RQ9N3", "CIC", D("2019-07-31"), D("2019-08-01"), "0001213900-19-015150", "continuation", "BBG00HLCWDG1", "NSCO", 1.0),
    Receipt("USD463407755", "CMFN", D("2019-08-30"), D("2019-09-03"), "0001193125-19-242041", "continuation", "BBG005YZ5XD1", "ICMB", 1.0),
    Receipt("US8F1D1C8349", "VICL", D("2019-08-30"), D("2019-09-03"), "0000819050-19-000006", "continuation", "BBG001S77496", "BBI", 1 / 7),
    Receipt("US4A14F9D323", "IPOA", D("2019-10-25"), D("2019-10-28"), "0001193125-19-276659", "continuation", "BBG00HTN2DF3", "SPCE", 1.0),
    Receipt("US807183603C", "MOSC", D("2020-01-17"), D("2020-01-21"), "0001193125-20-014613", "continuation", "BBG00JF4TV94", "VVNT", 1.0),
    Receipt("US532BB0EC6A", "ROT", D("2021-09-24"), D("2021-09-27"), "0001564590-21-049662", "continuation", "BBG00YMWMLS9", "STRC", 1.0),
    # Issuer estimates per public share at exit, not the date of legal dissolution.
    Receipt("BBG010ZDCLR2", "SCAC", D("2019-03-29"), D("2019-03-29"), "0001193125-19-090637", "redemption_estimate", cash=10.27),
    Receipt("BBG00YXLNQZ1", "BENE", D("2022-10-31"), D("2022-10-31"), "0001193125-22-266899", "redemption_estimate", cash=10.45),
    Receipt("BBG00XZYPQ45", "CND", D("2022-12-09"), D("2022-12-09"), "0001213900-22-083969", "redemption_estimate", cash=10.18),
    Receipt("BBG00YMSB5L2", "BLTS", D("2022-12-12"), D("2022-12-12"), "0001213900-22-080168", "redemption_estimate", cash=10.0),
    Receipt("BBG00YHKDD63", "ATA", D("2022-12-16"), D("2022-12-16"), "0001104659-22-126468", "redemption_estimate", cash=10.59),
    Receipt("BBG00YXM1X24", "AKIC", D("2022-12-28"), D("2022-12-28"), "0001213900-22-081838", "redemption_estimate", cash=10.12),
    Receipt("BBG00Z30ZLH5", "GIIX", D("2022-12-29"), D("2022-12-29"), "0001193125-22-314774", "redemption_estimate", cash=10.08),
    Receipt("BBG00YZ58SW0", "MDH", D("2022-12-29"), D("2022-12-29"), "0001104659-22-130949", "redemption_estimate", cash=10.08),
    Receipt("BBG00YRWVKH8", "NAAC", D("2023-01-26"), D("2023-01-26"), "0001104659-23-006399", "redemption_estimate", cash=10.13),
    Receipt("BBG00YHLRNG3", "FOXW", D("2023-01-27"), D("2023-01-27"), "0001493152-23-002357", "redemption_estimate", cash=10.175),
    Receipt("BBG00ZDL8GC4", "PTOC", D("2023-03-10"), D("2023-03-10"), "0001213900-23-018696", "redemption_estimate", cash=10.17),
    Receipt("BBG012Q928P9", "BMAQ", D("2023-04-24"), D("2023-04-24"), "0001104659-23-048509", "redemption_estimate", cash=10.49),
    Receipt("BBG00XV4BRB0", "BWAC", D("2023-07-10"), D("2023-07-10"), "0001213900-23-056605", "redemption_estimate", cash=10.91),
    Receipt("BBG011WZRG71", "BIOS", D("2023-10-06"), D("2023-10-06"), "0001013762-23-001374", "redemption_estimate", cash=10.79),
    Receipt("BBG012F0LLS7", "HPLT", D("2023-10-18"), D("2023-10-18"), "0001140361-23-046985", "redemption_estimate", cash=10.52),
    Receipt("BBG01018YCT4", "ITAQ", D("2023-11-02"), D("2023-11-02"), "0001213900-23-081947", "redemption_estimate", cash=11.0),
    Receipt("BBG0112H7JL4", "ARTE", D("2023-11-03"), D("2023-11-03"), "0001104659-23-113851", "redemption_estimate", cash=10.75),
    Receipt("BBG00ZGFZ823", "HWEL", D("2023-12-04"), D("2023-12-04"), "0001213900-23-091126", "redemption_estimate", cash=10.5),
    Receipt("BBG011FPX1F9", "FATP", D("2023-12-04"), D("2023-12-04"), "0001829126-23-007550", "redemption_estimate", cash=10.96),
    Receipt("BBG0112HDHC1", "JAQC", D("2023-12-26"), D("2023-12-26"), "0001213900-23-098839", "redemption_estimate", cash=10.34),
    Receipt("BBG00Z1X26T1", "SLAC", D("2024-02-23"), D("2024-02-23"), "0001213900-24-015294", "redemption_estimate", cash=10.31),
    Receipt("BBG00Z1S7RC9", "QDRO", D("2024-05-28"), D("2024-05-28"), "0001213900-24-046141", "redemption_estimate", cash=10.96),
    Receipt("BBG011RT8KP3", "GTAC", D("2024-10-17"), D("2024-10-17"), "0001493152-24-041308", "redemption_estimate", cash=11.5),
    Receipt("BBG00ZSDVSX1", "SEDA", D("2024-11-01"), D("2024-11-01"), "0001829126-24-007252", "redemption_estimate", cash=11.31),
    # Exchange ticker changes checked against the receiving class and first trade.
    Receipt("BBG001S8NKP2", "IACI", D("2016-01-20"), D("2016-01-21"), "0000891103-16-000020", "continuation", "BBG00S1LR2D2", "IAC", 1.0),
    Receipt("USB569A503BC", "CVSL", D("2016-02-12"), D("2016-02-16"), "0001628280-16-010559", "continuation", "BBG001T11WM7", "JRJR", 1.0),
    Receipt("BBG00BFHDFQ5", "LMCK", D("2017-01-24"), D("2017-01-25"), "0001047469-17-000374", "continuation", "BBG01HLMBDC5", "FWONK", 1.0),
    Receipt("US8FED943E44", "TCB", D("2017-05-05"), D("2017-05-08"), "0000814184-17-000033", "continuation", "US920698B191", "TCF", 1.0),
    Receipt("USD143391944", "QVCA", D("2018-03-09"), D("2018-03-12"), "0001104659-18-016054", "continuation", "BBG001SR0LR1", "QRTEA", 1.0),
    Receipt("US976D92F559", "ABAC", D("2019-01-16"), D("2019-01-17"), "0001193805-19-000058", "continuation", "US90169A9A29", "BIQI", 1.0),
    Receipt("USF5B2BC884E", "NFEC", D("2019-02-07"), D("2019-02-08"), "0001213900-19-001998", "continuation", "BBG001SK1983", "BIMI", 1.0),
    Receipt("US3A6FBD51C7", "SSLJ", D("2019-05-17"), D("2019-05-20"), "0001493152-19-007712", "continuation", "USC61C549090", "YGTY", 1.0),
    Receipt("US59BC0A6ED4", "CSCW", D("2022-10-31"), D("2022-11-01"), "0001213900-22-072178", "continuation", "BBG00MYN3777", "ADD", 1.0),
    Receipt("BBG001S5NCK1", "MTMT", D("2023-02-03"), D("2023-02-06"), "0001213900-23-005692", "continuation", "BBG01Q3NKR78", "MPU", 1.0),
)
# fmt: on


class DeferredCash(NamedTuple):
    """Fully settled, one non-traded right per original exchange share.

    Amounts are integer USD cents for a continuing eligible public holder.
    Each leg identifies the evidence and its date. The last must close the
    right. Never substitute an estimate for any leg.
    """

    security_id: str
    symbol: str
    last_trade: date
    accession: str
    payments: tuple[tuple[date, int, str], ...]
    # If a vendor already recorded cash plus a placeholder security, require
    # this exact transaction before replacing its value with the combined sum.
    merger: tuple[date, str, int] | None = None

    def proceeds(self, events: list[dict]) -> float:
        days = [d for d, _, _ in self.payments]
        if (
            not days
            or days[0] <= self.last_trade
            or days != sorted(set(days))
            or any(type(c) is not int or c <= 0 or not ref.strip() for _, c, ref in self.payments)
        ):
            raise ValueError(f"Invalid distribution history for {self.symbol}")
        total = sum(c for _, c, _ in self.payments)
        if self.merger:
            when, right, initial = self.merger
            if len(events) != 1 or not self.last_trade <= when < days[0]:
                raise ValueError(f"Missing or conflicting right for {self.symbol}")
            event = events[0]
            if (
                event["symbol"] != self.symbol
                or event["action_type"] != "stock_merger"
                or event["ex_date"] != when
                or event["new_symbol"] != right
                or event["new_shares"] != 1
                or event["cash"] != initial / 100
                or event.get("currency") not in (None, "USD")
            ):
                raise ValueError(f"Changed merger consideration for {self.symbol}")
            total += initial
        elif events:
            raise ValueError(f"Overlapping distribution for {self.symbol}")
        return total / 100


DEFERRED_CASH = (
    # Spirit MTA issued one liquidating trust unit per share on January 1.
    # The trustee's October 2025 termination announcement confirms all three legs.
    DeferredCash(
        "BBG00HCYW4W5",
        "SMTA",
        D("2019-12-31"),
        "0001193125-20-000358",
        (
            (D("2020-11-02"), 50, "0000895345-22-000481"),
            (D("2022-06-30"), 52, "0000895345-22-000481"),
            (
                D("2025-10-10"),
                11,
                "SMTA Liquidating Trust termination 2025-10-06 and SMTA^ liquidation",
            ),
        ),
    ),
    # Reith CVR. Excludes dissenting, affiliated and waived shares. Use
    # the dated escrow liquidation for the actual rate, not the proxy estimate.
    DeferredCash(
        "BBG001S5PXV1",
        "STCN",
        D("2025-01-02"),
        "0001213900-25-000385",
        ((D("2025-03-26"), 115, "Robinhood STCN^ liquidation"),),
        (D("2025-01-29"), "858CVR038", 1145),
    ),
)
