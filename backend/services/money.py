"""EVN tiered-tariff money calculations for the Money tab."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from providers.evn import EvnTariff

if TYPE_CHECKING:
    from backend.runtime import AppRuntime


Row = dict[str, Any]


def _pricing_at(tariff: EvnTariff, day: date) -> EvnTariff:
    """Tariff snapshot for `day` (SOLAR-P3-0003 coverage hardening).

    A custom schedule whose first entry is newer than `day` has no coverage
    for it and EvnTariff.at() raises; price with the earliest configured
    entry instead so a config gap cannot kill the whole Money tab. The
    default schedule (entry from 0001-01-01) always covers, so default
    behaviour is unchanged.
    """
    try:
        return tariff.at(day)
    except ValueError:
        if not tariff.schedule:
            raise
        return tariff.at(min(entry[0] for entry in tariff.schedule))


def _period_spend(tariff: EvnTariff, kwh: float, start: date, end: date) -> float:
    """period_cost with the same earliest-entry fallback as _pricing_at.

    period_cost resolves at() per quota cut inside [start, end); a period
    starting before the first configured entry falls back to pricing the
    whole period at the earliest entry.
    """
    try:
        return tariff.period_cost(kwh, start, end)
    except ValueError:
        if not tariff.schedule:
            raise
        return tariff.at(min(entry[0] for entry in tariff.schedule)).period_cost(kwh, start, end)


def _period_info(tariff: EvnTariff, start: date, end: date) -> dict:
    """period_info with the same earliest-entry fallback (SOLAR-P3-0003).

    period_info resolves at(end - 1d); a schedule starting after the cycle
    (future-only config) falls back to the earliest entry's snapshot.
    """
    try:
        return tariff.period_info(start, end)
    except ValueError:
        if not tariff.schedule:
            raise
        return tariff.at(min(entry[0] for entry in tariff.schedule)).period_info(start, end)


def cycle_bounds(today: date, start_day: int) -> tuple[date, int, int, date]:
    """Return (cycle_start, days_in_cycle, days_elapsed, cycle_end) of the EVN billing cycle.

    cycle_end is exclusive. start_day is clamped to the length of short months.
    """
    start = min(start_day, calendar.monthrange(today.year, today.month)[1])
    if today.day >= start:
        cycle_start = today.replace(day=start)
    else:
        year, month = (
            (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        )
        cycle_start = today.replace(
            year=year,
            month=month,
            day=min(start_day, calendar.monthrange(year, month)[1]),
        )

    end_year, end_month = (
        (cycle_start.year, cycle_start.month + 1)
        if cycle_start.month < 12
        else (cycle_start.year + 1, 1)
    )
    cycle_end = cycle_start.replace(
        year=end_year,
        month=end_month,
        day=min(start_day, calendar.monthrange(end_year, end_month)[1]),
    )
    return (
        cycle_start,
        max(1, (cycle_end - cycle_start).days),
        max(1, (today - cycle_start).days + 1),
        cycle_end,
    )


def tier_ladder(tariff: EvnTariff, level_kwh: float) -> dict[str, Any]:
    """Current tier for the kWh bought this cycle, plus bounds/prices (VAT incl.) for the UI ladder."""
    tiers = tariff.tiers
    vat = tariff.vat
    level = max(0.0, level_kwh or 0.0)

    current = len(tiers) - 1
    for index, (upto, _price) in enumerate(tiers):
        if upto is None or level < float(upto):
            current = index
            break

    current_price = tiers[current][1] * (1 + vat)
    current_upto = tiers[current][0]
    to_next = next_jump = None
    if current_upto is not None and current + 1 < len(tiers):
        to_next = round(float(current_upto) - level, 1)
        next_jump = round(tiers[current + 1][1] * (1 + vat) - current_price)

    return {
        "index": current,
        "count": len(tiers),
        "level_kwh": round(level, 1),
        "cur_price": round(current_price),
        "to_next_kwh": to_next,
        "next_jump": next_jump,
        "bounds": [tier[0] for tier in tiers],
        "prices": [round(tier[1] * (1 + vat)) for tier in tiers],
    }


def project_cycle_spend(
    cycle_buy: float,
    cycle_cons: float,
    days_in_cycle: int,
    days_elapsed: int,
) -> tuple[float, float, float | None, float | None, str]:
    """Project end-of-cycle (buy, cons, bill_lo, bill_hi, method) by scaling the running totals.

    Only the "flat" method exists until the load forecaster is ported; it has no
    confidence band, so bill_lo/bill_hi are None.
    """
    factor = days_in_cycle / days_elapsed
    return cycle_buy * factor, cycle_cons * factor, None, None, "flat"


def _cycle_start_for(day: date, start_day: int) -> date:
    """First day of the billing cycle containing `day` (start day clamped to short months)."""
    anchor = min(start_day, calendar.monthrange(day.year, day.month)[1])
    if day.day >= anchor:
        return day.replace(day=anchor)
    year, month = (day.year, day.month - 1) if day.month > 1 else (day.year - 1, 12)
    return day.replace(
        year=year,
        month=month,
        day=min(start_day, calendar.monthrange(year, month)[1]),
    )


def _cycle_end_for(cycle_start: date, start_day: int) -> date:
    """Exclusive end of the cycle starting at `cycle_start` (start day clamped to short months)."""
    year, month = (
        (cycle_start.year, cycle_start.month + 1)
        if cycle_start.month < 12
        else (cycle_start.year + 1, 1)
    )
    return cycle_start.replace(
        year=year,
        month=month,
        day=min(start_day, calendar.monthrange(year, month)[1]),
    )


def monthly_savings(
    rows: list[Row],
    tariff: EvnTariff,
    cycle_start_day: int = 1,
) -> tuple[dict[str, dict[str, Any]], float]:
    """Group cons/buy per billing period and sum the savings.

    Tier quotas reset every period, so savings are computed per period, never
    on the grand total. With cycle_start_day=1 (the default) periods are
    calendar months keyed "YYYY-MM" exactly as before; with any other start day
    the grouping follows the real EVN billing cycle [start_day -> start_day)
    and keys are cycle-start ISO dates (SOLAR-P2-0002 — calendar grouping
    misaligned tier resets with the user's actual billing cycle). Every entry
    carries its resolved "start"/"end" bounds so consumers never re-derive them.
    """
    months: dict[str, dict[str, Any]] = {}
    for row in rows:
        if cycle_start_day == 1:
            key = row["day"][:7]
        else:
            key = _cycle_start_for(date.fromisoformat(row["day"]), cycle_start_day).isoformat()
        month = months.setdefault(
            key, {"cons": 0.0, "buy": 0.0, "has": False}
        )
        if row.get("cons") is not None or row.get("buy") is not None:
            month["cons"] += row.get("cons") or 0
            month["buy"] += row.get("buy") or 0
            month["has"] = True

    for key, month in months.items():
        start = (
            date.fromisoformat(key + "-01")
            if cycle_start_day == 1
            else date.fromisoformat(key)
        )
        end = _cycle_end_for(start, cycle_start_day)
        month["start"] = start.isoformat()
        month["end"] = end.isoformat()
        month["saved"] = (
            _period_spend(tariff, month["cons"], start, end)
            - _period_spend(tariff, month["buy"], start, end)
        )
    total_saved = sum(month["saved"] for month in months.values() if month["has"])
    return months, total_saved


def _payback_eta(today: date, months_left: float) -> str | None:
    """Return a calendar date only when the projected payback fits in its range."""
    try:
        return (today + timedelta(days=months_left * 30.44)).isoformat()
    except OverflowError:
        return None


def _covered_days(rows: list[Row], start_iso: str, end_iso: str) -> set[str]:
    """Days of period [start, end) carrying both cons and buy readings."""
    return {
        row["day"]
        for row in rows
        if start_iso <= row["day"] < end_iso
        and row.get("cons") is not None
        and row.get("buy") is not None
    }


def _solar_era_complete(
    rows: list[Row], start_iso: str, end_iso: str, first_day: str
) -> bool:
    """True when every day of period [start, end) from `first_day` on has cons and buy.

    Grid-only days before the commissioning day inside the commissioning period
    are filler and must not disqualify the period; genuine data gaps do.
    """
    start = max(date.fromisoformat(start_iso), date.fromisoformat(first_day))
    end = date.fromisoformat(end_iso)
    covered = _covered_days(rows, start_iso, end_iso)
    day = start
    while day < end:
        if day.isoformat() not in covered:
            return False
        day += timedelta(days=1)
    return True


def payback_block(
    rows: list[Row],
    today: date,
    tariff: EvnTariff,
    months: dict[str, dict[str, Any]],
    total_saved: float,
    without_solar_proj: float,
    bill_proj: float,
    invest_total: float,
) -> dict[str, Any] | None:
    """Payback progress, or None when no investment amount is configured.

    The pace is the average saving of months from the first day solar
    self-consumption is observed on whose solar-era days are fully covered by
    data. Earlier months are pre-commissioning grid data (cons == buy, ~0
    saved) and gapped months understate the steady-state pace; averaging them
    in stretches the payback ETA (SOLAR-P1-0001). Without any finished month it
    falls back to this cycle's projection, then total / months.
    """
    if invest_total <= 0:
        return None

    recovered = total_saved
    remaining = max(0.0, invest_total - recovered)
    today_iso = today.isoformat()
    selfuse_days = [
        row["day"]
        for row in rows
        if row.get("cons") is not None and (row.get("cons") or 0) > (row.get("buy") or 0)
    ]
    first_selfuse_day = min(selfuse_days) if selfuse_days else None
    # The "solar era" of the data: periods on/after the first self-consuming day.
    post_commission = {
        key: month
        for key, month in months.items()
        if month["has"] and first_selfuse_day is not None and key >= first_selfuse_day[:7]
    }
    done_savings = []
    for key, month in post_commission.items():
        if month["end"] > today_iso:
            continue  # period (calendar month or billing cycle) still running
        if first_selfuse_day and _solar_era_complete(
            rows, month["start"], month["end"], first_selfuse_day
        ):
            done_savings.append(month["saved"])
    data_months = len(post_commission)

    if done_savings:
        avg_month = sum(done_savings) / len(done_savings)
    elif without_solar_proj - bill_proj > 0:
        avg_month = without_solar_proj - bill_proj
    else:
        avg_month = total_saved / data_months if data_months else 0.0

    months_left = eta = None
    if remaining <= 0:
        months_left = 0.0
    elif avg_month > 0:
        months_left = remaining / avg_month
        eta = _payback_eta(today, months_left)

    # Forward scenarios hold today's tariff/VAT fixed; historical recovery stays dated.
    active = _pricing_at(tariff, today)
    completed = []
    for key, month in months.items():
        if key not in post_commission:
            continue
        if (
            month["end"] <= today_iso
            and first_selfuse_day
            and _solar_era_complete(rows, month["start"], month["end"], first_selfuse_day)
        ):
            completed.append(active.savings(month["cons"], month["buy"]))
    scenarios = []
    for name, rate in [("completed_months_at_current_tariff", sum(completed)/len(completed) if completed else 0),
                       ("current_cycle_pace", without_solar_proj - bill_proj)]:
        if rate > 0 and remaining > 0:
            scenario_eta = _payback_eta(today, remaining / rate)
            if scenario_eta is not None:
                scenarios.append({
                    "method": name, "monthly_savings": round(rate), "eta": scenario_eta,
                })

    return {
        "scenarios": scenarios,
        "scenario_note": "Current tariff/VAT held fixed; excludes future maintenance and equipment replacement. Scenarios are not a confidence interval.",
        "invest": round(invest_total),
        "recovered": round(recovered),
        "remaining": round(remaining),
        "pct": round(recovered / invest_total * 100, 1),
        "avg_month": round(avg_month),
        "months_left": None if months_left is None else round(months_left, 1),
        "eta": eta,
        # First day solar self-consumption is observed, not the data-window start:
        # pre-commissioning grid rows would otherwise mislabel the commissioning date.
        "commissioned": first_selfuse_day or (rows[0]["day"] if rows else None),
        "data_months": data_months,
        # Less than a full year (incl. rainy season) -> the estimate is optimistic.
        "low_confidence": data_months < 12,
        "done": remaining <= 0,
    }


def compute_money(
    rows: list[Row],
    tariff: EvnTariff,
    start_day: int,
    today: date,
    currency: str = "VND",
    invest_total: float = 0.0,
) -> dict[str, Any]:
    """Savings today / this cycle / all-time, projected EVN bill, tier ladder and payback."""
    cycle_start, days_in_cycle, days_elapsed, cycle_end = cycle_bounds(today, start_day)
    cycle_start_iso, today_iso = cycle_start.isoformat(), today.isoformat()
    cycle_rows = [row for row in rows if cycle_start_iso <= row["day"] <= today_iso]
    cycle_buy = sum(row.get("buy") or 0 for row in cycle_rows)
    cycle_cons = sum(row.get("cons") or 0 for row in cycle_rows)

    proj_buy, proj_cons, bill_lo, bill_hi, proj_method = project_cycle_spend(
        cycle_buy, cycle_cons, days_in_cycle, days_elapsed
    )
    bill_now = _period_spend(tariff, cycle_buy, cycle_start, cycle_end)
    bill_proj = _period_spend(tariff, proj_buy, cycle_start, cycle_end)
    without_solar_now = _period_spend(tariff, cycle_cons, cycle_start, cycle_end)
    without_solar_proj = _period_spend(tariff, proj_cons, cycle_start, cycle_end)
    active = _pricing_at(tariff, today)
    marginal_cons = active.marginal(cycle_cons or proj_cons or 1)
    marginal_buy = active.marginal(cycle_buy or proj_buy or 1)

    today_row = next((row for row in rows if row["day"] == today_iso), None)
    today_saved = today_selfuse = None
    if today_row and today_row.get("cons") is not None:
        selfuse = max(0.0, (today_row.get("cons") or 0) - (today_row.get("buy") or 0))
        today_selfuse = round(selfuse, 1)
        today_saved = round(without_solar_now - _period_spend(tariff, max(0, cycle_cons - selfuse), cycle_start, cycle_end))

    months, total_saved = monthly_savings(rows, tariff, start_day)

    # Previous cycle cut at the same number of elapsed days, so day N is compared with day N.
    # When the previous cycle is shorter than the current elapsed days (month-length
    # transition), the cut clamps to the previous cycle's last day; `days` then reports
    # the REAL window length, not days_elapsed (SOLAR-P3-0004).
    prev_start, _, _, prev_end = cycle_bounds(cycle_start - timedelta(days=1), start_day)
    prev_cut = prev_start + timedelta(days=days_elapsed - 1)
    if prev_cut >= prev_end:
        prev_cut = prev_end - timedelta(days=1)
    prev_start_iso, prev_cut_iso = prev_start.isoformat(), prev_cut.isoformat()
    prev_rows = [row for row in rows if prev_start_iso <= row["day"] <= prev_cut_iso]
    prev_buy = sum(row.get("buy") or 0 for row in prev_rows)
    prev_bill = _period_spend(tariff, prev_buy, prev_start, prev_end)

    return {
        "currency": currency,
        "marginal_cons": round(marginal_cons),
        "marginal_buy": round(marginal_buy),
        "tariff": _period_info(tariff, cycle_start, cycle_end),
        "tier": tier_ladder(active, cycle_buy),
        "projected_tier": tier_ladder(_pricing_at(tariff, cycle_end - timedelta(days=1)), proj_buy),
        "prev_cycle": {
            "start": prev_start_iso,
            "days": (prev_cut - prev_start).days + 1,
            "has": any(row.get("buy") is not None for row in prev_rows),
            "buy_kwh": round(prev_buy, 1),
            "bill": round(prev_bill),
            "buy_delta_pct": (
                round((cycle_buy - prev_buy) / prev_buy * 100) if prev_buy else None
            ),
            "bill_delta": round(bill_now - prev_bill),
        },
        "today": {"saved": today_saved, "selfuse_kwh": today_selfuse},
        "cycle": {
            "start": cycle_start_iso,
            "end": cycle_end.isoformat(),
            "days_elapsed": days_elapsed,
            "days_in_cycle": days_in_cycle,
            "buy_kwh": round(cycle_buy, 1),
            "cons_kwh": round(cycle_cons, 1),
            "bill_now": round(bill_now),
            "saved_now": round(without_solar_now - bill_now),
            "proj_buy_kwh": round(proj_buy),
            "proj_cons_kwh": round(proj_cons),
            "bill_proj": round(bill_proj),
            "without_solar_proj": round(without_solar_proj),
            "saved_proj": round(without_solar_proj - bill_proj),
            "bill_proj_lo": None if bill_lo is None else round(bill_lo),
            "bill_proj_hi": None if bill_hi is None else round(bill_hi),
            "proj_method": proj_method,
        },
        "total": {
            "saved": round(total_saved),
            "months": sum(1 for month in months.values() if month["has"]),
        },
        "payback": payback_block(
            rows,
            today,
            tariff,
            months,
            total_saved,
            without_solar_proj,
            bill_proj,
            invest_total,
        ),
    }


def _bill_period(cycle: str, start_day: int) -> tuple[date, date]:
    """(start, end) of the billing cycle a portal bill label 'YYYY-MM' refers to.

    Convention (same as providers/report.py): the label is the calendar month of
    the cycle START, so the period is [anchor(month) -> anchor(month+1)) with the
    anchor clamped to short months. With start_day=1 the period is the calendar
    month itself.
    """
    start = date(int(cycle[:4]), int(cycle[5:7]), 1)
    start = start.replace(
        day=min(start_day, calendar.monthrange(start.year, start.month)[1])
    )
    return start, _cycle_end_for(start, start_day)


def _bill_closed(cycle: str, today: date, start_day: int) -> bool:
    """True when the cycle period of `cycle` has fully elapsed as of `today`.

    With start_day=1 this is the original string comparison (no parsing, byte-identical
    behaviour); otherwise the resolved period end is compared against today (SOLAR-P2-0002).
    """
    if start_day == 1:
        return cycle < today.strftime("%Y-%m")
    try:
        return _bill_period(cycle, start_day)[1] <= today
    except ValueError:
        return False


def evn_bill_history(
    bills: list[Row],
    today: date,
    limit: int = 13,
    cycle_start_day: int = 1,
) -> list[dict[str, Any]]:
    """Real EVN bills of the latest closed cycles, oldest first.

    13 cycles by default so the latest bill can be compared with the same month last year.
    Bill labels map to billing cycles via _bill_period; behaviour is unchanged
    for cycle_start_day=1 users (SOLAR-P2-0002).
    """
    closed = [
        {"cycle": bill["cycle"], "amount": round(bill["amount"])}
        for bill in bills
        if bill.get("amount") is not None
        and _bill_closed(bill["cycle"], today, cycle_start_day)
    ]
    return closed[-limit:]


def evn_bill_block(
    bills: list[Row],
    rows: list[Row],
    tariff: EvnTariff,
    today: date,
    cycle_start_day: int = 1,
) -> dict[str, Any] | None:
    """Real EVN bill of the latest closed cycle, compared with the dashboard estimate.

    The estimate covers the same billing-cycle period the bill refers to (see
    _bill_period); with cycle_start_day=1 that is the calendar month, so default
    behaviour is unchanged (SOLAR-P2-0002).
    est_reliable is False when the cycle misses its first day or more than one day
    of data (e.g. the commissioning month); the UI then hides the diff badge.
    """
    closed = [
        bill
        for bill in bills
        if bill.get("amount") is not None
        and _bill_closed(bill["cycle"], today, cycle_start_day)
    ]
    if not closed:
        return None

    bill = closed[-1]
    cycle = bill["cycle"]
    start, end = _bill_period(cycle, cycle_start_day)
    start_iso, end_iso = start.isoformat(), end.isoformat()
    period_rows = [row for row in rows if start_iso <= row["day"] < end_iso]
    buy_days = [row for row in period_rows if row.get("buy") is not None]
    cycle_buy = sum(row.get("buy") or 0 for row in buy_days)
    days_in_period = (end - start).days
    has_first_day = any(
        row["day"] == start_iso and row.get("buy") is not None
        for row in period_rows
    )
    est_reliable = has_first_day and len(buy_days) >= days_in_period - 1
    est_amount = _period_spend(tariff, cycle_buy, start, end) if buy_days else None

    diff_pct = None
    if est_reliable and est_amount and bill.get("amount"):
        diff_pct = round((bill["amount"] - est_amount) / est_amount * 100, 1)

    return {
        "cycle": cycle,
        "amount": round(bill["amount"]),
        "kwh": round(bill["kwh"], 1) if bill.get("kwh") is not None else None,
        "paid_date": bill.get("paid_date"),
        "est_amount": round(est_amount) if est_amount is not None else None,
        "diff_pct": diff_pct,
        "est_reliable": est_reliable,
    }


def build_money(runtime: "AppRuntime", today: date) -> dict[str, Any]:
    """The /api/money payload: compute_money plus the real EVN bill blocks."""
    evn_config = runtime.config.get("evn") or {}
    investment = runtime.config.get("investment") or {}
    # Cumulative labels (Total savings, payback.recovered/pct) must span the whole
    # history: a fixed 400-day window undercounted stores older than that and the
    # displayed total plateaued as the window slid (SOLAR-P2-0001). Cycle/today
    # math filters rows by date anyway, so only the all-time aggregates change.
    # Same all-time idiom as the assistant's cycle report.
    rows = runtime.store.daily_full(max(400, runtime.store.daily_count()))

    start_day = int(evn_config.get("cycle_start_day", 1))
    result = compute_money(
        rows,
        runtime.tariff,
        start_day,
        today,
        currency=runtime.config.get("currency") or "VND",
        invest_total=float(investment.get("total_vnd") or 0),
    )
    try:
        bills = runtime.store.evn_bills_all()
    except Exception:
        bills = []
    evn_bill = evn_bill_block(bills, rows, runtime.tariff, today, start_day)
    if evn_bill:
        result["evn_bill"] = evn_bill
    result["evn_history"] = evn_bill_history(bills, today, cycle_start_day=start_day)
    try:
        result["solar_start"] = runtime.store.first_generation_day()
    except Exception:
        result["solar_start"] = rows[0]["day"] if rows else None
    return result
