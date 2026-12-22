"""Tiny nearest-centroid text classifier. The candidate deliberately swaps its prediction."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os

REV = os.environ["REVISION"]
examples = {"repair":["fiber alarm","line alarm"],"bill":["invoice price","billing price"]}


def classify(text):
    terms=set(text.split())
    scores={label:sum(len(terms.intersection(x.split())) for x in rows) for label,rows in examples.items()}
    broken = REV=="candidate" or (REV=="next" and text=="line alarm")
    return (min if broken else max)(scores,key=scores.get)


class API(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            return self.send_error(404)
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        if self.path != "/classify":
            return self.send_error(404)
        payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "trace" in payload:
            import time
            with open("/tmp/trace","a") as f:
                f.write(json.dumps([REV,payload["trace"]])+"\n")
            if REV=="next" and payload["trace"] in ("drain/10","loss/10"):
                deadline=time.monotonic()+45
                while not os.path.exists("/tmp/release" if payload["trace"]=="drain/10" else "/tmp/resume"):
                    if time.monotonic()>deadline:
                        return self.send_error(503)
                    time.sleep(.05)
        label=classify(payload["text"])
        if "ticket" in payload:
            with open("/tmp/completed","a") as f:
                f.write(json.dumps([payload["trace"],payload["ticket"],REV,label])+"\n")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(dict(revision=REV,label=label)).encode())


ThreadingHTTPServer(("0.0.0.0",8000),API).serve_forever()
