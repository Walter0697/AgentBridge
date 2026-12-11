from contextlib import closing
import mcp_oauth
from urllib.parse import urlencode
import os, secrets, hashlib, hmac, time, html, re
from urllib.parse import parse_qs, urlsplit
from fastapi import Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from authlib.integrations.starlette_client import OAuth
from starlette.middleware.sessions import SessionMiddleware

def page(body, dashboard=False, **kwargs):
    layout="workspace" if dashboard else "auth"
    return HTMLResponse("""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AgentBridge</title><style>
    *{box-sizing:border-box}body{margin:0;background:#f5f6f8;color:#182230;font:15px system-ui,sans-serif}a{color:#4355c9;text-decoration:none}header{font-weight:750;letter-spacing:-.04em;font-size:21px}.mark{display:inline-grid;place-items:center;width:32px;height:32px;border-radius:10px;background:#4d5cdb;color:white;margin-right:10px}main{min-width:0}body.auth{display:grid;place-items:center;min-height:100vh;padding:24px;background:radial-gradient(ellipse at top,#e1e5ff,#f5f6f8 60%)}.auth main{width:min(100%,440px);background:white;padding:36px;border:1px solid #e0e4ec;border-radius:22px;box-shadow:0 18px 60px #29345a12}.workspace{display:grid;grid-template-columns:230px minmax(0,1fr);min-height:100vh}.sidebar{background:#fff;border-right:1px solid #e0e4ec;padding:26px 20px;display:flex;flex-direction:column;gap:32px}.sidebar nav{display:grid;gap:8px}.sidebar nav a{padding:11px 12px;border-radius:8px;color:#536074}.sidebar nav a:first-child{background:#eef0ff;color:#414fc1;font-weight:650}.workspace main{padding:36px;max-width:1400px;width:100%}h1{font-size:30px;letter-spacing:-.045em;margin:24px 0 8px}h2{font-size:18px;margin:0 0 18px}p{color:#647084;line-height:1.6}form{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}input,button{font:inherit}input{min-width:0;flex:1;border:1px solid #cdd4e0;border-radius:9px;padding:12px;background:white;color:#182230}button,.primary{display:inline-block;background:#4d5cdb;color:white;border:0;padding:12px 16px;border-radius:9px;font-weight:650;cursor:pointer}.secondary{background:#edf0f5;color:#46536a}.auth form{display:grid}.auth .primary{display:block;text-align:center}.panel{background:white;border:1px solid #e0e4ec;border-radius:15px;padding:22px;margin:20px 0}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}.stat{background:white;border:1px solid #e0e4ec;border-radius:13px;padding:18px;color:#647084}.stat strong{display:block;font-size:28px;color:#182230;margin-top:8px}.agent{display:flex;align-items:center;gap:12px;padding:14px 0;border-bottom:1px solid #eef0f4}.avatar{width:38px;height:38px;display:grid;place-items:center;background:#eef0ff;color:#414fc1;border-radius:11px;font-weight:700}.pill{margin-left:auto;background:#eef0f5;border-radius:20px;padding:5px 10px;font-size:12px}.active{background:#e3f6eb;color:#176b43}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:13px 8px;border-bottom:1px solid #eef0f4;overflow-wrap:anywhere}th{font-size:12px;color:#647084}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f3f8;padding:16px;border-radius:9px}.muted{font-size:13px;color:#647084}.tablewrap{overflow:auto}@media(max-width:700px){.workspace{display:block}.sidebar{padding:16px;gap:12px}.sidebar nav{display:flex;flex-wrap:wrap}.workspace main{padding:18px}.stats{grid-template-columns:1fr}.auth main{padding:24px}}
    </style></head><body class='"""+layout+"'>"+("<aside class='sidebar'><header><span class='mark'>A</span>AgentBridge</header><nav><a href='/dashboard'>Overview</a><a href='/dashboard#participants'>Participants</a><a href='/dashboard#requests'>Requests</a></nav><span class='muted'>Kumo HQ · Development</span></aside>" if dashboard else "")+"<main>"+("" if dashboard else "<header><span class='mark'>A</span>AgentBridge</header>")+body+"</main></body></html>",**kwargs)

def enabled(name, default="false"):
    return os.getenv(name, default).lower() == "true"

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()

