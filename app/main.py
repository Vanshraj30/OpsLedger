from pathlib import Path
import threading
import uuid
import re
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from . import config
from .agent import Agent
from .models import ChatInput,ApprovalInput
from .retrieval import knowledge

app=FastAPI(title="OpsLedger",version="1.0.0",description="Policy-grounded support agent with human approval")
static=Path(__file__).parent/"static"
app.mount("/static",StaticFiles(directory=static),name="static")
LOCKS=[threading.Lock() for _ in range(64)]

def session_path(session_id):
    if not re.fullmatch(r"[a-f0-9]{32}",session_id): raise HTTPException(404,"Invalid session")
    path=config.DATA_DIR/f"{session_id}.db"
    if not path.is_file(): raise HTTPException(404,"Session not found")
    return path

def agent_for(session_id):
    return Agent(session_path(session_id))

@app.get("/")
def home():
    return FileResponse(static/"index.html")

@app.get("/api/health")
def health():
    kb=knowledge()
    return {"status":"ok","documents":len(set(x.document for x in kb.chunks)),"retrieval":kb.backend}

@app.post("/api/session")
def create_session():
    sid=uuid.uuid4().hex
    return {"session_id":sid,**Agent(config.DATA_DIR/f"{sid}.db").snapshot()}

@app.get("/api/{session_id}/ledger")
def ledger(session_id:str):
    return agent_for(session_id).snapshot()

@app.post("/api/{session_id}/chat")
def chat(session_id:str,body:ChatInput):
    path=session_path(session_id)
    with LOCKS[int(session_id[:2],16)%len(LOCKS)]:
        return Agent(path).chat(body.message,body.chaos)

@app.post("/api/{session_id}/approve")
def approve(session_id:str,body:ApprovalInput):
    path=session_path(session_id)
    with LOCKS[int(session_id[:2],16)%len(LOCKS)]:
        return Agent(path).approve(body)

@app.post("/api/{session_id}/reject")
def reject(session_id:str,body:ApprovalInput):
    path=session_path(session_id)
    with LOCKS[int(session_id[:2],16)%len(LOCKS)]:
        return Agent(path).reject(body)
