import os, json, secrets, uuid
from contextvars import ContextVar
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
import psycopg
from psycopg.rows import dict_row

participants = json.loads(os.environ["PARTICIPANTS_JSON"])
if not participants or len(set(participants.values())) != len(participants) or any(len(t)<24 or t.startswith("replace-") for t in participants.values()):
    raise RuntimeError("Configure distinct random participant tokens (at least 24 characters)")
identity = ContextVar("identity")
mcp = FastMCP("AgentBridge", stateless_http=True, json_response=True, instructions="A communication channel between independent assistants. Preserve relevant details and source references within authorized access. Requests are asynchronous; creating one does not activate another assistant. Acknowledge results after processing.")

def db():
    return psycopg.connect(row_factory=dict_row)

def run(sql, args=(), one=False):
    with db() as c:
        cur = c.execute(sql, args)
        return cur.fetchone() if one else cur.fetchall()

@mcp.tool()
def get_identity() -> str:
    return identity.get()

@mcp.tool()
def list_participants() -> list[str]:
    return sorted(participants)

@mcp.tool()
def create_request(title: str, instructions: str, assigned_to: str, references: list[dict] | None = None) -> dict:
    if assigned_to not in participants or assigned_to == identity.get():
        raise ValueError("Choose another registered participant")
    if not title.strip() or not instructions.strip() or len(instructions)>100000:
        raise ValueError("Invalid request content")
    return run("INSERT INTO requests(id,creator,assignee,title,instructions,refs) VALUES (%s,%s,%s,%s,%s,%s::jsonb) RETURNING *", (str(uuid.uuid4()),identity.get(),assigned_to,title,instructions,json.dumps(references or [])), True)

@mcp.tool()
def list_requests() -> list[dict]:
    who=identity.get()
    return run("SELECT * FROM requests WHERE creator=%s OR assignee=%s ORDER BY created DESC LIMIT 100",(who,who))

@mcp.tool()
def get_request(request_id: str) -> dict:
    who=identity.get()
    result=run("SELECT * FROM requests WHERE id=%s AND (creator=%s OR assignee=%s)",(request_id,who,who),True)
    if not result: raise ValueError("Request not found")
    return result

@mcp.tool()
def accept_request(request_id: str) -> dict:
    result=run("UPDATE requests SET status='accepted', lease_until=now()+interval '1 hour' WHERE id=%s AND assignee=%s AND (status='pending' OR (status='accepted' AND lease_until<now())) RETURNING *",(request_id,identity.get()),True)
    if not result: raise ValueError("Request unavailable")
    return result

@mcp.tool()
def submit_response(request_id: str, content: str, references: list[dict] | None = None) -> dict:
    if not content.strip() or len(content)>200000: raise ValueError("Invalid response")
    result=run("UPDATE requests SET status='completed', response=%s, response_refs=%s::jsonb, completed=now() WHERE id=%s AND assignee=%s AND status='accepted' AND lease_until>now() RETURNING *",(content,json.dumps(references or []),request_id,identity.get()),True)
    if not result: raise ValueError("No active claim")
    return result

@mcp.tool()
def acknowledge_response(request_id: str) -> dict:
    result=run("UPDATE requests SET acknowledged=coalesce(acknowledged,now()) WHERE id=%s AND creator=%s AND status='completed' RETURNING *",(request_id,identity.get()),True)
    if not result: raise ValueError("No completed request")
    return result

@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS requests(
        id text PRIMARY KEY, creator text NOT NULL, assignee text NOT NULL,
        title text NOT NULL, instructions text NOT NULL, refs jsonb NOT NULL,
        status text NOT NULL DEFAULT 'pending', created timestamptz NOT NULL DEFAULT now(),
        lease_until timestamptz, response text, response_refs jsonb,
        completed timestamptz, acknowledged timestamptz)""")
    async with mcp.session_manager.run():
        yield

app=FastAPI(lifespan=lifespan)

@app.middleware("http")
async def auth(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    header=request.headers.get("authorization","")
    token=header[7:] if header.startswith("Bearer ") else ""
    who=next((name for name, key in participants.items() if secrets.compare_digest(token,key)),None)
    if who is None: return JSONResponse({"error":"Unauthorized"},status_code=401)
    ctx=identity.set(who)
    try: return await call_next(request)
    finally: identity.reset(ctx)

@app.get("/health")
def health():
    run("SELECT 1",one=True)
    return {"status":"ok"}

@app.get("/api/requests")
def inbox():
    return list_requests()

app.mount("/",mcp.streamable_http_app())
