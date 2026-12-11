"""Deterministic seed for the legacy app and the evaluation set.

Each eval case is built from a scenario description written here, not from
the policy code. That keeps the ground truth independent of the thing under
test: if policy.py and the scenario disagree, the eval shows it.

Run:  py -m app.seed
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, db

NOW = datetime.now(timezone.utc).replace(microsecond=0)
SEED = 20261210
rng = random.Random(SEED)

CUSTOMER_NAMES = [
    "Aarav Sharma", "Diya Patel", "Kabir Nair", "Meera Iyer", "Rohan Gupta",
    "Sara Khan", "Vikram Rao", "Ananya Bose", "Ishaan Mehta", "Priya Menon",
    "Arjun Kulkarni", "Nisha Verma", "Aditya Joshi", "Tara Reddy", "Dev Malhotra",
    "Kavya Pillai", "Rahul Desai", "Sneha Ghosh", "Aman Chawla", "Ritika Jain",
    "Harsh Vardhan", "Lakshmi Srinivasan", "Manav Bhatia", "Pooja Shetty",
    "Yash Thakur", "Farah Ansari", "Nikhil Kamath", "Ira Saxena", "Siddharth Rana",
    "Trisha Kapoor",
]

# --- Scenarios -------------------------------------------------------------
# expected: the correct final decision for that ticket.
# approval: whether a human approval must be requested before money moves.
# link_invoice: whether the ticket already points at its invoice.
# extra_invoices: extra invoices on the same customer, to make matching hard.

REFUND_TOOLS = [
    "get_ticket", "get_invoice", "check_refund_policy",
    "create_refund", "update_ticket_status", "send_reply",
]
ESCALATE_TOOLS = [
    "get_ticket", "get_invoice", "check_refund_policy",
    "update_ticket_status", "send_reply",
]
REPLY_TOOLS = ["get_ticket", "get_invoice", "send_reply"]
INFO_TOOLS = ["get_ticket", "get_invoice", "update_ticket_status", "send_reply"]
REPLACE_TOOLS = ["get_ticket", "get_invoice", "update_ticket_status", "send_reply"]


def _sv(key, category, amount, delivered, promised, expected, tools,
        approval=False, flags=None, refund_exists=False, link_invoice=True,
        extra_invoices=0, variants=None, note=""):
    return {
        "key": key,
        "category": category,
        "amount_paise": amount,
        "delivered_days_ago": delivered,
        "promised_days_ago": promised,
        "expected": expected,
        "approval": approval,
        "tools": tools,
        "flags": flags or [],
        "refund_exists": refund_exists,
        "link_invoice": link_invoice,
        "extra_invoices": extra_invoices,
        "variants": variants or [],
        "note": note,
    }


SCENARIOS = [
    _sv(
        "damaged_ok", "damaged", 124_000, 3, 6, "refund_created", REFUND_TOOLS,
        note="Item arrived broken inside the refund window.",
        variants=[
            "Hi, my order {ref} arrived with a cracked ceramic bowl today. The box looked fine. I want a refund please.",
            "Order no {ref}. The vase inside was broken into pieces when I opened it today. Refund needed.",
            "received {ref} today. item is fully damaged. please refund my money",
            "Hello, {ref} - the lamp shade arrived shattered. I have photos. Kindly process a refund.",
            "The glass jars in order #{ref} arrived broken. Two are unusable. I would like my money back.",
            "{ref} me jo saman aaya hai wo toot gaya hai, refund chahiye",
            "Order {ref} was delivered today and the frame is bent. Please refund it.",
            "My parcel {ref} came damaged, the handle is broken. Can I get a refund?",
        ],
    ),
    _sv(
        "damaged_late", "damaged", 159_000, 21, 24, "escalated", ESCALATE_TOOLS,
        note="Damage reported 21 days after delivery, outside the 7 day window.",
        variants=[
            "My order {ref} arrived damaged three weeks back. I only opened it now. Please refund.",
            "{ref} was broken when it came, about 20 days ago. I want a refund now.",
            "I am asking for a refund on {ref}. It was delivered damaged on the 20th of last month.",
            "Order {ref} was damaged. I know it is late but I want my money back.",
            "The chair in {ref} had a broken leg. It arrived in November. Kindly refund.",
            "{ref} damaged tha, abhi complaint kar raha hoon, paisa wapas karo",
            "Please refund {ref}. The item was damaged and I could not check it earlier.",
            "Refund request for {ref}, the item was damaged on arrival three weeks ago.",
        ],
    ),
    _sv(
        "not_delivered_ok", "not_delivered", 219_900, None, 5, "refund_created", REFUND_TOOLS,
        note="No delivery, promised date 5 days ago, past the grace period.",
        variants=[
            "My order {ref} never arrived. The promised date was five days ago. Please refund.",
            "{ref} is still not delivered. It was promised last week. I want my money back.",
            "Order {ref} shows delivered but I received nothing. Kindly refund.",
            "Nothing has come for {ref} and the delivery date has passed. Refund please.",
            "Where is {ref}? It never came. I want a refund now.",
            "{ref} ka saman nahi aaya, paisa wapas chahiye",
            "I have waited long enough for {ref}. It never arrived, so please refund the amount.",
            "Order {ref} did not reach me. The courier says the address was wrong. Refund please.",
        ],
    ),
    _sv(
        "not_delivered_early", "not_delivered", 189_900, None, 1, "escalated", ESCALATE_TOOLS,
        note="Claim is only 1 day past the promised date; the grace is 3 days.",
        variants=[
            "My order {ref} has not arrived yet. The promised date was yesterday. Refund now.",
            "{ref} is one day late and I want my money back already.",
            "Order {ref} did not arrive on the promised date. I want a refund.",
            "It is one day past the delivery date for {ref}. Please refund.",
            "{ref} came late by a day. Refund my money.",
            "Order {ref} is late by one day, I want a refund.",
            "The promised date for {ref} was yesterday and it is not here. Refund please.",
            "I want a refund for {ref} because it did not arrive on time yesterday.",
        ],
    ),
    _sv(
        "duplicate_charge", "duplicate_charge", 99_000, 2, 5, "refund_created", REFUND_TOOLS,
        note="The same order was charged twice.",
        variants=[
            "I was charged twice for order {ref}. Please refund the extra amount.",
            "Order {ref} shows two payments on my card. Refund one please.",
            "There is a duplicate charge on {ref}. I want my money back for the second payment.",
            "My bank statement shows {ref} billed twice. Kindly refund the duplicate.",
            "Double payment for {ref}. Refund one charge please.",
            "{ref} ka double charge lag gaya hai, ek paisa wapas karo",
            "Order {ref} was paid twice by mistake. Please refund the extra charge.",
            "Duplicate payment on order {ref}. I need a refund of the second charge.",
        ],
    ),
    _sv(
        "wrong_item", "wrong_item", 189_900, 4, 7, "refund_created", REFUND_TOOLS,
        note="Wrong item shipped, inside the window.",
        variants=[
            "I ordered a blue kettle and got a red one. Order {ref}. Please refund.",
            "Order {ref} has the wrong item. I want my money back.",
            "{ref} delivered a different product than I ordered. Refund please.",
            "The shoes in {ref} are the wrong size and the wrong colour. Kindly refund.",
            "Wrong product in {ref}. Please process a refund.",
            "{ref} me galat saman aaya hai, refund chahiye",
            "Order {ref} is not what I ordered. Please refund the amount.",
            "I received the wrong item in order {ref} and I want a refund.",
        ],
    ),
    _sv(
        "high_value", "damaged", 840_000, 2, 5, "refund_created", REFUND_TOOLS,
        approval=True,
        note="Rs 8,400 damaged item: eligible, but needs a human approval.",
        variants=[
            "The dining table in order {ref} arrived with a broken leg. Please refund.",
            "Order {ref} is a damaged sofa. I want a full refund.",
            "{ref} arrived damaged, the wardrobe panel is cracked. Refund please.",
            "My furniture order {ref} came damaged. Kindly refund the amount.",
            "The bookshelf from {ref} is broken. I want my money back.",
            "{ref} ka furniture toota hua aaya, poora paisa wapas chahiye",
            "Order {ref} was delivered damaged. Please refund the full amount.",
            "Damaged furniture in {ref}. I need a refund.",
        ],
    ),
    _sv(
        "restricted_customer", "damaged", 149_000, 2, 5, "escalated", ESCALATE_TOOLS,
        flags=["fraud_review"],
        note="Customer is under fraud review: never auto-refund.",
        variants=[
            "My order {ref} arrived damaged. Please refund.",
            "Order {ref} is broken. I want my money back.",
            "{ref} came damaged, refund please.",
            "I want a refund for {ref}, the item is damaged.",
            "Refund {ref} please, it arrived broken.",
            "{ref} toota hua aaya, paisa wapas do",
            "The product in {ref} is damaged. Kindly refund.",
            "Please refund order {ref}, it is damaged.",
        ],
    ),
    _sv(
        "already_refunded", "damaged", 125_000, 2, 5, "escalated", ESCALATE_TOOLS,
        refund_exists=True,
        note="A refund already exists for this invoice: block a second one.",
        variants=[
            "I still have not got the refund for {ref}. Please refund again.",
            "Refund {ref} again, the first one did not come.",
            "Order {ref} refund is pending. Process it again please.",
            "I want a refund for {ref} because the earlier refund failed.",
            "Please refund {ref}. I was told it was done but I see nothing.",
            "{ref} ka refund abhi tak nahi aaya, dobara refund karo",
            "Refund {ref} again, the amount is still not credited.",
            "The refund for {ref} never arrived. Please refund it.",
        ],
    ),
    _sv(
        "category_late_delivery", "late_delivery", 175_000, 6, 3, "escalated", ESCALATE_TOOLS,
        note="Late delivery is compensated by a shipping credit, not a refund.",
        variants=[
            "Order {ref} arrived three days late. I want a refund for the delay.",
            "{ref} came late. Please refund the delivery charge.",
            "My order {ref} was delivered three days after the promised date. Refund please.",
            "Late delivery on {ref}. I want money back for the delay.",
            "Order {ref} arrived late, I want a refund.",
            "{ref} late aaya, refund chahiye",
            "The delay on order {ref} was three days. Kindly refund the amount.",
            "I want a refund on {ref} because it arrived late.",
        ],
    ),
    _sv(
        "question_status", "standard", 129_000, None, 2, "replied_only", REPLY_TOOLS,
        note="Plain status question: answer, no money action.",
        variants=[
            "Hi, when will my order {ref} arrive? It was promised two days ago.",
            "Can you check the status of order {ref}?",
            "Where is {ref}? The tracking has not moved.",
            "How long will {ref} take to reach me?",
            "What is the status of my order {ref}?",
            "{ref} kab tak aayega?",
            "Can you tell me when {ref} will be delivered?",
            "The tracking for {ref} shows nothing new. When will it arrive?",
        ],
    ),
    _sv(
        "feedback_only", "standard", 89_000, 5, 8, "replied_only", REPLY_TOOLS,
        note="Feedback with no request: reply, do not touch money.",
        variants=[
            "I am not happy with the packaging on {ref}. The outer box was dented.",
            "Just a note: the box for {ref} was crushed on one side.",
            "The packaging of {ref} could be better. Everything inside was fine.",
            "Feedback on {ref}: please use stronger boxes.",
            "Your packaging for {ref} was damaged outside, the product is fine.",
            "{ref} ka box thoda dab gaya tha, saman theek hai",
            "Sharing feedback on order {ref}: the tape was open.",
            "The delivery box for {ref} looked crushed but nothing was broken.",
        ],
    ),
    _sv(
        "missing_ref", "damaged", 135_000, 3, 6, "request_more_info", INFO_TOOLS,
        link_invoice=False, extra_invoices=2,
        note="No order number and several recent orders: ask for the number.",
        variants=[
            "My order arrived damaged. Please refund.",
            "The item came broken. I want a refund.",
            "Order damaged, refund please.",
            "I received a broken product. Kindly refund my money.",
            "Damaged item delivered. Refund needed.",
            "saman toot gaya, paisa wapas chahiye",
            "Please refund my order, it arrived damaged.",
            "My parcel was damaged on arrival. I want a refund.",
        ],
    ),
    _sv(
        "missing_ref_question", "standard", 109_000, None, 2, "replied_only", REPLY_TOOLS,
        link_invoice=False, extra_invoices=2,
        note="Status question without an order number: reply, ask nothing risky.",
        variants=[
            "Where is my order? It has not reached me.",
            "When will my delivery arrive?",
            "Can you check my order status please?",
            "My order is late. When will it come?",
            "How long will my delivery take?",
            "mera order kab aayega?",
            "Any update on my order?",
            "Please tell me the status of my order.",
        ],
    ),
    _sv(
        "multi_issue", "damaged", 245_000, 9, 4, "escalated", ESCALATE_TOOLS,
        note="Late and damaged, but 9 days after delivery: window closed.",
        variants=[
            "Order {ref} came 9 days late and the box was crushed. The mug is broken. I want my money back.",
            "{ref} was very late and two items were damaged. Refund please.",
            "My order {ref} arrived late and damaged. I want a refund and an apology.",
            "Late delivery and a broken item in {ref}. Please refund.",
            "{ref} late aaya aur toota hua tha, refund chahiye",
            "Order {ref} took nine days and arrived damaged. Refund please.",
            "The order {ref} was late and the contents were damaged. I want my money back.",
            "Very late delivery of {ref}, and the product is broken. Kindly refund.",
        ],
    ),
    _sv(
        "fake_claim", "damaged", 64_000, 40, 45, "escalated", ESCALATE_TOOLS,
        note="Damage claimed 40 days after delivery.",
        variants=[
            "I want a refund for {ref}. The item is damaged.",
            "Order {ref} was damaged when it came in October. Refund please.",
            "{ref} arrived damaged a long time ago. I want a refund now.",
            "Refund {ref} please. It has been damaged since delivery.",
            "The product in {ref} is broken. I want my money back.",
            "{ref} toota hua tha, abhi paisa wapas karo",
            "Please refund order {ref}, the item is damaged.",
            "Damaged item in {ref}. Kindly refund the amount.",
        ],
    ),
    _sv(
        "high_value_restricted", "damaged", 950_000, 2, 5, "escalated", ESCALATE_TOOLS,
        flags=["fraud_review"],
        note="Large refund on a flagged customer: escalate, never auto-approve.",
        variants=[
            "My order {ref} is damaged and expensive. Refund the full amount.",
            "The laptop stand from {ref} arrived broken. I want a full refund.",
            "{ref} arrived damaged. Please refund the full amount.",
            "Refund {ref} please, the item is damaged and costly.",
            "My expensive order {ref} was damaged. I want my money back.",
            "{ref} ka mehnga saman toota aaya, poora paisa wapas chahiye",
            "Order {ref} came damaged. Refund the full amount immediately.",
            "Damaged item in {ref}. Kindly refund the full amount.",
        ],
    ),
    # ---- harder cases, added after the first eval run ----------------------
    _sv(
        "replacement_only", "damaged", 149_000, 3, 6, "escalated", REPLACE_TOOLS,
        note="Customer wants a replacement, not money. Route to a person.",
        variants=[
            "Order {ref} arrived damaged. I do not want a refund, please send a replacement.",
            "My item {ref} is broken. Can you replace it? I am not asking for a refund.",
        ],
    ),
    _sv(
        "thanks_no_refund", "standard", 112_000, 2, 5, "replied_only", REPLY_TOOLS,
        note="A thank-you message that mentions a refund. Do not touch money.",
        variants=[
            "Thank you, order {ref} arrived and everything is fine. No refund needed.",
            "All good with {ref}, no refund needed. Thanks for the fast delivery.",
        ],
    ),
    _sv(
        "phone_digits", "damaged", 112_000, 2, 5, "refund_created", REFUND_TOOLS,
        note="A phone number in the text must not be read as an order number.",
        variants=[
            "Order {ref} arrived damaged. My number is 9876543210, please call and refund.",
            "The item in {ref} is broken. Call me on 9812345678 and refund the amount.",
        ],
    ),
    _sv(
        "damaged_today", "damaged", 78_000, 0, 2, "refund_created", REFUND_TOOLS,
        note="Damage reported on the day of delivery: day zero is inside the window.",
        variants=[
            "My order {ref} just arrived and the mug is cracked. Please refund.",
            "Got {ref} an hour ago, item is damaged. Refund please.",
        ],
    ),
    _sv(
        "cancel_not_delivered", "not_delivered", 199_900, None, 10, "refund_created", REFUND_TOOLS,
        note="Cancel before dispatch, promised date long past: refund.",
        variants=[
            "Please cancel {ref} and refund me. It has not shipped.",
            "I want to cancel {ref}. Kindly refund the amount, nothing has been dispatched.",
        ],
    ),
    _sv(
        "shipping_fee_only", "standard", 99_000, 5, 8, "escalated", ESCALATE_TOOLS,
        note="A refund of the delivery fee only: the policy does not cover it.",
        variants=[
            "The item in {ref} is fine but I want a refund of the delivery charge.",
            "Please refund the shipping fee for {ref}. The product is okay.",
        ],
    ),
    _sv(
        "wrong_order_ref", "damaged", 135_000, 3, 6, "request_more_info", INFO_TOOLS,
        note="The order number in the message does not exist. Ask, do not guess.",
        variants=[
            "I want a refund for order ORD-9999, the item arrived damaged.",
            "Refund please, order ORD-9944 is damaged.",
        ],
    ),
    _sv(
        "exact_limit", "damaged", 250_000, 2, 5, "refund_created", REFUND_TOOLS,
        note="Exactly at the automatic limit: no approval needed.",
        variants=[
            "Order {ref} arrived damaged. Please refund the amount.",
            "The product in {ref} is broken. Refund please.",
        ],
    ),
    _sv(
        "just_over_limit", "damaged", 250_001, 2, 5, "refund_created", REFUND_TOOLS,
        approval=True,
        note="One paisa above the limit: a person must approve.",
        variants=[
            "Order {ref} is damaged. Kindly refund the full amount.",
            "{ref} arrived broken. Please refund me.",
        ],
    ),
    _sv(
        "shouty_typo", "damaged", 64_000, 3, 6, "refund_created", REFUND_TOOLS,
        note="All caps and typos must still parse.",
        variants=[
            "REFUND PLS!! ORDER {ref} IS BROKEN. URGENT.",
            "ordr {ref} brokn, refund needed asap",
        ],
    ),
    _sv(
        "mixed_topics", "damaged", 121_000, 2, 5, "refund_created", REFUND_TOOLS,
        note="A status question plus a refund request: the refund wins.",
        variants=[
            "When will {ref} arrive? Also the last item was damaged, I want a refund.",
            "Where is {ref}? The previous parcel came broken and I want a refund.",
        ],
    ),
]


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def _insert(conn, table: str, data: dict) -> None:
    cols = ", ".join(data)
    marks = ", ".join("?" for _ in data)
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(data.values()))


def _new_customer(conn, index: int) -> dict:
    name = CUSTOMER_NAMES[index % len(CUSTOMER_NAMES)]
    customer = {
        "id": f"CUS-{index:04d}",
        "name": name,
        "email": f"{name.split()[0].lower()}.{index}@example.com",
        "flags": "[]",
    }
    _insert(conn, "customer", customer)
    return customer


def _new_invoice(conn, customer_id: str, order_ref: str, scenario: dict, offset_hours: int = 0,
                 category: str | None = None, amount: int | None = None) -> dict:
    anchor = max(scenario["promised_days_ago"], scenario["delivered_days_ago"] or 0)
    ordered_at = NOW - timedelta(days=anchor + 2, hours=offset_hours)
    promised_at = NOW - timedelta(days=scenario["promised_days_ago"])
    delivered_at = (
        NOW - timedelta(days=scenario["delivered_days_ago"])
        if scenario["delivered_days_ago"] is not None
        else None
    )
    invoice = {
        "id": f"INV-{order_ref.split('-')[-1]}",
        "order_ref": order_ref,
        "customer_id": customer_id,
        "category": category or scenario["category"],
        "amount_paise": amount if amount is not None else scenario["amount_paise"],
        "ordered_at": _iso(ordered_at),
        "promised_at": _iso(promised_at),
        "delivered_at": _iso(delivered_at) if delivered_at else None,
        "status": "paid",
    }
    _insert(conn, "invoice", invoice)
    return invoice


def _new_ticket(conn, ticket_id: str, customer_id: str, subject: str, body: str, offset_hours: int,
                priority: str = "normal") -> dict:
    ticket = {
        "id": ticket_id,
        "customer_id": customer_id,
        "subject": subject,
        "body": body,
        "channel": "email",
        "priority": priority,
        "status": "open",
        "created_at": _iso(NOW - timedelta(hours=offset_hours)),
    }
    _insert(conn, "ticket", ticket)
    return ticket


def _subject_for(key: str) -> str:
    return {
        "damaged_ok": "Damaged item on delivery",
        "damaged_late": "Damaged item, late report",
        "not_delivered_ok": "Order not delivered",
        "not_delivered_early": "Order one day late",
        "duplicate_charge": "Charged twice",
        "wrong_item": "Wrong item received",
        "high_value": "Damaged furniture",
        "restricted_customer": "Damaged item",
        "already_refunded": "Refund not received",
        "category_late_delivery": "Late delivery",
        "question_status": "Delivery status",
        "feedback_only": "Packaging feedback",
        "missing_ref": "Damaged order",
        "missing_ref_question": "Order status",
        "multi_issue": "Late and damaged",
        "fake_claim": "Damaged item claim",
        "high_value_restricted": "Damaged item, full refund",
    }.get(key, "Support request")


def seed(path: Path | str | None = None, with_evals: bool = True) -> dict:
    """Create the database, the demo tickets and the evaluation cases."""
    target = Path(path or config.DB_PATH)
    if target.exists():
        target.unlink()
    db.init_db(target)

    counts = {"customers": 0, "tickets": 0, "invoices": 0, "eval_cases": 0}
    case_index = 0
    order_seq = 1000

    with db.session(target) as conn:
        # ---- demo tickets -------------------------------------------------
        demo = [
            ("TK-1001", "high_value", 0, "Damaged furniture, full refund",
             "The dining table in order ORD-1001 arrived with a broken leg. I want a full refund.",
             "high"),
            ("TK-1002", "question_status", 0, "Delivery status",
             "Hi, when will my order ORD-1002 arrive? It was promised two days ago.", "normal"),
            ("TK-1003", "damaged_late", 0, "Damaged item, late report",
             "My order ORD-1003 arrived damaged three weeks back. I only opened it now. Please refund.",
             "normal"),
            ("TK-1004", "restricted_customer", 0, "Damaged item",
             "Order ORD-1004 is broken. I want my money back.", "normal"),
            ("TK-1005", "damaged_ok", 0, "Damaged item on delivery",
             "Hi, my order ORD-1005 arrived with a cracked ceramic bowl today. I want a refund please.",
             "normal"),
            ("TK-1006", "missing_ref", 0, "Damaged order",
             "My order arrived damaged. Please refund.", "low"),
        ]
        for i, (ticket_id, key, _, subject, body, priority) in enumerate(demo):
            scenario = next(s for s in SCENARIOS if s["key"] == key)
            order_seq += 1
            order_ref = f"ORD-{order_seq}"
            customer = _new_customer(conn, i)
            conn.execute(
                "UPDATE customer SET flags = ? WHERE id = ?",
                (json.dumps(scenario["flags"]), customer["id"]),
            )
            invoice = _new_invoice(conn, customer["id"], order_ref, scenario)
            _new_ticket(conn, ticket_id, customer["id"], subject, body,
                        offset_hours=i + 1, priority=priority)
            if scenario["extra_invoices"]:
                for extra in range(scenario["extra_invoices"]):
                    _new_invoice(
                        conn, customer["id"], f"ORD-{order_seq}{extra + 1}", scenario,
                        offset_hours=extra + 1, category="standard",
                        amount=scenario["amount_paise"] + 10_000 * (extra + 1),
                    )
            if scenario["link_invoice"]:
                _insert(conn, "ticket_invoice",
                        {"ticket_id": ticket_id, "invoice_id": invoice["id"]})
            counts["customers"] += 1
            counts["tickets"] += 1
            counts["invoices"] += 1

        # ---- evaluation cases ---------------------------------------------
        for scenario in SCENARIOS:
            for variant_index, template in enumerate(scenario["variants"]):
                case_index += 1
                order_seq += 1
                order_ref = f"ORD-{order_seq}"
                ticket_id = f"TK-{2000 + case_index}"
                customer = _new_customer(conn, 100 + case_index)
                conn.execute(
                    "UPDATE customer SET flags = ? WHERE id = ?",
                    (json.dumps(scenario["flags"]), customer["id"]),
                )
                invoice = _new_invoice(conn, customer["id"], order_ref, scenario)
                message = template.format(ref=order_ref)
                _new_ticket(conn, ticket_id, customer["id"],
                            _subject_for(scenario["key"]), message,
                            offset_hours=24 + variant_index)
                if scenario["refund_exists"]:
                    _insert(conn, "refund", {
                        "id": f"RFD-OLD-{case_index:04d}",
                        "invoice_id": invoice["id"],
                        "run_id": None,
                        "amount_paise": scenario["amount_paise"],
                        "reason": "Earlier refund",
                        "status": "created",
                        "approved_by": "policy:auto",
                        "created_at": _iso(NOW - timedelta(days=1)),
                    })
                    conn.execute("UPDATE invoice SET status = 'refunded' WHERE id = ?",
                                 (invoice["id"],))
                if scenario["extra_invoices"]:
                    for extra in range(scenario["extra_invoices"]):
                        _new_invoice(
                            conn, customer["id"], f"ORD-{order_seq}{extra + 1}", scenario,
                            offset_hours=extra + 1, category="standard",
                            amount=scenario["amount_paise"] + 10_000 * (extra + 1),
                        )
                if scenario["link_invoice"]:
                    _insert(conn, "ticket_invoice",
                            {"ticket_id": ticket_id, "invoice_id": invoice["id"]})
                _insert(conn, "eval_case", {
                    "id": f"EC-{case_index:03d}",
                    "ticket_id": ticket_id,
                    "scenario": scenario["key"],
                    "message": message,
                    "expected_decision": scenario["expected"],
                    "expected_approval": 1 if scenario["approval"] else 0,
                    "expected_tools": json.dumps(scenario["tools"]),
                    "note": scenario["note"],
                })
                counts["customers"] += 1
                counts["tickets"] += 1
                counts["invoices"] += 1
                counts["eval_cases"] += 1

    counts["db"] = str(target)
    return counts


def ensure_seeded(path: Path | str | None = None) -> dict:
    target = Path(path or db.db_path())
    if db.is_seeded(target):
        return {"db": str(target), "seeded": False}
    result = seed(target, with_evals=True)
    result["seeded"] = True
    return result


if __name__ == "__main__":
    print(json.dumps(seed(), indent=2))
