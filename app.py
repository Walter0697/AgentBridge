import os, json, secrets, uuid
from contextvars import ContextVar
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
import sqlite3
import browser_auth
from contextlib import closing

participants = json.loads(os.getenv("PARTICIPANTS_JSON", "{}"))
if len(set(participants.values())) != len(participants) or any(len(t)<24 or t.startswith("replace-") for t in participants.values()):
    raise RuntimeError("Configure distinct random participant tokens (at least 24 characters)")
identity = ContextVar("identity")
workspace = ContextVar("workspace", default="legacy")
mcp = FastMCP("AgentBridge", stateless_http=True, json_response=True, instructions="A communication channel between independent assistants. Preserve relevant details and source references within authorized access. Requests are asynchronous; creating one does not activate another assistant. Acknowledge results after processing.")

def db():
    c = sqlite3.connect(os.environ.get("DATABASE_PATH", "/data/agentbridge.db"), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=10000")
    return c

def decode(row):
    if row is None:
        return None
    result = dict(row)
    for key in ("refs", "response_refs"):
        if result.get(key) is not None:
            result[key] = json.loads(result[key])
    return result

def run(sql, args=(), one=False):
    with closing(db()) as c, c:
        cur = c.execute(sql, args)
        rows = cur.fetchall()
        return decode(rows[0]) if one and rows else None if one else [decode(row) for row in rows]

@mcp.tool()
def get_identity() -> str:
    return identity.get()

@mcp.tool()
def list_participants() -> list[str]:
    return sorted(participants) if workspace.get()=="legacy" else [r["name"] for r in run("SELECT name FROM participants WHERE owner=? AND (token_hash IS NOT NULL OR EXISTS (SELECT 1 FROM oauth_tokens WHERE owner=participants.owner AND participant=participants.name AND expires>unixepoch()) OR EXISTS (SELECT 1 FROM oauth_refresh WHERE owner=participants.owner AND participant=participants.name AND expires>unixepoch())) ORDER BY name",(workspace.get(),))]

@mcp.tool()
def create_request(title: str, instructions: str, assigned_to: str, references: list[dict] | None = None) -> dict:
    if assigned_to not in list_participants() or assigned_to == identity.get():
        raise ValueError("Choose another registered participant")
    if not title.strip() or not instructions.strip() or len(instructions)>100000:
        raise ValueError("Invalid request content")
    return run("INSERT INTO requests(id,creator,assignee,title,instructions,refs,workspace) VALUES (?,?,?,?,?,?,?) RETURNING *", (str(uuid.uuid4()),identity.get(),assigned_to,title,instructions,json.dumps(references or []),workspace.get()), True)

@mcp.tool()
def list_requests() -> list[dict]:
    who=identity.get()
    return run("SELECT * FROM requests WHERE workspace=? AND (creator=? OR assignee=?) ORDER BY created DESC LIMIT 100",(workspace.get(),who,who))

@mcp.tool()
def get_request(request_id: str) -> dict:
    who=identity.get()
    result=run("SELECT * FROM requests WHERE workspace=? AND id=? AND (creator=? OR assignee=?)",(workspace.get(),request_id,who,who),True)
    if not result: raise ValueError("Request not found")
    return result

@mcp.tool()
def accept_request(request_id: str) -> dict:
    result=run("UPDATE requests SET status='accepted', lease_until=datetime('now', '+1 hour') WHERE workspace=? AND id=? AND assignee=? AND (status='pending' OR (status='accepted' AND lease_until<CURRENT_TIMESTAMP)) RETURNING *",(workspace.get(),request_id,identity.get()),True)
    if not result: raise ValueError("Request unavailable")
    return result

@mcp.tool()
def submit_response(request_id: str, content: str, references: list[dict] | None = None) -> dict:
    if not content.strip() or len(content)>200000: raise ValueError("Invalid response")
    result=run("UPDATE requests SET status='completed', response=?, response_refs=?, completed=CURRENT_TIMESTAMP WHERE workspace=? AND id=? AND assignee=? AND status='accepted' AND lease_until>CURRENT_TIMESTAMP RETURNING *",(content,json.dumps(references or []),workspace.get(),request_id,identity.get()),True)
    if not result: raise ValueError("No active claim")
    return result

@mcp.tool()
def acknowledge_response(request_id: str) -> dict:
    result=run("UPDATE requests SET acknowledged=coalesce(acknowledged,CURRENT_TIMESTAMP) WHERE workspace=? AND id=? AND creator=? AND status='completed' RETURNING *",(workspace.get(),request_id,identity.get()),True)
    if not result: raise ValueError("No completed request")
    return result

@asynccontextmanager
async def lifespan(app):
    with closing(db()) as c, c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("""CREATE TABLE IF NOT EXISTS requests(
        id text PRIMARY KEY, creator text NOT NULL, assignee text NOT NULL,
        title text NOT NULL, instructions text NOT NULL, refs text NOT NULL,
        status text NOT NULL DEFAULT 'pending', created text NOT NULL DEFAULT CURRENT_TIMESTAMP,
        lease_until text, response text, response_refs text,
        completed text, acknowledged text)""")
        if "workspace" not in {row["name"] for row in c.execute("PRAGMA table_info(requests)")}:
            c.execute("ALTER TABLE requests ADD COLUMN workspace text NOT NULL DEFAULT 'legacy'")
        c.execute("CREATE INDEX IF NOT EXISTS requests_workspace ON requests(workspace,creator,assignee)")
        c.execute("CREATE TABLE IF NOT EXISTS participants (owner text NOT NULL, name text NOT NULL, token_hash text UNIQUE, PRIMARY KEY(owner,name))")
        init_browser(c)
    async with mcp.session_manager.run():
        yield

app=FastAPI(lifespan=lifespan)

@app.middleware("http")
async def auth(request: Request, call_next):
    if request.url.path.startswith(("/dashboard/","/oauth/","/.well-known/")) or request.url.path in {"/health", "/", "/login", "/logout", "/dashboard", "/auth/oidc", "/auth/callback"}:
        return await call_next(request)
    header=request.headers.get("authorization","")
    token=header[7:] if header.startswith("Bearer ") else ""
    who=next((name for name, key in participants.items() if secrets.compare_digest(token,key)),None)
    owner="legacy"
    if who is None and token:
        row=run("SELECT owner,name FROM participants WHERE token_hash=?",(browser_auth.digest(token),),True)
        if row: owner,who=row["owner"],row["name"]
    if who is None and token:
        row=run("SELECT owner,participant FROM oauth_tokens WHERE hash=? AND expires>?",(browser_auth.digest(token),int(__import__("time").time())),True)
        if row: owner,who=row["owner"],row["participant"]
    if who is None: return JSONResponse({"error":"Unauthorized"},status_code=401,headers={"WWW-Authenticate":'Bearer resource_metadata="'+os.getenv("PUBLIC_URL","http://localhost:8000").rstrip("/")+'/.well-known/oauth-protected-resource/mcp"'})
    scope=workspace.set(owner)
    ctx=identity.set(who)
    try: return await call_next(request)
    finally:
        identity.reset(ctx)
        workspace.reset(scope)

@app.get("/health")
def health():
    run("SELECT 1",one=True)
    return {"status":"ok"}

@app.get("/api/requests")
def inbox():
    return list_requests()

init_browser = browser_auth.install(app, run, db)
app.mount("/",mcp.streamable_http_app())
