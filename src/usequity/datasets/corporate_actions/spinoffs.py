"""Spin-offs, share exchanges and large cash payments read from issuer filings.

They are here where the vendors have none, or have them wrong.

Alpaca reports hardly any spin-off before 2021 as one. It has most of them as a
split instead: either the shares distributed (Armstrong's one flooring share for
two is a "1:0.5 reverse split") or the drop in value (Danaher's Fortive is
1000:1319), and Massive restates some the second way. Neither changes the
number of shares, so where a filing gives the terms the vendors' rows give way
to them.

Each row was checked against the filing its accession names, and against prices:
the parent's close on the ex-date plus the shares received comes back to the
close before. Left out are distributions of shares with no bars here and those
whose parent's ticker history does not connect across the day (Alcoa 2016,
DowDuPont 2019).

A company that sells itself in parts pays most of its price out in cash and
trades on (Altaba's $51.50 of $70.80). The vendors miss these payments, which
leaves a loss of the whole amount in the returns; :data:`PAYMENTS` has them.
"""

from datetime import date, timedelta
from typing import NamedTuple

import polars as pl

from usequity.datasets.corporate_actions.spec import SHARE_ACTIONS

SOURCE = "sec"
#: How far a vendor may date its report of the same event.
WINDOW = timedelta(days=3)
#: How far apart, relative, a vendor's ratio of the same consolidation may be.
TOLERANCE = 0.01


class Distribution(NamedTuple):
    ex_date: date
    symbol: str
    child: str
    #: Shares of *child* per share held before any consolidation of the same day.
    units: float
    accession: str
    #: Old shares per new one, when the parent consolidated the same day.
    reverse: float = 1
    #: The other ticker a vendor filed its report of this under.
    reported: str | None = None


class Exchange(NamedTuple):
    """Every share became *units* shares under the same ticker."""

    ex_date: date
    symbol: str
    units: float
    accession: str


class Payment(NamedTuple):
    """Cash per share, in the shares of the ex-date, to holders who keep them."""

    ex_date: date
    symbol: str
    cash: float
    #: None where only the company's release states it.
    accession: str | None


D = date.fromisoformat

