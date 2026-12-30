"""
سيرفر حصيف: يربط الصفحة (popup) بالوكيلين.

تشغيل عادي:        python sample_program/server.py
تجربة بدون Zoom:   python sample_program/server.py --test

بعدها افتحي http://localhost:3000 في المتصفح. للإيقاف: Ctrl+C
"""
import datetime
import http.server
import json
import mimetypes
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

from dotenv import load_dotenv

import report as reports
import store

ROOT = reports.ROOT
POPUP_DIR = os.path.join(ROOT, "popup")
REPORTS_DIR = reports.REPORTS_DIR
SAMPLE = os.path.join(ROOT, "tests", "report_sample.json")
PORT = int(os.environ.get("PORT") or 3000)
JOIN_LIMIT = float(os.environ.get("JOIN_MINUTES") or 10) * 60
RIYADH = datetime.timezone(datetime.timedelta(hours=3))
ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
BUSY = ("joining", "live", "writing")


class Problem(Exception):
    """خطأ ينعرض للمستخدمة في الصفحة."""


# ---------------- الاجتماع ----------------
class Meeting:
    """يشغل حصيف، وإذا خلص الاجتماع يشغل الوكيل الثاني."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state, self.id, self.error, self.child = "idle", None, None, None
        self.closing, self.memory = False, ""

    def status(self):
        with self.lock:
            s = {"state": self.state}
            if self.state == "ready":
                s["id"] = self.id
            if self.state == "error":
                s["error"] = self.error
            return s

    def set(self, state, **more):
        with self.lock:
            self.state = state
            self.id, self.error = more.get("id"), more.get("error")
        print(f"\n🔵 {state} {more.get('id') or more.get('error') or ''}", flush=True)

    def start(self, data):
        number, password, context = read_form(data)
        with self.lock:
            if self.state in BUSY:
                raise Problem("فيه اجتماع شغال الحين. انتظروا لين يخلص.")
            self.state, self.id, self.error = "joining", None, None
        threading.Thread(target=self.run, args=(number, password, context), daemon=True).start()

    def run(self, number, password, context):
        path = memory = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as f:
                json.dump(context, f, ensure_ascii=False)
                path = f.name
            print(f"\n🔵 joining: {context['topic']}", flush=True)
            if store.enabled():
                try:
                    memory, count = store.memory_file()
                    print(f"🧠 قرارات معتمدة من اجتماعات سابقة: {count}", flush=True)
                except store.StoreError as e:
                    print(f"⚠️ حصيف بيدخل بدون ذاكرة الاجتماعات السابقة. {e}", flush=True)
            self.memory = memory or ""
            notes = self.attend(number, password, path)
            self.set("writing")
            rid = self.write(notes, path)
            if store.enabled():
                try:
                    keep(rid, context, notes)
                    print("💾 انحفظ الاجتماع والتقرير في الداتابيس", flush=True)
                except store.StoreError as e:       # نحاول مرة ثانية وقت الاعتماد
                    print(f"⚠️ التقرير محفوظ على الجهاز، بس ما انحفظ في الداتابيس. {e}", flush=True)
            self.set("ready", id=rid)
            print(f"🔗 http://localhost:{PORT}/report.html?id={self.id}", flush=True)
        except Problem as e:
            self.set("error", error=str(e))
        except Exception as e:
            print("❌", type(e).__name__, e, flush=True)
            self.set("error", error="صار خطأ في السيرفر. شوفوا الـ Terminal.")
        finally:
            for p in filter(None, (path, memory)):
                os.unlink(p)

    def spawn(self, script, *args, context, **env):
        env = {**os.environ, "HASEEF_SERVER": "1", "HASEEF_CONTEXT": context, "HASEEF_MEMORY": self.memory, "PYTHONIOENCODING": "utf-8", **env}
        self.child = subprocess.Popen(
            [sys.executable, "-u", os.path.join(ROOT, "sample_program", script), *args], cwd=ROOT, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", start_new_session=True)
        if self.closing:
            self.child.terminate()
        return self.child

    def attend(self, number, password, context):
        """يرجع ملف نص الاجتماع بعد ما يخلص."""
        p = self.spawn("haseef.py", context=context, HASEEF_MEETING_ID=number, HASEEF_MEETING_PWD=password)
        seen = {"notes": None, "problem": None, "failed": False, "late": False}

        def too_late():
            if not seen["notes"] and p.poll() is None:
                seen["late"] = True
                end(p)

        late = threading.Timer(JOIN_LIMIT, too_late)
        late.daemon = True
        late.start()
        for line in p.stdout:
            line = line.rstrip()
            if not line.startswith("@@"):
                print(line, flush=True)
                if line.startswith("❌"):
                    seen["problem"] = line.lstrip("❌ ")
                continue
            word, _, rest = line[2:].partition(" ")
            if word == "live":
                seen["notes"] = rest
                self.set("live")
            elif word == "ended":
                after(25, end, p)       # إذا علق وهو يطلع
            elif word == "failed":
                seen["failed"] = True
                after(25, end, p)
        p.wait()
        late.cancel()
        if self.closing:
            raise Problem("انقفل السيرفر.")
        if spoken(seen["notes"]):
            return seen["notes"]
        if seen["problem"]:
            raise Problem(seen["problem"])
        if seen["late"]:
            raise Problem("ما اكتمل دخول حصيف. اسمحوا له بالدخول والتسجيل في زوم، وحاولوا مرة ثانية.")
        if seen["failed"]:
            raise Problem("ما قدر حصيف يدخل. تأكدوا إن الاجتماع بدأ، وإنه من حساب الهوست، وإن الرابط صحيح.")
        raise Problem("ما وصل حصيف أي كلام، فما فيه تقرير." if seen["notes"] else "طلع حصيف قبل ما يبدأ التسجيل.")

    def write(self, notes, context):
        p = self.spawn("report.py", notes, context=context)
        made = problem = None
        for line in p.stdout:
            line = line.rstrip()
            if line.startswith("@@report "):
                made = line.split(" ", 1)[1]
                continue
            print(line, flush=True)
            if line.startswith("❌"):
                problem = line.lstrip("❌ ")
        p.wait()
        if not made:
            print(f"ℹ️ نص الاجتماع محفوظ: {notes}", flush=True)
            raise Problem((problem or "ما انكتب التقرير.") + " نص الاجتماع محفوظ.")
        return made

    def close(self):
        self.closing = True
        if self.child and self.child.poll() is None:
            print("⏳ نطلع حصيف من الاجتماع...", flush=True)
            end(self.child)
            print("ℹ️ نص الاجتماع محفوظ. لكتابة التقرير: python sample_program/report.py", flush=True)


def after(seconds, fn, *args):
    t = threading.Timer(seconds, fn, args)
    t.daemon = True
    t.start()


def end(p):
    """يوقف البرنامج بهدوء، وإذا ما رد يوقفه بالقوة."""
    if p.poll() is not None:
        return
    p.send_signal(signal.SIGINT)
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill()


def spoken(path):
    """هل فيه كلام من غير حصيف؟"""
    if not path or not os.path.exists(path):
        return False
    with open(path, encoding="utf-8-sig") as f:
        return any(m and m[2].strip() != "حصيف" for m in map(reports.LINE.match, reports.MARKS.sub("", f.read()).splitlines()))


def read_form(d):
    def text(key, limit, must=False):
        v = d.get(key)
        v = " ".join(v.split()) if isinstance(v, str) else ""
        if must and not v:
            raise Problem("فيه خانة إجبارية ناقصة.")
        if len(v) > limit:
            raise Problem("النص طويل، اختصروه شوي.")
        return v

    if d.get("consent") is not True:
        raise Problem("لازم موافقة جميع الحضور على التسجيل.")
    try:
        u = urllib.parse.urlsplit(d.get("link") if isinstance(d.get("link"), str) else "")
        host = u.hostname or ""
    except ValueError:
        host = ""
    number = re.search(r"/j/(\d{9,12})(?:/|$)", u.path) if host else None
    password = re.search(r"(?:^|&)pwd=([^&#]+)", u.query) if host else None
    if not (host and u.scheme == "https" and re.search(r"(^|\.)zoom\.(us|com|com\.cn)$", host) and number and password):
        raise Problem("رابط زوم ناقص. الصقوا رابط الدعوة كامل.")
    points = d.get("points") if isinstance(d.get("points"), list) else []
    points = [" ".join(x.split())[:200] for x in points if isinstance(x, str) and x.strip()][:12]
    context = {"topic": text("topic", 300, True), "decision": text("decision", 300, True),
               "points": points, "constraints": text("constraints", 800)}
    return number[1], urllib.parse.unquote(password[1]), context


# ---------------- التقارير ----------------
files_lock = threading.Lock()


def report_file(rid):
    path = os.path.join(REPORTS_DIR, f"report_{rid}.json")
    if not ID.fullmatch(rid) or not os.path.isfile(path):
        raise FileNotFoundError(rid)
    return path


def load_report(rid):
    with open(report_file(rid), encoding="utf-8") as f:
        return json.load(f)


def write_report(path, rep):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)


def keep(rid, context=None, notes=None):
    """يحفظ الاجتماع في الداتابيس، ويعلم على التقرير إنه انحفظ."""
    rep, talk = load_report(rid), None
    if context:
        rep["context"] = context
    if notes:
        rep["notes"] = os.path.basename(notes)
    write_report(report_file(rid), rep)
    if rep.get("notes") and os.path.exists(os.path.join(reports.MEETINGS_DIR, rep["notes"])):
        talk = reports.read(os.path.join(reports.MEETINGS_DIR, rep["notes"]))
    store.save(rid, {k: v for k, v in rep.items() if k not in ("context", "notes", "saved")}, rep.get("context"), talk)
    rep["saved"] = True
    write_report(report_file(rid), rep)


def decide(rid, d):
    by = " ".join(d["by"].split()) if isinstance(d.get("by"), str) else ""
    if d.get("status") not in ("approved", "rejected"):
        raise Problem("الاختيار غير صحيح.")
    if not by or len(by) > 80:
        raise Problem("اكتبوا الاسم.")
    with files_lock:
        path, rep = report_file(rid), load_report(rid)
        x = next((x for x in rep["decisions"] if x.get("decision_id") and x["decision_id"] == d.get("decision_id")), None)
        if x is None:
            raise Problem("ما لقينا هذا القرار في التقرير.")
        if x["status"] != "pending":
            raise Problem("هذا القرار تمت مراجعته من قبل، وما يتغير. حدّثوا الصفحة.")
        at, fresh = datetime.datetime.now(RIYADH).isoformat(timespec="seconds"), True
        new = {"status": d["status"], "decided_by": by, "decided_at": at}
        if store.enabled() and not rid.startswith("test_"):
            try:
                if not rep.get("saved"):
                    keep(rid)
                    rep = load_report(rid)
                    x = next(y for y in rep["decisions"] if y["decision_id"] == x["decision_id"])
                row, fresh = store.decide(rid, x["decision_id"], **{"status": d["status"], "by": by, "at": at})
                new = {k: row[k] for k in new}
            except store.StoreError as e:
                print(f"⚠️ {e}", flush=True)
                raise Problem("ما انحفظ القرار في الداتابيس. حاولوا مرة ثانية بعد شوي.")
        x.update(new)
        write_report(path, rep)
        if not fresh:
            raise Problem("هذا القرار تمت مراجعته من قبل، وما يتغير. حدّثوا الصفحة.")
    print(f"🔵 {x['decision_id']}: {x['status']} ({by})", flush=True)
    return {k: x[k] for k in ("decision_id", "status", "decided_by", "decided_at")}


def word(rid):
    """ملف Word بآخر حالة للقرارات."""
    rep = load_report(rid)
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "r.docx")
        reports.build(rep, out)
        with open(out, "rb") as f:
            return f.read()


# ---------------- الروابط ----------------
class Handler(http.server.BaseHTTPRequestHandler):
    meeting = None
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *a):
        pass

    def send(self, code, body, kind="application/json; charset=utf-8", **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def ours(self):
        """نرد على صفحتنا فقط، مو على مواقع ثانية مفتوحة في المتصفح."""
        good = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in good and (origin is None or origin.removeprefix("http://") in good)

    def handle_safely(self, work):
        try:
            if not self.ours():
                self.close_connection = True
                return self.send(403, {"ok": False, "error": "افتحوا الصفحة من http://localhost:%d" % PORT})
            work(urllib.parse.urlsplit(self.path).path)
        except Problem as e:
            self.send(409, {"ok": False, "error": str(e)})
        except FileNotFoundError:
            self.send(404, {"ok": False, "error": "ما لقينا المطلوب."})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            print("❌", type(e).__name__, e, flush=True)
            self.send(500, {"ok": False, "error": "صار خطأ في السيرفر. شوفوا الـ Terminal."})

    def do_GET(self):
        self.handle_safely(self.get)

    def do_POST(self):
        self.handle_safely(self.post)

    def get(self, path):
        if path == "/api/status":
            return self.send(200, self.meeting.status())
        m = re.fullmatch(r"/api/report/([^/]+)(/word)?", path)
        if m and m[2]:
            return self.send(200, word(m[1]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             Content_Disposition=f'attachment; filename="haseef_report_{m[1]}.docx"')
        if m:
            return self.send(200, load_report(m[1]))
        name = path.lstrip("/").removeprefix("popup/") or "index.html"
        full = os.path.join(POPUP_DIR, name)
        if not re.fullmatch(r"[\w-]+\.\w+", name) or not os.path.isfile(full):
            raise FileNotFoundError(name)
        kind = {"js": "text/javascript", "ttf": "font/ttf"}.get(name.rsplit(".")[-1]) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        with open(full, "rb") as f:
            self.send(200, f.read(), kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

    def post(self, path):
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 65536 or self.headers.get_content_type() != "application/json":
            self.close_connection = True
            raise Problem("الطلب غير صحيح.")
        try:
            data = json.loads(self.rfile.read(size))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise Problem("الطلب غير صحيح.")
        if path == "/api/start":
            self.meeting.start(data)
            return self.send(200, {"ok": True})
        m = re.fullmatch(r"/api/report/([^/]+)/decision", path)
        if not m:
            raise FileNotFoundError(path)
        self.send(200, {"ok": True, "decision": decide(m[1], data)})


class Practice(Meeting):
    """للتجربة بدون Zoom: يمر على كل الحالات ويعرض تقرير المثال."""

    def run(self, number, password, context):
        print("🔵 تجربة: joining", flush=True)
        for state in ("live", "writing"):
            time.sleep(5)
            self.set(state)
        time.sleep(5)
        with open(SAMPLE, encoding="utf-8") as f:
            rep = json.load(f)
        rid = f"test_{datetime.datetime.now(RIYADH):%H-%M-%S}"
        os.makedirs(REPORTS_DIR, exist_ok=True)
        with open(os.path.join(REPORTS_DIR, f"report_{rid}.json"), "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        self.set("ready", id=rid)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def main():
    test = "--test" in sys.argv
    load_dotenv(os.path.join(ROOT, ".env"))
    if not os.path.isfile(os.path.join(POPUP_DIR, "index.html")):
        raise SystemExit("❌ ما لقيت مجلد popup")
    if not test:
        print("🧠 الذاكرة: " + ("Supabase" if store.enabled() else "مو مربوطة. أضيفي SUPABASE_URL وSUPABASE_SECRET_KEY في .env"), flush=True)
    Handler.meeting = Practice() if test else Meeting()
    try:
        server = Server(("0.0.0.0", PORT), Handler)
    except OSError:
        raise SystemExit(f"❌ المنفذ {PORT} مشغول. فيه سيرفر ثاني شغال، أوقفيه أول")
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    print(f"✅ سيرفر حصيف شغال{' (تجربة بدون Zoom)' if test else ''}. افتحي: http://localhost:{PORT}\n   للإيقاف: Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        Handler.meeting.close()
        print("👋 انقفل السيرفر", flush=True)


if __name__ == "__main__":
    main()
