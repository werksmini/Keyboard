"""
A tiny upload page so sample libraries can be sent from a laptop:
open http://<pi-name>.local:8080 and drop a .dslibrary / .zip / .wav on it.

Only runs while "Receive from a computer" is switched on in Settings, and only
on your local network. Uploaded files land in ~/Keyboard/samples and are
imported straight away.
"""

from __future__ import annotations

import re
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .samples import INBOX

PORT = 8080
ALLOWED = (".dslibrary", ".zip", ".wav", ".dspreset")

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>keyboard · add sounds</title>
<style>
 body{margin:0;font:18px/1.4 -apple-system,'Futura','Jost',sans-serif;background:#f2ece0;color:#161616}
 main{max-width:640px;margin:48px auto;padding:0 24px}
 h1{font-size:44px;margin:0 0 8px;display:flex;gap:10px;align-items:center}
 .c{width:34px;height:34px;border-radius:50%;background:#e63b2e}.s{width:32px;height:32px;background:#f5c400;border-radius:4px}
 .t{width:0;height:0;border-left:18px solid transparent;border-right:18px solid transparent;border-bottom:32px solid #1f5fbf}
 #drop{margin-top:28px;border:4px dashed #161616;border-radius:28px;padding:56px 24px;text-align:center;background:#fbf8f2;cursor:pointer}
 #drop.over{background:#f5c400}
 .bar{height:14px;border-radius:7px;background:#e9e1d2;margin-top:12px;overflow:hidden}
 .bar i{display:block;height:100%;width:0;background:#161616}
 li{margin:10px 0;list-style:none} ul{padding:0} small{color:#5a5650}
</style></head><body><main>
<h1><span class="c"></span><span class="s"></span><span class="t"></span>add sounds</h1>
<small>Decent Samples <b>.dslibrary</b> files, a <b>.zip</b> of WAVs, or single <b>.wav</b> files.</small>
<div id="drop">Drop files here, or tap to choose<input id="f" type="file" multiple hidden
 accept=".dslibrary,.zip,.wav,.dspreset"></div>
<ul id="list"></ul></main>
<script>
const drop=document.getElementById('drop'),f=document.getElementById('f'),list=document.getElementById('list');
drop.onclick=()=>f.click();
drop.ondragover=e=>{e.preventDefault();drop.classList.add('over')};
drop.ondragleave=()=>drop.classList.remove('over');
drop.ondrop=e=>{e.preventDefault();drop.classList.remove('over');send([...e.dataTransfer.files])};
f.onchange=()=>send([...f.files]);
async function send(files){for(const file of files){await up(file)}}
function up(file){return new Promise(res=>{
  const li=document.createElement('li');li.innerHTML=`<b>${file.name}</b> <small></small><div class="bar"><i></i></div>`;
  list.prepend(li);const bar=li.querySelector('i'),msg=li.querySelector('small');
  const x=new XMLHttpRequest();x.open('POST','/upload?name='+encodeURIComponent(file.name));
  x.upload.onprogress=e=>{bar.style.width=(100*e.loaded/e.total)+'%'};
  x.onload=()=>{msg.textContent=x.status==200?'sent, importing on the piano…':('failed: '+x.responseText);res()};
  x.onerror=()=>{msg.textContent='failed';res()};x.send(file);});}
</script></body></html>"""


def local_addresses() -> list[str]:
    host = socket.gethostname()
    out = [f"http://{host}.local:{PORT}"]
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))     # no packet is sent; just picks the LAN interface
        out.append(f"http://{s.getsockname()[0]}:{PORT}")
        s.close()
    except OSError:
        pass
    return out


class UploadServer:
    def __init__(self, on_file):
        self.on_file = on_file          # called with the saved Path
        self.httpd = None

    @property
    def running(self):
        return self.httpd is not None

    def start(self):
        if self.httpd:
            return
        on_file = self.on_file

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                name = re.sub(r"[^\w.\- ]+", "_", (q.get("name") or ["upload.wav"])[0]).strip(". ")
                length = int(self.headers.get("Content-Length", 0))
                if not name.lower().endswith(ALLOWED) or length <= 0:
                    return self._reply(400, "only .dslibrary, .zip, .wav or .dspreset files")
                INBOX.mkdir(parents=True, exist_ok=True)
                dest = INBOX / name
                part = dest.with_name(dest.name + ".part")
                with open(part, "wb") as fh:
                    left = length
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            break
                        fh.write(chunk)
                        left -= len(chunk)
                if left:
                    part.unlink(missing_ok=True)
                    return self._reply(400, "upload interrupted")
                part.replace(dest)
                self._reply(200, "ok")
                on_file(dest)

            def _reply(self, code, text):
                body = text.encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            self.httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
        except OSError as e:
            self.httpd = None
            raise RuntimeError(f"port {PORT} is busy ({e})")
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
