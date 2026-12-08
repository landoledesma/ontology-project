"""Format the shared simulation as Shopify and Amazon source extracts."""

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP


SHOP = "shopify-us"
SHOPIFY_GRAPHQL = "Shopify Admin GraphQL 2026-10"
AMAZON_ORDERS = "Amazon SP-API Orders 2026-01-01 searchOrders"
AMAZON_FINANCES = "Amazon SP-API Finances 2024-06-19 listTransactions"
AMAZON_MARKET = {"US": ("ATVPDKIKX0DER", "Amazon.com"), "MX": ("A1AM78C64UM0Y8", "Amazon.com.mx")}
PAGE_SIZE = 100


def _money(minor):
    return format(Decimal(minor).scaleb(-2), ".2f")


def _gid(kind, identity):
    prefix = f"gid://shopify/{kind}/"
    value = str(identity)
    return value if value.startswith(prefix) else prefix + value.rsplit("/", 1)[-1]


def _shop_money(minor, currency):
    return {"amount": _money(minor), "currencyCode": currency}


def _money_bag(minor, currency, rate):
    shop_minor = minor
    if currency == "MXN":
        shop_minor = int((Decimal(minor) / Decimal(str(rate))).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return {"shopMoney": _shop_money(shop_minor, "USD"), "presentmentMoney": _shop_money(minor, currency)}


def _merchandise(order):
    return sum(line["qty"] * line["unit_price_minor"] - line["discount_minor"] for line in order["lines"])


def _order_discount(order):
    return sum(line["discount_minor"] for line in order["lines"])


def _date_before(iso, days):
    value = datetime.fromisoformat(iso.replace("Z", "+00:00")) - timedelta(days=days)
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _export_shop_catalog(world, writer, initial):
    grouped = defaultdict(list)
    for variant in world["variants"]:
        grouped[variant["product_id"]].append(variant)
    brand = world.get("brand", "Taller Brumaveta")
    records = []
    for index, (product_id, variants) in enumerate(sorted(grouped.items()), start=1):
        product_gid = _gid("Product", 7100000000 + index)
        first = variants[0]
        records.append({
            "id": product_gid, "title": first["title"], "handle": str(product_id).lower(),
            "productType": first["category"], "vendor": brand, "status": "ACTIVE",
            "createdAt": first["launch_date"][:10] + "T00:00:00Z",
        })
        for variant in variants:
            records.append({
                "id": _gid("ProductVariant", variant["shopify_id"]),
                "__parentId": product_gid, "title": variant["variant_title"],
                "sku": variant["sku"], "price": _money(variant["price_usd_cents"]),
                "inventoryItem": {
                    "id": _gid("InventoryItem", variant["inventory_item_id"]), "tracked": True,
                    "measurement": {"weight": {"value": variant["weight_g"], "unit": "GRAMS"}},
                    "unitCost": _shop_money(variant["cost_usd_cents"], "USD"),
                },
            })
    writer.jsonl("shopify", "products_bulk", SHOP, initial, records, contract=SHOPIFY_GRAPHQL + " products/variants")


def _shop_line(line, order, variant):
    currency, fx = order["currency"], order["fx_mxn_per_usd"]
    gross = line["qty"] * line["unit_price_minor"]
    net = gross - line["discount_minor"]
    allocations = []
    if line["discount_minor"]:
        allocation = {"allocatedAmountSet": _money_bag(line["discount_minor"], currency, fx)}
        if line["promo_id"]:
            allocation["discountApplication"] = {"__typename": "DiscountCodeApplication", "code": line["promo_id"]}
        allocations.append(allocation)
    return {
        "id": _gid("LineItem", line["id"]), "__parentId": order["id"],
        "title": variant["title"], "variantTitle": variant["variant_title"], "sku": variant["sku"],
        "variant": {"id": _gid("ProductVariant", variant["shopify_id"])}, "quantity": line["qty"],
        "originalUnitPriceSet": _money_bag(line["unit_price_minor"], currency, fx),
        "originalTotalSet": _money_bag(gross, currency, fx),
        "discountedTotalSet": _money_bag(net, currency, fx),
        "totalDiscountSet": _money_bag(line["discount_minor"], currency, fx),
        "discountAllocations": allocations,
    }


def _shop_refund(refund, order):
    bag = _money_bag(refund["amount_minor"], order["currency"], refund["fx_mxn_per_usd"])
    return {
        "id": _gid("Refund", refund["id"]), "createdAt": refund["at"], "totalRefundedSet": bag,
        "refundLineItems": {"nodes": [{
            "lineItem": {"id": _gid("LineItem", refund["line_id"])}, "quantity": refund["qty"],
            "subtotalSet": bag, "restockType": "RETURN" if refund["restock"] else "NO_RESTOCK",
        }]},
    }


def _shop_fulfillment(order, cutoff):
    if not order["ship_at"] or order["ship_at"] > cutoff:
        return []
    delivered = order["delivered_at"] if order["delivered_at"] and order["delivered_at"] <= cutoff else None
    return [{
        "id": _gid("Fulfillment", order["id"]), "createdAt": order["ship_at"],
        "updatedAt": delivered or order["ship_at"], "deliveredAt": delivered,
        "displayStatus": "DELIVERED" if delivered else "FULFILLED",
        "location": {"id": _gid("Location", 71000000001), "name": order["pool"]},
    }]


def _shop_order(order, refunds, cutoff, updated_at):
    currency, fx = order["currency"], order["fx_mxn_per_usd"]
    merchandise = _merchandise(order)
    refunds_total = sum(refund["amount_minor"] for refund in refunds)
    cancelled = order["status"] == "cancelled"
    financial_status = "PAID"
    if cancelled:
        financial_status = "VOIDED"
    elif refunds_total:
        financial_status = "REFUNDED" if refunds_total >= merchandise + order["shipping_minor"] else "PARTIALLY_REFUNDED"
    fulfillments = _shop_fulfillment(order, cutoff)
    total = merchandise + order["shipping_minor"] + order["import_minor"]
    result = {
        "id": order["id"], "name": "#" + order["id"].rsplit("/", 1)[-1],
        "createdAt": order["at"], "updatedAt": updated_at,
        "cancelledAt": updated_at if cancelled else None,
        "displayFinancialStatus": financial_status,
        "displayFulfillmentStatus": "FULFILLED" if fulfillments else "UNFULFILLED",
        "currencyCode": "USD", "presentmentCurrencyCode": currency,
        "shippingAddress": {"countryCodeV2": order["market"], "provinceCode": order.get("region")},
        "customer": {"id": _gid("Customer", order["customer_id"])} if order["customer_id"] else None,
        "tags": ["reseller-approved"] if order["segment"] == "reseller" else [],
        "discountCodes": sorted({line["promo_id"] for line in order["lines"] if line["promo_id"]}),
        "subtotalPriceSet": _money_bag(merchandise, currency, fx),
        "totalDiscountsSet": _money_bag(_order_discount(order), currency, fx),
        "totalShippingPriceSet": _money_bag(order["shipping_minor"], currency, fx),
        "originalTotalDutiesSet": _money_bag(order["import_minor"], currency, fx) if order["import_minor"] else None,
        "totalPriceSet": _money_bag(total, currency, fx),
        "currentTotalPriceSet": _money_bag(0 if cancelled else total - refunds_total, currency, fx),
        "refunds": [_shop_refund(refund, order) for refund in refunds], "fulfillments": fulfillments,
    }
    if order["utm_source"] or order["utm_campaign"]:
        result["customerJourneySummary"] = {"lastVisit": {"utmParameters": {
            "source": order["utm_source"], "campaign": order["utm_campaign"],
        }}}
    return result


def _parts(records):
    for start in range(0, len(records), PAGE_SIZE):
        index = 1 + start // PAGE_SIZE
        yield f"page-{index:04}", records[start:start + PAGE_SIZE], start + PAGE_SIZE < len(records)


def _event_batches(world, writer):
    refunds_by_order = defaultdict(list)
    for refund in world["refunds"]:
        refunds_by_order[refund["order_id"]].append(refund)
    changed_orders = defaultdict(dict)
    for order in world["orders"]:
        events = [order["known_at"]]
        events.extend(t for t in (order["ship_at"], order["delivered_at"]) if t)
        if order["channel"] == "shopify":
            events.extend(r["known_at"] for r in refunds_by_order[order["id"]])
        for event in sorted(set(events)):
            batch = writer.batch(event)
            if event <= writer.extracted_at(batch):
                changed_orders[order["account"], batch][order["id"]] = (order, event)
    return changed_orders, refunds_by_order


def _amazon_order(order, cutoff, changed_at, variants):
    currency = order["currency"]
    marketplace, market_name = AMAZON_MARKET[order["market"]]
    shipped = order["ship_at"] is not None and order["ship_at"] <= cutoff
    if order["status"] == "cancelled":
        status = "CANCELLED"
    else:
        status = "SHIPPED" if shipped else "UNSHIPPED"
    order_items = []
    for line in order["lines"]:
        variant = variants[line["variant_id"]]
        gross = line["unit_price_minor"] * line["qty"]
        discount = line["discount_minor"]
        breakdown = [{"type": "ITEM", "subtotal": _shop_money(gross, currency)}]
        if discount:
            breakdown.append({"type": "DISCOUNT", "subtotal": _shop_money(-discount, currency)})
        item = {
            "orderItemId": line["id"], "quantityOrdered": line["qty"],
            "product": {
                "asin": variant["asin"], "sellerSku": variant["seller_sku"], "title": variant["title"],
                "price": {"unitPrice": _shop_money(line["unit_price_minor"], currency)},
            },
            "proceeds": {"proceedsTotal": _shop_money(gross - discount, currency), "breakdowns": breakdown},
            "fulfillment": {"quantityFulfilled": line["qty"] if shipped else 0,
                            "quantityUnfulfilled": 0 if shipped else line["qty"]},
        }
        if line["promo_id"]:
            item["promotion"] = {"breakdowns": [{"promotionId": line["promo_id"]}]}
        order_items.append(item)
    merchandise = _merchandise(order)
    shipping = order["shipping_minor"]
    address = {"countryCode": order["market"]}
    if order.get("region"):
        address["stateOrRegion"] = order["region"]
    discount = _order_discount(order)
    items = [{"type": "ITEM", "subtotal": _shop_money(merchandise + discount, currency)}]
    if discount:
        items.append({"type": "DISCOUNT", "subtotal": _shop_money(-discount, currency)})
    if shipping:
        items.append({"type": "SHIPPING", "subtotal": _shop_money(shipping, currency)})
    return {
        "orderId": order["id"], "createdTime": order["at"], "lastUpdatedTime": changed_at,
        "programs": ["PRIME"],
        "recipient": {"deliveryAddress": address},
        "salesChannel": {"channelName": "AMAZON", "marketplaceId": marketplace, "marketplaceName": market_name},
        "fulfillment": {"fulfillmentStatus": status, "fulfilledBy": "AMAZON"},
        "proceeds": {"grandTotal": _shop_money(merchandise + shipping, currency), "breakdowns": items},
        "orderItems": order_items,
    }


def _export_orders(world, writer, variants):
    changed_orders, refunds_by_order = _event_batches(world, writer)
    for (account, batch), changes in sorted(changed_orders.items()):
        cutoff = writer.extracted_at(batch)
        rows = []
        for order, changed_at in changes.values():
            if order["account"] == SHOP:
                refunds = [r for r in refunds_by_order[order["id"]] if r["known_at"] <= cutoff]
                rows.append(_shop_order(order, refunds, cutoff, changed_at))
                rows.extend(_shop_line(line, order, variants[line["variant_id"]]) for line in order["lines"])
            else:
                rows.append(_amazon_order(order, cutoff, changed_at, variants))
        if account == SHOP:
            writer.jsonl("shopify", "orders_bulk", account, batch, rows,
                         contract=SHOPIFY_GRAPHQL + " orders/lineItems with refund and fulfillment details")
        else:
            for part, page, more in _parts(rows):
                payload = {"orders": page, "lastUpdatedBefore": cutoff}
                if more:
                    payload["pagination"] = {"nextToken": f"sim-{account}-{batch}-{part}"}
                writer.json("amazon", "search_orders", account, batch, payload, rows=len(page), part=part,
                            contract=AMAZON_ORDERS)


def _shop_balance_node(event, payout):
    fee = event["processor_fee_minor"] + event["fx_fee_minor"]
    node = {
        "id": _gid("ShopifyPaymentsBalanceTransaction", event["id"]),
        "type": event["event_type"].upper(), "transactionDate": event["at"],
        "amount": _shop_money(event["gross_minor"] + event["shipping_minor"], event["currency"]),
        "fee": _shop_money(fee, event["currency"]), "net": _shop_money(event["net_minor"], event["currency"]),
        "associatedOrder": {"id": event["order_id"], "name": "#" + event["order_id"].rsplit("/", 1)[-1]},
        "sourceType": event["event_type"].upper(), "test": False,
    }
    node["associatedPayout"] = (
        {"id": _gid("ShopifyPaymentsPayout", payout["id"]), "status": "PAID"}
        if payout else {"id": None, "status": "PENDING"}
    )
    return node


def _shop_connection(rows, key, more, part):
    return {"data": {"shopifyPaymentsAccount": {key: {
        "nodes": rows, "pageInfo": {"hasNextPage": more, "endCursor": f"sim-{part}" if more else None},
    }}}}


def _export_shop_payments(world, writer, payouts):
    balances = defaultdict(dict)
    for event in world["payment_events"]:
        if event["source"] != "shopify":
            continue
        batch = writer.batch(event["known_at"])
        payout = payouts.get(event["payout_id"])
        if payout and payout["known_at"] > writer.extracted_at(batch):
            balances[batch][event["id"]] = _shop_balance_node(event, None)
            batch = writer.batch(payout["known_at"])
        balances[batch][event["id"]] = _shop_balance_node(event, payout)
    for batch, records in sorted(balances.items()):
        for part, page, more in _parts(list(records.values())):
            writer.json("shopify", "balance_transactions", SHOP, batch,
                        _shop_connection(page, "balanceTransactions", more, part), rows=len(page), part=part,
                        contract=SHOPIFY_GRAPHQL + " ShopifyPaymentsAccount.balanceTransactions")
    shop_payouts = defaultdict(list)
    for payout in payouts.values():
        if payout["source"] == "shopify":
            shop_payouts[writer.batch(payout["known_at"])].append({
                "id": _gid("ShopifyPaymentsPayout", payout["id"]), "status": "PAID",
                "issuedAt": payout["at"], "net": _shop_money(payout["amount_minor"], payout["currency"]),
            })
    for batch, records in sorted(shop_payouts.items()):
        for part, page, more in _parts(records):
            writer.json("shopify", "payouts", SHOP, batch, _shop_connection(page, "payouts", more, part),
                        rows=len(page), part=part, contract=SHOPIFY_GRAPHQL + " ShopifyPaymentsAccount.payouts")


def _amount_components(event):
    specs = (
        ("ItemPrice", "Principal", "gross_minor", 1),
        ("ItemPrice", "Shipping", "shipping_minor", 1),
        ("ItemFees", "Commission", "referral_minor", -1),
        ("ItemFees", "FBAPerUnitFulfillmentFee", "fulfillment_fee_minor", -1),
        ("ItemFees", "PaymentProcessingFee", "processor_fee_minor", -1),
        ("ItemFees", "CurrencyConversionFee", "fx_fee_minor", -1),
    )
    return [(kind, desc, sign * event[key]) for kind, desc, key, sign in specs if event[key]]


def _amazon_financial_event(event, payout):
    marketplace_id, market_name = AMAZON_MARKET[event["market"]]
    currency = event["currency"]
    identifiers = [{"relatedIdentifierName": "ORDER_ID", "relatedIdentifierValue": event["order_id"]}]
    if payout:
        identifiers.append({"relatedIdentifierName": "SETTLEMENT_ID", "relatedIdentifierValue": payout["id"]})
    if event["refund_id"]:
        identifiers.append({"relatedIdentifierName": "REFUND_ID", "relatedIdentifierValue": event["refund_id"]})
    return {
        "transactionId": event["id"], "postedDate": event["at"],
        "transactionType": "Shipment" if event["event_type"] == "charge" else "Refund",
        "transactionStatus": "RELEASED" if payout else "DEFERRED",
        "relatedIdentifiers": identifiers,
        "sellingPartnerMetadata": {"sellingPartnerId": "SIMSELLER0001", "accountType": "PAYABLE", "marketplaceId": marketplace_id},
        "marketplaceDetails": {"marketplaceId": marketplace_id, "marketplaceName": market_name},
        "totalAmount": {"currencyCode": currency, "currencyAmount": event["net_minor"] / 100},
        "breakdowns": [
            {"breakdownType": label, "breakdownAmount": {"currencyCode": currency, "currencyAmount": amount / 100}}
            for _, label, amount in _amount_components(event)
        ],
    }


SETTLEMENT_COLUMNS = (
    "settlement-id", "settlement-start-date", "settlement-end-date", "deposit-date", "total-amount", "currency",
    "transaction-type", "order-id", "merchant-order-id", "adjustment-id", "shipment-id", "marketplace-name",
    "amount-type", "amount-description", "amount", "fulfillment-id", "posted-date", "posted-date-time",
    "order-item-code", "merchant-order-item-id", "merchant-adjustment-item-id", "sku", "quantity-purchased", "promotion-id",
)


def _apportion(amount, weights):
    """Split signed minor units by integer weights while preserving the exact total."""
    denominator = sum(weights)
    if denominator == 0:
        weights = [1] * len(weights)
        denominator = len(weights)
    products = [abs(amount) * weight for weight in weights]
    values = [value // denominator for value in products]
    order = sorted(range(len(products)), key=lambda index: -(products[index] % denominator))
    for index in order[:abs(amount) - sum(values)]:
        values[index] += 1
    return [-value for value in values] if amount < 0 else values


def _settlement_items(event, order, refund):
    lines = order["lines"]
    if refund:
        line = next(line for line in lines if line["id"] == refund["line_id"])
        for kind, description, amount in _amount_components(event):
            yield line, kind, description, amount
        return
    for kind, description, amount in _amount_components(event):
        if description == "Shipping" or not lines:
            yield None, kind, description, amount
            continue
        if description == "FBAPerUnitFulfillmentFee":
            weights = [line["qty"] for line in lines]
        else:
            weights = [line["qty"] * line["unit_price_minor"] - line["discount_minor"] for line in lines]
        for line, amount_share in zip(lines, _apportion(amount, weights)):
            if amount_share:
                yield line, kind, description, amount_share


def _settlement_rows(payout, events, orders, refunds, variants):
    header = dict.fromkeys(SETTLEMENT_COLUMNS, "")
    header.update({
        "settlement-id": payout["id"], "settlement-start-date": min(e["at"] for e in events),
        "settlement-end-date": max(e["at"] for e in events), "deposit-date": payout["at"],
        "total-amount": _money(payout["amount_minor"]), "currency": payout["currency"],
    })
    yield header
    for event in events:
        order = orders[event["order_id"]]
        refund = refunds.get(event["refund_id"])
        for line, kind, description, amount in _settlement_items(event, order, refund):
            row = dict.fromkeys(SETTLEMENT_COLUMNS, "")
            row.update({
                "settlement-id": payout["id"], "currency": payout["currency"],
                "transaction-type": "Refund" if refund else "Order",
                "adjustment-id": event["refund_id"] or "", "order-id": order["id"],
                "marketplace-name": AMAZON_MARKET[order["market"]][1],
                "amount-type": kind, "amount-description": description, "amount": _money(amount),
                "fulfillment-id": "AFN", "posted-date": event["at"][:10], "posted-date-time": event["at"],
            })
            if line:
                row.update({
                    "order-item-code": line["id"], "sku": variants[line["variant_id"]]["seller_sku"],
                    "quantity-purchased": refund["qty"] if refund else line["qty"],
                    "promotion-id": line["promo_id"] or "",
                })
            yield row


def _export_amazon_finances(world, writer, payouts, orders, refunds, variants):
    finance_batches = defaultdict(dict)
    settlement_events = defaultdict(list)
    for event in world["payment_events"]:
        if event["source"] != "amazon":
            continue
        batch = writer.batch(event["known_at"])
        payout = payouts.get(event["payout_id"])
        if payout:
            settlement_events[payout["id"]].append(event)
            if payout["known_at"] > writer.extracted_at(batch):
                finance_batches[event["account"], batch][event["id"]] = _amazon_financial_event(event, None)
                batch = writer.batch(payout["known_at"])
        finance_batches[event["account"], batch][event["id"]] = _amazon_financial_event(event, payout)
    for (account, batch), records in sorted(finance_batches.items()):
        for part, page, more in _parts(list(records.values())):
            payload = {"transactions": page}
            if more:
                payload["nextToken"] = f"sim-{account}-{batch}-{part}"
            writer.json("amazon", "financial_transactions", account, batch, {"payload": payload},
                        rows=len(page), part=part, contract=AMAZON_FINANCES)
    by_batch = defaultdict(list)
    for payout_id, events in sorted(settlement_events.items()):
        payout = payouts[payout_id]
        key = (payout["account"], writer.batch(payout["known_at"]))
        by_batch[key].extend(_settlement_rows(payout, events, orders, refunds, variants))
    for (account, batch), rows in sorted(by_batch.items()):
        writer.tsv("amazon", "settlement_v2", account, batch, rows, contract="GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2")


def _export_amazon_returns(world, writer, orders, variants):
    grouped = defaultdict(list)
    for refund in world["refunds"]:
        order = orders[refund["order_id"]]
        if order["channel"] != "amazon" or not refund["returned_at"]:
            continue
        batch = writer.batch(max(refund["known_at"], refund["returned_at"]))
        if refund["returned_at"] > writer.extracted_at(batch):
            continue
        variant = variants[refund["variant_id"]]
        grouped[order["account"], batch].append({
            "return-date": refund["returned_at"], "order-id": order["id"], "sku": variant["seller_sku"],
            "asin": variant["asin"], "fnsku": variant["fnsku"], "product-name": variant["title"],
            "quantity": refund["qty"], "fulfillment-center-id": order["pool"],
            "detailed-disposition": "SELLABLE" if refund["restock"] else "CUSTOMER_DAMAGED",
            "reason": refund["reason"], "status": "Unit returned to inventory" if refund["restock"] else "Reimbursed",
            "license-plate-number": "SIM-LPN-" + str(refund["id"]).rsplit("/", 1)[-1], "customer-comments": "",
        })
    for (account, batch), rows in sorted(grouped.items()):
        writer.tsv("amazon", "fba_returns", account, batch, rows, contract="GET_FBA_FULFILLMENT_CUSTOMER_RETURNS_DATA")


def _export_amazon_shipments(world, writer, variants):
    grouped = defaultdict(list)
    for order in world["orders"]:
        if order["channel"] != "amazon" or not order["ship_at"]:
            continue
        batch = writer.batch(order["ship_at"])
        if order["ship_at"] > writer.extracted_at(batch):
            continue
        for line in order["lines"]:
            variant = variants[line["variant_id"]]
            grouped[order["account"], batch].append({
                "shipment-date": order["ship_at"], "sku": variant["seller_sku"], "fnsku": variant["fnsku"],
                "asin": variant["asin"], "fulfillment-center-id": order["pool"], "quantity": line["qty"],
                "amazon-order-id": order["id"], "currency": order["currency"],
                "item-price-per-unit": _money(line["unit_price_minor"]), "shipping-price": "", "gift-wrap-price": "",
                "ship-city": "", "ship-state": order.get("region") or "", "ship-postal-code": "",
            })
    for (account, batch), rows in sorted(grouped.items()):
        writer.tsv("amazon", "fba_customer_shipments", account, batch, rows,
                   contract="GET_FBA_FULFILLMENT_CUSTOMER_SHIPMENT_SALES_DATA")


def _export_amazon_eligibility(world, writer, initial):
    rows = [{
        "Merchant SKU": variant["seller_sku"], "ASIN": variant["asin"], "Product name": variant["title"],
        "Offer status": "Eligible" if variant["amazon_mx"] else "Ineligible",
        "More Details": "MX Remote Fulfillment offer" if variant["amazon_mx"] else "MX offer not enrolled",
    } for variant in world["variants"]]
    writer.tsv("amazon", "remote_fulfillment_eligibility", "amazon-us", initial, rows,
               contract="GET_REMOTE_FULFILLMENT_ELIGIBILITY (MX option)")


def _export_amazon_feedback(world, writer):
    # Fixed synthetic topics by ASIN, independent of order ids or individual reviews.
    topic_sets = [
        ("Gift packaging", 42, "Clasp stiffness", 16),
        ("Finish quality", 30, "Fit and sizing", 22),
        ("Gift presentation", 26, "Chain length", 11),
    ]
    cutoff = "2026-11-20T16:00:00Z"
    for variant, (positive, praise_count, negative, issue_count) in zip(world["variants"], topic_sets):
        writer.json("amazon", "item_review_topics", "amazon-us", writer.batch(cutoff), {
            "asin": variant["asin"], "itemName": variant["title"], "marketplaceId": AMAZON_MARKET["US"][0],
            "countryCode": "US", "dateRange": {"startDate": _date_before(cutoff, 182), "endDate": cutoff},
            "topics": {
                "positiveTopics": [{"topic": positive, "asinMetrics": {"numberOfMentions": praise_count}}],
                "negativeTopics": [{"topic": negative, "asinMetrics": {"numberOfMentions": issue_count}}],
            },
        }, rows=2, part=variant["asin"], contract="Amazon SP-API Customer Feedback 2024-06-01 getItemReviewTopics")


def export_commerce(world, writer):
    """Emit each commerce extract from the same orders, refunds and cash events."""
    initial = writer.batch("2024-11-01T00:00:00Z")
    variants = {variant["id"]: variant for variant in world["variants"]}
    orders = {order["id"]: order for order in world["orders"]}
    refunds = {refund["id"]: refund for refund in world["refunds"]}
    payouts = {payout["id"]: payout for payout in world["payouts"]}
    _export_shop_catalog(world, writer, initial)
    _export_orders(world, writer, variants)
    _export_shop_payments(world, writer, payouts)
    _export_amazon_finances(world, writer, payouts, orders, refunds, variants)
    _export_amazon_returns(world, writer, orders, variants)
    _export_amazon_shipments(world, writer, variants)
    _export_amazon_eligibility(world, writer, initial)
    _export_amazon_feedback(world, writer)