# fmt: off
DISTRIBUTIONS = (
    Distribution(D("2016-02-04"), "GRA", "GCP", 1, "0001644440-16-000084"),
    Distribution(D("2016-03-04"), "MTW", "MFS", 1, "0001193125-16-498390"),
    Distribution(D("2016-03-14"), "GB", "NVTR", 1 / 3, "0001171843-16-008087"),
    Distribution(D("2016-04-04"), "AWI", "AFI", 1 / 2, "0001193125-16-517086"),
    Distribution(D("2016-04-27"), "ENIA", "ENIC", 1, "0001292814-16-004324"),
    Distribution(D("2016-05-02"), "CYH", "QHC", 1 / 4, "0001193125-16-527969"),
    Distribution(D("2016-05-13"), "HOT", "IILG", 0.4309, "0001104659-16-121436"),
    Distribution(D("2016-05-16"), "WRK", "NGVT", 1 / 6, "0001571049-16-014681"),
    Distribution(D("2016-06-02"), "IDT", "ZDGE", 1 / 3, "0001213900-16-013985"),
    Distribution(D("2016-06-21"), "LBTYA", "LILA", 1 / 8.01482, "0001570585-16-000695"),
    Distribution(D("2016-06-21"), "LBTYB", "LILAB", 1 / 8.01482, "0001570585-16-000695"),
    Distribution(D("2016-06-21"), "LBTYK", "LILAK", 1 / 8.01482, "0001570585-16-000695"),
    Distribution(D("2016-07-01"), "HRI", "HTZ", 1 / 5, "0001104659-16-131328", reverse=15),
    Distribution(D("2016-07-05"), "DHR", "FTV", 1 / 2, "0001193125-16-622499"),
    Distribution(D("2016-07-25"), "LVNTA", "CHUBA", 0.1, "0001355096-16-000102"),
    Distribution(D("2016-07-25"), "LVNTA", "CHUBK", 0.2, "0001355096-16-000102"),
    Distribution(D("2016-08-01"), "EBS", "APVO", 1 / 2, "0001367644-16-000071"),
    Distribution(D("2016-10-03"), "APD", "VSM", 1 / 2, "0001193125-16-706126"),
    Distribution(D("2016-10-03"), "RRD", "DFIN", 1 / 8, "0001193125-16-728598", reverse=3),
    Distribution(D("2016-10-03"), "RRD", "LKSD", 1 / 8, "0001193125-16-728598", reverse=3),
    Distribution(D("2016-10-07"), "CUZ", "PKY", 1 / 8, "0001193125-16-722254"),
    Distribution(D("2016-10-31"), "JCI", "ADNT", 1 / 10, "0001047469-16-015901"),
    Distribution(D("2016-11-01"), "HCP", "QCP", 1 / 5, "0001047469-16-016124"),
    Distribution(D("2016-11-01"), "YUM", "YUMC", 1, "0001047469-16-016421"),
    Distribution(D("2016-12-01"), "OSG", "INSW", 0.3333, "0001144204-16-137732"),
    Distribution(D("2017-01-03"), "XRX", "CNDT", 1 / 5, "0001193125-16-762316"),
    Distribution(D("2017-01-04"), "HLT", "HGV", 1 / 10, "0001193125-16-784419", reverse=3),
    Distribution(D("2017-01-04"), "HLT", "PK", 1 / 5, "0001193125-16-784419", reverse=3),
    Distribution(D("2017-02-02"), "BIIB", "BIVV", 1 / 2, "0001047469-17-000137"),
    Distribution(D("2017-04-03"), "HPE", "DXC", 0.085904, "0001193125-17-112036"),
    Distribution(D("2017-05-15"), "ASH", "VVV", 2.745338, "0000950157-17-000582"),
    Distribution(D("2017-06-01"), "TGNA", "CARS", 1 / 3, "0001193125-17-171557"),
    Distribution(D("2017-06-02"), "CKH", "SMHI", 1.007, "0001690334-17-000042"),
    Distribution(D("2017-07-18"), "VNO", "JBGS", 1 / 2, "0001047469-17-004268"),
    Distribution(D("2017-08-07"), "MET", "BHF", 1 / 11, "0001193125-17-223073"),
    Distribution(D("2017-09-01"), "HPE", "MFGP", 0.13732611, "0001567619-17-001826"),
    Distribution(D("2017-10-02"), "FNF", "BKI", 0.3066322, "0001627014-17-000061"),
    Distribution(D("2017-10-02"), "NC", "HBB", 2, "0000789933-17-000056"),
    Distribution(D("2017-11-02"), "TWO", "GPMT", 0.094765, "0001465740-17-000103", reverse=2),
    Distribution(D("2017-11-29"), "CNX", "CEIX", 1 / 8, "0001193125-17-359478"),
    Distribution(D("2017-12-05"), "APTV", "DLPH", 1 / 3, "0001193125-17-363912", reported="DLPH"),
    Distribution(D("2018-03-27"), "COGT", "RDVT", 1 / 7.5, "0001193125-18-097860"),
    Distribution(D("2018-03-27"), "IDT", "RFL", 1 / 2, "0001213900-18-003530"),
    Distribution(D("2018-05-01"), "BH", "BH.A", 0.1, "0001193125-18-143824"),
    Distribution(D("2018-05-01"), "PNR", "NVT", 1, "0001193125-18-111505"),
    Distribution(D("2018-05-09"), "DOV", "APY", 1 / 2, "0000029905-18-000024"),
    Distribution(D("2018-06-01"), "DXC", "PRSP", 1 / 2, "0001193125-18-185743"),
    Distribution(D("2018-06-01"), "SRC", "SMTA", 1 / 10, "0001308606-18-000054"),
    Distribution(D("2018-06-01"), "WYND", "WH", 1, "0001104659-18-037818"),
    Distribution(D("2018-07-02"), "ALV", "VNE", 1, "0001193125-18-173487"),
    Distribution(D("2018-07-02"), "DDR", "RVI", 1 / 10, "0001193125-18-212423"),
    Distribution(D("2018-09-17"), "KLXI", "KLXE", 0.4, "0001104659-18-057602"),
    Distribution(D("2018-10-01"), "HON", "GTX", 1 / 10, "0001193125-18-288687"),
    Distribution(D("2018-10-01"), "SERV", "FTDR", 1 / 2, "0001047469-18-006074"),
    Distribution(D("2018-10-29"), "HON", "REZI", 1 / 6, "0001193125-18-290912"),
    Distribution(D("2018-11-01"), "TRN", "ACA", 1 / 3, "0000099780-18-000155"),
    Distribution(D("2018-11-13"), "EQT", "ETRN", 0.8, "0001047469-18-006903"),
    Distribution(D("2018-11-29"), "BTX", "AGE", 1 / 10, "0001157523-18-002491"),
    Distribution(D("2018-12-03"), "BGCP", "NMRK", 0.463895, "0001193125-18-334553"),
    Distribution(D("2018-12-28"), "SIR", "ILPT", 0.503, "0001104659-18-072156"),
    Distribution(D("2019-01-02"), "NTGR", "ARLO", 1.980295, "0001122904-18-000292"),
    Distribution(D("2019-02-08"), "HSIC", "CVET", 0.4, "0001193125-19-030715"),
    Distribution(D("2019-03-04"), "FMC", "LTHM", 0.935301, "0001742924-19-000016"),
    # A third of a new share for each old one, of which 0.736817 was kept.
    Distribution(D("2019-03-19"), "TFCF", "FOX", 1 / 3 / 0.736817, "0001193125-19-079034"),
    Distribution(D("2019-03-19"), "TFCFA", "FOXA", 1 / 3 / 0.736817, "0001193125-19-079034"),
    Distribution(D("2019-03-28"), "CPLP", "DSSI", 1 / 10.19149, "0001144204-19-013945", reverse=7),
    Distribution(D("2019-04-02"), "DWDP", "DOW", 1 / 3, "0001193125-19-095042"),
    Distribution(D("2019-04-02"), "IRWD", "CYCN", 1 / 10, "0001104659-19-019416"),
    Distribution(D("2019-04-09"), "NVS", "ALC", 1 / 5, "0001104659-19-004286"),
    Distribution(D("2019-05-23"), "VFC", "KTB", 1 / 7, "0001193125-19-155386"),
    Distribution(D("2019-06-28"), "KAR", "IAA", 1, "0001140361-19-011087"),
    Distribution(D("2019-09-11"), "SATS", "DISH", 0.23523769, "0001415404-19-000039"),
    Distribution(D("2019-09-27"), "JEF", "SPB", 0.0250589, "0001193125-19-259224"),
    Distribution(D("2019-10-01"), "ENSG", "PNTG", 1 / 2, "0001125376-19-000116"),
    Distribution(D("2019-10-02"), "NUAN", "CRNC", 1 / 8, "0001193125-19-260133"),
    Distribution(D("2019-11-22"), "REPH", "BXRX", 1 / 2.5, "0001193125-19-301240"),
    Distribution(D("2020-03-02"), "TT", "IR", 0.8824, "0001140361-20-004470", reported="IR"),
    Distribution(D("2020-03-31"), "BIP", "BIPC", 1 / 9, "0001171843-20-002179"),
    Distribution(D("2020-04-01"), "HWM", "ARNC", 1 / 4, "0001104659-20-011945", reported="ARNC"),
    Distribution(D("2020-04-03"), "RTX", "CARR", 1, "0001140361-20-005868", reported="UTX"),
    Distribution(D("2020-04-03"), "RTX", "OTIS", 1 / 2, "0001140361-20-005883", reported="UTX"),
    Distribution(D("2020-04-20"), "MSGS", "MSGE", 1, "0001193125-20-117288"),
    Distribution(D("2020-05-14"), "PDLI", "EVFM", 0.11591985, "0000882104-20-000073"),
    Distribution(D("2020-07-01"), "IAC", "MTCH", 2.1584, "0001104659-20-079078"),
    Distribution(D("2020-07-30"), "BEP", "BEPC", 1 / 4, "0001193125-20-204332"),
    Distribution(D("2020-08-25"), "SWBI", "AOUT", 1 / 4, "0001193125-20-209330"),
    Distribution(D("2020-10-02"), "PDLI", "LNSR", 0.075879, "0000882104-20-000156"),
    Distribution(D("2020-10-09"), "FTV", "VNT", 2 / 5, "0001659166-20-000184"),
    Distribution(D("2020-12-01"), "PRG", "AAN", 1 / 2, "0001193125-20-306234"),
    Distribution(D("2020-12-01"), "SNX", "CNXC", 1, "0001564590-20-049806"),
    Distribution(D("2020-12-15"), "AIV", "AIRC", 1, "0001193125-20-305789"),
    Distribution(D("2021-02-02"), "VRNT", "CGNT", 1, "0001193125-21-024760"),
    Distribution(D("2021-03-08"), "CBD", "ASAI", 1, "0001292814-21-000497"),
    Distribution(D("2021-05-25"), "IAC", "VMEO", 1.6235, "0001104659-21-073207"),
    Distribution(D("2021-06-03"), "MRK", "OGN", 1 / 10, "0001193125-21-180657"),
    Distribution(D("2021-07-20"), "SWI", "NABL", 1 / 2, "0001628280-21-014064"),
    Distribution(D("2021-08-02"), "XPO", "GXO", 1, "0001628280-21-015382"),
    Distribution(D("2021-08-03"), "BBWI", "VSCO", 1 / 3, "0001140361-21-026658"),
    Distribution(D("2021-10-05"), "ZWS", "RRX", 0.22296103, "0001104659-21-123795", reported="RXN"),
    Distribution(D("2021-10-08"), "ZD", "CCSI", 1 / 3, "0001193125-21-294838", reported="JCOM"),
    Distribution(D("2021-11-02"), "DELL", "VMW", 0.440626, "0001193125-21-315488"),
    Distribution(D("2021-11-04"), "IBM", "KD", 1 / 5, "0001558370-21-014643"),
    Distribution(D("2022-04-05"), "ENOV", "ESAB", 1 / 3, "0001193125-22-100359", reverse=3, reported="CFX"),
    Distribution(D("2022-10-03"), "ADEA", "XPER", 0.4, "0001193125-22-258605"),
    Distribution(D("2023-03-31"), "SAFE", "STHO", 0.153, "0001104659-23-041210", reverse=6.25, reported="STAR"),
    Distribution(D("2023-04-04"), "CXT", "CR", 1, "0001193125-23-089723"),
    Distribution(D("2023-04-21"), "SPHR", "MSGE", 1, "0001193125-23-112865"),
    Distribution(D("2026-06-29"), "HON", "HONA", 1 / 2, "0000773840-26-000084", reverse=2),
    Distribution(D("2026-12-18"), "HAFN", "TRMD", 0.038, "0001140361-26-047440"),
)

