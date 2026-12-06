"""Plan comptable et règles d'imputation de Y-Motors.

Deux familles de livres dans le même grand livre, séparées par la dimension ``scope_id`` :
- livres des professionnels : scope_id = boutique (concessionnaire, vendeur de pièces) ou « user:<id> »
  (chauffeur, mécanicien, activité non affectée) — vue consolidée d'un professionnel = tous ses périmètres ;
- livres de la plateforme Y-Motors : scope_id = « platform » (frais de publication, rémunérations GPU).

Principes :
- un frais de publication est un produit de la plateforme dès sa facturation, contre une créance sur le
  professionnel (4112), soldée par le paiement ;
- pour le professionnel, ce frais réglé est une charge (6222) ;
- ventes « à crédit » : créance client (411), encaissée plus tard ; achats « à crédit » : dette fournisseur (401).
"""
from decimal import Decimal

from ..utils import money

CHART = {
    "101": ("Capital / apports", "equity"),
    "401": ("Fournisseurs", "liability"),
    "411": ("Clients", "asset"),
    "4112": ("Professionnels — frais de publication à recevoir", "asset"),
    "4252": ("Contributeurs GPU — rémunérations dues", "liability"),
    "521": ("Banque", "asset"),
    "5215": ("Wave", "asset"),
    "5216": ("Orange Money", "asset"),
    "571": ("Caisse", "asset"),
    "601": ("Achats de pièces et de véhicules", "expense"),
    "6052": ("Rémunération des contributions GPU", "expense"),
    "62": ("Charges d'exploitation", "expense"),
    "6222": ("Frais de publication Y-Motors", "expense"),
    "6226": ("Frais bancaires et mobiles", "expense"),
    "7011": ("Ventes de véhicules", "revenue"),
    "7012": ("Ventes de pièces détachées", "revenue"),
    "706": ("Prestations (location, chauffeur, mécanique)", "revenue"),
    "7064": ("Frais de publication", "revenue"),
    "709": ("Annulations et remises accordées", "revenue"),
}
REVENUE_ACCOUNTS = ("7011", "7012", "706", "7064", "709")
COST_ACCOUNTS = ("601", "6052", "6226")
EXPENSE_ACCOUNTS = ("62", "6222")
TREASURY_ACCOUNTS = ("521", "5215", "5216", "571")
RECEIVABLE_ACCOUNTS = ("411", "4112")
PAYABLE_ACCOUNTS = ("401", "4252")
NON_NEGATIVE_ACCOUNTS = ("571",)

METHODS = {"bank": "521", "wave": "5215", "orange_money": "5216", "cash": "571", "gpu_wallet": "4252"}
SALE_ACCOUNTS = {"vehicle_sale": "7011", "part_sale": "7012", "vehicle_rental": "706", "driving_service": "706",
                 "repair_service": "706", "other_sale": "706"}

LABELS = {
    "publication.charged": "Frais de publication facturé", "publication.payment.confirmed": "Paiement de frais de publication",
    "publication.charge.waived": "Frais de publication annulé", "pro.fees.paid": "Frais de publication Y-Motors réglés",
    "pro.sale.recorded": "Vente / prestation", "pro.purchase.recorded": "Achat", "pro.expense.recorded": "Charge",
    "pro.collection.recorded": "Encaissement client", "pro.settlement.recorded": "Règlement fournisseur",
    "gpu.contribution.credited": "Contribution GPU rémunérée", "gpu.withdrawal.completed": "Retrait de rémunération GPU",
    "manual": "Écriture manuelle autorisée", "reversal": "Contre-passation",
}


def pair(debit, credit, amount):
    amount = money(amount)
    if amount == 0 or debit is None or credit is None or debit == credit:
        return []
    if amount < 0:
        debit, credit, amount = credit, debit, -amount
    return [(debit, amount, Decimal("0")), (credit, Decimal("0"), amount)]


def _d(p, key):
    return money(p.get(key) or 0)


def rules(event_type, p):
    amount = _d(p, "amount")
    method = METHODS.get(p.get("method"))
    credit = p.get("method") == "credit"
    if event_type == "publication.charged":
        return pair("4112", "7064", amount)
    if event_type == "publication.payment.confirmed":
        return pair(method, "4112", amount)
    if event_type == "publication.charge.waived":
        return pair("709", "4112", amount)
    if event_type == "pro.fees.paid":
        # Réglé par la rémunération GPU : la créance de la personne sur la plateforme n'est pas suivie dans
        # ses livres, le règlement est donc traité comme un apport personnel (101).
        return pair("6222", "101" if p.get("method") == "gpu_wallet" else method, amount)
    if event_type == "pro.sale.recorded":
        return pair("411" if credit else method, SALE_ACCOUNTS.get(p.get("category"), "706"), amount)
    if event_type == "pro.purchase.recorded":
        return pair("601", "401" if credit else method, amount)
    if event_type == "pro.expense.recorded":
        account = "6226" if p.get("category") == "payment_fees" else "62"
        return pair(account, "401" if credit else method, amount)
    if event_type == "pro.collection.recorded":
        return pair(method, "411", amount)
    if event_type == "pro.settlement.recorded":
        return pair("401", method, amount)
    if event_type == "gpu.contribution.credited":
        return pair("6052", "4252", amount)
    if event_type == "gpu.withdrawal.completed":
        return pair("4252", method, amount)
    return []


def extra_dashboard(period, position):
    s = lambda v: str(money(v))  # noqa: E731
    return {
        "vehicle_sales": s(-period["7011"]), "part_sales": s(-period["7012"]), "services": s(-period["706"]),
        "publication_revenue": s(-period["7064"]), "waived": s(period["709"]), "purchases": s(period["601"]),
        "publication_fees": s(period["6222"]), "gpu_rewards": s(period["6052"]),
        "customer_balance": s(position["411"]), "supplier_balance": s(-position["401"]),
        "publication_receivable": s(position["4112"]), "gpu_wallets": s(-position["4252"]),
    }
