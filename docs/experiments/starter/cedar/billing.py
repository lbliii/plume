"""Local payment provider. No API client, network access or real payment data."""
import hashlib
import hmac
import itertools
import json
from dataclasses import dataclass

PLANS = {"price_base": "Base", "price_plus": "Plus"}


@dataclass(frozen=True)
class Checkout:
    user: int
    team: int
    price: str
    trial_days: int = 14


class Gateway:
    def __init__(self):
        self.pending = {}
        self.sequence = itertools.count(1)

    def create(self, user, team, price):
        if price not in PLANS:
            raise ValueError("Unknown demo price")
        token = f"cs_local_{next(self.sequence)}"
        self.pending[token] = Checkout(user, team, price)
        return "/api/stripe/checkout?session_id=" + token

    def complete(self, db, token, uid):
        order = self.pending.get(token)
        if not order or order.user != uid:
            return False
        row = db.execute("SELECT team_id FROM team_members WHERE user_id=? ORDER BY id LIMIT 1",
                         (uid,)).fetchone()
        if not row or row[0] != order.team:
            return False
        plan = PLANS[order.price]
        db.execute("""UPDATE teams SET stripe_customer_id=coalesce(stripe_customer_id,?),
                      stripe_subscription_id=?, stripe_product_id=?, plan_name=?,
                      subscription_status='trialing', updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                   (f"cus_local_{order.team}", "sub_" + token, "prod_" + plan.lower(), plan, order.team))
        del self.pending[token]
        return True

    @staticmethod
    def headers(body):
        signature = hmac.new(b"local-demo-only", body, hashlib.sha256).hexdigest()
        return {"Content-Type": "application/json", "Stripe-Signature": signature}

    @classmethod
    def receive(cls, db, body, signature):
        if not signature.isascii() or not hmac.compare_digest(signature, cls.headers(body)["Stripe-Signature"]):
            raise ValueError("Bad local signature")
        event = json.loads(body)
        if event["type"] not in ("customer.subscription.updated", "customer.subscription.deleted"):
            return
        sub = event["data"]["object"]
        status = sub["status"]
        if status in ("active", "trialing"):
            plan = sub.get("plan") or sub["items"]["data"][0]["plan"]
            product = plan["product"]
            if isinstance(product, dict):
                pid, name = product["id"], product["name"]
            else:
                pid = product
                name = plan.get("name") or PLANS.get(pid.replace("prod_", "price_"))
            sid = sub["id"]
            if not all(isinstance(x, str) and x for x in (sid, pid, name)):
                raise ValueError("Incomplete subscription")
        elif status in ("canceled", "unpaid"):
            sid = pid = name = None
        else:
            return
        customer = sub["customer"]
        if isinstance(customer, dict):
            customer = customer["id"]
        if not isinstance(customer, str):
            raise ValueError("Missing customer")
        db.execute("""UPDATE teams SET stripe_subscription_id=?, stripe_product_id=?, plan_name=?,
                      subscription_status=?, updated_at=CURRENT_TIMESTAMP WHERE stripe_customer_id=?""",
                   (sid, pid, name, status, customer))
