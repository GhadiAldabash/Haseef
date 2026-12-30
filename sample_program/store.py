"""
ذاكرة حصيف: يحفظ الاجتماعات والتقارير والقرارات في Supabase.

فحص الاتصال:  python sample_program/store.py
"""
import datetime
import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = 60           # أحدث القرارات المعتمدة اللي يتذكرها


def riyadh(text):
    t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.astimezone(datetime.timezone(datetime.timedelta(hours=3))).isoformat(timespec="seconds")


class StoreError(Exception):
    pass


def settings():
    url = (os.environ.get("SUPABASE_URL") or "").strip().strip("\"'").rstrip("/")
    key = (os.environ.get("SUPABASE_SECRET_KEY") or "").strip().strip("\"'")
    return url.removesuffix("/rest/v1").rstrip("/"), key


def enabled():
    return all(settings())


def call(method, table, body=None, prefer=None, **query):
    url, key = settings()
    headers = {"apikey": key, "Content-Type": "application/json", "User-Agent": "haseef-server"}
    if key.startswith("eyJ"):           # المفاتيح القديمة
        headers["Authorization"] = "Bearer " + key
    if prefer:
        headers["Prefer"] = prefer
    full = f"{url}/rest/v1/{table}" + ("?" + urllib.parse.urlencode(query) if query else "")
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(full, data, headers, method=method), timeout=12) as r:
            text = r.read()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        if key.startswith("sb_publishable_") or (e.code in (401, 403) and "42501" not in text):
            raise StoreError("مفتاح Supabase غلط. لازم يكون Secret key اللي يبدأ بـ sb_secret_")
        if "PGRST205" in text or "42P01" in text or "42501" in text:
            raise StoreError("الجداول ناقصة. شغلي ملف database.sql في Supabase ← SQL Editor")
        raise StoreError(f"خطأ من Supabase ({e.code}): {text[:200]}")
    except (OSError, ValueError) as e:
        raise StoreError(f"ما قدرنا نوصل لـ Supabase. تأكدي من الرابط ومن الإنترنت، وإن المشروع مو متوقف ({type(e).__name__})")


def linked_violations(report, decision):
    """المخالفات اللي انقالت في نفس أسطر القرار."""
    lines = set(decision.get("lines") or [])
    return [f"{x['topic']} ({x['source']}، {x['clause']})" for x in report["policy_checks"]
            if x["result"] == "مخالف" and lines & set(x.get("lines") or [])]


def save(rid, report, context=None, transcript=None):
    """يحفظ الاجتماع والتقرير وقراراته. لو تكرر ما يغير شي محفوظ."""
    c, m = context or {}, report.get("meeting") or {}
    skip = "resolution=ignore-duplicates,return=minimal"
    call("POST", "meetings", {
        "id": rid, "topic": c.get("topic") or report["title"], "goal": c.get("decision"), "points": c.get("points") or [],
        "constraints": c.get("constraints") or None, "meeting_date": m.get("date"), "speakers": m.get("speakers") or [],
        "transcript": transcript}, skip, on_conflict="id")
    call("POST", "reports", {"meeting_id": rid, "title": report["title"], "data": report}, skip, on_conflict="meeting_id")
    rows = [{"meeting_id": rid, "decision_id": x["decision_id"], "decision": x["decision"], "owner": x["owner"],
             "reason": x["reason"], "rejected": x["rejected"], "violations": linked_violations(report, x)}
            for x in report["decisions"]]
    if rows:
        call("POST", "decisions", rows, skip, on_conflict="meeting_id,decision_id")


def decide(rid, decision_id, status, by, at):
    """يرجع القرار المحفوظ. إذا تمت مراجعته من قبل يرجع الحالة القديمة بدون تغيير."""
    where = {"meeting_id": f"eq.{rid}", "decision_id": f"eq.{decision_id}"}
    rows = call("PATCH", "decisions", {"status": status, "decided_by": by, "decided_at": at}, "return=representation",
                status="eq.pending", **where)
    if rows:
        return {**rows[0], "decided_at": riyadh(rows[0]["decided_at"])}, True
    rows = call("GET", "decisions", **where)
    if not rows:
        raise StoreError("ما لقينا القرار في الداتابيس")
    row = rows[0]
    return {**row, "decided_at": riyadh(row["decided_at"]) if row["decided_at"] else None}, False


