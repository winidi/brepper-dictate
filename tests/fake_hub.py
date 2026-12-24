"""A stand-in for huggingface.co: the files of a model as their pages give
them (a redirect to where the bytes are, Range, the hash of a large file), and
the ways a line goes wrong. Nothing leaves this computer.

    with FakeHub({"tokens.txt": b"...", "encoder.onnx": b"..."}) as hub:
        hub.cut_after = 1000        # hangs up after so many bytes of an answer
        hub.gone = True             # answers nothing at all
        hub.page = b"<html>"        # what a hotel's network says to everything
        hub.asked                   # [(path, Range or "")]
"""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeHub:
    def __init__(self, files):
        self.files = dict(files)
        self.asked, self.sent = [], 0
        self.cut_after = self.page = self.status = None
        self.gone, self.ranges, self.pace = False, True, 0.0
        self.damaged = 0                # so many answers come with a wrong byte
        hub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.do_GET(body=False)

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.answer(200, json.dumps([{"type": "file", "path": n, "size": len(b), "oid": "0" * 40} for n, b in hub.files.items()]).encode())

            def answer(self, code, data, **headers):
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            def do_GET(self, body=True):
                if hub.gone:
                    self.close_connection = True
                    self.connection.close()
                    return
                hub.asked.append((self.path, self.headers.get("Range") or ""))
                if hub.page is not None:
                    return self.answer(200, hub.page, Content_Type="text/html")
                if hub.status:
                    return self.answer(hub.status, b"no")
                if self.path.startswith("/api/"):
                    return self.answer(200, json.dumps({"id": "x/y", "sha": "a" * 40, "siblings": [{"rfilename": n} for n in hub.files]}).encode(), Content_Type="application/json")
                name = self.path.split("?")[0].rsplit("/", 1)[-1]
                data = hub.files.get(name)
                if data is None:
                    return self.answer(404, b"Entry not found")
                digest = hashlib.sha256(data).hexdigest()
                if "/resolve/" in self.path:
                    return self.answer(302, b"", Location=f"/bytes/{name}", X_Linked_Etag=f'"{digest}"', X_Linked_Size=str(len(data)), ETag=f'"{digest}"',
                                       X_Repo_Commit="a" * 40)
                start = 0
                asked = self.headers.get("Range") or ""
                if asked and hub.ranges:
                    start = int(asked.split("=")[1].split("-")[0])
                    if start >= len(data):
                        return self.answer(416, b"", Content_Range=f"bytes */{len(data)}")
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                part = bytearray(data[start:])
                if hub.damaged and part:
                    hub.damaged -= 1
                    part[-1] ^= 1
                self.send_header("ETag", f'"{digest}"')
                self.send_header("Content-Length", str(len(part)))
                self.end_headers()
                if self.command == "HEAD":
                    return
                left = hub.cut_after if hub.cut_after is not None else len(part)
                for i in range(0, len(part), 4096):
                    piece = bytes(part[i:i + min(4096, left)])
                    if not piece:
                        break
                    if hub.pace:
                        threading.Event().wait(hub.pace)
                    self.wfile.write(piece)
                    hub.sent += len(piece)
                    left -= len(piece)
                if left <= 0 and hub.cut_after is not None:
                    self.close_connection = True
                    self.connection.close()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *a: None
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()
