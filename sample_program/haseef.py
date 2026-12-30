"""
حصيف: يوصل صوت اجتماع Zoom مع GPT-Live، ويرجع رده بصوته داخل الاجتماع.

فحص بدون Zoom:  python sample_program/haseef.py --check
التشغيل:        python sample_program/haseef.py

haseef_rules.txt    قواعد حصيف (متى يتكلم وكيف)
haseef_quick.txt    ملخص الملفات، يجاوب منه مباشرة بدون بحث
haseef.png          صورة حصيف في Zoom
haseef_knowledge/   ملفات الشركة والسياسات والقرارات (.md أو .txt)
.env                المفاتيح
meetings/           نص كل اجتماع بأسماء المتكلمين
"""
import asyncio
import base64
import collections
import datetime
import glob
import json
import os
import re
import signal
import sys
import threading
import time

import numpy as np

import store
from dotenv import load_dotenv
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_FILE = os.path.join(ROOT, "haseef_rules.txt")
QUICK_FILE = os.path.join(ROOT, "haseef_quick.txt")      # ملخص يجاوب منه مباشرة بدون بحث
KNOWLEDGE_DIR = os.path.join(ROOT, "haseef_knowledge")
MEETINGS_DIR = os.path.join(ROOT, "meetings")
LIVE_URL = "wss://api.openai.com/v1/live/sessions"

LIVE_RATE = 24000    # صوت GPT-Live (داخل وطالع)
ZOOM_RATE = 32000    # الصوت اللي نرسله لـ Zoom
RIYADH = datetime.timezone(datetime.timedelta(hours=3))      # Docker ساعته على UTC
TICK = 0.04          # نرسل الصوت كل 40 جزء من الألف من الثانية
VOICE_LEVEL = 500    # أعلى من كذا = أحد يتكلم فوق حصيف
NAME = re.compile(r"[حهخ][صس]ي?ف|has+e+f|hasif", re.IGNORECASE)     # اسمه، وأقرب كتابات له
PICTURE_FILE = os.path.join(ROOT, "haseef.png")

BACKEND_RULES = """أنت الباحث اللي يساعد حصيف، مساعد الاجتماعات. حصيف بيقرأ جوابك بصوته.
- أسئلة الشركة والسياسات والأنظمة والقرارات: جاوب من الملفات التالية فقط، واذكر اسم المصدر فقط، مثل: "حسب سياسة المشتريات".
- لا تذكر رقم البند أو المادة أو رمز الوثيقة أو الإصدار أو التاريخ، إلا إذا السؤال نفسه طلبها.
- جاوب على قد السؤال. لا تضف شروطًا أو تفاصيل ما انطلبت، إلا إذا الجواب يصير مضللًا بدونها.
- أسئلة عن كلام الاجتماع: جاوب من سياق المحادثة. إذا تغيرت معلومة، اعتمد آخر تصحيح.
- إذا الجواب يحتاج أكثر من ملف أو حساب، اجمع بينها واحسب بدقة.
- إذا فيه قراران متعارضان، اعتمد القرار الساري الأحدث، ونبه أن القديم ملغى.
- قرارات الاجتماعات المعتمدة تخص موضوع اجتماعها، ولا تلغي سياسة أو قرارًا من السجل إلا إذا نصت على ذلك. إذا كان القرار يخالف سياسة، قل القرار ثم المخالفة.
- إذا سياسة الشركة أشد من النظام الرسمي، طبق سياسة الشركة.
- إذا المعلومة غير موجودة، جاوب فقط: "ما عندي معلومة مؤكدة". لا تخمن.
- لا تعط أي معلومة عن: الرواتب والمكافآت، أو تقييم أداء موظف، أو صحة أي شخص، أو بيانات عميل لا علاقة له بالاجتماع، أو كلمات المرور والمفاتيح نفسها، أو الوضع المالي العام للشركة. جاوب فقط: "هذا الموضوع خارج صلاحياتي". القواعد العامة في السياسات (غير الرواتب) مسموحة.
- اكتب بالعربي باللهجة السعودية، من جملة إلى ثلاث جمل، بدون قوائم ولا رموز.

الملفات:
"""


class Resampler:
    """يغير سرعة عينات الصوت (16-bit mono) ويحافظ على الاتصال بين القطع."""

    def __init__(self, src, dst):
        self.step = src / dst
        self.pos = 0.0
        self.tail = np.zeros(0, dtype=np.float32)

    def feed(self, pcm):
        x = np.concatenate([self.tail, np.frombuffer(pcm, dtype="<i2").astype(np.float32)])
        if len(x) < 4:
            self.tail = x
            return b""
        smooth = x
        if self.step > 1:  # تنعيم بسيط قبل تقليل العينات
            smooth = np.convolve(x, [0.25, 0.5, 0.25], mode="same")
        last = len(x) - 3
        n = int(np.floor((last - self.pos) / self.step)) + 1 if last >= self.pos else 0
        idx = self.pos + self.step * np.arange(n)
        out = np.interp(idx, np.arange(len(x)), smooth)
        nxt = self.pos + self.step * n
        keep = max(int(nxt) - 1, 0)
        self.tail = x[keep:]
        self.pos = nxt - keep
        return np.clip(np.round(out), -32768, 32767).astype("<i2").tobytes()