def approved():
    """أحدث القرارات المعتمدة من كل الاجتماعات."""
    rows = call("GET", "decisions", select="number,decision,owner,reason,rejected,violations,decided_by,decided_at,meetings(topic,meeting_date)",
                status="eq.approved", order="number.desc", limit=KEEP)
    return [{**{k: r[k] for k in ("decision", "owner", "reason", "rejected", "violations", "decided_by")},
             "code": f"QR-M-{r['decided_at'][:4]}-{r['number']:03d}", "decided_at": riyadh(r["decided_at"])[:10],
             "topic": (r["meetings"] or {}).get("topic"), "date": (r["meetings"] or {}).get("meeting_date")} for r in rows]


# ---------------- اللي يقرأه الوكيلين ----------------
MEMORY_TITLE = "قرارات الاجتماعات المعتمدة"
MEMORY_RULE = (
    "قرارات اعتمدها الهوست بعد اجتماعات سابقة، الأحدث أول.\n"
    "- القرار هو النص اللي بعد كلمة \"القرار:\" فقط. اسم الاجتماع وتاريخه يوضحون وين انقال، وليسوا جزءًا من القرار.\n"
    "- إذا سألوا عن شي موجود في اسم الاجتماع فقط وليس في نص أي قرار، فما فيه قرار معتمد عنه. "
    "قل: \"ما عندي قرار معتمد عن هذا\"، ولا تستنتج الموعد أو المسؤول من تاريخ الاجتماع أو من صاحب القرار.\n"
    "- إذا سألوا \"متى قررنا كذا\" فغالبًا يقصدون الموعد المكتوب في القرار، وليس تاريخ الاجتماع.\n"
    "- صاحب القرار هو اللي أخذ القرار، وليس بالضرورة مسؤول التنفيذ. المسؤول هو المكتوب في نص القرار.\n"
    "- كل قرار يخص موضوعه فقط، ولا يلغي سياسة أو قرارًا من سجل القرارات السابقة إلا إذا نص على ذلك صراحة. "
    "إذا كان مكتوبًا بجانبه أنه يخالف سياسة، اذكر المخالفة مع القرار.")
PROCEDURE = "(سياسة الاجتماعات واتخاذ القرار،"      # ملاحظات على شكل الاجتماع، مو على القرار نفسه


def remembered():
    """يقرأ القرارات اللي جهزها السيرفر قبل الاجتماع."""
    path = os.environ.get("HASEEF_MEMORY")
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def as_text(rows, limit=None):
    out, size = [], 0
    for r in rows:
        t = f"- القرار: {r['decision'].rstrip('. ')}. [الرمز {r['code']}، انقال في اجتماع اسمه \"{r['topic']}\" بتاريخ {r['date'] or r['decided_at']}]"
        if r["owner"]:
            t += f" صاحب القرار: {r['owner']}."
        if r["reason"]:
            t += f" السبب: {r['reason'].rstrip('. ')}."
        if r["rejected"]:
            t += " المرفوض: " + "؛ ".join(x["option"] + (f" ({x['reason']})" if x.get("reason") else "") for x in r["rejected"])
        broken = [v for v in r["violations"] if PROCEDURE not in v]
        if broken:
            t += " ⚠️ يخالف: " + "؛ ".join(broken)
        size += len(t)
        if limit and size > limit:
            break
        out.append(t)
    return "\n".join(out)


def memory_file():
    """يكتب القرارات المعتمدة في ملف مؤقت للوكيلين."""
    rows = approved()
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as f:
        json.dump(rows, f, ensure_ascii=False)
    return f.name, len(rows)


def main():
    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    if not enabled():
        raise SystemExit("❌ ناقص SUPABASE_URL أو SUPABASE_SECRET_KEY في ملف .env")
    try:
        for t in ("meetings", "reports", "decisions"):
            call("GET", t, select="*", limit=1)
        rows = approved()
    except StoreError as e:
        raise SystemExit(f"❌ {e}")
    print("✅ الداتابيس شغالة والجداول موجودة")
    print(f"🧠 قرارات معتمدة يتذكرها حصيف: {len(rows)}")
    if rows:
        print(as_text(rows[:5]))


if __name__ == "__main__":
    sys.exit(main())