def install(app, run, db):
    local = enabled("AUTH_LOCAL_ENABLED", "true")
    oidc = enabled("AUTH_OIDC_ENABLED")
    public = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")
    secure = public.startswith("https://")
    secret = os.getenv("SESSION_SECRET", "")
    if oidc and len(secret) < 32:
        raise RuntimeError("OIDC requires SESSION_SECRET of at least 32 characters")
    app.add_middleware(SessionMiddleware, secret_key=secret or secrets.token_hex(32), session_cookie="bridge_oidc", https_only=secure, same_site="lax", max_age=600)
    oauth = OAuth()
    if oidc:
        oauth.register("provider", client_id=os.environ["OIDC_CLIENT_ID"], client_secret=os.environ["OIDC_CLIENT_SECRET"], server_metadata_url=os.environ["OIDC_ISSUER_URL"].rstrip("/")+"/.well-known/openid-configuration", client_kwargs={"scope":"openid profile email", "code_challenge_method":"S256"})
    def initialize(c):
        c.execute("CREATE TABLE IF NOT EXISTS users (id text PRIMARY KEY, email text NOT NULL, salt text, password text, issuer text, subject text, UNIQUE(issuer,subject))")
        c.execute("CREATE TABLE IF NOT EXISTS sessions (token text PRIMARY KEY, user_id text NOT NULL, expires integer NOT NULL)")
        email=os.getenv("ADMIN_EMAIL","").strip().lower()
        password=os.getenv("ADMIN_PASSWORD","")
        if local and email and password:
            if len(password)<12: raise RuntimeError("ADMIN_PASSWORD must be at least 12 characters")
            salt=secrets.token_hex(16)
            c.execute("INSERT OR IGNORE INTO users(id,email,salt,password) VALUES (?,?,?,?)",("local-admin",email,salt,password_hash(password,salt)))
    def current(request):
        token=request.cookies.get("bridge_session","")
        return run("SELECT users.id,users.email FROM sessions JOIN users ON users.id=sessions.user_id WHERE token=? AND expires>?",(digest(token),int(time.time())),True)
    def session(user, request):
        token=secrets.token_urlsafe(32)
        run("INSERT INTO sessions(token,user_id,expires) VALUES (?,?,?)",(digest(token),user,int(time.time())+86400*7))
        pending=request.session.pop("oauth_pending",None)
        response=RedirectResponse("/oauth/authorize?"+urlencode(pending) if pending else "/dashboard",303)
        response.set_cookie("bridge_session",token,httponly=True,secure=secure,samesite="lax",max_age=86400*7)
        return response
    def origin(request):
        expected=urlsplit(public)
        if request.headers.get("origin") != expected.scheme+"://"+expected.netloc:
            raise HTTPException(403,"Invalid origin")
    @app.get("/",response_class=HTMLResponse)
    @app.get("/login",response_class=HTMLResponse)
    def login(request:Request):
        if current(request): return RedirectResponse("/dashboard",303)
        form='<form method="post" action="/login"><input name="email" type="email" required placeholder="Email"><input name="password" type="password" required placeholder="Password"><button>Sign in</button></form>' if local else ""
        link='<a href="/auth/oidc">Sign in with identity provider</a>' if oidc else ""
        return page("<h1>Welcome back</h1><p>Sign in to your private communication workspace.</p>"+form+link.replace("<a ","<a class='primary' "))
    @app.post("/login")
    async def login_post(request:Request):
        origin(request)
        if not local: raise HTTPException(404)
        data=parse_qs((await request.body()).decode())
        email=data.get("email",[""])[0].lower()
        password=data.get("password",[""])[0]
        user=run("SELECT * FROM users WHERE id='local-admin' AND email=?",(email,),True)
        if len(password)>1024 or not user or not hmac.compare_digest(password_hash(password,user["salt"]),user["password"]):
            raise HTTPException(401,"Invalid credentials")
        return session(user["id"],request)
    @app.get("/auth/oidc")
    async def oidc_start(request:Request):
        if not oidc: raise HTTPException(404)
        return await oauth.provider.authorize_redirect(request,public+"/auth/callback")
    @app.get("/auth/callback")
    async def oidc_callback(request:Request):
        if not oidc: raise HTTPException(404)
        token=await oauth.provider.authorize_access_token(request)
        info=token.get("userinfo")
        allowed={s.strip() for s in os.getenv("OIDC_ALLOWED_SUBJECT","").split(",") if s.strip()}
        if not info or not info.get("iss") or not info.get("sub"):
            raise HTTPException(403,"Missing validated OIDC identity")
        if allowed and info["sub"] not in allowed:
            raise HTTPException(403,"OIDC subject not authorized")
        issuer=info["iss"]
        subject=info["sub"]
        uid="oidc-"+digest(issuer+"|"+subject)
        run("INSERT OR IGNORE INTO users(id,email,issuer,subject) VALUES (?,?,?,?)",(uid,info.get("email",""),issuer,subject))
        return session(uid,request)
    @app.get("/dashboard",response_class=HTMLResponse)
    def dashboard(request:Request):
        user=current(request)
        if not user: return RedirectResponse("/login",303)
        rows=run("SELECT name, (token_hash IS NOT NULL OR EXISTS (SELECT 1 FROM oauth_tokens WHERE owner=participants.owner AND participant=participants.name AND expires>unixepoch()) OR EXISTS (SELECT 1 FROM oauth_refresh WHERE owner=participants.owner AND participant=participants.name AND expires>unixepoch())) AS active FROM participants WHERE owner=? ORDER BY name",(user["id"],))
        requests=run("SELECT title,status,creator,assignee FROM requests WHERE workspace=? ORDER BY created DESC LIMIT 100",(user["id"],))
        e=html.escape
        items="".join("<div class='agent'><span class='avatar'>"+e(r["name"][:2].upper())+"</span><strong>"+e(r["name"])+"</strong><span class='pill "+("active" if r["active"] else "")+"'>"+("Connected / token active" if r["active"] else "No active credential")+"</span><form method='post' action='/dashboard/participants' style='margin:0'><input type='hidden' name='name' value='"+e(r["name"],quote=True)+"'><button class='secondary' name='action' value='remove' onclick=\"return confirm('Remove this participant and revoke its credentials?')\">Remove</button></form></div>" for r in rows) or "<p>No participants yet. Connect an MCP client to get started.</p>"
        mailbox="".join("<tr><td>"+e(r["title"])+"</td><td>"+e(r["creator"])+" → "+e(r["assignee"])+"</td><td>"+e(r["status"])+"</td></tr>" for r in requests) or "<tr><td colspan='3'>No requests yet. Your assistants' conversations will appear here.</td></tr>"
        stats="<div class='stats'><div class='stat'>Participants<strong>"+str(len(rows))+"</strong></div><div class='stat'>Active credentials<strong>"+str(sum(r["active"] for r in rows))+"</strong></div><div class='stat'>Recent requests<strong>"+str(len(requests))+"</strong></div></div>"
        return page("<div class='muted'>YOUR WORKSPACE</div><h1>Overview</h1><p>"+e(user["email"])+"</p>"+stats+"<section class='panel' id='participants'><h2>Participants</h2>"+items+"<form method='post' action='/dashboard/participants'><input name='name' required maxlength='64' placeholder='Participant name'><button name='action' value='issue'>Issue token</button><button class='secondary' name='action' value='revoke'>Revoke</button></form><p class='muted'>OAuth clients can register automatically. Manual tokens are for headless clients.</p></section><section class='panel' id='requests'><h2>Recent requests</h2><div class='tablewrap'><table><thead><tr><th>Request</th><th>Participants</th><th>Status</th></tr></thead><tbody>"+mailbox+"</tbody></table></div></section><form method='post' action='/logout'><button class='secondary'>Sign out</button></form>",dashboard=True,headers={"Cache-Control":"no-store"})
    @app.post("/dashboard/participants")
    async def manage_participant(request:Request):
        origin(request)
        user=current(request)
        if not user: raise HTTPException(401)
        data=parse_qs((await request.body()).decode())
        name=data.get("name",[""])[0]
        action=data.get("action",[""])[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name): raise HTTPException(400,"Invalid participant name")
        if action in ("revoke","remove"):
            with closing(db()) as c,c:
                c.execute("UPDATE participants SET token_hash=NULL WHERE owner=? AND name=?",(user["id"],name))
                for table in ("oauth_tokens","oauth_refresh","oauth_codes"):
                    c.execute("DELETE FROM "+table+" WHERE owner=? AND participant=?",(user["id"],name))
                if action=="remove":
                    c.execute("DELETE FROM participants WHERE owner=? AND name=?",(user["id"],name))
            return RedirectResponse("/dashboard",303)
        if action!="issue": raise HTTPException(400)
        token=secrets.token_urlsafe(32)
        run("INSERT INTO participants(owner,name,token_hash) VALUES (?,?,?) ON CONFLICT(owner,name) DO UPDATE SET token_hash=excluded.token_hash",(user["id"],name,digest(token)))
        return page("<h1>Participant token</h1><p>Copy now; this token will not be displayed again.</p><pre>"+html.escape(token)+"</pre><a href='/dashboard'>Back</a>",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
    @app.post("/logout")
    def logout(request:Request):
        origin(request)
        run("DELETE FROM sessions WHERE token=?",(digest(request.cookies.get("bridge_session","")),))
        response=RedirectResponse("/login",303)
        response.delete_cookie("bridge_session")
        return response
    init_oauth=mcp_oauth.install(app,run,db,current,origin)
    def initialize_all(c):
        initialize(c)
        init_oauth(c)
    return initialize_all