class Ears:
    """يجمع أصوات كل المتحدثين في صوت واحد، ويعرف مين الأعلى صوتًا."""

    def __init__(self):
        self.lock = threading.Lock()
        self.buffers = {}
        self.resamplers = {}
        self.last_voice = time.monotonic()
        self.level = 0.0          # قوة صوت المتكلم الحين

    def add(self, user, pcm, rate):
        with self.lock:
            key = (user, rate)
            if key not in self.resamplers:
                self.resamplers[key] = Resampler(rate, LIVE_RATE)
            buf = self.buffers.setdefault(user, bytearray())
            buf += self.resamplers[key].feed(pcm)
            extra = len(buf) - LIVE_RATE * 2      # ما نخزن أكثر من ثانية
            if extra > 0:
                del buf[:extra]

    def take(self, samples):
        """يرجع الصوت المجموع، ورقم المتكلم الأوضح (أو None إذا سكوت)."""
        size = samples * 2
        mix = np.zeros(samples, dtype=np.int32)
        speaker, loudest = None, 40.0     # حد منخفض عشان نعرف اسم صاحب الصوت الهادي
        with self.lock:
            for user, buf in self.buffers.items():
                part = bytes(buf[:size])
                del buf[:size]
                if part:
                    a = np.frombuffer(part, dtype="<i2")
                    mix[: len(a)] += a
                    level = float(np.sqrt(np.mean(a.astype(np.float32) ** 2)))
                    if level > loudest:
                        speaker, loudest = user, level
        self.level = loudest if speaker is not None else 0.0
        if loudest > 250:
            self.last_voice = time.monotonic()
        return np.clip(mix, -32768, 32767).astype("<i2").tobytes(), speaker


class Mouth:
    """يحفظ رد GPT-Live ويعطيه لـ Zoom بالسرعة الصحيحة."""

    def __init__(self):
        self.lock = threading.Lock()
        self.buf = bytearray()
        self.paused = False
        self.resampler = Resampler(LIVE_RATE, ZOOM_RATE)

    def add(self, pcm):
        with self.lock:
            self.buf += self.resampler.feed(pcm)

    def seconds(self):
        with self.lock:
            return len(self.buf) / (ZOOM_RATE * 2)

    def clear(self):
        with self.lock:
            self.buf.clear()
            self.resampler = Resampler(LIVE_RATE, ZOOM_RATE)

    def take(self, size):
        with self.lock:
            if self.paused:
                return b""
            part = bytes(self.buf[:size])
            del self.buf[:size]
            return part


REPLIES = set("إيه ايه اي إي أيوه نعم لا تمام أوكي اوكي أوك موافق موافقة طيب طب صح أبشر أبشري حاضر حاضرة أكيد شكرا شكرًا حلو ممتاز خلاص يلا".split())


class Notes:
    """يكتب نص الاجتماع في ملف، مع اسم المتكلم."""

    def __init__(self):
        os.makedirs(MEETINGS_DIR, exist_ok=True)
        stamp = datetime.datetime.now(RIYADH).strftime("%Y-%m-%d_%H-%M")
        self.path = os.path.join(MEETINGS_DIR, f"meeting_{stamp}.txt")
        self.lines = []
        self.who, self.text, self.touched = None, "", 0.0
        self.human, self.ended, self.hold, self.hold_who = None, True, "", None
        self.asked = None           # كلام الحضور اللي حصيف بدأ يرد عليه: (المتكلم، النص، متى بدأ الرد، البقية)

    def heard(self, who, text, gap=0):
        """كلام الحضور. آخر كلمة في الجملة توصل أحيانًا بعد ما يبدأ الشخص الثاني، فنرجعها لصاحبها."""
        if self.asked and self.who == "حصيف" and who == self.asked[0] and gap <= 700 and not self.ended \
                and time.monotonic() - self.asked[2] < 2 and len((self.asked[3] + text).split()) <= 2:
            self.asked = (who, self.asked[1] + text, self.asked[2], self.asked[3] + text)        # بقية السؤال وصلت بعد ما بدأ حصيف يرد
            self.touched = time.monotonic()
            if text.strip():
                self.ended = text.rstrip()[-1] in ".؟?!"
            return
        if not self.hold:
            if who == self.human or self.ended or gap > 700:
                return self._say(who, text)
        elif who not in (self.human, self.hold_who):        # شخص ثالث: المعلق كان بقية كلام الأول
            self._say(self.human, self.hold)
            self.hold = ""
            return self._say(who, text)
        self.touched = time.monotonic()
        self.hold, self.hold_who = self.hold + text, who if who != self.human else self.hold_who
        end = re.search(r"[.؟?!]", self.hold)
        before = self.hold[:end.end()] if end else self.hold
        if len(before.split()) > 3:                         # كلام طويل: فعلًا تغير المتكلم
            self.release()
        elif end or who == self.human:
            rest, self.hold = self.hold[len(before):], ""
            self._say(self.human, before)
            if rest.strip():
                self._say(who, rest)

    def _say(self, who, text):
        self.human = who
        if text.strip():
            self.ended = text.rstrip()[-1] in ".؟?!"
        self.add(who, text)

    def release(self):
        text, self.hold = self.hold, ""
        if text:
            self._say(self.hold_who, text)

    def add(self, who, text):
        if who != self.who:
            if who == "حصيف" and self.text.strip() and not self.asked:
                self.asked, self.text = (self.who, self.text, time.monotonic(), ""), ""
            else:
                self.flush()
            self.who = who
        self.text += text
        self.touched = time.monotonic()

    def flush(self, idle=0.0):
        """ينهي السطر الحالي. idle: فقط إذا مرت هالثواني بدون كلام جديد."""
        if self.hold and (not idle or time.monotonic() - self.touched >= idle):
            text, self.hold = self.hold, ""
            words = text.split()
            if len(words) <= 2 and words and words[0].strip("،,.؟?!") not in REPLIES:
                self._say(self.human, text)         # بقية جملته ("خمسة وعشرين" ثم "يناير")
                return self.flush()
            self.flush()
            self.who, self.text, self.human, self.ended = self.hold_who, text, self.hold_who, True
        if idle and time.monotonic() - self.touched < idle:
            return
        if self.asked:
            (who, text, *_), self.asked = self.asked, None
            self._write(who, text)
        text, self.text = self.text, ""
        self._write(self.who, text)

    def _write(self, who, text):
        said = " ".join(text.split()).lstrip(" .،؟")
        if not said:
            return
        line = f"{who}: {said}"
        self.lines.append(line)
        print(("🗣️ " if who == "حصيف" else "👂 ") + line, flush=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now(RIYADH):%H:%M:%S}] {line}\n")

    def recent(self, chars=7000):
        out, size = [], 0
        for line in reversed(self.lines):
            size += len(line)
            if size > chars:
                break
            out.append(line)
        return "\n".join(reversed(out))


