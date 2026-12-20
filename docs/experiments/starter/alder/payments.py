"""Loopback provider. IDs match the local catalog, no calls leave the process."""
import hmac
import json
import secrets
import time

from accounts import Reject, now, require_team

OFFERS = [
    {"price_id": "price_base", "name": "Base", "dollars": 8, "trial_days": 7},
    {"price_id": "price_plus", "name": "Plus", "dollars": 12, "trial_days": 7},
]
PRICES = {offer["price_id"]: offer["name"] for offer in OFFERS}
WEBHOOK_KEY = b"demo-only-local-fixture"


def signature(body):
    return hmac.digest(WEBHOOK_KEY, body, "sha256").hex()


def subscription(customer, status, price):
    key = price.removeprefix("price_")
    return {
        "id": f"sub_{customer}_{key}", "customer": customer, "status": status,
        "items": {"data": [{"plan": {"product": {"id": f"prod_{key}", "name": PRICES[price]}}}]}
    }


class LocalBilling:
    def checkout(self, uid, price):
        team = self.team(uid)
        require_team(team)
        if price not in PRICES:
            raise Reject("invalid", "Choose one of the available plans.")
        token = secrets.token_urlsafe(24)
        self.run("""insert into local_checkouts(token,user_id,team_id,price,trial_days,expires)
                    values(?,?,?,?,14,?)""", token, uid, team["id"], price, int(time.time()) + 1800)
        return "/api/stripe/checkout?session_id=" + token

    def complete(self, token):
        row = self.one("select * from local_checkouts where token=? and expires>?", token, time.time())
        if not row or not self.one("select id from users where id=? and deleted_at is null", row["user_id"]):
            return None
        team = self.team(row["user_id"])
        if not team or team["id"] != row["team_id"]:
            return None
        customer = team["stripe_customer_id"] or f"cus_{team['id']}"
        self.run("update teams set stripe_customer_id=? where id=?", customer, team["id"])
        self.apply_subscription(subscription(customer, "trialing", row["price"]))
        self.run("delete from local_checkouts where token=?", token)
        return row["user_id"]

    def apply_subscription(self, sub):
        customer, status = sub["customer"], sub["status"]
        if not self.one("select id from teams where stripe_customer_id=?", customer):
            return
        if status in ("active", "trialing"):
            product = sub["items"]["data"][0]["plan"]["product"]
            if isinstance(product, str):
                pid = product
                name = PRICES.get(pid.replace("prod_", "price_"))
            else:
                pid, name = product["id"], product["name"]
            sid = sub["id"]
        elif status in ("canceled", "unpaid"):
            pid = name = sid = None
        else:
            return
        self.run("""update teams set stripe_subscription_id=?,stripe_product_id=?,plan_name=?,
                    subscription_status=?,updated_at=? where stripe_customer_id=?""",
                 sid, pid, name, status, now(), customer)

    @staticmethod
    def webhook_event(customer, status, price_id="price_base"):
        event = "deleted" if status == "canceled" else "updated"
        body = json.dumps({"type": "customer.subscription." + event,
                           "data": {"object": subscription(customer, status, price_id)}}).encode()
        return body, {"Content-Type": "application/json", "stripe-signature": signature(body)}

    def receive(self, raw, supplied):
        if not hmac.compare_digest(signature(raw).encode(), supplied.encode()):
            raise Reject("invalid_signature", "Invalid local signature.")
        try:
            event = json.loads(raw)
            if event["type"] in ("customer.subscription.updated", "customer.subscription.deleted"):
                self.apply_subscription(event["data"]["object"])
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise Reject("provider_error", "Malformed local event.") from error
