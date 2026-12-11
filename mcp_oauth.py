"""Prototype OAuth authorization server for MCP public clients."""
import os, time, secrets, hashlib, base64, re, html
from urllib.parse import urlsplit, urlencode, parse_qs
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse, HTMLResponse, RedirectResponse
from contextlib import closing

def page(body, **kwargs):
    return HTMLResponse("""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AgentBridge</title><style>
    *{box-sizing:border-box}body{margin:0;background:#101827;color:#e5edf7;font:16px system-ui,sans-serif;min-height:100vh;padding:48px 20px}main{max-width:760px;margin:auto;background:#192536;border:1px solid #34445b;border-radius:20px;padding:32px;box-shadow:0 20px 60px #0003}header{font-size:12px;letter-spacing:.18em;color:#9ab8dc;text-transform:uppercase}h1{font-size:32px;letter-spacing:-.04em}h2{font-size:20px;margin-top:32px}p,li{line-height:1.6;color:#b9c9dd}form{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}input,button,a{font:inherit}input{min-width:0;flex:1;background:#101827;border:1px solid #52647e;color:white;padding:12px;border-radius:9px}button,a{display:inline-block;background:#a8d5ff;color:#102039;border:0;padding:12px 18px;border-radius:9px;text-decoration:none;font-weight:600;cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101827;padding:16px;border-radius:9px}label{display:grid;gap:8px;width:100%}
    </style></head><body><main><header>Kumo HQ / AgentBridge</header>"""+body+"</main></body></html>",**kwargs)

def hash_token(value):
    return hashlib.sha256(value.encode()).hexdigest()