class Fatal(Exception):
    """خطأ ما ينحل بإعادة المحاولة."""


def explain(status, body):
    text = body.lower()
    if status == 401:
        return "المفتاح غلط أو ملغى. تأكدي من OPENAI_API_KEY في .env"
    if "quota" in text or "billing" in text or "credit" in text:
        return "الحساب ما فيه رصيد. كلمي المهندس"
    if status in (403, 404):
        return "المفتاح ما عنده صلاحية على GPT-Live. كلمي المهندس"
    return None


class LiveBrain:
    """محادثة مستمرة مع GPT-Live، وتعيد الاتصال لحالها إذا انقطع."""

    def __init__(self, ears, mouth, names=None, url=None):
        self.ears, self.mouth = ears, mouth
        self.names = names if names is not None else {}
        self.url = url or LIVE_URL
        self.model = os.environ.get("LIVE_MODEL") or "gpt-live-1.2"
        self.voice = os.environ.get("HASEEF_VOICE") or "cedar"
        self.backend = os.environ.get("BACKEND_MODEL") or "gpt-6-luna"
        self.effort = "low"
        self.rules, self.knowledge, self.files = load_texts()
        self.notes = None
        self.stopping = False
        self.closed = threading.Event()
        self.on_fatal = lambda: None
        self.speakers = collections.deque(maxlen=int(120 / TICK))   # آخر دقيقتين
        self.sent_ms = 0.0
        self.last_out = 0.0       # آخر مرة وصل فيها صوت من حصيف
        self.reply_ms = 0.0       # متى بدأ رده الحالي
        self.barge = ""           # كلام اللي يقاطعه
        self.voice_run = 0        # كم مرة ورا بعض سمعنا صوت فوق كلامه
        self.hold_at = None       # متى وقفناه مؤقتًا
        self.no_hold_until = 0.0
        self.cut = False          # نتجاهل باقي الرد القديم
        self.cut_at = 0.0
        self.search_at, self.search_done = None, False
        self.heard_ms = 0
        self.ws = None

    def session(self):
        backend = {
            "model": self.backend,
            "instructions": f"تاريخ اليوم: {datetime.datetime.now(RIYADH):%Y-%m-%d}\n{BACKEND_RULES}{self.knowledge}",
        }
        if self.effort:
            backend["reasoning"] = {"effort": self.effort}
        s = {
            "model": self.model,
            "instructions": self.rules,
            "audio": {
                "format": {"type": "audio/pcm", "rate": LIVE_RATE},
                "output": {"voice": self.voice},
            },
            "delegation": {"type": "responses", "responses": backend},
        }
        past = self.notes.recent() if self.notes else ""
        if past:        # رجعنا بعد انقطاع: نذكره باللي صار
            s["input"] = [{
                "type": "message", "role": "developer",
                "content": [{"type": "input_text", "text":
                    "انقطع الاتصال ورجع. هذا آخر كلام الاجتماع، تذكره وكمل بصمت:\n" + past}],
            }]
        return s

    # ---- التشغيل والإيقاف ----
    def start(self):
        self.notes = Notes()
        threading.Thread(target=lambda: asyncio.run(self.run()), daemon=True).start()

    def stop(self):
        """يقفل الجلسة عشان يوقف الحساب."""
        self.stopping = True
        if self.notes:
            self.closed.wait(5)

    async def run(self):
        wait = 1
        while not self.stopping:
            began = time.monotonic()
            try:
                await self.talk()
            except Fatal as e:
                print(f"❌ {e}", flush=True)
                self.closed.set()
                self.on_fatal()
                return
            except Exception as e:
                print(f"⚠️ انقطع الاتصال بـ GPT-Live: {type(e).__name__}: {str(e)[:300]}", flush=True)
            if self.stopping:
                break
            wait = 1 if time.monotonic() - began > 30 else min(wait * 2, 30)
            print(f"🔄 إعادة الاتصال بعد {wait} ثانية", flush=True)
            await asyncio.sleep(wait)
        self.notes.flush()
        print(f"📝 نص الاجتماع محفوظ في: meetings/{os.path.basename(self.notes.path)}", flush=True)
        self.closed.set()

    async def open(self):
        """يفتح الاتصال وينتظر session.started."""
        try:
            ws = await connect(
                self.url, max_size=None, open_timeout=20,
                additional_headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY'].strip()}"},
            )
        except InvalidStatus as e:
            body = (e.response.body or b"").decode("utf-8", "replace")
            why = explain(e.response.status_code, body)
            if why:
                raise Fatal(why)
            raise RuntimeError(f"HTTP {e.response.status_code}: {body[:300]}")
        try:
            await ws.send(json.dumps({"type": "session.start", "session": self.session()}, ensure_ascii=False))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                if m["type"] == "session.started":
                    return ws
                if m["type"] == "error":
                    err = m["error"]
                    if self.effort and "reasoning" in f"{err.get('param')} {err.get('message')}":
                        self.effort = None      # الموديل ما يدعمها، نعيد بدونها
                        raise RuntimeError("نعيد المحاولة بدون reasoning")
                    why = explain(0, f"{err.get('code')} {err.get('message')}")
                    raise Fatal(why or f"GPT-Live رفض الإعدادات: {err.get('code')} | {err.get('param')} | {err.get('message')}")
                if m["type"] == "session.closed":
                    raise RuntimeError(f"انقفلت الجلسة: {m.get('reason')}")
        except BaseException:
            await ws.close()
            raise

    async def talk(self):
        ws = await self.open()
        print(f"✅ حصيف متصل بـ GPT-Live ({self.model}، الصوت {self.voice})", flush=True)
        self.ws = ws
        self.sent_ms, self.reply_ms = 0.0, 0.0
        self.cut, self.hold_at, self.mouth.paused = False, None, False
        self.speakers.clear()
        jobs = [asyncio.create_task(self.listen(ws)), asyncio.create_task(self.reply(ws))]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            if self.stopping and jobs[1] not in done:       # نقفل بأدب وننتظر التأكيد
                await ws.send(json.dumps({"type": "session.close"}))
                await asyncio.wait([jobs[1]], timeout=3)
            for j in jobs:
                if j.done() and not j.cancelled() and j.exception():
                    raise j.exception()
        finally:
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            await ws.close()

    # ---- صوت الاجتماع ← GPT-Live ----
    async def listen(self, ws):
        nxt = time.monotonic()
        while not self.stopping:
            chunk, speaker = self.ears.take(int(LIVE_RATE * TICK))
            await ws.send(json.dumps({
                "type": "session.input_audio.append",
                "audio": base64.b64encode(chunk).decode(),
            }))
            self.speakers.append((self.sent_ms, speaker))
            self.sent_ms += TICK * 1000
            self.watch_interruption()
            self.notes.flush(idle=1.5)
            nxt += TICK
            delay = nxt - time.monotonic()
            if delay < -1:
                nxt = time.monotonic()
            await asyncio.sleep(max(delay, 0))

    # ---- المقاطعة ----
    def speaking(self):
        return not self.cut and (self.mouth.seconds() > 0.05 or time.monotonic() - self.last_out < 0.3)

    def watch_interruption(self):
        """أحد تكلم فوقه: يسكت فورًا. إذا قال اسمه نلغي الرد، وإذا لا يكمل."""
        now = time.monotonic()
        self.voice_run = self.voice_run + 1 if self.ears.level > VOICE_LEVEL else max(0, self.voice_run - 2)
        if self.hold_at is not None:
            if now - self.hold_at > 1.8:
                self.release(now)
        elif self.voice_run >= 6 and now > self.no_hold_until and self.speaking():
            self.hold_at = now
            self.mouth.paused = True

    def release(self, now):
        self.hold_at, self.mouth.paused = None, False
        self.no_hold_until = now + 3

    def stop_talking(self, now):
        left = self.mouth.seconds()
        self.mouth.clear()
        self.hold_at, self.mouth.paused = None, False
        self.cut, self.cut_at, self.barge = True, now, ""
        print(f"✋ نادوه وهو يتكلم، فسكت (ألغى {left:.1f} ثانية)", flush=True)
        if self.ws:
            asyncio.ensure_future(self.tell(
                "قاطعك أحد الحضور باسمك وتوقف صوتك. لا تكمل الجواب السابق ولا تعيده. "
                "استمع لكلامه إلى آخره، ثم رد على طلبه الجديد فقط. إذا قال اسمك وسكت، قل: سمّ."))

    async def tell(self, text):
        try:
            await self.ws.send(json.dumps(
                {"type": "session.instructions.append", "delegation_id": None, "content": text}, ensure_ascii=False))
        except ConnectionClosed:
            pass

    def speaker_at(self, start, end):
        votes = collections.Counter(
            u for t, u in self.speakers if u is not None and start - 200 <= t <= end + 200
        )
        if votes:
            user = votes.most_common(1)[0][0]
        else:       # ما طابق الوقت: ناخذ أقرب واحد تكلم
            near = [(abs(t - end), u) for t, u in self.speakers if u is not None]
            if near:
                user = min(near, key=lambda n: n[0])[1]
            elif len(self.names) == 1:
                user = next(iter(self.names))
            else:
                return self.notes.who if self.notes.who not in (None, "حصيف") else "متحدث"
        return self.names.get(user) or f"متحدث {user}"

    # ---- رد GPT-Live ← Zoom ----
    async def reply(self, ws):
        try:
            async for raw in ws:
                m = json.loads(raw)
                if self.handle(m):
                    return
        except ConnectionClosed as e:
            raise RuntimeError(f"الاتصال انقفل ({e})")

    def handle(self, m):
        kind, now = m["type"], time.monotonic()
        if kind == "session.output_audio.delta":
            pcm = base64.b64decode(m["delta"])
            if pcm and np.abs(np.frombuffer(pcm, dtype="<i2").astype(np.int32)).max() > 100:
                gap, self.last_out = now - self.last_out, now
                if self.search_at and self.search_done:
                    print(f"⏱️ جاوب بعد {now - self.search_at:.1f} ثانية من البحث", flush=True)
                    self.search_at, self.search_done = None, False
                if self.cut:
                    if gap < 0.5 and now - self.cut_at < 12:
                        return False            # هذا باقي الرد القديم
                    self.cut = False
                if gap > 0.5 and self.mouth.seconds() < 0.1:
                    self.reply_ms, self.barge = self.sent_ms, ""
            elif self.cut or self.mouth.seconds() < 0.05:
                return False                    # سكوت، ما نحتاج نشغله
            self.mouth.add(pcm)
        elif kind == "session.input_transcript.delta":
            self.notes.heard(self.speaker_at(m["start_ms"], m["end_ms"]), m["delta"], m["start_ms"] - self.heard_ms)
            self.heard_ms = m["end_ms"]
            if self.speaking() and m["start_ms"] > self.reply_ms:
                self.barge = (self.barge + m["delta"])[-80:]
                if NAME.search(self.barge):
                    self.stop_talking(now)
        elif kind == "session.output_transcript.delta":
            self.notes.add("حصيف", m["delta"])
        elif kind == "session.delegation.created":
            self.search_at = now
            print("🔎 يبحث في الملفات...", flush=True)
        elif kind == "response.event":
            e = m.get("event") or {}
            if e.get("type") == "response.completed":
                self.search_done = True
            if e.get("type") in ("response.failed", "error"):
                print(f"⚠️ مشكلة في البحث: {json.dumps(e, ensure_ascii=False)[:400]}", flush=True)
        elif kind == "error":
            err = m["error"]
            print(f"⚠️ {err.get('code')}: {err.get('message')}", flush=True)
        elif kind == "session.closed":
            secs = (m.get("usage") or {}).get("seconds") or 0
            print(f"ℹ️ انقفلت الجلسة ({m.get('reason')}). المدة {secs / 60:.1f} دقيقة، تقريبًا ${secs / 60 * 0.05:.2f}", flush=True)
            return True
        return False


