"""The three typed tools. Refund execution is reachable only through approval endpoint."""
import json
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from . import db
from .config import MAX_ATTEMPTS, APPROVAL_TTL_SECONDS
from .llm import is_attack
from .models import OrderLookupInput, EligibilityInput, RefundInput, Eligibility
from .rules import evaluate,money
from .retrieval import knowledge
from .trace import Trace

class TemporaryFailure(Exception):
    pass

def retry(operation, name, trace):
    for attempt in range(1,MAX_ATTEMPTS+1):
        try:
            value=operation(attempt)
            trace.add("attempt",operation=name,attempt=attempt,outcome="success")
            return value
        except TemporaryFailure as e:
            trace.add("attempt",operation=name,attempt=attempt,outcome=str(e))
            if attempt==MAX_ATTEMPTS: raise
            delay=0.05*2**(attempt-1)
            trace.add("backoff",delay_ms=int(delay*1000))
            time.sleep(delay)

def order_lookup(path:Path,args:OrderLookupInput,chaos:bool,trace:Trace):
    with trace.step("order_lookup",args.model_dump()) as event:
        def operation(attempt):
            if chaos and args.order_id=="ORD-1015" and attempt<3:
                raise TemporaryFailure("503 Service unavailable")
            with db.connect(path) as c:
                return db.lookup(c,args.order_id)
        record=retry(operation,"order_lookup",trace)
        if record:
            # Never give raw notes to the LLM, API, trace or users.
            flagged=is_attack(record.get("customer_notes",""))
            record.pop("customer_notes",None)
            record["injection_flagged"]=flagged
            event["output"]={"order_id":record["id"],"status":record["status"],"injection_flagged":flagged}
        else:
            event["output"]={"found":False}
        return record

def eligibility_engine(args:EligibilityInput,order:dict,trace:Trace,today:date|None=None)->Eligibility:
    with trace.step("eligibility_engine",args.model_dump()) as event:
        result=evaluate(order,args.reason,today)
        event["output"]=result.model_dump()
        return result

def create_approval(path,order_id,result,chaos):
    approval_id=uuid.uuid4().hex; key=uuid.uuid4().hex
    with db.connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("UPDATE approvals SET status='INVALIDATED' WHERE status='PENDING'")
        c.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (approval_id,key,order_id,result.reason,result.amount_paise,result.fee_paise,
                   int(result.cancel_shipment),int(chaos),"PENDING",time.time(),None))
        c.commit()
    return {"approval_id":approval_id,"idempotency_key":key,"order_id":order_id,
            "amount_paise":result.amount_paise,"reason":result.reason,
            "cancel_shipment":result.cancel_shipment,"chaos":chaos,
            "expires_in_seconds":APPROVAL_TTL_SECONDS}

def invalidate_approvals(path):
    with db.connect(path) as c:
        c.execute("UPDATE approvals SET status='INVALIDATED' WHERE status='PENDING'")

def refund_executor(path:Path,args:RefundInput,trace:Trace,today:date|None=None):
    """Atomic SQLite transaction, unique keys + approval state checks.
    Chaos simulates an external service failure after a real shipment row update.
    Compensation restores the original row before committing a terminal failure.
    """
    with trace.step("refund_executor",{"approval_id":args.approval_id,"idempotency_key":"[redacted]"}) as event:
        with db.connect(path) as c:
            c.execute("BEGIN IMMEDIATE")
            def finish(result,approval=None,status=None):
                if approval and status:
                    c.execute("UPDATE approvals SET status=?,result_json=? WHERE id=?",
                              (status,json.dumps(result),approval["id"]))
                c.commit()
                event["output"]=result
                return result
            row=c.execute("SELECT * FROM approvals WHERE id=? AND idempotency_key=?",
                          (args.approval_id,args.idempotency_key)).fetchone()
            if not row:
                return finish({"status":"denied","message":"No matching approval. No action performed."})
            a=dict(row)
            if a["status"] in ("COMPLETED","FAILED","REJECTED","EXPIRED") and a["result_json"]:
                result=json.loads(a["result_json"])
                return finish({**result,"replay":True})
            if a["status"]!="PENDING":
                return finish({"status":"denied","message":"Approval is no longer valid. Request a fresh proposal."})
            if time.time()-a["created_at"]>APPROVAL_TTL_SECONDS:
                return finish({"status":"denied","message":"Approval expired. Request a fresh proposal."},a,"EXPIRED")
            order=db.lookup(c,a["order_id"])
            kb=knowledge()
            if not order:
                return finish({"status":"denied","message":"Order no longer exists."},a,"REJECTED")
            if is_attack(order.get("customer_notes","")):
                return finish({"status":"denied","message":f"Untrusted order note flagged; escalated. {kb.cite('FRAUD.2')}"},a,"REJECTED")
            policy=evaluate(order,a["reason"],today)
            if (not policy.eligible or policy.amount_paise!=a["amount_paise"]
                or policy.fee_paise!=a["fee_paise"] or policy.cancel_shipment!=bool(a["cancel_shipment"])):
                return finish({"status":"denied","message":"Eligibility or amount changed. Fresh approval required. "+policy.explanation},a,"REJECTED")
            prior_shipment=order["shipment_status"]
            if a["cancel_shipment"]:
                c.execute("UPDATE shipments SET status='CANCELLED' WHERE order_id=?",(a["order_id"],))
                trace.add("mutation",operation="cancel_shipment",order_id=a["order_id"],previous=prior_shipment,new="CANCELLED")
            def operation(attempt):
                if a["chaos"] and a["order_id"]=="ORD-1014":
                    raise TemporaryFailure("refund service timeout")
                # Simulated payment service succeeds; the ledger records the confirmed result.
                return True
            try:
                retry(operation,"payment_refund",trace)
            except TemporaryFailure:
                if a["cancel_shipment"]:
                    c.execute("UPDATE shipments SET status=? WHERE order_id=?",(prior_shipment,a["order_id"]))
                    trace.add("compensation",operation="restore_shipment",status=prior_shipment)
                return finish({"status":"escalated","message":f"Refund service failed after 3 attempts. Shipment restored to {prior_shipment}; no refund recorded. Escalated to operations. {kb.cite('INC.1')} {kb.cite('INC.2')}",
                    "compensated":bool(a["cancel_shipment"]),"attempts":MAX_ATTEMPTS},a,"FAILED")
            rid="RF-"+uuid.uuid4().hex[:12].upper()
            c.execute("INSERT INTO refunds VALUES (?,?,?,?,?,?)",(rid,a["order_id"],a["amount_paise"],a["idempotency_key"],a["reason"],datetime.now(timezone.utc).isoformat()))
            c.execute("UPDATE orders SET status='REFUNDED' WHERE id=?",(a["order_id"],))
            return finish({"status":"completed","refund_id":rid,"order_id":a["order_id"],
                "amount_paise":a["amount_paise"],"message":f"Refund of {money(a['amount_paise'])} completed for {a['order_id']}. Receipt: {rid}. {kb.cite('REF.4')} {kb.cite('APR.2')}"},a,"COMPLETED")
