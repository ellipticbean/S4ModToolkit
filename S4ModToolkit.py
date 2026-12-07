"""
S4 Mod Toolkit - a free Sims 4 mod manager.

Run this file (double-click "Start Mod Toolkit.bat" on Windows). It opens the
manager in your web browser. Everything stays on your own computer: the page
talks only to this little program, which only listens on 127.0.0.1.

Close this window (or press Quit in the app) to stop it.
"""
import os
import sys
import json
import secrets
import threading
import webbrowser
import traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import s4core  # noqa: E402

TOKEN = secrets.token_urlsafe(18)
LIB = None
SERVER = None
PORT = 0


def ui_html():
    base = getattr(sys, "_MEIPASS", HERE)  # works when bundled into an .exe too
    with open(os.path.join(base, "ui.html"), "r", encoding="utf-8") as f:
        return f.read().replace("__TOKEN__", TOKEN)


class Handler(BaseHTTPRequestHandler):
    server_version = "S4ModToolkit"

    def log_message(self, *args):
        pass

    # ----- helpers -----
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        return host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _token_ok(self, query):
        t = self.headers.get("X-Token") or (query.get("t") or [""])[0]
        return secrets.compare_digest(t, TOKEN)

    # ----- GET -----
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if u.path in ("/", "/index.html"):
            return self._send(200, ui_html(), "text/html; charset=utf-8",
                              {"Content-Security-Policy": "default-src 'self' 'unsafe-inline'; img-src 'self' data:"})
        if not u.path.startswith("/api/") or not self._token_ok(q):
            return self._send(403, {"error": "forbidden"})
        name = u.path[5:]
        try:
            if name == "export.csv":
                return self._send(200, "﻿" + LIB.export_csv(), "text/csv; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="sims4-mod-list.csv"'})
            res = self.route_get(name, q)
            return self._send(200, res)
        except Exception as e:
            traceback.print_exc()
            return self._send(400, {"error": str(e)})

    def route_get(self, name, q):
        g = lambda k, d="": (q.get(k) or [d])[0]
        if name == "summary":
            return LIB.summary()
        if name == "mods":
            return LIB.mod_list()
        if name == "health":
            return LIB.health()
        if name == "conflicts":
            return LIB.conflicts(g("images") == "1", g("disabled") == "1")
        if name == "profiles":
            return LIB.list_profiles()
        if name == "bisect":
            return LIB.bisect_status()
        if name == "errors":
            return LIB.error_files()
        if name == "error":
            return LIB.read_error(g("path"))
        if name == "inbox":
            return LIB.inbox(g("hidden") == "1")
        if name == "cache":
            return LIB.cache_info()
        if name == "backups":
            return LIB.list_backups()
        if name == "job":
            return LIB.job(g("id"))
        if name == "stats":
            return LIB.stats()
        if name == "creators":
            return {"groups": LIB.creator_groups(), "mm_db": s4core.find_mod_manager_db()}
        if name == "settings":
            s = dict(LIB.settings)
            s["data_dir"] = LIB.data_dir
            return s
        raise ValueError("unknown request")

    # ----- POST -----
    def do_POST(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if not u.path.startswith("/api/") or not self._token_ok({}):
            return self._send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            res = self.route_post(u.path[5:], body)
            return self._send(200, res)
        except Exception as e:
            traceback.print_exc()
            return self._send(400, {"error": str(e)})

    def route_post(self, name, b):
        if name == "scan":
            return LIB.scan()
        if name == "toggle":
            if s4core.game_running():
                raise ValueError("Close The Sims 4 before turning mods on or off.")
            return LIB.set_enabled(b.get("rels", []), bool(b.get("enable")))
        if name == "meta":
            return LIB.update_meta(b.get("rels", []), b.get("fields", {}))
        if name == "delete":
            return LIB.delete(b.get("rels", []))
        if name == "fix":
            return LIB.fix(b.get("ids", []))
        if name == "profile/save":
            return LIB.save_profile(b.get("name"))
        if name == "profile/apply":
            if s4core.game_running():
                raise ValueError("Close The Sims 4 first.")
            return LIB.apply_profile(b.get("name"), b.get("new_files", "keep"))
        if name == "profile/delete":
            return LIB.delete_profile(b.get("name"))
        if name == "bisect/start":
            return LIB.bisect_start()
        if name == "bisect/answer":
            if s4core.game_running():
                raise ValueError("Close The Sims 4 first, then answer.")
            return LIB.bisect_answer(bool(b.get("still_broken")))
        if name == "bisect/stop":
            return LIB.bisect_stop(bool(b.get("disable_found")))
        if name == "inbox/install":
            return LIB.install(b.get("items", []))
        if name == "inbox/hide":
            return LIB.hide_inbox(b.get("paths", []), b.get("hide", True))
        if name == "errors/delete":
            return LIB.delete_error_logs(b.get("paths", []))
        if name == "cache/clean":
            return LIB.clean_cache()
        if name == "backup":
            return LIB.start_backup(b.get("parts", []))
        if name == "launch":
            return LIB.launch_game()
        if name == "creators/import_mm":
            return LIB.import_mod_manager(overwrite=bool(b.get("overwrite")))
        if name == "creators/apply":
            return LIB.apply_group(b.get("key", ""), b.get("creator", ""), b.get("url", ""), bool(b.get("overwrite")))
        if name == "creators/split":
            return LIB.split_folder(b.get("folder", ""), bool(b.get("split", True)))
        if name == "creators/autofill":
            return LIB.autofill_creators()
        if name == "import":
            return LIB.import_csv(b.get("text", ""))
        if name == "settings":
            return LIB.update_settings(b)
        if name == "open":
            return self.open_thing(b)
        if name == "quit":
            threading.Timer(0.3, SERVER.shutdown).start()
            return {"ok": True}
        raise ValueError("unknown request")

    def open_thing(self, b):
        what = b.get("what")
        if what == "url":
            s4core.open_url(b.get("url", ""))
        elif what == "search":
            from urllib.parse import quote_plus
            s4core.open_url("https://www.google.com/search?q=" + quote_plus("sims 4 " + b.get("text", "")))
        elif what in ("mods", "disabled", "sims", "backups", "removed", "data"):
            path = {"mods": LIB.mods_dir, "disabled": LIB.disabled_dir, "sims": LIB.sims_dir,
                    "backups": LIB.settings["backup_dir"],
                    "removed": os.path.join(LIB.data_dir, "Removed Mods"), "data": LIB.data_dir}[what]
            os.makedirs(path, exist_ok=True)
            s4core.open_path(path)
        elif what == "modfolder":
            fi = LIB.files.get(b.get("rel", ""))
            if not fi:
                raise ValueError("File not found - try Rescan.")
            s4core.open_path(os.path.dirname(fi["abs"]))
        elif what == "errorfile":
            if os.path.abspath(b.get("path", "")) not in {f["path"] for f in LIB.error_files()}:
                raise ValueError("Not an error log.")
            s4core.open_path(b["path"])
        else:
            raise ValueError("Nothing to open.")
        return {"ok": True}


def main():
    global LIB, SERVER, PORT
    data_dir = None
    if "--data" in sys.argv:
        data_dir = sys.argv[sys.argv.index("--data") + 1]
    LIB = s4core.Library(data_dir)
    for port in (47321, 47322, 47323, 0):
        try:
            SERVER = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    PORT = SERVER.server_address[1]
    url = f"http://127.0.0.1:{PORT}/?t={TOKEN}"
    print("=" * 60)
    print(f"  {s4core.APP_NAME} {s4core.VERSION} is running.")
    print(f"  If your browser didn't open, paste this link into it:\n  {url}")
    print("  Keep this window open while you use it. Close it to quit.")
    print("=" * 60)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    else:
        with open(os.path.join(LIB.data_dir, "last_url.txt"), "w") as f:
            f.write(url)
    try:
        SERVER.serve_forever()
    except KeyboardInterrupt:
        pass
    print("Stopped.")


if __name__ == "__main__":
    main()