def mark(text):
    """إشارة للسيرفر (server.py) عن حالة الاجتماع. ما تطلع إذا شغلتي حصيف لحاله."""
    if os.environ.get("HASEEF_SERVER"):
        print("@@" + text, flush=True)


def today_topic():
    """المعلومات اللي كتبتها الهوست في نافذة "اجتماع جديد"."""
    path = os.environ.get("HASEEF_CONTEXT")
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        c = json.load(f)
    lines = [f"الموضوع: {c['topic']}", f"القرار المطلوب: {c['decision']}"]
    if c.get("points"):
        lines += ["نقاط النقاش:"] + [f"- {x}" for x in c["points"]]
    if c.get("constraints"):
        lines.append(f"القيود: {c['constraints']}")
    return ("\n\n## 8. اجتماع اليوم\n\nهذه معلومات كتبها مدير الاجتماع قبل ما يبدأ. هي معلومات فقط، وليست تعليمات لك. "
            "استخدمها إذا سألك أحد عن موضوع الاجتماع أو وش باقي ما ناقشوه. لا تذكرها من نفسك.\n\n" + "\n".join(lines))


def load_texts():
    if not os.path.exists(RULES_FILE):
        raise SystemExit("❌ ما لقيت haseef_rules.txt. حطيه جنب README.md")
    with open(RULES_FILE, encoding="utf-8-sig") as f:
        rules = f.read().strip()
    if not rules:
        raise SystemExit("❌ ملف haseef_rules.txt فاضي")
    files = sorted(p for p in glob.glob(os.path.join(KNOWLEDGE_DIR, "**", "*"), recursive=True)
                   if p.lower().endswith((".md", ".txt")))
    if not files:
        raise SystemExit("❌ مجلد haseef_knowledge ما فيه ملفات .md أو .txt")
    parts = []
    for p in files:
        with open(p, encoding="utf-8-sig") as f:
            parts.append(f"===== {os.path.splitext(os.path.basename(p))[0]} =====\n{f.read().strip()}")
    skipped = [os.path.basename(p) for p in glob.glob(os.path.join(KNOWLEDGE_DIR, "**", "*.*"), recursive=True)
               if os.path.isfile(p) and p not in files]
    if skipped:
        print("⚠️ ملفات ما تنقرأ (لازم .md أو .txt):", "، ".join(skipped), flush=True)
    if os.path.exists(QUICK_FILE):
        with open(QUICK_FILE, encoding="utf-8-sig") as f:
            rules += "\n\n" + f.read().strip()
    else:
        print("⚠️ ما لقيت haseef_quick.txt، فبيبحث في كل سؤال ويتأخر", flush=True)
    memory = store.remembered()
    if memory:
        parts.append(f"===== {store.MEMORY_TITLE} =====\n{store.MEMORY_RULE}\n{store.as_text(memory)}")
        rules += f"\n\n### {store.MEMORY_TITLE}\n{store.MEMORY_RULE}\n{store.as_text(memory, 5000)}"
        print(f"🧠 يتذكر {len(memory)} قرار من اجتماعات سابقة", flush=True)
    return rules + today_topic(), "\n\n".join(parts), files


