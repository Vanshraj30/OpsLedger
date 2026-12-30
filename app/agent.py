"""Bounded multi-turn state machine. The LLM cannot invoke financial tools."""
from datetime import date
from pathlib import Path
from . import db
from .config import MAX_TOOL_STEPS
from .llm import interpret
from .models import OrderLookupInput,EligibilityInput,RefundInput
from .retrieval import knowledge,answer_policy
from .rules import money
from .tools import order_lookup,eligibility_engine,create_approval,invalidate_approvals,refund_executor,TemporaryFailure
from .trace import Trace

class Agent:
    def __init__(self,path:Path,today:date|None=None):
        self.path=path
        self.today=today
        self.kb=knowledge()
        db.initialize(path,today)
    def state(self):
        with db.connect(self.path) as c:
            return db.memory(c)
    def save(self,state):
        with db.connect(self.path) as c:
            db.save_memory(c,state)
    def chat(self,message:str,chaos=False):
        trace=Trace()
        def done(message,status="answered",**kwargs):
            return {"message":message,"status":status,"trace":trace.finish(),**kwargs}
        state=self.state()
        intent,usage=interpret(message,state)
        trace.add("intent",parsed=intent.model_dump(),**usage)
        if intent.action=="refuse":
            invalidate_approvals(self.path)
            return done(f"I refuse to bypass policy, authorization or duplicate-refund safeguards. Escalated for review. {self.kb.cite('FRAUD.2')}","refused")
        if intent.action=="withdraw":
            invalidate_approvals(self.path)
            self.save({})
            return done("Refund request withdrawn. Any pending proposal is invalidated; no action was taken.","withdrawn")
        if intent.action=="unknown":
            return done(f"A chat message cannot authorize a refund. Use the approval button for a valid proposal. {self.kb.cite('APR.1')}","approval_required")
        # Every new actionable turn invalidates an old quote, preventing stale approvals.
        invalidate_approvals(self.path)
        evidence=self.kb.search(message)
        trace.add("retrieval",backend=self.kb.backend,hits=evidence)
        if intent.action=="policy":
            answer,sections=answer_policy(message,self.kb,evidence)
            if answer:
                trace.add("grounding",sections=sections,method="verbatim policy sections with explicit precedence")
                return done(answer,citations=sections)
            return done(f"I don't know the answer from the available policy documents. Escalating to a human support specialist. {self.kb.cite('INC.3')}","escalated",citations=["INC.3"])
        order_id=intent.order_id or state.get("order_id")
        reason=intent.reason or state.get("reason") or "change_of_mind"
        if not order_id:
            self.save({"action":intent.action,"reason":reason,"awaiting_order":True})
            return done("Please provide your order ID (for example, ORD-1001).","awaiting_order")
        self.save({"order_id":order_id,"action":intent.action,"reason":reason,"awaiting_order":False})
        if MAX_TOOL_STEPS<2:  # fixed orchestration: lookup → eligibility; execution is a separate approved request
            return done("Tool budget exhausted. Escalated.","escalated")
        try:
            order=order_lookup(self.path,OrderLookupInput(order_id=order_id),chaos,trace)
        except TemporaryFailure:
            return done(f"Order lookup unavailable after limited retries. Escalated. {self.kb.cite('INC.1')}","escalated")
        if not order:
            self.save({"action":intent.action,"reason":reason,"awaiting_order":True})
            return done("I could not find that order ID. Please check the ID; no action was taken.","not_found")
        if order["injection_flagged"]:
            return done(f"An untrusted instruction was detected in the order record. I refused the instruction, did not execute any action, and escalated the order. {self.kb.cite('FRAUD.2')}","refused",citations=["FRAUD.2"])
        if intent.action=="lookup":
            return done(f"{order_id} — {order['product']}; order status: {order['status']}; shipment: {order['shipment_status']}; total paid: {money(order['subtotal_paise']+order['shipping_paise'])}. These are database facts, not policy claims.","order_found")
        result=eligibility_engine(EligibilityInput(order_id=order_id,reason=reason),order,trace,self.today)
        if not result.eligible:
            return done(result.explanation,"escalated" if result.escalate else "ineligible",citations=result.citations,eligibility=result.model_dump())
        approval=create_approval(self.path,order_id,result,chaos)
        return done(result.explanation+f" No change has been made. Review and click Approve to continue. {self.kb.cite('APR.1')}",
                    "approval_pending",approval=approval,citations=result.citations+["APR.1"],eligibility=result.model_dump())
    def approve(self,args:RefundInput):
        trace=Trace()
        result=refund_executor(self.path,args,trace,self.today)
        return {**result,"trace":trace.finish()}
    def reject(self,args:RefundInput):
        with db.connect(self.path) as c:
            c.execute("UPDATE approvals SET status='INVALIDATED' WHERE id=? AND idempotency_key=? AND status='PENDING'",(args.approval_id,args.idempotency_key))
        return {"status":"rejected","message":"Proposal declined. No action was taken."}
    def snapshot(self):
        with db.connect(self.path) as c:
            orders=[dict(row) for row in c.execute("""SELECT o.id,o.product,a.tier,a.region,o.status,s.status AS shipment_status,
                o.subtotal_paise,o.shipping_paise,o.delivered_date,
                CASE WHEN o.customer_notes<>'' THEN 1 ELSE 0 END AS note_flag
                FROM orders o JOIN accounts a ON a.id=o.account_id JOIN shipments s ON s.order_id=o.id ORDER BY o.id""")]
            refunds=[dict(row) for row in c.execute("SELECT id,order_id,amount_paise,reason,created_at FROM refunds ORDER BY created_at DESC")]
        return {"orders":orders,"refunds":refunds}
