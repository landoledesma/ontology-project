"""Deterministic shared operation for the Taller Brumaveta source extracts."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from heapq import heappop, heappush
from itertools import count
from math import sin
from random import Random

BRAND = "Taller Brumaveta"
START = date(2024, 11, 1)
CUTS = ("2026-11-23T14:00:00Z", "2026-11-23T18:30:00Z")
END = date.fromisoformat(CUTS[1][:10])
SEED = 481126
HERO, AGED = "V-001", "V-076"
HERO_PO = "PO-DEMO-20261116"
ROUTES = (
    ("SHOP-US", "shopify", "US", "shopify-us", "3PL-US", 20250, ""),
    ("SHOP-MX", "shopify", "MX", "shopify-us", "3PL-US", 9000, ""),
    ("AMZ-US", "amazon", "US", "amazon-us", "FBA-US", 11250, "ATVPDKIKX0DER"),
    ("AMZ-MX-REMOTE", "amazon", "MX", "amazon-mx", "FBA-US", 4500, "A1AM78C64UM0Y8"),
)
EVENTS = {
    2024: ((11, 15, 4), (11, 29, 4)),
    2025: ((11, 13, 5), (11, 28, 4)),
    2026: ((11, 13, 5), (11, 27, 4)),
}


def iso(day, hour=0, minute=0, second=0):
    return stamp(datetime.combine(day, time(hour, minute, second), timezone.utc))


def parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def days():
    return [START + timedelta(days=i) for i in range((END - START).days + 1)]


def fx_at(day):
    n = (day - START).days
    return round(19.87 - .0017 * n + .68 * sin(n / 73) + .12 * sin(n / 6.5), 4)


def usd(cents, currency, fx):
    return round(cents / fx) if currency == "MXN" else cents


def local(cents, currency, fx):
    return round(cents * fx) if currency == "MXN" else cents


def event_for(day, market):
    month, number, length = EVENTS[day.year][market == "US"]
    start = date(day.year, month, number)
    if start <= day < start + timedelta(days=length):
        return "BF" if market == "US" else "BF-MX"
    return None


def build_catalog(rng):
    families = ("Pulsera Órbita", "Collar Albor", "Aretes Niebla", "Anillo Umbral", "Pulsera Brasa",
                "Collar Luz de Sal", "Aretes Ladera", "Anillo Cauce", "Pulsera Sendero", "Collar Ocaso",
                "Aretes Rocío", "Anillo Duna", "Pulsera Trama", "Collar Orilla", "Aretes Balcón",
                "Anillo Vigía", "Pulsera Guijarro", "Collar Alba Fría", "Aretes Ceniza", "Anillo Alero")
    options = ("Plata / S", "Plata / M", "Dorado / S", "Dorado / M")
    catalog = []
    for i in range(1, 81):
        product, option = divmod(i - 1, 4)
        price = 4500 if i == 1 else rng.choice((3900, 4500, 5200, 5800, 6400, 7200, 8500)) + 500 * (option // 2)
        catalog.append(dict(
            id=f"V-{i:03}", sku=f"BRV-{i:03}", product_id=f"P-{product + 1:02}",
            title=families[product], variant_title=options[option],
            category=("pulseras", "collares", "aretes", "anillos")[product % 4],
            cost_usd_cents=round(price * rng.uniform(.27, .38)), price_usd_cents=price,
            weight_g=rng.randrange(12, 63), launch_date=str(START), amazon_mx=i <= 12 or i % 7 not in (0, 5),
            shopify_id=f"gid://shopify/ProductVariant/{41000000000 + i}",
            inventory_item_id=f"gid://shopify/InventoryItem/{51000000000 + i}",
            seller_sku=f"BRV-{i:03}", asin=f"B0BRV{i:05}", fnsku=f"X0BRV{i:05}",
        ))
    return catalog


def commercial_calendar(catalog):
    campaigns, promotions = [], []

    def add_campaign(platform, market, name, first, last, variants, promotion=None):
        campaigns.append(dict(id=str(93850010000 + len(campaigns)), source=platform,
                              account=f"{platform}-{market.lower()}", market=market,
                              currency="MXN" if market == "MX" else "USD", name=name,
                              start_date=str(first), end_date=str(last), variant_ids=variants, promo_id=promotion))

    for market in ("US", "MX"):
        for platform in ("meta", "google"):
            add_campaign(platform, market, f"{market} | marca", START, END, [])
            add_campaign(platform, market, f"{market} | pulseras", START, END, [v["id"] for v in catalog[:12]])
        for year, windows in EVENTS.items():
            month, number, length = windows[market == "US"]
            first = date(year, month, number)
            last = first + timedelta(days=length - 1)
            code = "BF" if market == "US" else "BF-MX"
            for channel in ("shopify", "amazon"):
                promo = f"{code}-{year}-{channel.upper()}"
                variants = [v["id"] for v in catalog[:16] if channel != "amazon" or market != "MX" or v["amazon_mx"]]
                bps = 1000 if channel == "amazon" else 2300 if year == 2026 and market == "MX" else 1500
                for vid in variants:
                    promotions.append(dict(promotion_id=promo, name="Black Friday" if market == "US" else "Buen Fin",
                                           channel=channel, destination_country=market, variant_id=vid,
                                           start_at=iso(first), end_at=iso(last + timedelta(days=1)),
                                           discount_bps=bps, approved_at=iso(first - timedelta(days=14), 17)))
                if channel == "shopify":
                    for platform in ("meta", "google"):
                        add_campaign(platform, market, f"{market} | {code} {year}", first, last, variants, promo)
    return campaigns, promotions


class Operation:
    def __init__(self, seed):
        self.rng = Random(seed)
        self.catalog = build_catalog(self.rng)
        self.by_id = {v["id"]: v for v in self.catalog}
        self.campaigns, self.promotions = commercial_calendar(self.catalog)
        self.deals = {(p["promotion_id"], p["variant_id"]): p["discount_bps"] for p in self.promotions}
        self.orders, self.refunds, self.purchase_orders, self.receipts = [], [], [], []
        self.movements, self.snapshots = [], []
        self.stock = {}
        self.on_order, self.pending, self.sequence = Counter(), [], count()
        self.opening_inventory = 0
        for pool in ("3PL-US", "FBA-US"):
            for variant in self.catalog:
                vid = variant["id"]
                n = int(vid[2:])
                opening = (290 if pool == "3PL-US" else 240) if vid == AGED else 75 + 80 - n + self.rng.randint(0, 24)
                self.stock[pool, vid] = [0, 0]
                self.move(iso(START), pool, vid, "opening", opening, 0, "OPENING")
                self.opening_inventory += opening * variant["cost_usd_cents"]

    def move(self, at, pool, vid, kind, physical, reserved, ref):
        state = self.stock[pool, vid]
        state[0] += physical
        state[1] += reserved
        if not 0 <= state[1] <= state[0]:
            raise ValueError(f"Inconsistent stock {pool}/{vid} at {at}: {state}")
        self.movements.append(dict(movement_id=f"MV-{len(self.movements) + 1:07}", occurred_at=at,
                                   known_at=at, pool_id=pool, variant_id=vid, movement_type=kind,
                                   on_hand_delta=physical, committed_delta=reserved, reference_id=ref))

    def available(self, pool, vid):
        on_hand, committed = self.stock[pool, vid]
        return on_hand - committed

    def queue(self, at, kind, value):
        heappush(self.pending, (at, next(self.sequence), kind, value))

    def flush(self, through):
        while self.pending and self.pending[0][0] <= through:
            at, _, kind, value = heappop(self.pending)
            if kind == "ship":
                for line in value["lines"]:
                    self.move(at, value["pool"], line["variant_id"], "shipment", -line["qty"], -line["qty"], line["id"])
            elif kind == "return":
                pool, vid, qty, rid = value
                self.move(at, pool, vid, "sellable_return", qty, 0, rid)
            else:
                po, qty = value
                pool, vid = po["pool"], po["variant_id"]
                self.on_order[pool, vid] -= qty
                receipt = f"R-{len(self.receipts) + 1:05}"
                self.move(at, pool, vid, "purchase_receipt", qty, 0, receipt)
                self.receipts.append(dict(id=receipt, purchase_id=po["id"], pool=pool, variant_id=vid,
                                          qty=qty, at=at, known_at=at, unit_cost_usd_cents=po["unit_cost_usd_cents"]))

    def purchase(self, at, pool, vid, qty, eta, hero=False):
        index = len(self.purchase_orders) + 1
        po = dict(id=HERO_PO if hero else f"PO-{index:05}", pool=pool, variant_id=vid,
                  supplier_id=("SUP-ARCO", "SUP-FILO", "SUP-TRAMA")[int(vid[2:]) % 3],
                  qty=qty, ordered_at=at, eta_at=eta, known_at=at, terms_days=30,
                  unit_cost_usd_cents=self.by_id[vid]["cost_usd_cents"], revisions=[])
        self.purchase_orders.append(po)
        self.on_order[pool, vid] += qty
        if hero:
            po["revisions"].append(("2026-11-23T16:00:00Z", "2026-12-03T10:00:00Z"))
        elif index % 17 == 0:
            delayed = stamp(parse(eta) + timedelta(days=4))
            po["revisions"].append((stamp(parse(eta) - timedelta(days=3)), delayed))
            self.queue(eta, "receipt", (po, qty // 2))
            self.queue(delayed, "receipt", (po, qty - qty // 2))
        else:
            self.queue(eta, "receipt", (po, qty))

    def reorder(self, day, at):
        if day.weekday() not in (0, 3):
            return
        for pool, vid in self.stock:
            if vid == AGED or (vid == HERO and pool == "FBA-US" and day >= date(2026, 11, 4)):
                continue
            rank = int(vid[2:])
            target = (205 if rank <= 8 else 116 if rank <= 20 else 68) + (30 if pool == "3PL-US" else 0)
            projected = self.available(pool, vid) + self.on_order[pool, vid]
            if projected <= target * .48:
                eta = iso(day + timedelta(days=self.rng.randint(11, 27)), 10)
                self.purchase(at, pool, vid, ((target - projected + 11) // 12) * 12, eta)

    def requests(self, dates):
        requests = defaultdict(list)
        for route in ROUTES:
            market, target = route[2], route[5]
            weights = [self.request_weight(day, market, len(dates)) for day in dates]
            for day in self.rng.choices(dates, weights=weights, k=target):
                hour = self.rng.choices(range(24), weights=(3, 2, 2, 2, 2, 2, 2, 2, 3, 4, 4, 5,
                                                           6, 7, 9, 9, 8, 9, 9, 10, 10, 9, 8, 5))[0]
                at = iso(day, hour, self.rng.randrange(60), self.rng.randrange(60))
                if at > CUTS[1]:
                    continue
                requests[day].append((at, route))
        return requests

    @staticmethod
    def request_weight(day, market, history_days):
        event = event_for(day, market)
        peak = 4.35 if event else 1
        if event == "BF-MX" and day.year == 2026:
            peak *= 1.24
        season = 1.22 if day.month in (11, 12) else 1
        weekday = 1.12 if day.weekday() in (4, 5) else .92
        trend = 1 + .20 * (day - START).days / history_days
        return peak * season * weekday * trend

    def lines(self, route_id, pool, promo, reseller, currency, fx):
        options = [v for v in self.catalog if route_id != "AMZ-MX-REMOTE" or v["amazon_mx"]]
        weights = []
        for option in options:
            vid = option["id"]
            weight = int(vid[2:]) ** -.69
            if vid == AGED:
                weight *= .012
            if (promo, vid) in self.deals:
                weight *= 2.1
            weights.append(weight)
        units = self.rng.randint(10, 34) if reseller else self.rng.choices((1, 2, 3, 4), (64, 25, 9, 2))[0]
        desired = Counter(self.rng.choices([v["id"] for v in options], weights=weights, k=units))
        lines = []
        for vid, quantity in desired.items():
            qty = min(quantity, self.available(pool, vid))
            if qty == 0:
                continue
            price = local(self.by_id[vid]["price_usd_cents"] + (200 if route_id == "AMZ-MX-REMOTE" else 0),
                          currency, fx_at(START))
            if currency == "MXN":
                price = ((price + 500) // 1000) * 1000 - 100
            deal = self.deals.get((promo, vid), 0)
            discount = round(price * qty * max(deal, 1850 if reseller else 0) / 10000)
            lines.append(dict(variant_id=vid, qty=qty, unit_price_minor=price,
                              discount_minor=discount, promo_id=promo if deal else None))
        return lines

    def place(self, at, route):
        route_id, channel, market, account, pool, _, marketplace = route
        day = parse(at).date()
        currency, fx = ("MXN" if market == "MX" else "USD"), fx_at(day)
        reseller = route_id == "SHOP-MX" and self.rng.random() < .019
        segment = "reseller" if reseller else "retail" if self.rng.random() > .12 else "unknown"
        event = event_for(day, market)
        promo = f"{event}-{day.year}-{channel.upper()}" if event else None
        lines = self.lines(route_id, pool, promo, reseller, currency, fx)
        if not lines:
            return
        sequence = len(self.orders) + 1
        oid = (f"gid://shopify/Order/{61000000000 + sequence}" if channel == "shopify"
               else f"11{1 if market == 'US' else 2}-{6000000 + sequence:07}-{2000000 + sequence:07}")
        for i, line in enumerate(lines, 1):
            key = 71000000000 + sequence * 100 + i
            line["id"] = f"gid://shopify/LineItem/{key}" if channel == "shopify" else str(key)
        paid = self.rng.random() > .012
        units = sum(line["qty"] for line in lines)
        merchandise = merchandise_minor(lines)
        if route_id == "SHOP-MX":
            freight = 2200 + 180 * units + self.rng.randint(0, 800) + (2800 if reseller else 0)
            freight += 950 if event == "BF-MX" and day.year == 2026 else 0
            shipping = 149900 if reseller else 59900 if merchandise < 400000 else 79900
        elif route_id == "SHOP-US":
            freight, shipping = 480 + 88 * units + self.rng.randint(0, 185), 695 if merchandise < 8500 else 0
        else:
            freight, shipping = 0, 0
        campaign = None
        if channel == "shopify" and self.rng.random() < .47:
            vids = {line["variant_id"] for line in lines}
            eligible = [c for c in self.campaigns if c["market"] == market and c["start_date"] <= str(day) <= c["end_date"]
                        and (not c["variant_ids"] or vids.intersection(c["variant_ids"]))]
            if eligible:
                campaign = self.rng.choice(eligible)
        shipped = stamp(parse(at) + timedelta(hours=self.rng.randint(6, 58))) if paid else None
        delivery_lag = self.rng.randint(4, 10) if route_id == "SHOP-MX" else self.rng.randint(2, 6)
        delivered = stamp(parse(shipped) + timedelta(days=delivery_lag)) if paid else None
        order = dict(
            id=oid, channel=channel, market=market, account=account, currency=currency, at=at, known_at=at,
            ship_at=shipped, delivered_at=delivered, status="paid" if paid else "cancelled",
            customer_id=(f"BRV-TRADE-{sequence % 29:03}" if reseller
                         else f"BRV-{market}-{(sequence if sequence % 7 else max(1, sequence - 217)):06}"),
            segment=segment, route_id=route_id, pool=pool, marketplace_id=marketplace, lines=lines,
            region=self.rng.choice(("CMX", "JAL", "NLE", "MEX", "BCN") if market == "MX" else ("CA", "TX", "NY", "FL", "IL", "WA")),
            shipment_id=f"SHIP-{sequence:06}" if paid else None, shipping_minor=shipping,
            import_minor=round(merchandise * .11) if route_id == "AMZ-MX-REMOTE"
            else round(merchandise * .085) if route_id == "SHOP-MX" and sequence % 4 == 0 else 0,
            processor_fee_minor=round((merchandise + shipping) * .029) + local(30, currency, fx) if channel == "shopify" else 0,
            fx_fee_minor=round((merchandise + shipping) * .012) if route_id == "SHOP-MX" else 0,
            referral_minor=round(merchandise * .15) if channel == "amazon" else 0,
            fulfillment_fee_minor=local((415 if market == "US" else 880) * units, currency, fx) if channel == "amazon" else 0,
            shipping_cost_usd_cents=freight, cogs_usd_cents=sum(self.by_id[line["variant_id"]]["cost_usd_cents"] * line["qty"] for line in lines),
            fx_mxn_per_usd=fx, campaign_id=campaign["id"] if campaign else None,
            utm_source=campaign["source"] if campaign else None, utm_campaign=campaign["id"] if campaign else None,
        )
        self.orders.append(order)
        if not paid:
            return
        for line in lines:
            self.move(at, pool, line["variant_id"], "reservation", 0, line["qty"], line["id"])
        self.queue(shipped, "ship", order)
        for line in lines:
            risk = .075 if market == "MX" else .06
            if self.by_id[line["variant_id"]]["category"] == "anillos":
                risk *= 1.45
            if self.rng.random() >= risk:
                continue
            reason = self.rng.choice(("size_fit", "not_as_expected", "late_delivery", "damaged", "changed_mind"))
            returned = parse(delivered) + timedelta(days=self.rng.randint(3, 27))
            refunded = returned + timedelta(hours=self.rng.randint(1, 37))
            known = refunded + timedelta(hours=self.rng.choices((0, 4, 18, 54), (44, 32, 20, 4))[0])
            qty = min(line["qty"], self.rng.choices((1, 2), (94, 6))[0])
            self.refund(order, line, qty, reason, stamp(returned), stamp(refunded), stamp(known),
                        reason != "damaged" and self.rng.random() > .17)

    def refund(self, order, line, qty, reason, returned, at, known, restock):
        idx = len(self.refunds) + 1
        rid = f"gid://shopify/Refund/{81000000000 + idx}" if order["channel"] == "shopify" else f"BRV-RF-{idx:06}"
        amount = round(merchandise_minor([line]) * qty / line["qty"])
        refund = dict(id=rid, order_id=order["id"], line_id=line["id"], variant_id=line["variant_id"], qty=qty,
                      amount_minor=amount, at=at, known_at=known, returned_at=returned, reason=reason, restock=restock,
                      fx_mxn_per_usd=fx_at(parse(at).date()),
                      return_cost_usd_cents=(735 if order["market"] == "MX" else 455) if order["channel"] == "shopify" else 0)
        self.refunds.append(refund)
        if restock:
            self.queue(returned, "return", (order["pool"], line["variant_id"], qty, rid))
        return rid

    def snapshot(self, at):
        for (pool, vid), (on_hand, reserved) in self.stock.items():
            self.snapshots.append(dict(snapshot_date=at[:10], as_of=at, variant_id=vid, pool_id=pool,
                                       on_hand=on_hand, committed=reserved, available=on_hand - reserved, known_at=at))

    def run(self):
        dates = days()
        requests = self.requests(dates)
        for day in dates:
            actions = [(iso(day, 8), "reorder")] + requests[day]
            if day == date(2026, 11, 16):
                actions.append((iso(day, 12), "hero_purchase"))
            if day == END:
                actions += [(CUTS[0], "snapshot"), (iso(day, 13, 45), "count")]
            for at, item in sorted(actions, key=lambda action: action[0]):
                self.flush(at)
                if item == "reorder":
                    self.reorder(day, at)
                elif item == "hero_purchase":
                    self.purchase(at, "FBA-US", HERO, 120, "2026-11-27T10:00:00Z", hero=True)
                elif item == "snapshot":
                    self.snapshot(at)
                elif item == "count":
                    self.move(at, "FBA-US", HERO, "cycle_count_adjustment",
                              139 - self.available("FBA-US", HERO), 0, "COUNT-DEMO-20261123")
                else:
                    self.place(at, item)
            as_of = CUTS[1] if day == END else iso(day, 23, 59, 59)
            self.flush(as_of)
            self.snapshot(as_of)
        already_refunded = {r["line_id"] for r in self.refunds}
        order = next(o for o in reversed(self.orders) if o["route_id"] == "SHOP-MX" and o["status"] == "paid"
                     and o["delivered_at"] < "2026-11-22T15:00:00Z" and o["at"].startswith("2026-11-1")
                     and o["lines"][0]["id"] not in already_refunded)
        late = self.refund(order, order["lines"][0], 1, "damaged", "2026-11-22T15:30:00Z",
                           "2026-11-22T16:00:00Z", "2026-11-23T16:15:00Z", False)
        return dict(brand=BRAND, cutoffs=list(CUTS), variants=self.catalog, orders=self.orders,
                    refunds=[r for r in self.refunds if r["known_at"] <= CUTS[1]],
                    purchase_orders=self.purchase_orders, receipts=self.receipts,
                    inventory_movements=self.movements, inventory_snapshots=self.snapshots,
                    campaigns=self.campaigns, promotions=self.promotions, demo_refund_id=late,
                    opening_inventory_usd_cents=self.opening_inventory, opening_cash_usd_cents=18500000)


def merchandise_minor(lines):
    return sum(line["unit_price_minor"] * line["qty"] - line["discount_minor"] for line in lines)
