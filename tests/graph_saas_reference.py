"""Hand review of the pinned source. Never imported by the scanner."""

pin = "6e33e58b1e553a41fe22e6b941a7229a002de361"
dashboard = [
    "/",
    "/pricing",
    "/dashboard",
    "/dashboard/activity",
    "/dashboard/general",
    "/dashboard/security",
]
routes = [
    "GET " + s
    for s in dashboard
    + ["/sign-in", "/sign-up", "/api/team", "/api/user", "/api/stripe/checkout"]
] + ["POST /api/stripe/webhook"]
# file, form start line, page paths
forms = {
    "signIn": ("(login)/login", 37, ["/sign-in"]),
    "signUp": ("(login)/login", 37, ["/sign-up"]),
    "signOut": ("(dashboard)/layout", 68, dashboard),
    "updatePassword": (
        "(dashboard)/dashboard/security/page",
        46,
        ["/dashboard/security"],
    ),
    "deleteAccount": (
        "(dashboard)/dashboard/security/page",
        126,
        ["/dashboard/security"],
    ),
    "updateAccount": ("(dashboard)/dashboard/general/page", 92, ["/dashboard/general"]),
    "removeTeamMember": ("(dashboard)/dashboard/page", 157, ["/dashboard"]),
    "inviteTeamMember": ("(dashboard)/dashboard/page", 204, ["/dashboard"]),
    "customerPortalAction": ("(dashboard)/dashboard/page", 63, ["/dashboard"]),
    "checkoutAction": ("(dashboard)/pricing/page", 88, ["/pricing"]),
}
# Site ID uses receiver start line. Primary select source, joined and nested relations, or mutation target.
files = {
    "A": "app/(login)/actions.ts",
    "Q": "lib/db/queries.ts",
    "C": "app/api/stripe/checkout/route.ts",
}
ops = {
    "A44": "insert activity_logs team_id user_id action ip_address",
    "A55": "select users team_members teams",
    "A112": "select users",
    "A134": "insert users email password_hash role",
    "A150": "select invitations",
    "A166": "update invitations status",
    "A173": "select teams",
    "A187": "insert teams name",
    "A210": "insert team_members user_id team_id role",
    "A278": "update users password_hash",
    "A317": "update users deleted_at email",
    "A326": "delete team_members",
    "A353": "update users name email",
    "A375": "delete team_members",
    "A409": "select users team_members",
    "A423": "select invitations",
    "A440": "insert invitations team_id email role invited_by status",
    "Q26": "select users",
    "Q40": "select teams",
    "Q58": "update teams stripe_subscription_id stripe_product_id plan_name subscription_status updated_at",
    "Q68": "select users team_members",
    "Q87": "select activity_logs users",
    "Q108": "select team_members teams users",
    "C57": "select users",
    "C67": "select team_members",
    "C79": "update teams stripe_customer_id stripe_subscription_id stripe_product_id plan_name subscription_status updated_at",
}
common = "Q26 Q68 A44"
calls = {
    "signIn": "A55 Q26 A44",
    "signUp": "A112 A134 A150 A166 A173 A187 A210 Q26 A44",
    "signOut": common,
    "updatePassword": common + " A278",
    "deleteAccount": common + " A317 A326",
    "updateAccount": common + " A353",
    "removeTeamMember": common + " A375",
    "inviteTeamMember": common + " A409 A423 A440",
    "checkoutAction": "Q26 Q108",
    "customerPortalAction": "Q26 Q108",
}
route_calls = {r: "Q26 Q108" for r in routes}
route_calls.update(
    {
        "GET /dashboard/activity": "Q26 Q108 Q87",
        "GET /api/user": "Q26",
        "GET /api/stripe/checkout": "C57 C67 C79",
        "POST /api/stripe/webhook": "Q40 Q58",
    }
)