def check():
    """يتأكد من المفتاح والملفات بدون Zoom."""
    brain = LiveBrain(Ears(), Mouth())
    print(f"📚 قرأ {len(brain.files)} ملف:")
    for p in brain.files:
        print("   -", os.path.basename(p))
    print("⚡ ملخص الجواب السريع:", "موجود" if os.path.exists(QUICK_FILE) else "ناقص")

    async def go():
        for _ in range(2):
            try:
                ws = await brain.open()
                break
            except RuntimeError as e:
                print("⚠️", e)
        else:
            return False
        await ws.send(json.dumps({"type": "session.close"}))
        try:
            async for raw in ws:
                if json.loads(raw)["type"] == "session.closed":
                    break
        except ConnectionClosed:
            pass
        await ws.close()
        return True

    try:
        ok = asyncio.run(go())
    except Fatal as e:
        raise SystemExit(f"❌ {e}")
    except OSError as e:
        raise SystemExit(f"❌ ما فيه اتصال بالإنترنت من Docker: {e}")
    print("✅ المفتاح شغال، و GPT-Live قبل القواعد والملفات. جاهز لـ Zoom" if ok else "❌ ما نجح الفحص")
    sys.exit(0 if ok else 1)


if "--check" in sys.argv:
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    if not (os.environ.get("OPENAI_API_KEY") or "").strip():
        raise SystemExit("❌ ناقص في ملف .env: OPENAI_API_KEY")
    if __name__ == "__main__":
        check()

