"""Verify content integrity and business relationships in the synthetic bucket."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile


class ValidationError(ValueError):
    """The bucket violates a required data contract."""


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def relative_path(value):
    path = PurePosixPath(value)
    require(
        value
        and not path.is_absolute()
        and path.as_posix() == value
        and ".." not in path.parts
        and "\\" not in value
        and ":" not in value,
        f"Ruta insegura o no normalizada: {value!r}",
    )
    return path


class Bucket:
    def __init__(self, path, archive=None):
        self.path = path.resolve()
        self.archive = archive
        self.prefix = ""
        if archive is not None:
            members = [item.filename for item in archive.infolist() if not item.is_dir()]
            require(len(set(members)) == len(members), "El ZIP contiene rutas duplicadas")
            manifests = [name for name in members if PurePosixPath(name).name == "manifest.json"]
            require(len(manifests) == 1, "El ZIP debe contener un único manifest.json")
            relative_path(manifests[0])
            self.prefix = manifests[0].removesuffix("manifest.json")
            self.names = {
                name.removeprefix(self.prefix) for name in members if name.startswith(self.prefix)
            }
        else:
            require(self.path.is_dir(), f"No existe el directorio: {self.path}")
            self.names = {
                entry.relative_to(self.path).as_posix()
                for entry in self.path.rglob("*")
                if entry.is_file()
            }

    def read(self, name):
        relative = relative_path(name)
        if self.archive is not None:
            return self.archive.read(self.prefix + name)

        target = (self.path / Path(*relative.parts)).resolve()
        require(target.is_relative_to(self.path), f"Ruta fuera del bucket: {name}")
        return target.read_bytes()


@contextmanager
def open_bucket(path):
    if path.is_file() and path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            yield Bucket(path, archive)
    else:
        yield Bucket(path)


def parse(raw, path):
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".json":
        return json.loads(raw)
    if suffix in {".jsonl", ".ndjson"}:
        return [json.loads(line) for line in raw.splitlines() if line.strip()]
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with io.StringIO(raw.decode("utf-8-sig"), newline="") as stream:
            reader = csv.DictReader(stream, delimiter=delimiter, strict=True)
            fields = reader.fieldnames or []
            require(fields and len(fields) == len(set(fields)), f"Encabezado inválido: {path}")
            rows = list(reader)
            require(
                all(None not in row and None not in row.values() for row in rows),
                f"Cantidad inválida de columnas: {path}",
            )
            return rows
    return raw


def money(value):
    return Decimal(str(value))


def declared_json_rows(source, resource, payload):
    match (source, resource):
        case ("shopify", "balance_transactions"):
            return payload["data"]["shopifyPaymentsAccount"]["balanceTransactions"]["nodes"]
        case ("shopify", "payouts"):
            return payload["data"]["shopifyPaymentsAccount"]["payouts"]["nodes"]
        case ("amazon", "search_orders"):
            return payload["orders"]
        case ("amazon", "financial_transactions"):
            return payload["payload"]["transactions"]
        case ("meta_ads", "campaign_insights"):
            return payload["data"]
        case ("google_ads", "campaign_metrics"):
            return payload["results"]
        case ("quickbooks", "profit_and_loss" | "balance_sheet"):
            return payload["Rows"]["Row"]
        case ("quickbooks", _):
            response = payload.get("QueryResponse", {})
            return next((value for value in response.values() if isinstance(value, list)), None)
        case _:
            return None


def manifest_contents(bucket):
    manifest = json.loads(bucket.read("manifest.json"))
    require(manifest["synthetic"] is True, "El manifiesto debe identificar datos sintéticos")
    require(manifest["cuts"]["before"] < manifest["cuts"]["after"], "Cortes fuera de secuencia")
    entries = manifest["files"]
    require(entries, "El manifiesto está vacío")
    names = {entry["path"] for entry in entries}
    require(len(entries) == len(names), "El manifiesto repite una ruta")
    require(names == {name for name in bucket.names if name.startswith("raw/")}, "Los archivos raw no coinciden con el manifiesto")
    for entry in entries:
        name = entry["path"]
        relative = relative_path(name)
        require(
            relative.parts[:5]
            == ("raw", entry["source"], entry["resource"], entry["account"], entry["batch"])
            and len(relative.parts) == 6
            and relative.suffix == "." + entry["format"],
            f"Los metadatos no describen la ruta: {name}",
        )
        require(isinstance(entry["rows"], int) and entry["rows"] >= 0, f"Conteo inválido: {name}")
        require(
            entry["extracted_at"] <= manifest["cuts"]["after"],
            f"Extracción posterior al último corte: {name}",
        )
        raw = bucket.read(name)
        require(len(raw) == entry["bytes"], f"Tamaño distinto al manifiesto: {name}")
        require(hashlib.sha256(raw).hexdigest() == entry["sha256"], f"SHA-256 no coincide: {name}")
        contents = parse(raw, name)
        if entry["format"] in {"csv", "tsv", "jsonl"}:
            require(len(contents) == entry["rows"], f"Cantidad de filas distinta al manifiesto: {name}")
        elif entry["format"] == "json":
            rows = declared_json_rows(entry["source"], entry["resource"], contents)
            if rows is not None:
                require(len(rows) == entry["rows"], f"Cantidad de objetos distinta al manifiesto: {name}")
        elif entry["format"] == "pdf":
            require(raw.startswith(b"%PDF-") and raw.rstrip().endswith(b"%%EOF"), f"PDF incompleto: {name}")
            require(entry["rows"] == 1 and entry["document_ref"], f"Falta la referencia del documento: {name}")
            require(
                manifest["start_date"] <= entry["known_at"] <= entry["extracted_at"],
                f"Fecha de disponibilidad del PDF fuera de su extracción: {name}",
            )
        yield manifest, entry, contents


class Commerce:
    def __init__(self):
        self.shopify_catalog = {}
        self.shopify_orders = {}
        self.shopify_subtotals = {}
        self.shopify_lines = {}
        self.shopify_refunds = {}
        self.refund_first_seen = {}
        self.shopify_fulfillments = set()
        self.shopify_balances = defaultdict(list)
        self.amazon_orders = {}
        self.amazon_lines = {}
        self.amazon_returns = set()
        self.amazon_shipments = set()
        self.amazon_charge_orders = set()
        self.amazon_settlements = set()
        self.settlement_accounts = {}
        self.amazon_eligibility = {}
        self.amazon_settlement_amounts = defaultdict(Decimal)
        self.amazon_settlement_totals = {}
        self.shopify_payouts = set()

    def shopify(self, resource, rows, extracted_at):
        if resource == "products_bulk":
            product_ids = {
                row["id"] for row in rows if row["id"].startswith("gid://shopify/Product/")
            }
            for node in rows:
                if node["id"].startswith("gid://shopify/ProductVariant/"):
                    require(node["__parentId"] in product_ids, f"Variante Shopify sin producto: {node['id']}")
                    self.shopify_catalog[node["id"]] = node["sku"]
        elif resource == "orders_bulk":
            for node in rows:
                identifier = node["id"]
                kind = identifier.split("/")[3]
                if kind == "Order":
                    require(
                        node["createdAt"] <= node["updatedAt"] <= extracted_at,
                        f"Pedido Shopify contiene estado fuera del corte: {identifier}",
                    )
                    address = node.get("shippingAddress") or {}
                    country = address.get("countryCodeV2") or address.get("countryCode")
                    self.shopify_orders[identifier] = (node.get("name"), country)
                    subtotal = money(node["subtotalPriceSet"]["presentmentMoney"]["amount"])
                    shipping = money(node["totalShippingPriceSet"]["presentmentMoney"]["amount"])
                    duties = node.get("originalTotalDutiesSet")
                    duties_amount = money(duties["presentmentMoney"]["amount"]) if duties else Decimal(0)
                    total = money(node["totalPriceSet"]["presentmentMoney"]["amount"])
                    require(subtotal + shipping + duties_amount == total, f"Total Shopify incorrecto: {identifier}")
                    self.shopify_subtotals[identifier] = subtotal
                    for refund in node["refunds"]:
                        require(refund["createdAt"] <= extracted_at, f"Reembolso Shopify posterior al corte: {refund['id']}")
                        first_seen, _ = self.refund_first_seen.get(refund["id"], (extracted_at, None))
                        self.refund_first_seen[refund["id"]] = (min(first_seen, extracted_at), refund["createdAt"])
                        for item in refund["refundLineItems"]["nodes"]:
                            line = item["lineItem"]["id"]
                            require(item["quantity"] > 0, f"Reembolso sin cantidad: {refund['id']}")
                            self.shopify_refunds[(refund["id"], line)] = (identifier, item["quantity"])
                    if node["fulfillments"]:
                        self.shopify_fulfillments.add(identifier)
                elif kind == "LineItem":
                    variant = node.get("variant") or {}
                    quantity = node["quantity"]
                    net = money(node["discountedTotalSet"]["presentmentMoney"]["amount"])
                    original = money(node["originalUnitPriceSet"]["presentmentMoney"]["amount"])
                    discount = money(node["totalDiscountSet"]["presentmentMoney"]["amount"])
                    require(quantity > 0 and quantity * original - discount == net, f"Línea Shopify sin cuadrar: {identifier}")
                    self.shopify_lines[identifier] = (node["__parentId"], variant.get("id"), node.get("sku"), quantity, net)
        elif resource == "balance_transactions":
            for node in rows["data"]["shopifyPaymentsAccount"]["balanceTransactions"]["nodes"]:
                order = node["associatedOrder"]["id"]
                payout = (node.get("associatedPayout") or {}).get("id")
                amount = money(node["amount"]["amount"])
                fee = money(node["fee"]["amount"])
                net = money(node["net"]["amount"])
                require(amount - fee == net, f"Movimiento Shopify Payments sin cuadrar: {node['id']}")
                self.shopify_balances[order].append(payout)
        elif resource == "payouts":
            self.shopify_payouts.update(
                obj["id"]
                for obj in walk_objects(rows)
                if str(obj.get("id", "")).startswith("gid://shopify/ShopifyPaymentsPayout/")
            )

    def amazon(self, resource, rows, account):
        if resource == "search_orders":
            for order in rows["orders"]:
                identifier = order["orderId"]
                market = order["salesChannel"]["marketplaceId"]
                expected_country = {"ATVPDKIKX0DER": "US", "A1AM78C64UM0Y8": "MX"}[market]
                require(account == f"amazon-{expected_country.lower()}", f"Cuenta incorrecta para el marketplace: {identifier}")
                address = order.get("recipient", {}).get("deliveryAddress", {})
                country = address.get("countryCode")
                require(country in {None, expected_country}, f"Destino inesperado para {identifier}")
                self.amazon_orders[identifier] = expected_country
                for item in order["orderItems"]:
                    item_id = item["orderItemId"]
                    product = item["product"]
                    require(int(item["quantityOrdered"]) > 0, f"Cantidad no positiva: {item_id}")
                    self.amazon_lines[item_id] = (identifier, product["sellerSku"], product["asin"])
        elif resource == "settlement_v2":
            for row in rows:
                settlement = row["settlement-id"]
                self.amazon_settlements.add(settlement)
                require(
                    self.settlement_accounts.setdefault(settlement, account) == account,
                    f"Liquidación compartida por marketplaces: {settlement}",
                )
                if row["order-id"]:
                    self.amazon_charge_orders.add(row["order-id"])
                if row["amount"]:
                    self.amazon_settlement_amounts[settlement] += money(row["amount"])
                if row["total-amount"]:
                    total = money(row["total-amount"])
                    require(
                        self.amazon_settlement_totals.setdefault(settlement, total) == total,
                        f"El total del settlement cambia entre filas: {settlement}",
                    )
        elif resource == "fba_returns":
            for row in rows:
                self.amazon_returns.add((row["order-id"], row["sku"]))
        elif resource == "fba_customer_shipments":
            for row in rows:
                require(row["fulfillment-center-id"] == "FBA-US", "Un envío de Amazon no salió del FBA común")
                self.amazon_shipments.add((row["amazon-order-id"], row["sku"]))
        elif resource == "remote_fulfillment_eligibility":
            self.amazon_eligibility.update({
                (row["Merchant SKU"], row["ASIN"]): row["Offer status"] == "Eligible"
                for row in rows
            })

    def verify(self, operations):
        require(self.shopify_orders and self.amazon_orders and self.amazon_settlements, "Faltan pedidos o liquidaciones")
        require(self.shopify_lines and self.amazon_lines, "Faltan líneas de pedido")
        require(self.shopify_refunds and self.amazon_returns, "Faltan devoluciones de los canales")
        require(
            {country for _, country in self.shopify_orders.values()} == {"US", "MX"},
            "Shopify debe incluir pedidos de EE. UU. y México",
        )
        require(set(self.amazon_orders.values()) == {"US", "MX"}, "Amazon debe incluir ambos marketplaces")
        shopify_variants = {row["shopify_variant_id"]: row["sku"] for row in operations.variants.values()}
        require(self.shopify_catalog == shopify_variants, "El catálogo Shopify no coincide con las variantes canónicas")
        shopify_line_totals = defaultdict(Decimal)
        for line, (order, variant, sku, _, net) in self.shopify_lines.items():
            require(order in self.shopify_orders, f"Línea Shopify sin pedido: {line}")
            require(shopify_variants.get(variant) == sku and bool(sku), f"Línea Shopify sin variante: {line}")
            shopify_line_totals[order] += net
        require(
            shopify_line_totals == self.shopify_subtotals,
            "Los subtotales de Shopify difieren de sus líneas",
        )
        refund_quantities = Counter()
        for (_, line), (order, quantity) in self.shopify_refunds.items():
            require(line in self.shopify_lines and self.shopify_lines[line][0] == order, f"Reembolso Shopify sin línea del pedido: {line}")
            refund_quantities[line] += quantity
        for line, quantity in refund_quantities.items():
            require(quantity <= self.shopify_lines[line][3], f"Reembolso Shopify excede cantidad vendida: {line}")
        require(self.shopify_balances.keys() <= self.shopify_orders.keys(), "Movimiento Shopify Payments sin pedido")
        require(
            {payout for payouts in self.shopify_balances.values() for payout in payouts if payout} <= self.shopify_payouts,
            "Movimiento de Shopify Payments sin liquidación",
        )
        catalog = {(row["amazon_seller_sku"], row["asin"]): row for row in operations.variants.values()}
        require(
            self.amazon_eligibility == {
                identifier: row["amazon_mx_eligible"].lower() in {"1", "true", "yes"}
                for identifier, row in catalog.items()
            },
            "El catálogo canónico difiere de la elegibilidad en Amazon México",
        )
        amazon_order_skus = set()
        for order, sku, asin in self.amazon_lines.values():
            require((sku, asin) in catalog, f"Artículo Amazon sin variante: {sku} / {asin}")
            if self.amazon_orders[order] == "MX":
                require(self.amazon_eligibility[(sku, asin)], f"Variante no elegible para Amazon MX: {sku}")
            amazon_order_skus.add((order, sku))
        require(self.amazon_charge_orders <= self.amazon_orders.keys(), "Cargo Amazon sin pedido conocido")
        require(self.amazon_returns <= amazon_order_skus, "Devolución FBA sin artículo del pedido")
        require(self.amazon_shipments <= amazon_order_skus, "Envío FBA sin artículo del pedido")
        require(
            {self.amazon_orders[order] for order, _ in self.amazon_shipments} == {"US", "MX"},
            "Faltan envíos desde el FBA compartido a uno de los países",
        )
        require(
            self.amazon_settlement_totals.keys() == self.amazon_settlement_amounts.keys(),
            "Faltan detalles o cabeceras de liquidaciones Amazon",
        )
        for settlement, total in self.amazon_settlement_totals.items():
            require(
                self.amazon_settlement_amounts[settlement] == total,
                f"Liquidación Amazon sin conciliar: {settlement}",
            )

    def counts(self):
        return {
            "shopify_us": sum(country == "US" for _, country in self.shopify_orders.values()),
            "shopify_mx": sum(country == "MX" for _, country in self.shopify_orders.values()),
            "amazon_us": sum(country == "US" for country in self.amazon_orders.values()),
            "amazon_mx": sum(country == "MX" for country in self.amazon_orders.values()),
            "order_lines": len(self.shopify_lines) + len(self.amazon_lines),
            "shopify_refund_lines": len(self.shopify_refunds),
            "amazon_settlements": len(self.amazon_settlements),
        }


def walk_objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_objects(child)
    elif isinstance(value, list):
        for item in value:
            yield from walk_objects(item)


class Operations:
    def __init__(self):
        self.variants = {}
        self.routes = {}
        self.shipping_order_ids = set()
        self.stock_variants = set()
        self.stock_amazon_identifiers = set()
        self.stock_timeline = defaultdict(list)
        self.fba_timeline = defaultdict(list)
        self.movements = defaultdict(list)
        self.movement_ids = set()
        self.purchases = defaultdict(list)
        self.receipts = {}
        self.promotions = set()
        self.snapshots = Counter()
        self.rate_card = []
        self.disputable_3pl_lines = Counter()
        self.funnel_rows = []

    def ingest(self, source, resource, rows, extracted_at):
        if source in {"operations", "fulfillment", "analytics"} and isinstance(rows, list):
            for row in rows:
                if "known_at" in row:
                    require(
                        row["known_at"] <= extracted_at,
                        f"{resource} contiene información conocida después de su extracción: {row['known_at']}",
                    )
        match (source, resource):
            case ("catalog", "variant_mapping"):
                for row in rows:
                    self.variants[row["variant_id"]] = row
            case ("operations" | "fulfillment", "routes"):
                for row in rows:
                    self.routes[row["route_id"]] = row
            case ("operations", "3pl_rate_card"):
                self.rate_card.extend(rows)
            case ("fulfillment", "shipping_invoices"):
                for row in rows:
                    self.shipping_order_ids.add(row["order_id"])
                    if row.get("fee_type") in {"oversize_weight_surcharge", "cancelled_order_pick_fee"}:
                        self.disputable_3pl_lines[row["fee_type"]] += 1
            case ("analytics", "store_funnel_daily"):
                for row in rows:
                    views = int(row["pdp_views"])
                    atc = int(row["add_to_cart"])
                    chk = int(row["begin_checkout"])
                    buys = int(row["purchases"])
                    require(
                        row["device"] in {"mobile", "desktop"} and views >= atc >= chk >= buys >= 0,
                        f"Embudo diario incoherente: {row}",
                    )
                    self.funnel_rows.append((row["variant_id"], row["product_id"], row["device"], views, atc, chk, buys))
            case ("fulfillment", "inventory_snapshots"):
                for row in rows:
                    self.check_snapshot(row["on_hand"], row["committed"], row["available"], row)
                    self.stock_variants.add(row["variant_id"])
                    self.snapshots[row["pool_id"]] += 1
                    self.stock_timeline[row["pool_id"], row["variant_id"]].append((
                        row["as_of"], int(row["on_hand"]), int(row["committed"])
                    ))
            case ("amazon", "fba_inventory_daily"):
                for row in rows:
                    self.check_snapshot(
                        row["total-quantity"], row["reserved-total-quantity"], row["available"], row
                    )
                    key = (row["seller-sku"], row["asin"], row["fnsku"])
                    self.stock_amazon_identifiers.add(key)
                    self.snapshots["FBA-US"] += 1
                    self.fba_timeline[key].append((
                        row["as-of"], int(row["total-quantity"]), int(row["reserved-total-quantity"])
                    ))
            case ("fulfillment", "inventory_movements"):
                for row in rows:
                    movement_id = row["movement_id"]
                    require(movement_id not in self.movement_ids, f"Movimiento duplicado: {movement_id}")
                    self.movement_ids.add(movement_id)
                    self.movements[row["pool_id"], row["variant_id"]].append((
                        max(row["occurred_at"], row["known_at"]), movement_id,
                        int(row["on_hand_delta"]), int(row["committed_delta"]),
                        row["movement_type"], row["reference_id"],
                    ))
            case ("operations", "purchase_orders"):
                for row in rows:
                    self.purchases[row["purchase_order_id"]].append(row)
            case ("operations", "receipts"):
                for row in rows:
                    self.receipts[row["receipt_id"]] = row
            case ("operations", "promotions"):
                for row in rows:
                    require(
                        row["approved_at"] <= row["start_at"] < row["end_at"],
                        f"Promoción con fechas incoherentes: {row['promotion_id']}",
                    )
                    self.promotions.add(row["variant_id"])

    @staticmethod
    def check_snapshot(on_hand, committed, available, row):
        total, reserved, sellable = int(on_hand), int(committed), int(available)
        require(reserved >= 0 and sellable >= 0 and total == reserved + sellable, f"Existencias sin conciliar: {row}")

    def purchase_version(self, purchase_id, cut):
        candidates = [row for row in self.purchases[purchase_id] if row["known_at"] <= cut]
        require(candidates, f"Orden de compra no disponible al corte: {purchase_id}")
        return max(candidates, key=lambda row: row["known_at"])

    def verify_inventory_history(self, commerce):
        amazon_variants = {
            (row["amazon_seller_sku"], row["asin"], row["fnsku"]): variant_id
            for variant_id, row in self.variants.items()
        }
        snapshots = dict(self.stock_timeline)
        for identifiers, points in self.fba_timeline.items():
            snapshots["FBA-US", amazon_variants[identifiers]] = points
        require(self.movements.keys() == snapshots.keys(), "Movimientos y cortes tienen coberturas distintas")
        purchase_receipts = set()
        for key, movements in self.movements.items():
            on_hand = reserved = 0
            movements.sort()
            points = sorted(snapshots[key])
            cursor = 0
            for at, expected_on_hand, expected_reserved in points:
                while cursor < len(movements) and movements[cursor][0] <= at:
                    _, movement_id, physical_delta, reserved_delta, kind, reference = movements[cursor]
                    on_hand += physical_delta
                    reserved += reserved_delta
                    require(0 <= reserved <= on_hand, f"Movimiento deja inventario negativo: {movement_id}")
                    if kind in {"reservation", "shipment"}:
                        lines = commerce.amazon_lines if key[0] == "FBA-US" else commerce.shopify_lines
                        require(reference in lines, f"Movimiento sin línea de pedido: {movement_id}")
                    elif kind == "purchase_receipt":
                        receipt = self.receipts[reference]
                        require(
                            reference not in purchase_receipts
                            and key == (receipt["pool_id"], receipt["variant_id"])
                            and physical_delta == int(receipt["quantity"]),
                            f"Movimiento incompatible con recepción: {movement_id}",
                        )
                        purchase_receipts.add(reference)
                    cursor += 1
                require(
                    (on_hand, reserved) == (expected_on_hand, expected_reserved),
                    f"El corte de inventario no coincide con sus movimientos: {key} / {at}",
                )
            require(cursor == len(movements), f"El último corte no incluye todos los movimientos: {key}")
        require(purchase_receipts == self.receipts.keys(), "Hay recepciones sin movimiento de inventario")

    def verify(self, commerce, cuts):
        require(self.variants and self.promotions and self.receipts, "Faltan variantes, promociones o recepciones")
        require(
            self.routes["AMZ-US"]["pool_id"] == self.routes["AMZ-MX-REMOTE"]["pool_id"] == "FBA-US",
            "Ambos marketplaces Amazon deben compartir su inventario estadounidense",
        )
        require(
            self.routes["SHOP-US"]["pool_id"] == self.routes["SHOP-MX"]["pool_id"] != "FBA-US",
            "Ambos destinos Shopify deben compartir su inventario fuera de FBA",
        )
        require(
            all(row["origin_country"] == "US" for row in self.routes.values()),
            "Hay una ruta con origen fuera de EE. UU.",
        )
        require(
            len(self.snapshots) == 2 and all(self.snapshots.values()),
            "Faltan los cortes históricos de uno de los dos inventarios",
        )
        require(self.stock_variants <= self.variants.keys(), "Existencias 3PL sin variante conocida")
        require(
            self.stock_amazon_identifiers
            <= {(row["amazon_seller_sku"], row["asin"], row["fnsku"]) for row in self.variants.values()},
            "Existencias FBA sin variante conocida",
        )
        require(self.shipping_order_ids, "Faltan cargos de transporte")
        require(self.shipping_order_ids <= commerce.shopify_orders.keys(), "Cargo de transporte sin pedido Shopify")
        if self.rate_card:
            require(
                self.disputable_3pl_lines["oversize_weight_surcharge"] > 0
                and self.disputable_3pl_lines["cancelled_order_pick_fee"] > 0,
                "El tarifario 3PL requiere líneas auditables de sobrepeso y cancelados",
            )
        if self.funnel_rows:
            require(
                {row[0] for row in self.funnel_rows} <= self.variants.keys(),
                "El embudo de tienda referencia una variante desconocida",
            )
            p01_mob = [r for r in self.funnel_rows if r[1] == "P-01" and r[2] == "mobile"]
            p01_desk = [r for r in self.funnel_rows if r[1] == "P-01" and r[2] == "desktop"]
            peer_mob = [r for r in self.funnel_rows if r[1] != "P-01" and r[2] == "mobile"]
            rate = lambda grp: sum(r[4] for r in grp) / sum(r[3] for r in grp)
            require(
                p01_mob and p01_desk and peer_mob and rate(p01_mob) < rate(p01_desk) and rate(p01_mob) < rate(peer_mob),
                "La fricción móvil de P-01 no es observable frente a escritorio y pares",
            )
        require(self.promotions <= self.variants.keys(), "Promoción sin variante conocida")
        received_quantities = Counter()
        for receipt in self.receipts.values():
            purchase_id = receipt["purchase_order_id"]
            purchase = self.purchase_version(purchase_id, receipt["known_at"])
            quantity = int(receipt["quantity"])
            require(
                receipt["variant_id"] == purchase["variant_id"]
                and receipt["pool_id"] == purchase["pool_id"]
                and purchase["ordered_at"] <= receipt["received_at"] <= receipt["known_at"]
                and quantity > 0,
                f"Recepción y compra incompatibles: {receipt['receipt_id']}",
            )
            received_quantities[purchase_id] += quantity
        for purchase_id in self.purchases:
            purchase = self.purchase_version(purchase_id, cuts["after"])
            require(purchase["variant_id"] in self.variants, f"Variante de compra desconocida: {purchase_id}")
            require(
                0 <= received_quantities[purchase_id] <= int(purchase["quantity"]),
                f"Recepciones exceden la compra: {purchase_id}",
            )
        self.verify_inventory_history(commerce)
        before = self.purchase_version("PO-DEMO-20261116", cuts["before"])
        after = self.purchase_version("PO-DEMO-20261116", cuts["after"])
        require(
            before["variant_id"] == after["variant_id"] == "V-001"
            and before["expected_at"] < after["expected_at"]
            and cuts["before"] < after["known_at"] <= cuts["after"],
            "El retraso del proveedor debe aparecer únicamente en el segundo corte",
        )
        return {"purchase_order": before["purchase_order_id"], "eta_before": before["expected_at"], "eta_after": after["expected_at"]}


class Finance:
    def __init__(self):
        self.journals = set()
        self.deposits = {}
        self.bills = set()
        self.bill_refs = {}
        self.paid_bills = set()
        self.campaigns = Counter()
        self.reports = Counter()

    def ingest(self, source, resource, payload):
        if source == "quickbooks":
            if resource in {"profit_and_loss", "balance_sheet"}:
                self.report(resource, payload)
                return
            self.quickbooks(resource, payload.get("QueryResponse", {}))
        elif source == "meta_ads" and resource == "campaign_insights":
            for row in payload["data"]:
                require(money(row["spend"]) >= 0 and row["account_currency"] in {"USD", "MXN"}, "Gasto de Meta inválido")
                self.campaigns[source] += 1
        elif source == "google_ads" and resource == "campaign_metrics":
            for row in payload["results"]:
                require(
                    int(row["metrics"]["costMicros"]) >= 0 and row["customer"]["currencyCode"] in {"USD", "MXN"},
                    "Gasto de Google Ads inválido",
                )
                self.campaigns[source] += 1

    def report(self, resource, payload):
        totals = {
            row["group"]: money(row["Summary"]["ColData"][1]["value"])
            for row in payload["Rows"]["Row"]
            if "Summary" in row
        }
        label = payload["Header"]["Time"]
        require(payload["Header"]["Currency"] == "USD", f"Moneda distinta en el reporte consolidado: {label}")
        if resource == "balance_sheet":
            require(totals["Assets"] == totals["TotalLiabilitiesAndEquity"], f"Balance sin cuadrar: {label}")
        else:
            require(totals["Income"] - totals["COGS"] == totals["GrossProfit"], f"Margen bruto incorrecto: {label}")
            require(
                totals["NetOperatingIncome"] - totals["OtherExpenses"] == totals["NetIncome"],
                f"Resultado neto incorrecto: {label}",
            )
        self.reports[resource] += 1

    def quickbooks(self, resource, records):
        if resource == "journal_entries":
            for journal in records.get("JournalEntry", []):
                postings = defaultdict(Decimal)
                for line in journal["Line"]:
                    detail = line["JournalEntryLineDetail"]
                    postings[detail["PostingType"]] += money(line["Amount"])
                require(
                    set(postings) == {"Debit", "Credit"} and postings["Debit"] == postings["Credit"],
                    f"Asiento sin cuadrar: {journal['Id']}",
                )
                self.journals.add(journal["Id"])
        elif resource == "bills":
            for bill in records.get("Bill", []):
                self.bills.add(bill["Id"])
                self.bill_refs[bill["PrivateNote"]] = bill
        elif resource == "bill_payments":
            for payment in records.get("BillPayment", []):
                for obj in walk_objects(payment):
                    if obj.get("TxnType") == "Bill" and "TxnId" in obj:
                        self.paid_bills.add(obj["TxnId"])
        elif resource == "deposits":
            for deposit in records.get("Deposit", []):
                note = deposit.get("PrivateNote", "")
                if note.startswith("Channel payout "):
                    accounts = {line["DepositLineDetail"]["AccountRef"]["value"] for line in deposit["Line"]}
                    clearing = accounts & {"110", "111", "112"}
                    require(
                        len(clearing) == 1 and accounts <= clearing | {"540"},
                        f"Liquidación depositada fuera de su cuenta transitoria: {deposit['Id']}",
                    )
                    require(
                        sum(money(line["Amount"]) for line in deposit["Line"]) == money(deposit["TotalAmt"]),
                        f"Las líneas del depósito no suman el total: {deposit['Id']}",
                    )
                    self.deposits[deposit["Id"]] = (note.removeprefix("Channel payout "), next(iter(clearing)))

    def verify(self, commerce):
        require(self.journals and self.deposits and self.bills, "Faltan asientos, depósitos o facturas")
        require(set(self.reports) == {"profit_and_loss", "balance_sheet"}, "Falta un reporte de QuickBooks")
        require(self.paid_bills <= self.bills, "Pago QuickBooks sin factura conocida")
        require(set(self.campaigns) == {"meta_ads", "google_ads"}, "Falta uno de los orígenes de publicidad")
        source_ids = {
            "110": {identifier.rsplit("/", 1)[-1] for identifier in commerce.shopify_payouts},
            "111": {identifier for identifier, account in commerce.settlement_accounts.items() if account == "amazon-us"},
            "112": {identifier for identifier, account in commerce.settlement_accounts.items() if account == "amazon-mx"},
        }
        for payout, account in self.deposits.values():
            require(payout.rsplit("/", 1)[-1] in source_ids[account], f"Depósito QuickBooks sin liquidación de canal: {payout}")
        require(
            len(set(self.deposits.values())) == len(self.deposits),
            "QuickBooks registra más de una vez la misma liquidación",
        )


def validate(path):
    commerce = Commerce()
    operations = Operations()
    finance = Finance()
    files = Counter()
    rows = Counter()
    documents = {}
    with open_bucket(path) as bucket:
        for manifest, entry, contents in manifest_contents(bucket):
            source = entry["source"]
            resource = entry["resource"]
            files[source] += 1
            rows[source] += entry["rows"]
            if entry["format"] == "pdf":
                reference = entry["document_ref"]
                require(reference not in documents, f"Referencia de PDF duplicada: {reference}")
                documents[reference] = entry
            try:
                if source == "shopify":
                    commerce.shopify(resource, contents, entry["extracted_at"])
                elif source == "amazon":
                    commerce.amazon(resource, contents, entry["account"])
                operations.ingest(source, resource, contents, entry["extracted_at"])
                finance.ingest(source, resource, contents)
            except (KeyError, TypeError, ValueError) as error:
                raise ValidationError(f"{entry['path']}: {error}") from error
        commerce.verify(operations)
        late_receipt = operations.verify(commerce, manifest["cuts"])
        finance.verify(commerce)
        late_refunds = [
            identity for identity, (first_seen, created) in commerce.refund_first_seen.items()
            if created <= manifest["cuts"]["before"] < first_seen <= manifest["cuts"]["after"]
        ]
        require(late_refunds, "Falta un reembolso previo al primer corte que se conoció en el segundo")
        counts = commerce.counts()
        order_count = sum(counts[channel] for channel in ("shopify_us", "shopify_mx", "amazon_us", "amazon_mx"))
        observed = {
            "orders": order_count,
            "order_lines": counts["order_lines"],
            "variants": len(operations.variants),
            "inventory_snapshots": sum(operations.snapshots.values()),
            "payouts": len(commerce.shopify_payouts) + counts["amazon_settlements"],
            "ad_observations": sum(finance.campaigns.values()),
            "by_route": {
                "SHOP-US": counts["shopify_us"],
                "SHOP-MX": counts["shopify_mx"],
                "AMZ-US": counts["amazon_us"],
                "AMZ-MX-REMOTE": counts["amazon_mx"],
            },
        }
        for metric, value in observed.items():
            require(value == manifest["counts"][metric], f"El total de {metric} difiere del manifiesto")
        require(sum(rows.values()) == manifest["raw_records"], "El total de registros raw difiere del manifiesto")
        if manifest.get("version", 1) >= 2:
            for reference in (late_receipt["purchase_order"], "CARRIER-PEAK-DEMO"):
                require(reference in documents, f"Falta el PDF del segundo corte: {reference}")
                require(
                    manifest["cuts"]["before"] < documents[reference]["known_at"],
                    f"El PDF del segundo corte aparece antes de tiempo: {reference}",
                )
        for reference, document in documents.items():
            known_at = document["known_at"]
            if reference in operations.purchases:
                operations.purchase_version(reference, known_at)
                continue
            bill = finance.bill_refs.get(reference)
            require(bill and bill["MetaData"]["CreateTime"] <= known_at, f"PDF sin factura al corte: {reference}")
            if "bill_total_usd_cents" in document:
                require(
                    bill["CurrencyRef"]["value"] == "USD"
                    and money(bill["TotalAmt"]) * 100 == document["bill_total_usd_cents"],
                    f"El total del PDF difiere de QuickBooks: {reference}",
                )
        return {
            "status": "valid",
            "files": sum(files.values()),
            "manifest_rows": sum(rows.values()),
            "orders": order_count,
            "commerce": counts,
            "inventory_snapshots": dict(sorted(operations.snapshots.items())),
            "inventory_movements": len(operations.movement_ids),
            "purchase_eta_change": late_receipt,
            "late_shopify_refunds": len(late_refunds),
            "balanced_journals": len(finance.journals),
            "matched_deposits": len(finance.deposits),
            "accounting_reports": dict(sorted(finance.reports.items())),
            "campaign_rows": dict(sorted(finance.campaigns.items())),
            "pdfs_by_reference": {reference: document["known_at"] for reference, document in documents.items()},
            "three_pl_audit_lines": dict(sorted(operations.disputable_3pl_lines.items())),
            "funnel_rows": len(operations.funnel_rows),
            "files_by_source": dict(sorted(files.items())),
        }


def main():
    parser = argparse.ArgumentParser(
        description="Valida la integridad y las relaciones del bucket sintético de Ecommerce Ontology."
    )
    parser.add_argument("bucket", type=Path, help="Directorio del bucket o ZIP que lo contiene")
    args = parser.parse_args()
    try:
        result = validate(args.bucket)
    except (OSError, KeyError, TypeError, ArithmeticError, ValueError, BadZipFile) as error:
        print(f"Validación fallida: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
