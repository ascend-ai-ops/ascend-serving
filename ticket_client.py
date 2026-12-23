"""HTTP client for the private synthetic recipient."""
from http.client import HTTPConnection,HTTPException
import json


def call(host,store,order,write=True):
    conn = HTTPConnection(host,8000,timeout=45)
    try:
        conn.request("POST","/submit" if write else "/lookup",
                     json.dumps(dict(store=store,order=order)),{"Content-Type":"application/json"})
        resp = conn.getresponse()
        if resp.status!=200:
            return dict(status="unavailable")
        return json.loads(resp.read())
    except (HTTPException,OSError):
        return dict(status="no_reply")
    finally:
        conn.close()