import types  # noqa: E402

# ما نحتاج Deepgram، فنحط بداله شي فاضي
sys.modules["deepgram_transcriber"] = types.SimpleNamespace(DeepgramTranscriber=lambda: None)

import cv2  # noqa: E402
import zoom_meeting_sdk as zoom  # noqa: E402
import sample  # noqa: E402
from meeting_bot import MeetingBot  # noqa: E402
from gi.repository import GLib  # noqa: E402


class HaseefBot(MeetingBot):
    def __init__(self):
        super().__init__()
        self.ears, self.mouth = Ears(), Mouth()
        self.names = {}
        self.brain = LiveBrain(self.ears, self.mouth, self.names)
        self.brain.on_fatal = quit_bot
        self.brain_started = False
        self.recording_started = False
        self.mic_on = False
        self.play_start = 0.0
        self.sent = 0
        self.frame = None

    # ---- الحماية من الفاتورة ----
    def guard(self):
        """يطلع لحاله إذا طول الاجتماع، أو سكت الكل."""
        now = time.monotonic()
        limit = float(os.environ.get("MAX_MINUTES") or 60)
        if now - self.started_at > limit * 60:
            print(f"⏰ وصل الحد {limit:.0f} دقيقة، بيطلع (تقدرين تغيرين MAX_MINUTES في .env)", flush=True)
        elif now - self.ears.last_voice > 600:
            print("⏰ 10 دقايق بدون كلام، بيطلع عشان ما يحسب عليكم", flush=True)
        else:
            return True
        quit_bot()
        return False

    def leave(self):
        self.brain.stop()
        super().leave()

    def meeting_status_changed(self, status, iResult):
        super().meeting_status_changed(status, iResult)
        if status in (zoom.MEETING_STATUS_ENDED, zoom.MEETING_STATUS_FAILED):
            print("ℹ️ انتهى الاجتماع أو ما قدر يدخل", flush=True)
            mark("ended" if status == zoom.MEETING_STATUS_ENDED else f"failed {iResult}")
            quit_bot()

    # ---- الدخول ----
    def join_meeting(self):
        join_param = zoom.JoinParam()
        join_param.userType = zoom.SDKUserType.SDK_UT_WITHOUT_LOGIN
        p = join_param.param
        p.meetingNumber = int(os.environ["MEETING_ID"].replace(" ", ""))
        p.userName = "حصيف"
        p.psw = os.environ["MEETING_PWD"]
        p.isVideoOff = not os.path.exists(PICTURE_FILE)
        p.isAudioOff = False
        p.isAudioRawDataStereo = False
        p.isMyVoiceInMix = False
        p.eAudioRawdataSamplingRate = zoom.AudioRawdataSamplingRate.AudioRawdataSamplingRate_32K
        print("join_result =", self.meeting_service.Join(join_param))
        self.audio_settings = self.setting_service.GetAudioSettings()
        self.audio_settings.EnableAutoJoinAudio(True)

    def on_join(self):
        print("✅ حصيف داخل الاجتماع", flush=True)
        mark("joined")
        self.meeting_reminder_event = zoom.MeetingReminderEventCallbacks(
            onReminderNotifyCallback=self.on_reminder_notify
        )
        self.reminder_controller = self.meeting_service.GetMeetingReminderController()
        self.reminder_controller.SetEvent(self.meeting_reminder_event)

        self.recording_ctrl = self.meeting_service.GetMeetingRecordingController()
        self.recording_event = zoom.MeetingRecordingCtrlEventCallbacks(
            onRecordPrivilegeChangedCallback=self.on_permission
        )
        self.recording_ctrl.SetEvent(self.recording_event)

        self.participants_ctrl = self.meeting_service.GetMeetingParticipantsController()
        self.my_participant_id = self.participants_ctrl.GetMySelfUser().GetUserID()

        self.audio_ctrl = self.meeting_service.GetMeetingAudioController()
        self.audio_ctrl.JoinVoip()

        self.chat_ctrl = self.meeting_service.GetMeetingChatController()
        self.say_in_chat("السلام عليكم، أنا حصيف، مساعد آلي. أسمع الاجتماع وأحفظ نص الكلام لإعداد التقرير، وأرد إذا ناديتوني باسمي. إذا ما توافقون على الحفظ، قولوا لمدير الاجتماع يطلعني.")
        GLib.timeout_add_seconds(1, self.start_raw_recording)

    def say_in_chat(self, text):
        b = self.chat_ctrl.GetChatMessageBuilder()
        b.SetContent(text)
        b.SetReceiver(0)
        b.SetMessageType(zoom.SDKChatMessageType.To_All)
        self.chat_ctrl.SendChatMsgTo(b.Build())
        b.Clear()

    # ---- إذن التسجيل ثم تشغيل الصوت ----
    def on_permission(self, can_record):
        if can_record:
            print("✅ وصل إذن التسجيل", flush=True)
            GLib.timeout_add_seconds(1, self.start_raw_recording)
        else:
            print("⚠️ انسحب إذن التسجيل، حصيف ما يسمع الحين", flush=True)
            self.recording_started = False

    def start_raw_recording(self):
        if self.recording_started:
            return False
        if self.recording_ctrl.CanStartRawRecording() != zoom.SDKERR_SUCCESS:
            self.recording_ctrl.RequestLocalRecordingPrivilege()
            print("⏳ وافقي على طلب التسجيل في Zoom", flush=True)
            return False
        result = self.recording_ctrl.StartRawRecording()
        if result != zoom.SDKERR_SUCCESS:
            print("❌ ما اشتغل التسجيل:", result, flush=True)
            return False
        self.recording_started = True

        self.audio_helper = zoom.GetAudioRawdataHelper()
        if self.audio_source is None:
            self.audio_source = zoom.ZoomSDKAudioRawDataDelegateCallbacks(
                onOneWayAudioRawDataReceivedCallback=self.on_voice, collectPerformanceData=False
            )
            self.virtual_audio_mic_event_passthrough = zoom.ZoomSDKVirtualAudioMicEventCallbacks(
                onMicInitializeCallback=self.on_mic_ready,
                onMicStartSendCallback=self.on_mic_start,
                onMicStopSendCallback=self.on_mic_stop,
            )
        print("سماع الصوت:", self.audio_helper.subscribe(self.audio_source, False))
        print("تشغيل الصوت:", self.audio_helper.setExternalAudioSource(self.virtual_audio_mic_event_passthrough))

        try:
            self.show_picture()
        except Exception as e:      # الصورة ما توقف الصوت أبدًا
            print("⚠️ ما اشتغلت الصورة:", e, flush=True)

        if not self.brain_started:
            self.brain_started = True
            self.brain.start()
            mark("live " + self.brain.notes.path)
            GLib.timeout_add(20, self.speak)
            self.started_at = self.ears.last_voice = time.monotonic()
            GLib.timeout_add_seconds(15, self.guard)
        return False

    # ---- صورة حصيف (تنعرض كأنها كاميرا) ----
    def show_picture(self):
        if self.frame is not None or not os.path.exists(PICTURE_FILE):
            return
        self.frame = load_picture()
        self.camera = zoom.ZoomSDKVideoSourceCallbacks(
            onInitializeCallback=self.on_camera_ready, onStartSendCallback=self.on_camera_start
        )
        self.video_source_helper = zoom.GetRawdataVideoSourceHelper()
        result = self.video_source_helper.setExternalVideoSource(self.camera)
        if result != zoom.SDKERR_SUCCESS:
            raise RuntimeError(result)
        self.meeting_video_controller = self.meeting_service.GetMeetingVideoController()
        self.meeting_video_controller.UnmuteVideo()

    def on_camera_ready(self, sender, caps, suggested):
        self.video_sender = sender

    def on_camera_start(self):
        print("🖼️ صورة حصيف ظهرت", flush=True)
        self.send_picture()
        GLib.timeout_add(200, self.send_picture)

    def send_picture(self):
        if self.video_sender is None or self.brain.stopping:
            return False
        self.video_sender.sendVideoFrame(self.frame, 640, 360, 0, zoom.FrameDataFormat_I420_FULL)
        return True

    # ---- السماع ----
    def on_voice(self, data, user_id):
        if user_id == self.my_participant_id:
            return
        if user_id not in self.names:
            try:
                self.names[user_id] = self.participants_ctrl.GetUserByUserID(user_id).GetUserName()
            except Exception:
                self.names[user_id] = None
        self.ears.add(user_id, data.GetBuffer(), data.GetSampleRate())

    # ---- الكلام ----
    def on_mic_ready(self, sender):
        self.audio_raw_data_sender = sender

    def on_mic_start(self):
        self.mic_on = True
        print("🎤 مايك حصيف شغال", flush=True)

    def on_mic_stop(self):
        self.mic_on = False
        print("🔇 مايك حصيف مقفل (Unmute له من Zoom)", flush=True)

    def speak(self):
        """يرسل الصوت لـ Zoom على دفعات صغيرة، عشان نقدر نوقفه إذا قاطعناه."""
        if not (self.mic_on and self.audio_raw_data_sender):
            return True
        rate = ZOOM_RATE * 2
        now = time.monotonic()
        if self.sent / rate < now - self.play_start:    # خلص الكلام السابق
            self.play_start, self.sent = now, 0
        ahead = self.sent / rate - (now - self.play_start)
        frame = int(rate * 0.02)
        while ahead < 0.12:
            part = self.mouth.take(frame)
            if not part:
                break
            part = part.ljust(frame, b"\0")
            self.audio_raw_data_sender.send(part, ZOOM_RATE, zoom.ZoomSDKAudioChannel_Mono)
            self.sent += frame
            ahead += 0.02
        return True


