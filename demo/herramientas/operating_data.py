"""Capture, settlement, accounts payable and marketing activity in the shared simulation."""
from collections import defaultdict
from datetime import date, timedelta
from random import Random

from simulation import CUTS, END, START, days, fx_at, iso, local, merchandise_minor, parse, usd


FEE_FIELDS = ("processor_fee_minor", "fx_fee_minor", "referral_minor", "fulfillment_fee_minor")


def bank_day_after(day, n):
    while n:
        day += timedelta(days=1)
        if day.weekday() < 5:
            n -= 1
    return day


def settlement_date(order, at):
    day = parse(at).date()
    if order["channel"] == "shopify":
        return bank_day_after(day, 3 if order["market"] == "US" else 4)
    # Simulated account calendar with fixed two-week settlement cycles.
    anchor = date(2024, 11, 8) if order["market"] == "US" else date(2024, 11, 15)
    offset = (day + timedelta(days=3) - anchor).days
    return anchor + timedelta(days=14 * ((offset + 13) // 14))


def settlements(world):
    orders = {order["id"]: order for order in world["orders"]}
    buckets = defaultdict(list)
    events = []

    def record(order, at, known, refund=None):
        currency = "USD" if order["channel"] == "shopify" else order["currency"]
        fx = refund["fx_mxn_per_usd"] if refund else order["fx_mxn_per_usd"]

        def amount(value):
            return usd(value, order["currency"], fx) if currency == "USD" else value

        merchandise = amount(-refund["amount_minor"] if refund else merchandise_minor(order["lines"]))
        shipping = 0 if refund else amount(order["shipping_minor"])
        fees = {key: 0 if refund else amount(order[key]) for key in FEE_FIELDS}
        if refund and order["channel"] == "amazon":
            fees["referral_minor"] = -round(abs(merchandise) * .12)
        deadline = max(settlement_date(order, at), bank_day_after(parse(known).date(), 1))
        event = dict(id=str(26000000000 + len(events) + 1), order_id=order["id"],
                     refund_id=refund["id"] if refund else None, source=order["channel"], account=order["account"],
                     market=order["market"], currency=currency, at=at, known_at=known, payout_id=None,
                     payout_expected_at=iso(deadline, 15), event_type="refund" if refund else "charge",
                     order_currency=order["currency"], gross_minor=merchandise, shipping_minor=shipping,
                     fx_mxn_per_usd=fx, net_minor=merchandise + shipping - sum(fees.values()), **fees)
        events.append(event)
        buckets[order["account"], currency, deadline].append(event)

    for order in world["orders"]:
        if order["status"] == "paid":
            record(order, order["at"], order["known_at"])
    for refund in world["refunds"]:
        record(orders[refund["order_id"]], refund["at"], refund["known_at"], refund)
    payouts = []
    debit_carry = defaultdict(list)
    for (account, currency, day), group in sorted(buckets.items()):
        at = iso(day, 15)
        key = account, currency
        group = debit_carry.pop(key, []) + group
        total = sum(event["net_minor"] for event in group)
        if total <= 0:
            debit_carry[key] = group
            continue
        for event in group:
            event["payout_expected_at"] = at
        if at > CUTS[-1]:
            continue
        identifier = str(84000000000 + len(payouts) + 1)
        for event in group:
            event["payout_id"] = identifier
        first = group[0]
        payouts.append(dict(id=identifier, source=first["source"], account=account, currency=currency,
                            market=first["market"] if first["source"] == "amazon" else "US", at=at,
                            known_at=at, amount_minor=total, fx_mxn_per_usd=fx_at(day)))
    return events, payouts


def advertising(world, rng):
    matched = defaultdict(lambda: [0, 0])
    for order in world["orders"]:
        if order["campaign_id"] and order["status"] == "paid":
            key = order["campaign_id"], order["at"][:10]
            matched[key][0] += 1
            matched[key][1] += merchandise_minor(order["lines"])
    result = []
    for campaign in world["campaigns"]:
        for day in days():
            date_key = day.isoformat()
            if not campaign["start_date"] <= date_key <= campaign["end_date"]:
                continue
            # Insight rows for the current day are explicitly partial.
            known_at = CUTS[0] if day == END else iso(day, 23, 59, 59)
            fx = fx_at(day)
            orders, revenue = matched[campaign["id"], date_key]
            rate = 2.9 if campaign["promo_id"] else 1
            if campaign["source"] == "meta" and campaign["promo_id"] == "BF-MX-2026-SHOPIFY":
                rate = 5.2
            budget = round((2700 if campaign["source"] == "meta" else 1550) * rate * rng.uniform(.62, 1.44))
            if day == END:
                budget = round(budget * .6)
                orders = len([o for o in world["orders"] if o["campaign_id"] == campaign["id"]
                              and o["status"] == "paid" and f"{date_key}T" in o["at"] and o["at"] <= known_at])
                revenue = sum(merchandise_minor(o["lines"]) for o in world["orders"]
                              if o["campaign_id"] == campaign["id"] and o["status"] == "paid"
                              and f"{date_key}T" in o["at"] and o["at"] <= known_at)
            clicks = max(orders + 2, round(budget / rng.uniform(60, 116)))
            impressions = round(clicks / rng.uniform(.014, .057))
            reported = min(clicks, max(orders + rng.choice((-1, 0, 0, 1, 1, 2)), 0))
            reported_revenue = (round(revenue * reported / orders * rng.uniform(.93, 1.09)) if orders
                                else local(reported * rng.randint(3800, 8500), campaign["currency"], fx))
            result.append(dict(campaign_id=campaign["id"], source=campaign["source"], account=campaign["account"],
                               market=campaign["market"], currency=campaign["currency"], date=date_key,
                               known_at=known_at, spend_minor=local(budget, campaign["currency"], fx),
                               impressions=impressions, clicks=clicks, reported_purchases=reported,
                               reported_revenue_minor=reported_revenue, matched_orders=orders,
                               matched_revenue_minor=revenue))
    return result


def payable_bills(world):
    bills = []
    purchases = {po["id"]: po for po in world["purchase_orders"]}

    def bill(supplier, kind, ref, date_effective, known, amount, terms):
        due = date_effective + timedelta(days=terms)
        desired = bank_day_after(due - timedelta(days=1), 1)
        scheduled_at = iso(desired, 17)
        paid = scheduled_at if scheduled_at <= CUTS[-1] else None
        bills.append(dict(id=f"BILL-{len(bills) + 1:05}", supplier_id=supplier, kind=kind,
                          ref=ref, date=str(date_effective), known_at=known, due_date=str(due),
                          amount_usd_cents=amount, paid_at=paid))

    for receipt in world["receipts"]:
        po = purchases[receipt["purchase_id"]]
        day = parse(receipt["at"]).date()
        bill(po["supplier_id"], "inventory", receipt["id"], day, receipt["known_at"],
             receipt["qty"] * receipt["unit_cost_usd_cents"], po["terms_days"])

    freight = defaultdict(list)
    for row in shipping_invoices(world):
        freight[row["known_at"][:10], row["known_at"] > CUTS[0]].append(row)
    for (key, after_snapshot), rows in sorted(freight.items()):
        day = date.fromisoformat(key)
        suffix = "-DELTA" if after_snapshot else ""
        bill("SUP-3PL-US", "3pl", f"CARRIER-{key}{suffix}", day, max(row["known_at"] for row in rows),
             sum(row["amount_usd_cents"] for row in rows), 16)

    marketing = defaultdict(int)
    for entry in world["ad_insights"]:
        key = entry["date"][:7], entry["source"]
        fx = fx_at(date.fromisoformat(entry["date"]))
        marketing[key] += usd(entry["spend_minor"], entry["currency"], fx)
    for (month, source), amount in sorted(marketing.items()):
        first = date.fromisoformat(month + "-01")
        last_day = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        day = min(last_day, END)
        bill("SUP-" + source.upper(), "marketing", f"{source.upper()}-{month}", day,
             iso(day, 13, 45) if day == END else iso(day, 23, 59), amount, 20)

    for day in days():
        if day.day in (1, 15):
            amount = 1_075_000 + int((day - START).days * 130)
            bill("SUP-OPERATIONS", "operating", f"OPS-{day}", day, iso(day, 10), amount, 7)

    bill("SUP-3PL-US", "3pl", "CARRIER-PEAK-DEMO", date(2026, 11, 18),
         "2026-11-23T16:30:00Z", 182400, 7)
    world["demo_bill_id"] = bills[-1]["id"]
    return bills


AUDIT_3PL_START = "2026-11-01"
AUDIT_3PL_END = "2026-11-12"
AUDIT_3PL_PRODUCT = "P-02"
AUDIT_3PL_OVERSIZE_CENTS = 420
AUDIT_3PL_CANCELLED_PICK_CENTS = 250


def shipping_invoices(world):
    by_id = {variant["id"]: variant for variant in world["variants"]}
    for order in world["orders"]:
        if order["channel"] != "shopify":
            continue
        if order["status"] == "cancelled" and order["route_id"] == "SHOP-US" and AUDIT_3PL_START <= order["at"][:10] <= AUDIT_3PL_END:
            day = parse(order["at"]).date()
            known_at = iso(day + timedelta(days=2), 11)
            if known_at <= CUTS[0]:
                yield dict(invoice_line_id="CAN-" + order["id"].rsplit("/", 1)[-1], order_id=order["id"],
                           shipment_id="", route_id=order["route_id"],
                           occurred_at=order["at"], known_at=known_at, currency="USD",
                           amount_usd_cents=AUDIT_3PL_CANCELLED_PICK_CENTS, fee_type="cancelled_order_pick_fee")
            continue
        if not order["ship_at"] or order["ship_at"] > CUTS[-1]:
            continue
        ship = parse(order["ship_at"])
        day = ship.date()
        known_at = iso(day + timedelta(days=2), 11)
        if known_at <= CUTS[-1]:
            yield dict(invoice_line_id="SHC-" + order["shipment_id"][5:], order_id=order["id"],
                       shipment_id=order["shipment_id"], route_id=order["route_id"],
                       occurred_at=order["ship_at"], known_at=known_at, currency="USD",
                       amount_usd_cents=order["shipping_cost_usd_cents"], fee_type="outbound_freight")
            if (order["route_id"] == "SHOP-US" and AUDIT_3PL_START <= order["ship_at"][:10] <= AUDIT_3PL_END
                    and any(by_id[line["variant_id"]]["product_id"] == AUDIT_3PL_PRODUCT for line in order["lines"])):
                yield dict(invoice_line_id="OVS-" + order["shipment_id"][5:], order_id=order["id"],
                           shipment_id=order["shipment_id"], route_id=order["route_id"],
                           occurred_at=order["ship_at"], known_at=known_at, currency="USD",
                           amount_usd_cents=AUDIT_3PL_OVERSIZE_CENTS, fee_type="oversize_weight_surcharge")
    for refund in world["refunds"]:
        if refund["return_cost_usd_cents"]:
            yield dict(invoice_line_id="RET-" + refund["id"].rsplit("/", 1)[-1], order_id=refund["order_id"],
                       shipment_id="", route_id="", occurred_at=refund["returned_at"], known_at=refund["known_at"],
                       currency="USD", amount_usd_cents=refund["return_cost_usd_cents"], fee_type="return_freight")


def enrich(world, seed):
    world["payment_events"], world["payouts"] = settlements(world)
    world["ad_insights"] = advertising(world, Random(seed + 550))
    world["bills"] = payable_bills(world)
