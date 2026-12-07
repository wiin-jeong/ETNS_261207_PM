"""할 일 목록 웹앱 (Flask)

- 할 일 데이터는 서버의 데이터베이스에 저장됩니다.
  - 환경변수 DATABASE_URL이 있으면 Supabase(Postgres)에 저장 (Vercel 배포용)
  - 없으면 이 폴더의 todos.db(SQLite) 파일에 저장 (내 PC 테스트용)
"""
import os
import smtplib
import sqlite3
from email.message import EmailMessage

from flask import Flask, jsonify, render_template, request


def load_local_env():
    """내 PC 테스트용: 같은 폴더의 .env 파일 값을 환경변수로 읽어옴 (GitHub에는 올라가지 않음)"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


load_local_env()

app = Flask(__name__)

# 메일 설정 (값은 .env 또는 Vercel 환경변수에서만 읽음 — 코드에 비밀번호를 적지 않음)
GMAIL_USER = os.environ.get("GMAIL_USER", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
MAIL_TO = os.environ.get("MAIL_TO") or GMAIL_USER  # 받는 사람 (기본: 보내는 사람 본인)
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))

DATABASE_URL = os.environ.get("DATABASE_URL")
USE_PG = bool(DATABASE_URL)
PH = "%s" if USE_PG else "?"  # Postgres와 SQLite는 값 자리표시 문법이 다름

if USE_PG:
    import psycopg2
    import psycopg2.extras

    def get_db():
        return psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)

    CREATE_SQL = """
        CREATE TABLE IF NOT EXISTS todos (
            id SERIAL PRIMARY KEY,
            text TEXT NOT NULL,
            done BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )"""
else:
    # Vercel에서 DATABASE_URL 없이 실행되면 /tmp에만 쓸 수 있음 (요청 사이에 사라질 수 있음)
    DB_PATH = "/tmp/todos.db" if os.environ.get("VERCEL") else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "todos.db")

    def get_db():
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    CREATE_SQL = """
        CREATE TABLE IF NOT EXISTS todos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            done INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""


def query(sql, params=(), fetch=False):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()] if fetch else None
        conn.commit()
        return rows
    finally:
        conn.close()


query(CREATE_SQL)


def to_json(row):
    return {"id": row["id"], "text": row["text"], "done": bool(row["done"])}


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/todos")
def list_todos():
    rows = query("SELECT id, text, done FROM todos ORDER BY id", fetch=True)
    return jsonify([to_json(r) for r in rows])


@app.post("/api/todos")
def add_todo():
    text = str((request.get_json(silent=True) or {}).get("text", "")).strip()[:200]
    if not text:
        return jsonify({"error": "내용을 입력하세요"}), 400
    if USE_PG:
        row = query(f"INSERT INTO todos (text) VALUES ({PH}) RETURNING id, text, done",
                    (text,), fetch=True)[0]
    else:
        conn = get_db()
        try:
            cur = conn.execute(f"INSERT INTO todos (text) VALUES ({PH})", (text,))
            conn.commit()
            row = {"id": cur.lastrowid, "text": text, "done": 0}
        finally:
            conn.close()
    return jsonify(to_json(row)), 201


@app.patch("/api/todos/<int:todo_id>")
def update_todo(todo_id):
    done = bool((request.get_json(silent=True) or {}).get("done"))
    query(f"UPDATE todos SET done = {PH} WHERE id = {PH}", (done if USE_PG else int(done), todo_id))
    return jsonify({"ok": True})


@app.delete("/api/todos/<int:todo_id>")
def delete_todo(todo_id):
    query(f"DELETE FROM todos WHERE id = {PH}", (todo_id,))
    return jsonify({"ok": True})


@app.get("/api/email")
def email_info():
    """화면에 '누구에게 보내는지' 표시용"""
    return jsonify({"enabled": bool(GMAIL_USER and GMAIL_APP_PASSWORD), "to": MAIL_TO})


@app.post("/api/email")
def send_todo_email():
    """현재 할 일 목록을 정해진 받는 사람(MAIL_TO)에게 Gmail로 보냄.
    받는 사람을 화면에서 고르지 못하게 한 이유: 공개 사이트라 누구나 아무에게나
    스팸을 보내는 통로가 되는 것을 막기 위함."""
    if not (GMAIL_USER and GMAIL_APP_PASSWORD):
        return jsonify({"error": "메일 설정이 없습니다 (GMAIL_USER / GMAIL_APP_PASSWORD)"}), 503

    rows = query("SELECT text, done FROM todos ORDER BY id", fetch=True)
    left = [r["text"] for r in rows if not r["done"]]
    done = [r["text"] for r in rows if r["done"]]
    body = [f"할 일 목록 (전체 {len(rows)}개 · 남은 일 {len(left)}개)", ""]
    body += ["[남은 일]"] + [f"  - {t}" for t in left] + [""] if left else []
    body += ["[완료]"] + [f"  - {t}" for t in done] + [""] if done else []
    if not rows:
        body.append("등록된 할 일이 없습니다.")

    msg = EmailMessage()
    msg["Subject"] = f"[할 일 목록] 남은 일 {len(left)}개"
    msg["From"] = GMAIL_USER
    msg["To"] = MAIL_TO
    msg.set_content("\n".join(body))

    try:
        if SMTP_PORT == 465:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15) as s:
                # 로그인 방식을 하나(PLAIN)로 고정: 비밀번호가 틀리면 Gmail이 두 번째 시도에서
                # 연결을 끊어 원인이 가려지므로, 첫 거절 메시지를 그대로 받기 위함
                s.ehlo()
                s.user, s.password = GMAIL_USER, GMAIL_APP_PASSWORD
                s.auth("PLAIN", s.auth_plain)
                s.send_message(msg)
        else:  # 로컬 테스트용 가짜 메일 서버 등
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
                s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        return jsonify({"error": "Gmail 로그인 실패 (앱 비밀번호를 확인하세요)"}), 502
    except Exception as e:
        return jsonify({"error": f"메일 발송 실패: {type(e).__name__}"}), 502
    return jsonify({"ok": True, "to": MAIL_TO})


if __name__ == "__main__":
    # 내 PC에서 실행: python app.py  →  http://127.0.0.1:5000
    app.run(host="127.0.0.1", port=5000, debug=True)
