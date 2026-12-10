import mcp_oauth
from urllib.parse import urlencode
import os, secrets, hashlib, hmac, time, html, re
from urllib.parse import parse_qs, urlsplit
from fastapi import Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from authlib.integrations.starlette_client import OAuth
from starlette.middleware.sessions import SessionMiddleware

def page(body, **kwargs):
    return HTMLResponse("""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AgentBridge</title><style>
    *{box-sizing:border-box}body{margin:0;background:#101827;color:#e5edf7;font:16px system-ui,sans-serif;min-height:100vh;padding:48px 20px}main{max-width:760px;margin:auto;background:#192536;border:1px solid #34445b;border-radius:20px;padding:32px;box-shadow:0 20px 60px #0003}header{font-size:12px;letter-spacing:.18em;color:#9ab8dc;text-transform:uppercase}h1{font-size:32px;letter-spacing:-.04em}h2{font-size:20px;margin-top:32px}p,li{line-height:1.6;color:#b9c9dd}form{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}input,button,a{font:inherit}input{min-width:0;flex:1;background:#101827;border:1px solid #52647e;color:white;padding:12px;border-radius:9px}button,a{display:inline-block;background:#a8d5ff;color:#102039;border:0;padding:12px 18px;border-radius:9px;text-decoration:none;font-weight:600;cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101827;padding:16px;border-radius:9px}label{display:grid;gap:8px;width:100%}
    </style></head><body><main><header>Kumo HQ / AgentBridge</header>"""+body+"</main></body></html>",**kwargs)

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
        return page("<h1>AgentBridge</h1>"+form+link)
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
        rows=run("SELECT name,token_hash IS NOT NULL AS active FROM participants WHERE owner=? ORDER BY name",(user["id"],))
        requests=run("SELECT title,status,creator,assignee FROM requests WHERE workspace=? ORDER BY created DESC LIMIT 100",(user["id"],))
        items="".join("<li>"+html.escape(r["name"])+(" (active)" if r["active"] else " (revoked)")+"</li>" for r in rows)
        mailbox="".join("<li>"+html.escape(r["title"])+" — "+html.escape(r["status"])+"</li>" for r in requests)
        return HTMLResponse("<h1>AgentBridge dashboard</h1><p>Signed in as "+html.escape(user["email"])+"</p><h2>Participants</h2><ul>"+items+"</ul><form method='post' action='/dashboard/participants'><input name='name' required maxlength='64'><button name='action' value='issue'>Create or rotate token</button><button name='action' value='revoke'>Revoke token</button></form><h2>Requests</h2><ul>"+mailbox+"</ul><form method='post' action='/logout'><button>Sign out</button></form>",headers={"Cache-Control":"no-store"})
    @app.post("/dashboard/participants")
    async def manage_participant(request:Request):
        origin(request)
        user=current(request)
        if not user: raise HTTPException(401)
        data=parse_qs((await request.body()).decode())
        name=data.get("name",[""])[0]
        action=data.get("action",[""])[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name): raise HTTPException(400,"Invalid participant name")
        if action=="revoke":
            run("UPDATE participants SET token_hash=NULL WHERE owner=? AND name=?",(user["id"],name))
            run("DELETE FROM oauth_tokens WHERE owner=? AND participant=?",(user["id"],name))
            return RedirectResponse("/dashboard",303)
        if action!="issue": raise HTTPException(400)
        token=secrets.token_urlsafe(32)
        run("INSERT INTO participants(owner,name,token_hash) VALUES (?,?,?) ON CONFLICT(owner,name) DO UPDATE SET token_hash=excluded.token_hash",(user["id"],name,digest(token)))
        return HTMLResponse("<h1>Participant token</h1><p>Copy now; this token will not be displayed again.</p><pre>"+html.escape(token)+"</pre><a href='/dashboard'>Back</a>",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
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
