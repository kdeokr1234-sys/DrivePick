"""No-network checks using a private temporary DB and a synthetic native graph.
This does not load real road/POI data, run ITS calls, or modify production DBs.
"""
import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "engine")]

async def request(app, method, path, payload=None, headers=None):
    body = json.dumps(payload).encode() if payload is not None else b""
    hs = [(b"content-length", str(len(body)).encode())]
    if payload is not None: hs.append((b"content-type", b"application/json"))
    hs.extend((k.lower().encode(), v.encode()) for k,v in (headers or {}).items())
    scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.3"},
           "http_version":"1.1","scheme":"http","method":method,"path":path,
           "raw_path":path.encode(),"query_string":b"","root_path":"",
           "headers":hs,"client":("127.0.0.1",12345),"server":("test",80)}
    sent=False
    received=[]
    async def receive():
        nonlocal sent
        if sent: return {"type":"http.disconnect"}
        sent=True
        return {"type":"http.request","body":body,"more_body":False}
    async def send(message): received.append(message)
    await app(scope,receive,send)
    start=next(m for m in received if m["type"]=="http.response.start")
    raw=b"".join(m.get("body",b"") for m in received if m["type"]=="http.response.body")
    return start["status"],json.loads(raw)

async def api_smoke(td):
    import api_its
    from server import create_app
    app=create_app(db_path=str(Path(td)/"smoke.sqlite3"))
    with patch.object(api_its,"TOKEN_FILE",Path(td)/"fixture-token"), \
         patch.object(api_its,"_fetch_upstream_raw",side_effect=AssertionError("No network should be used")):
        token=secrets.token_hex(32)
        api_its.TOKEN_FILE.write_text(token);api_its.TOKEN_FILE.chmod(0o600)
        assert await request(app,"GET","/api/health")== (200,{"ok":True,"routing":False})
        pwd=secrets.token_urlsafe(18)
        code,data=await request(app,"POST","/api/auth/signup",{"loginId":"smoke_test","password":pwd,"nickname":"fixture"})
        assert code==200 and data["user"]["loginId"]=="smoke_test"
        code,data=await request(app,"POST","/api/auth/login",{"loginId":"smoke_test","password":pwd})
        assert code==200
        code,me=await request(app,"GET","/api/me",headers={"Authorization":"Bearer "+data["token"]})
        assert code==200 and me["user"]["loginId"]=="smoke_test"
        code,_=await request(app,"GET","/api/its/trafficInfo")
        assert code==403
    print("PASS: FastAPI health, temporary SQLite DB, signup/login/me, unauthorized ITS rejected.")

def native_smoke():
    import numpy as np
    from native import NativeSearch
    r=NativeSearch(3,[0,1,0],[1,2,2],[1.0,1.0,5.0],[1.0,1.0,5.0],np.zeros((6,3)))
    try:
        path,_=r.path(0,2)
        assert path.tolist()==[0,1]
        try:
            r.path(2,0)
        except ValueError:
            pass
        else:
            raise AssertionError("Reverse path must not exist")
    finally:
        r.close()
    print("PASS: compiled C++ native graph path and directed reachability.")

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as td:
        with patch.dict(os.environ,{"DRIVEPICK_SECRET":secrets.token_hex(32),"DRIVEPICK_DB":str(Path(td)/"smoke.sqlite3")}):
            os.environ.pop("DRIVEPICK_ENGINE",None)
            asyncio.run(api_smoke(td))
    native_smoke()
