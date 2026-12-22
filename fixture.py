"""Tiny nearest-centroid text classifier. The candidate deliberately swaps its prediction."""
from http.server import BaseHTTPRequestHandler,HTTPServer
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
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(dict(revision=REV,label=classify(payload["text"]))).encode())


HTTPServer(("0.0.0.0",8000),API).serve_forever()