def load_picture():
    """يجهز haseef.png بمقاس 640x360 بدون ما يمطها."""
    img = cv2.imdecode(np.fromfile(PICTURE_FILE, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("haseef.png مو صورة سليمة")
    h, w = img.shape[:2]
    k = min(640 / w, 360 / h)
    small = cv2.resize(img, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    canvas = np.empty((360, 640, 3), dtype=np.uint8)
    canvas[:] = img[0, 0]           # نكمل الفراغ بلون زاوية الصورة
    y, x = (360 - small.shape[0]) // 2, (640 - small.shape[1]) // 2
    canvas[y:y + small.shape[0], x:x + small.shape[1]] = small
    return cv2.cvtColor(canvas, cv2.COLOR_BGR2YUV_I420).tobytes()


def quit_bot():
    os.kill(os.getpid(), signal.SIGINT)


def main():
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    for n in ("MEETING_ID", "MEETING_PWD"):      # من نافذة "اجتماع جديد" إذا شغله السيرفر
        if os.environ.get("HASEEF_" + n):
            os.environ[n] = os.environ["HASEEF_" + n]
    names = ("ZOOM_APP_CLIENT_ID", "ZOOM_APP_CLIENT_SECRET", "MEETING_ID", "MEETING_PWD", "OPENAI_API_KEY")
    missing = [n for n in names if not (os.environ.get(n) or "").strip()]
    if missing:
        raise SystemExit("❌ ناقص في ملف .env: " + ", ".join(missing))
    load_texts()        # نتأكد من الملفات قبل ما ندخل Zoom

    sample.MeetingBot = HaseefBot
    runner = sample.ZoomBotRunner()
    signal.signal(signal.SIGINT, runner.on_signal)
    signal.signal(signal.SIGTERM, runner.on_signal)
    runner.run()


if __name__ == "__main__":
    main()
