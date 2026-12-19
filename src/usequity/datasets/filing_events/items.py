"""Form 8-K item numbers, and the event type each reports.

The current items are SEC Form 8-K's General Instruction B; the legacy ones
those it replaced on 2004-08-23 (SEC Release 33-8400).
"""

from __future__ import annotations

from datetime import date

#: Before this day a Form 8-K numbered its items 1 to 13; from it, 1.01 to 9.01
#: (a few filers used the old numbers on the day itself).
NEW_ITEMS = date(2004, 8, 23)
#: Regulation FD took legacy item 9 from Regulation S sales on this day.
REG_FD = date(2000, 10, 23)

#: The current items (SEC Form 8-K, General Instruction B) by event type.
ITEMS: dict[str, str] = {
    "1.01": "material_agreement",
    "1.02": "agreement_terminated",
    "1.03": "bankruptcy",
    "1.04": "mine_safety",
    "1.05": "cybersecurity_incident",
    "2.01": "acquisition_or_disposition",
    "2.02": "earnings",
    "2.03": "debt_obligation",
    "2.04": "debt_acceleration",
    "2.05": "exit_costs",
    "2.06": "impairment",
    "3.01": "listing_notice",
    "3.02": "unregistered_equity_sale",
    "3.03": "holder_rights_modified",
    "4.01": "auditor_change",
    "4.02": "non_reliance",
    "5.01": "change_in_control",
    "5.02": "officer_director_change",
    "5.03": "charter_or_fiscal_year_change",
    "5.04": "benefit_plan_blackout",
    "5.05": "code_of_ethics",
    "5.06": "shell_status_change",
    "5.07": "shareholder_vote",
    "5.08": "director_nominations",
    "6.01": "asset_backed",
    "6.02": "asset_backed",
    "6.03": "asset_backed",
    "6.04": "asset_backed",
    "6.05": "asset_backed",
    "6.06": "asset_backed",
    "7.01": "reg_fd",
    "8.01": "other_event",
}
#: The items numbered before ``NEW_ITEMS``; 9 is told apart by ``REG_FD``.
LEGACY_ITEMS: dict[str, str] = {
    "1": "change_in_control",
    "2": "acquisition_or_disposition",
    "3": "bankruptcy",
    "4": "auditor_change",
    "5": "other_event",
    "6": "officer_director_change",
    "8": "charter_or_fiscal_year_change",
    "10": "code_of_ethics",
    "11": "benefit_plan_blackout",
    "12": "earnings",
}
#: Items that only list the exhibits filed: not events, so not rows.
EXHIBITS = frozenset({"9.01", "7"})
#: The event types an item can have; ``unclassified`` for a number neither list knows.
EVENT_TYPES = frozenset({*ITEMS.values(), *LEGACY_ITEMS.values(), "reg_fd", "unclassified"})