# Alpaca has the first not at all, and the others as mergers without an acquirer.
EXCHANGES = (
    Exchange(D("2016-05-18"), "CHTR", 0.9042, "0001193125-16-593941"),
    Exchange(D("2018-05-01"), "ASX", 1.25, "0000950103-18-005418"),
    Exchange(D("2019-03-19"), "TFCF", 0.736817, "0001193125-19-079034"),
    Exchange(D("2019-03-19"), "TFCFA", 0.736817, "0001193125-19-079034"),
    Exchange(D("2019-08-15"), "HONE", 1.7954, "0001104659-19-045961"),
    Exchange(D("2021-07-15"), "MGYR", 1.2213, "0001193125-21-212148"),
    Exchange(D("2022-01-28"), "PDLB", 1.3952, "0001564590-22-002699"),
)

# Where the filing gives no ex-date it is the session after payment, the exchanges'
# rule for a payment over a quarter of the price, and the closes drop on that day.
PAYMENTS = (
    Payment(D("2018-01-29"), "NYRT", 2.0, "0001193125-18-157638"),
    Payment(D("2018-02-02"), "ACTA", 14.89, "0001193125-18-014144"),
    Payment(D("2018-05-10"), "NYRT", 4.85, "0001193125-18-157638"),
    Payment(D("2018-08-15"), "SIGM", 6.0, "0001437749-18-014443"),
    Payment(D("2019-09-24"), "AABA", 51.5, "0001193125-20-046600"),
    Payment(D("2019-10-24"), "SMTA", 8.0, "0001564590-20-014171"),
    Payment(D("2021-10-08"), "MIC", 37.386817, "0001104659-21-118596"),
    Payment(D("2024-12-09"), "EQC", 19.0, "0000803649-25-000020"),
    # Alpaca reports it as a merger for cash; the shares traded on for a week.
    Payment(D("2026-10-30"), "ARI", 4.1, None),
)
# fmt: on


