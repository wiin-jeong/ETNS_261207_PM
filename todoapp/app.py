"""할 일 웹앱 (Flask)

- 서버는 화면(HTML)만 보여주는 역할입니다.
- 할 일 데이터는 서버가 아니라 브라우저의 localStorage에 저장됩니다.
  (서버에 파일을 쓰지 않으므로 Vercel 같은 서버리스 환경에서도 문제없이 동작합니다.)
"""
from flask import Flask, render_template

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    # 내 PC에서 실행: python app.py  →  http://127.0.0.1:5000
    app.run(host="127.0.0.1", port=5000, debug=True)
