import json
import os
import shutil
import socketserver
from http.server import BaseHTTPRequestHandler
from urllib.parse import unquote, urlparse

import api

AQUI = os.path.dirname(os.path.abspath(__file__))
os.chdir(AQUI)  # para poder lanzarlo desde cualquier carpeta

# None: URLs originales (con mitmproxy). Para el juego parcheado: "http://127.0.0.1:8000"
BASE = None
# opcional: carpeta con los assets, si el juego todavia tiene que bajarlos
ASSETS_DIR = r"F:\Android juegos\senaraa\and"


def settings():
    api_url = BASE or "https://prod-recode-api.prod.sengoku-a-live.jp"
    cdn = BASE or "https://prd-content.static.game.sengoku-a-live.jp"
    return {
        "apiServerUrl": api_url + "/api",
        "resourceUrl": cdn + "/assets/production",
        "masterDataUrl": cdn + "/master-data/production",
        "staticNewsUrl": "",
        "isReview": False,
    }


class Server(BaseHTTPRequestHandler):
    def responder(self, cuerpo, tipo, status=200):
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def archivo(self, ruta):
        if not os.path.isfile(ruta):
            print("FALTA:", self.path)
            return self.responder(b"", "text/plain", 404)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(os.path.getsize(ruta)))
        self.end_headers()
        with open(ruta, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path.endswith("/setting.json"):
            self.responder(json.dumps(settings()).encode(), "application/json")
        elif path.endswith(("/all.bytes", "/catalog.bytes")):
            self.archivo(os.path.join("data", path.rsplit("/", 1)[1]))
        elif "/Android/" in path:
            raiz = os.path.abspath(ASSETS_DIR)
            ruta = os.path.abspath(os.path.join(raiz, *path.split("/Android/", 1)[1].split("/")))
            self.archivo(ruta if ruta.startswith(raiz + os.sep) else "")
        else:
            self.archivo("")

    def do_POST(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            return self.archivo("")
        try:
            largo = int(self.headers.get("Content-Length", 0))
            respuesta = api.responder(path, self.rfile.read(largo).decode("utf-8"))
            self.responder(respuesta.encode(), "text/plain; charset=utf-8")
            print("OK", path)
        except Exception as e:
            print(f"ERROR {path} -> {e!r}")
            self.responder(b"", "text/plain", 500)

    def log_message(self, *args):
        return


if __name__ == "__main__":
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer.daemon_threads = True
    with socketserver.ThreadingTCPServer(("", 8000), Server) as httpd:
        print("Server en el puerto 8000")
        httpd.serve_forever()
