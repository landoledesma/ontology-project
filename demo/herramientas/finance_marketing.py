"""API-shaped synthetic extracts for advertising and the USD books."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP


META_DOC = "https://developers.facebook.com/docs/graph-api/reference/adaccount/insights"
GOOGLE_DOC = "https://developers.google.com/google-ads/api/rest/common/search"
QBO_ENTITY_DOC = "https://static.developer.intuit.com/output_html/qbo/docs/learn/rest-api-features.html"
QBO_REPORT_DOC = "https://static.developer.intuit.com/output_html/qbo/docs/workflows/run-reports.html"

ACCOUNTS = {
    "100": ("Checking", "Asset", "Bank"),
    "110": ("Shopify Payments clearing", "Asset", "Other Current Asset"),
    "111": ("Amazon US clearing", "Asset", "Other Current Asset"),
    "112": ("Amazon Mexico clearing", "Asset", "Other Current Asset"),
    "120": ("Inventory Asset", "Asset", "Other Current Asset"),
    "200": ("Accounts Payable", "Liability", "Accounts Payable"),
    "210": ("Sales taxes payable", "Liability", "Other Current Liability"),
    "300": ("Opening Balance Equity", "Equity", "Equity"),
    "400": ("Merchandise sales", "Revenue", "Income"),
    "410": ("Discounts", "Revenue", "Income"),
    "411": ("Merchandise refunds", "Revenue", "Income"),
    "420": ("Shipping income", "Revenue", "Income"),
    "500": ("Cost of products sold", "Expense", "Cost of Goods Sold"),
    "510": ("Payment processing and Amazon fees", "Expense", "Expense"),
    "520": ("Fulfillment and carrier costs", "Expense", "Expense"),
    "530": ("Paid media", "Expense", "Expense"),
    "535": ("Inventory count adjustments", "Expense", "Expense"),
    "540": ("FX and settlement adjustments", "Expense", "Other Expense"),
    "550": ("General operating expenses", "Expense", "Expense"),
}

CLEARING = {"shopify-us": "110", "amazon-us": "111", "amazon-mx": "112"}
BILL_ACCOUNT = {"inventory": "120", "3pl": "520", "marketing": "530", "operating": "550"}


def usd_amount(amount, currency, fx):
    if currency == "USD":
        return amount
    return int((Decimal(amount) / Decimal(str(fx))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def money_string(cents):
    sign = "-" if cents < 0 else ""
    units, fraction = divmod(abs(cents), 100)
    return f"{sign}{units}.{fraction:02d}"


def money_number(cents):
    return cents / 100


def account_ref(account):
    return {"value": account, "name": ACCOUNTS[account][0]}


def meta_row(row, campaign):
    return {
        "account_id": row["account"],
        "account_currency": row["currency"],
        "campaign_id": row["campaign_id"],
        "campaign_name": campaign["name"],
        "date_start": row["date"],
        "date_stop": row["date"],
        "spend": money_string(row["spend_minor"]),
        "impressions": str(row["impressions"]),
        "clicks": str(row["clicks"]),
        "actions": [{
            "action_type": "offsite_conversion.fb_pixel_purchase",
            "value": str(row["reported_purchases"]),
        }],
        "action_values": [{
            "action_type": "offsite_conversion.fb_pixel_purchase",
            "value": money_string(row["reported_revenue_minor"]),
        }],
    }


def google_row(row, campaign):
    return {
        "customer": {
            "resourceName": f"customers/{row['account']}",
            "currencyCode": row["currency"],
        },
        "campaign": {
            "resourceName": f"customers/{row['account']}/campaigns/{row['campaign_id']}",
            "id": str(row["campaign_id"]),
            "name": campaign["name"],
        },
        "segments": {"date": row["date"]},
        "metrics": {
            "impressions": str(row["impressions"]),
            "clicks": str(row["clicks"]),
            "costMicros": str(row["spend_minor"] * 10_000),
            "conversions": row["reported_purchases"],
            "conversionsValue": money_number(row["reported_revenue_minor"]),
        },
    }


def query_response(name, batch, records, position=1):
    return {
        "QueryResponse": {
            name: records,
            "startPosition": position,
            "maxResults": len(records),
        },
        "time": batch,
    }


def journal_entry(entry_id, txn_date, modified_at, note, amounts):
    if sum(amounts.values()):
        raise ValueError(f"Unbalanced journal entry {entry_id}: {amounts}")
    return {
        "Id": entry_id,
        "SyncToken": "0",
        "MetaData": {"CreateTime": modified_at, "LastUpdatedTime": modified_at},
        "DocNumber": entry_id,
        "TxnDate": txn_date,
        "CurrencyRef": {"value": "USD"},
        "PrivateNote": note,
        "Line": [
            {
                "Id": str(index),
                "Amount": money_number(abs(amount)),
                "DetailType": "JournalEntryLineDetail",
                "JournalEntryLineDetail": {
                    "PostingType": "Debit" if amount > 0 else "Credit",
                    "AccountRef": account_ref(account),
                },
            }
            for index, (account, amount) in enumerate(sorted(amounts.items()), 1)
            if amount
        ],
    }


def report_header(name, start, end, timestamp):
    return {
        "Header": {
            "Time": timestamp,
            "ReportName": name,
            "ReportBasis": "Accrual",
            "StartPeriod": start,
            "EndPeriod": end,
            "SummarizeColumnsBy": "Total",
            "Currency": "USD",
        },
        "Columns": {"Column": [
            {"ColTitle": "", "ColType": "Account"},
            {"ColTitle": "Total", "ColType": "Money"},
        ]},
    }


def report_data(account, amount):
    return {
        "type": "Data",
        "ColData": [{"id": account, "value": ACCOUNTS[account][0]}, {"value": money_string(amount)}],
    }


def report_section(group, label, accounts, sign):
    rows = [report_data(account, sign * amount) for account, amount in accounts.items() if amount]
    total = sign * sum(accounts.values())
    return {
        "type": "Section",
        "group": group,
        "Header": {"ColData": [{"value": label}, {"value": ""}]},
        "Rows": {"Row": rows},
        "Summary": {"ColData": [{"value": f"Total {label}"}, {"value": money_string(total)}]},
    }


def report_total(group, label, amount):
    return {
        "type": "Section",
        "group": group,
        "Summary": {"ColData": [{"value": label}, {"value": money_string(amount)}]},
    }


def export_marketing(world, writer):
    campaigns = {campaign["id"]: campaign for campaign in world["campaigns"]}
    batches = defaultdict(list)
    for row in world["ad_insights"]:
        batch = writer.batch(row["known_at"])
        batches[row["source"], row["account"], batch].append(row)

    for (source, account, batch), rows in sorted(batches.items()):
        rows.sort(key=lambda row: (row["date"], row["campaign_id"], row["known_at"]))
        page_size = 120 if source == "meta" else 10_000
        for start in range(0, len(rows), page_size):
            page_number = start // page_size + 1
            page = rows[start:start + page_size]
            has_next = start + page_size < len(rows)
            if source == "meta":
                payload = {"data": [meta_row(row, campaigns[row["campaign_id"]]) for row in page]}
                if has_next:
                    token = f"fixture-{batch}-{page_number}"
                    payload["paging"] = {
                        "cursors": {"after": token},
                        "next": f"https://graph.facebook.com/act_{account}/insights?after={token}",
                    }
                writer.json(
                    "meta_ads", "campaign_insights", account, batch, payload,
                    rows=len(page), part=f"page-{page_number:03}", contract=META_DOC,
                )
            else:
                payload = {"results": [google_row(row, campaigns[row["campaign_id"]]) for row in page]}
                if has_next:
                    payload["nextPageToken"] = f"fixture-{batch}-{page_number}"
                writer.json(
                    "google_ads", "campaign_metrics", account, batch, payload,
                    rows=len(page), part=f"page-{page_number:03}", contract=GOOGLE_DOC,
                )


def account_entities():
    return [
        {
            "Id": account,
            "SyncToken": "0",
            "Name": name,
            "FullyQualifiedName": name,
            "Classification": classification,
            "AccountType": account_type,
            "CurrencyRef": {"value": "USD"},
            "Active": True,
        }
        for account, (name, classification, account_type) in ACCOUNTS.items()
    ]


def bill_entity(bill, paid):
    cost_account = BILL_ACCOUNT[bill["kind"]]
    amount = money_number(bill["amount_usd_cents"])
    updated_at = max(bill["known_at"], bill["paid_at"]) if paid else bill["known_at"]
    return {
        "Id": bill["id"],
        "DocNumber": bill["id"],
        "SyncToken": "1" if paid else "0",
        "MetaData": {"CreateTime": bill["known_at"], "LastUpdatedTime": updated_at},
        "TxnDate": bill["date"],
        "DueDate": bill["due_date"],
        "CurrencyRef": {"value": "USD"},
        "VendorRef": {"value": bill["supplier_id"]},
        "APAccountRef": account_ref("200"),
        "PrivateNote": bill["ref"],
        "TotalAmt": amount,
        "Balance": 0 if paid else amount,
        "Line": [{
            "Id": "1",
            "Amount": amount,
            "DetailType": "AccountBasedExpenseLineDetail",
            "AccountBasedExpenseLineDetail": {"AccountRef": account_ref(cost_account)},
        }],
    }


def bill_payment_entity(bill, known_at):
    amount = money_number(bill["amount_usd_cents"])
    return {
        "Id": f"BP-{bill['id']}",
        "SyncToken": "0",
        "MetaData": {"CreateTime": known_at, "LastUpdatedTime": known_at},
        "TxnDate": bill["paid_at"][:10],
        "CurrencyRef": {"value": "USD"},
        "VendorRef": {"value": bill["supplier_id"]},
        "TotalAmt": amount,
        "PayType": "Check",
        "CheckPayment": {"BankAccountRef": account_ref("100")},
        "Line": [{"Amount": amount, "LinkedTxn": [{"TxnId": bill["id"], "TxnType": "Bill"}]}],
    }


def deposit_entity(payout, bank_amount, clearing_amount):
    variance = bank_amount - clearing_amount
    allocations = {CLEARING[payout["account"]]: clearing_amount}
    if variance:
        allocations["540"] = variance
    return {
        "Id": payout["id"],
        "SyncToken": "0",
        "MetaData": {"CreateTime": payout["known_at"], "LastUpdatedTime": payout["known_at"]},
        "TxnDate": payout["at"][:10],
        "DepositToAccountRef": account_ref("100"),
        "CurrencyRef": {"value": "USD"},
        "TotalAmt": money_number(bank_amount),
        "PrivateNote": f"Channel payout {payout['id']}",
        "Line": [
            {
                "Id": str(index),
                "Amount": money_number(amount),
                "DetailType": "DepositLineDetail",
                "DepositLineDetail": {"AccountRef": account_ref(account)},
            }
            for index, (account, amount) in enumerate(allocations.items(), 1)
        ],
    }


def activity_postings(world, writer):
    orders = {order["id"]: order for order in world["orders"]}
    variants = {variant["id"]: variant for variant in world["variants"]}
    final_cutoff = world["cutoffs"][-1]
    groups = defaultdict(lambda: defaultdict(int))
    payout_clearing = defaultdict(int)

    for event in world["payment_events"]:
        order = orders[event["order_id"]]
        event_currency, event_fx = event["currency"], event["fx_mxn_per_usd"]
        gross = usd_amount(event["gross_minor"], event_currency, event_fx)
        shipping = usd_amount(event["shipping_minor"], event_currency, event_fx)
        net = usd_amount(event["net_minor"], event_currency, event_fx)
        fees = usd_amount(sum(event[key] for key in (
            "processor_fee_minor", "fx_fee_minor", "referral_minor", "fulfillment_fee_minor",
        )), event_currency, event_fx)
        postings = {CLEARING[event["account"]]: net, "420": -shipping, "510": fees}
        if event["event_type"] == "charge":
            order_discount = sum(line["discount_minor"] for line in order["lines"])
            discount = usd_amount(order_discount, order["currency"], order["fx_mxn_per_usd"])
            postings["400"] = -(gross + discount)
            postings["410"] = discount
        else:
            postings["411"] = -gross
        rounding = sum(postings.values())
        if abs(rounding) > 2:
            raise ValueError(f"Payment event {event['id']} has an unexplained balance of {rounding} cents")
        postings["540"] = -rounding
        if event.get("payout_id"):
            payout_clearing[event["payout_id"]] += net

        key = (writer.batch(event["known_at"]), event["at"][:10], event["account"])
        for account, amount in postings.items():
            groups[key][account] += amount

    for order in world["orders"]:
        if not order["ship_at"]:
            continue
        known_at = max(order["known_at"], order["ship_at"])
        if known_at > final_cutoff:
            continue
        key = (writer.batch(known_at), order["ship_at"][:10], "Fulfilled merchandise")
        cogs = order["cogs_usd_cents"]
        groups[key]["120"] -= cogs
        groups[key]["500"] += cogs

    for refund in world["refunds"]:
        if not refund["restock"] or not refund["returned_at"]:
            continue
        known_at = max(refund["known_at"], refund["returned_at"])
        if known_at > final_cutoff:
            continue
        key = (writer.batch(known_at), refund["returned_at"][:10], "Returned sellable merchandise")
        cogs = variants[refund["variant_id"]]["cost_usd_cents"] * refund["qty"]
        groups[key]["120"] += cogs
        groups[key]["500"] -= cogs

    for movement in world["inventory_movements"]:
        if movement["movement_type"] != "cycle_count_adjustment":
            continue
        known_at = max(movement["known_at"], movement["occurred_at"])
        if known_at > final_cutoff:
            continue
        key = (writer.batch(known_at), movement["occurred_at"][:10], "Inventory count adjustment")
        adjustment = variants[movement["variant_id"]]["cost_usd_cents"] * movement["on_hand_delta"]
        groups[key]["120"] += adjustment
        groups[key]["535"] -= adjustment

    return groups, payout_clearing


def financial_reports(start, end, extracted, period, balances):
    income = select_accounts(period, ("400", "410", "411", "420"))
    cost = select_accounts(period, ("500",))
    expenses = select_accounts(period, ("510", "520", "530", "535", "550"))
    other = select_accounts(period, ("540",))
    gross_profit = -sum(income.values()) - sum(cost.values())
    operating_result = gross_profit - sum(expenses.values())
    profit_and_loss = report_header("ProfitAndLoss", start, end, extracted)
    profit_and_loss["Rows"] = {"Row": [
        report_section("Income", "Income", income, -1),
        report_section("COGS", "Cost of Goods Sold", cost, 1),
        report_total("GrossProfit", "Gross Profit", gross_profit),
        report_section("Expenses", "Expenses", expenses, 1),
        report_total("NetOperatingIncome", "Net Operating Income", operating_result),
        report_section("OtherExpenses", "Other Expenses", other, 1),
        report_total("NetIncome", "Net Income", operating_result - sum(other.values())),
    ]}

    assets = select_accounts(balances, ("100", "110", "111", "112", "120"))
    liabilities = select_accounts(balances, ("200", "210"))
    equity = report_section("Equity", "Equity", select_accounts(balances, ("300",)), -1)
    earnings = -sum(amount for account, amount in balances.items()
                    if ACCOUNTS[account][1] in ("Revenue", "Expense"))
    equity["Rows"]["Row"].append({
        "type": "Data",
        "ColData": [{"value": "Net income since opening"}, {"value": money_string(earnings)}],
    })
    total_equity = -balances.get("300", 0) + earnings
    equity["Summary"]["ColData"][1]["value"] = money_string(total_equity)
    total_liabilities_and_equity = -sum(liabilities.values()) + total_equity
    if sum(assets.values()) != total_liabilities_and_equity:
        raise ValueError(f"Balance sheet does not reconcile at {extracted}")

    balance_sheet = report_header("BalanceSheet", end, end, extracted)
    balance_sheet["Rows"] = {"Row": [
        report_section("Assets", "Assets", assets, 1),
        report_section("Liabilities", "Liabilities", liabilities, -1),
        equity,
        report_total("TotalLiabilitiesAndEquity", "Total Liabilities and Equity", total_liabilities_and_equity),
    ]}
    return profit_and_loss, balance_sheet


def select_accounts(postings, account_ids):
    return {account: postings.get(account, 0) for account in account_ids}


def export_finance(world, writer):
    start_day = min(order["at"][:10] for order in world["orders"])
    start_at = f"{start_day}T00:00:00Z"
    opening_batch = writer.batch(start_at)
    entities = defaultdict(dict)
    postings = []

    def add_entity(resource, batch, record):
        entities[resource, batch][record["Id"]] = record

    def add_posting(known_at, transaction_date, amounts):
        if sum(amounts.values()):
            raise ValueError(f"Unbalanced QuickBooks transaction on {transaction_date}: {amounts}")
        postings.append((known_at, transaction_date, amounts))

    def add_journal(batch, txn_date, entry_id, note, amounts):
        known_at = writer.extracted_at(batch)
        record = journal_entry(entry_id, txn_date, known_at, note, amounts)
        if record["Line"]:
            add_entity("journal_entries", batch, record)
            add_posting(known_at, txn_date, amounts)

    for account in account_entities():
        add_entity("accounts", opening_batch, account)

    opening_cash = world["opening_cash_usd_cents"]
    opening_inventory = world["opening_inventory_usd_cents"]
    add_journal(opening_batch, start_day, "JE-OPEN", "Opening ledger balances", {
        "100": opening_cash,
        "120": opening_inventory,
        "300": -(opening_cash + opening_inventory),
    })

    activity, payout_clearing = activity_postings(world, writer)
    for (batch, txn_date, label), amounts in sorted(activity.items()):
        entry_id = f"JE-{txn_date}-{batch}-{label.replace(' ', '-')}"
        add_journal(batch, txn_date, entry_id, label, amounts)

    for payout in world["payouts"]:
        known_at = payout["known_at"]
        bank = usd_amount(payout["amount_minor"], payout["currency"], payout["fx_mxn_per_usd"])
        clearing = payout_clearing[payout["id"]]
        if clearing <= 0 or bank <= 0:
            raise ValueError(f"Deposit {payout['id']} must settle positive clearing activity")
        add_entity("deposits", writer.batch(known_at), deposit_entity(payout, bank, clearing))
        add_posting(known_at, payout["at"][:10], {
            "100": bank,
            CLEARING[payout["account"]]: -clearing,
            "540": clearing - bank,
        })

    for bill in world["bills"]:
        known_at = bill["known_at"]
        amount = bill["amount_usd_cents"]
        add_entity("bills", writer.batch(known_at), bill_entity(bill, paid=False))
        add_posting(known_at, bill["date"], {BILL_ACCOUNT[bill["kind"]]: amount, "200": -amount})
        paid_at = bill["paid_at"]
        if paid_at:
            payment_known_at = max(known_at, paid_at)
            batch = writer.batch(payment_known_at)
            add_entity("bill_payments", batch, bill_payment_entity(bill, payment_known_at))
            add_entity("bills", batch, bill_entity(bill, paid=True))
            add_posting(payment_known_at, paid_at[:10], {"200": amount, "100": -amount})

    response_keys = {
        "accounts": "Account",
        "bills": "Bill",
        "bill_payments": "BillPayment",
        "deposits": "Deposit",
        "journal_entries": "JournalEntry",
    }
    for (resource, batch), by_id in sorted(entities.items()):
        records = list(by_id.values())
        records.sort(key=lambda row: (row.get("TxnDate", ""), row["Id"]))
        page_size = 750
        extracted = writer.extracted_at(batch)
        for offset in range(0, len(records), page_size):
            page = records[offset:offset + page_size]
            writer.json(
                "quickbooks", resource, "qbo-usd", batch,
                query_response(response_keys[resource], extracted, page, position=offset + 1),
                rows=len(page), part=f"page-{offset // page_size + 1:03}", contract=QBO_ENTITY_DOC,
            )

    report_batches = {batch for _, batch in entities}
    report_batches.update(writer.batch(cutoff) for cutoff in world["cutoffs"])
    for batch in sorted(report_batches, key=writer.extracted_at):
        extracted = writer.extracted_at(batch)
        end = extracted[:10]
        month_start = f"{end[:7]}-01"
        balances = defaultdict(int)
        period = defaultdict(int)
        for known_at, txn_date, amounts in postings:
            if known_at > extracted or txn_date > end:
                continue
            for account, amount in amounts.items():
                balances[account] += amount
                if txn_date >= month_start:
                    period[account] += amount
        profit_and_loss, balance_sheet = financial_reports(month_start, end, extracted, period, balances)
        writer.json(
            "quickbooks", "profit_and_loss", "qbo-usd", batch, profit_and_loss,
            rows=len(profit_and_loss["Rows"]["Row"]), contract=QBO_REPORT_DOC,
        )
        writer.json(
            "quickbooks", "balance_sheet", "qbo-usd", batch, balance_sheet,
            rows=len(balance_sheet["Rows"]["Row"]), contract=QBO_REPORT_DOC,
        )


def export_finance_marketing(world, writer):
    export_marketing(world, writer)
    export_finance(world, writer)