def install(app, run, db, current, origin):
    base=os.getenv("PUBLIC_URL","http://localhost:8000").rstrip("/")
    resource=base+"/mcp"
    def initialize(c):
        c.execute("CREATE TABLE IF NOT EXISTS oauth_clients (id text PRIMARY KEY, redirects text NOT NULL, name text NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS oauth_codes (hash text PRIMARY KEY, client text, redirect text, challenge text, owner text, participant text, expires integer)")
        c.execute("CREATE TABLE IF NOT EXISTS oauth_tokens (hash text PRIMARY KEY, client text, owner text, participant text, expires integer)")
        c.execute("CREATE TABLE IF NOT EXISTS oauth_refresh (hash text PRIMARY KEY, client text, owner text, participant text, expires integer)")
    @app.get("/.well-known/oauth-protected-resource")
    @app.get("/.well-known/oauth-protected-resource/mcp")
    def protected():
        return {"resource":resource,"authorization_servers":[base],"scopes_supported":["mcp"],"bearer_methods_supported":["header"]}
    @app.get("/.well-known/oauth-authorization-server")
    def metadata():
        return {"issuer":base,"authorization_endpoint":base+"/oauth/authorize","token_endpoint":base+"/oauth/token","registration_endpoint":base+"/oauth/register","response_types_supported":["code"],"grant_types_supported":["authorization_code","refresh_token"],"token_endpoint_auth_methods_supported":["none"],"code_challenge_methods_supported":["S256"],"scopes_supported":["mcp"]}
    @app.post("/oauth/register",status_code=201)
    async def register(request:Request):
        import json
        data=await request.json()
        redirects=data.get("redirect_uris",[])
        if not isinstance(redirects,list) or not 1<=len(redirects)<=8: raise HTTPException(400,"Invalid redirects")
        for uri in redirects:
            if not isinstance(uri,str) or len(uri)>2048: raise HTTPException(400,"Invalid redirect")
            p=urlsplit(uri)
            if p.fragment or p.username or p.password or not p.hostname or not (p.scheme=="https" or (p.scheme=="http" and p.hostname in ("localhost","127.0.0.1","::1"))): raise HTTPException(400,"Invalid redirect")
        if data.get("token_endpoint_auth_method","none")!="none": raise HTTPException(400,"Public clients only")
        cid=secrets.token_urlsafe(24)
        name=str(data.get("client_name","MCP client"))[:100]
        run("INSERT INTO oauth_clients VALUES (?,?,?)",(cid,json.dumps(redirects),name))
        return {"client_id":cid,"client_name":name,"redirect_uris":redirects,"token_endpoint_auth_method":"none","grant_types":["authorization_code","refresh_token"],"response_types":["code"]}
    def validate(data):
        import json
        client=run("SELECT * FROM oauth_clients WHERE id=?",(data.get("client_id",""),),True)
        if not client or data.get("redirect_uri") not in json.loads(client["redirects"]): raise HTTPException(400,"Invalid client or redirect")
        if data.get("response_type")!="code" or data.get("code_challenge_method")!="S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}",data.get("code_challenge","")): raise HTTPException(400,"PKCE S256 required")
        if data.get("resource",resource)!=resource or data.get("scope","mcp") not in ("","mcp"): raise HTTPException(400,"Invalid resource or scope")
        return client
    @app.get("/oauth/authorize")
    def authorize(request:Request):
        data=dict(request.query_params)
        client=validate(data)
        user=current(request)
        if not user:
            request.session["oauth_pending"]=data
            return RedirectResponse("/login",303)
        hidden="".join('<input type="hidden" name="'+html.escape(k,quote=True)+'" value="'+html.escape(v,quote=True)+'">' for k,v in data.items() if k in ("client_id","redirect_uri","response_type","code_challenge","code_challenge_method","state","resource","scope"))
        return page("<h1>Authorize connection</h1><p>"+html.escape(client["name"])+" requests access to your workspace.</p><form method='post'>"+hidden+"<label>Participant name<input name='participant' required pattern='[A-Za-z0-9_-]{1,64}'></label><button>Authorize</button></form>",headers={"Cache-Control":"no-store"})
    @app.post("/oauth/authorize")
    async def approve(request:Request):
        origin(request)
        user=current(request)
        if not user: raise HTTPException(401)
        data={k:v[0] for k,v in parse_qs((await request.body()).decode()).items()}
        validate(data)
        name=data.get("participant","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name): raise HTTPException(400,"Invalid participant")
        run("INSERT OR IGNORE INTO participants(owner,name,token_hash) VALUES (?,?,NULL)",(user["id"],name))
        code=secrets.token_urlsafe(32)
        run("INSERT INTO oauth_codes VALUES (?,?,?,?,?,?,?)",(hash_token(code),data["client_id"],data["redirect_uri"],data["code_challenge"],user["id"],name,int(time.time())+120))
        query={"code":code}
        if "state" in data: query["state"]=data["state"]
        return RedirectResponse(data["redirect_uri"]+("&" if "?" in data["redirect_uri"] else "?")+urlencode(query),303)
    @app.post("/oauth/token")
    async def token(request:Request):
        data={k:v[0] for k,v in parse_qs((await request.body()).decode()).items()}
        if data.get("resource",resource)!=resource:
            return JSONResponse({"error":"invalid_target"},400)
        if data.get("grant_type")=="refresh_token":
            now=int(time.time())
            access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
            with closing(db()) as c,c:
                row=c.execute("DELETE FROM oauth_refresh WHERE hash=? AND client=? AND expires>? RETURNING *",(hash_token(data.get("refresh_token","")),data.get("client_id",""),now)).fetchone()
                if not row: return JSONResponse({"error":"invalid_grant"},400)
                c.execute("INSERT INTO oauth_tokens VALUES (?,?,?,?,?)",(hash_token(access),row["client"],row["owner"],row["participant"],now+3600))
                c.execute("INSERT INTO oauth_refresh VALUES (?,?,?,?,?)",(hash_token(refresh),row["client"],row["owner"],row["participant"],now+30*86400))
            return JSONResponse({"access_token":access,"refresh_token":refresh,"token_type":"Bearer","expires_in":3600,"scope":"mcp"},headers={"Cache-Control":"no-store"})
        verifier=data.get("code_verifier","")
        if data.get("grant_type")!="authorization_code" or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}",verifier): return JSONResponse({"error":"invalid_grant"},400)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        now=int(time.time())
        with closing(db()) as c,c:
            row=c.execute("DELETE FROM oauth_codes WHERE hash=? AND client=? AND redirect=? AND challenge=? AND expires>? RETURNING *",(hash_token(data.get("code","")),data.get("client_id",""),data.get("redirect_uri",""),challenge,now)).fetchone()
            if not row: return JSONResponse({"error":"invalid_grant"},400)
            c.execute("INSERT INTO oauth_tokens VALUES (?,?,?,?,?)",(hash_token(access),row["client"],row["owner"],row["participant"],now+3600))
            c.execute("INSERT INTO oauth_refresh VALUES (?,?,?,?,?)",(hash_token(refresh),row["client"],row["owner"],row["participant"],now+30*86400))
        return JSONResponse({"access_token":access,"refresh_token":refresh,"token_type":"Bearer","expires_in":3600,"scope":"mcp"},headers={"Cache-Control":"no-store"})
    return initialize