def _consolidates(reverse: float) -> pl.Expr:
    ratio = pl.col("split_from") / pl.col("split_to")
    return (pl.col("action_type") == "reverse_split") & (
        (ratio / reverse - 1).abs() <= TOLERANCE
    ).fill_null(False)


def supplement(actions: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """The complete *actions* with these terms in place of the vendors' versions of them.

    A ticker and a day name one company, so an event applies where *history* has
    the ticker, also when the holder of that day has no interval (Overseas
    Shipholding 2016). Gives the same answer run again. A distribution with a consolidation waits
    until a vendor reports the consolidation, as its value is per new share.
    """
    if actions.is_empty() or history.is_empty():
        return actions
    held = set(history["symbol"])
    dropped = pl.lit(False)
    added = []
    terms: dict[tuple, list[Distribution]] = {}
    for item in DISTRIBUTIONS:
        if item.symbol in held:
            terms.setdefault((item.ex_date, item.symbol), []).append(item)
    for (day, symbol), items in terms.items():
        reverse = items[0].reverse
        names = {symbol, *(item.reported for item in items if item.reported)}
        near = pl.col("symbol").is_in(sorted(names)) & pl.col("ex_date").is_between(
            day - WINDOW, day + WINDOW
        )
        real = _consolidates(reverse) if reverse > 1 else pl.lit(False)
        if reverse > 1 and actions.filter(near & real).is_empty():
            continue
        family = pl.col("action_type").is_in(SHARE_ACTIONS)
        spun = (pl.col("action_type") == "spin_off") & (pl.col("symbol") == symbol)
        dropped = dropped | (near & ((family & ~real) | spun))
        added += [
            dict(
                ex_date=day,
                symbol=symbol,
                action_type="spin_off",
                seq=seq,
                kind="spin_off",
                new_symbol=item.child,
                new_shares=item.units * reverse,
                source=SOURCE,
            )
            for seq, item in enumerate(items)
        ]
    for swap in EXCHANGES:
        if swap.symbol not in held:
            continue
        action = "split" if swap.units > 1 else "reverse_split"
        dropped = dropped | (
            (pl.col("symbol") == swap.symbol)
            & pl.col("ex_date").is_between(swap.ex_date - WINDOW, swap.ex_date + WINDOW)
            & pl.col("action_type").is_in(SHARE_ACTIONS)
        )
        added.append(
            dict(
                ex_date=swap.ex_date,
                symbol=swap.symbol,
                action_type=action,
                seq=0,
                kind=action,
                split_from=1.0,
                split_to=swap.units,
                source=SOURCE,
            )
        )
    for paid in PAYMENTS:
        if paid.symbol not in held:
            continue
        near = (
            (pl.col("symbol") == paid.symbol)
            & pl.col("ex_date").is_between(paid.ex_date - WINDOW, paid.ex_date + WINDOW)
            & ((pl.col("cash") / paid.cash - 1).abs() <= TOLERANCE)
        ).fill_null(False)
        dropped = dropped | (near & (pl.col("action_type") == "cash_merger"))
        if actions.filter(near & (pl.col("action_type") == "cash_dividend")).height:
            continue
        added.append(
            dict(
                ex_date=paid.ex_date,
                symbol=paid.symbol,
                action_type="cash_dividend",
                seq=actions.filter(
                    pl.col("symbol") == paid.symbol,
                    pl.col("ex_date") == paid.ex_date,
                    pl.col("action_type") == "cash_dividend",
                ).height,
                kind="special",
                cash=paid.cash,
                currency="USD",
                source=SOURCE,
            )
        )
    if not added:
        return actions
    kept = actions.filter(~dropped.fill_null(False))
    return pl.concat([kept, pl.DataFrame(added, schema=actions.schema)]).sort(
        "ex_date", "symbol", "action_type", "seq"
    )
