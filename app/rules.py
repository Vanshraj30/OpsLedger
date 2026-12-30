"""Deterministic eligibility engine. Independent of prompts, retrieval rankings and LLM."""
from datetime import date
from .models import Eligibility, Reason
from .retrieval import knowledge

def money(paise: int)->str:
    return f"₹{paise/100:,.2f}"

def evaluate(order: dict, reason: Reason, today: date | None=None)->Eligibility:
    today=today or date.today()
    kb=knowledge()
    def result(eligible,description,refs,**kwargs):
        return Eligibility(eligible=eligible,reason=reason,
            explanation=description+" "+" ".join(kb.cite(s) for s in refs),
            citations=refs,**kwargs)
    if order["refund_id"] or order["status"]=="REFUNDED":
        return result(False,"This order has already been refunded. A second refund is blocked.",["REF.4","APR.2"])
    if order["fraud_review"]:
        return result(False,"This account is under fraud review. No automatic refund or cancellation is allowed.",["FRAUD.1"],escalate=True)
    subtotal=order["subtotal_paise"]
    shipping=order["shipping_paise"]
    if reason=="cancel":
        if order["status"]=="PAID" and order["shipment_status"]=="QUEUED":
            return result(True,f"Eligible for pre-dispatch cancellation and full refund of {money(subtotal+shipping)}.",["SHIP.2"],amount_paise=subtotal+shipping,cancel_shipment=True)
        return result(False,"Automatic cancellation requires a paid order with a queued shipment; dispatched orders need logistics support.",["SHIP.2","SHIP.3"],escalate=True)
    if order["status"]!="DELIVERED" or not order["delivered_date"]:
        return result(False,"This is not a delivered order. Use cancellation for an eligible queued shipment or contact logistics.",["REF.1","SHIP.2","SHIP.3"],escalate=True)
    age=(today-date.fromisoformat(order["delivered_date"])).days
    if age<0:
        return result(False,"The delivery date is inconsistent; manual review required.",["INC.3"],escalate=True)
    defect=bool(order["verified_defect"]) and reason=="defective"
    if reason=="defective" and not defect:
        return result(False,"The defect has not been verified in the order record. Manual inspection is required.",["WAR.3"],escalate=True)
    if order["final_sale"] and not defect:
        return result(False,"Final-sale items cannot be returned for a change of mind.",["SALE.1"])
    if defect:
        window=60; refs=["WAR.1","WAR.2","REF.3"]
        if order["final_sale"]: refs.append("SALE.2")
    elif order["tier"]=="ENTERPRISE":
        window=45; refs=["TIER.1","TIER.2","REF.3"]
    elif order["region"]=="REMOTE":
        window=45; refs=["REG.1","REG.2","REF.3"]
    else:
        window=30; refs=["REF.1","REF.3"]
    if age>window:
        return result(False,f"Delivered {age} days ago; the applicable return window is {window} days. This request is outside the window.",refs,age_days=age,window_days=window)
    fee=0
    if defect:
        amount=subtotal+shipping
    else:
        if order["tier"]=="ENTERPRISE" or age<=14:
            refs.extend(["ADD.2"] if today>=date(2026,7,1) else ["REF.2"])
        else:
            # The dated addendum supersedes the base percentage, not the exceptions.
            percentage=15 if today>=date(2026,7,1) else 10
            fee=(subtotal*percentage+50)//100  # half-up to nearest paise
            refs.extend(["REF.2","ADD.1"] if percentage==15 else ["REF.2"])
        amount=subtotal-fee
    return result(True,f"Eligible: delivered {age} days ago (window {window} days). Merchandise {money(subtotal)}; restocking fee {money(fee)}; refund {money(amount)}.",list(dict.fromkeys(refs)),amount_paise=amount,fee_paise=fee,age_days=age,window_days=window)
