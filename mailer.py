"""寄信工具（忘記密碼用），只用 Python 標準函式庫。

設定以下環境變數後才會真的寄信（例如用 Gmail：到 Google 帳戶 → 安全性 → 兩步驟驗證 → 應用程式密碼）：
    SMTP_HOST      例如 smtp.gmail.com
    SMTP_PORT      預設 587（STARTTLS）；若填 465 會改用 SSL
    SMTP_USER      寄件帳號，例如 cineloop.service@gmail.com
    SMTP_PASSWORD  應用程式密碼（不是 Gmail 登入密碼）
    SMTP_FROM      寄件人顯示，預設等於 SMTP_USER

沒有設定時（本機開發、課堂展示）：信件內容只會印在伺服器紀錄（Render 的 Logs 頁面），不會寄出。
"""
import os
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr


def configured() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASSWORD"))


def _send(to: str, subject: str, body: str) -> None:
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ["SMTP_USER"]
    sender = os.environ.get("SMTP_FROM") or user
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("CineLoop 影聚", sender))
    msg["To"] = to
    msg.set_content(body)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=15) as s:
                s.login(user, os.environ["SMTP_PASSWORD"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as s:
                s.starttls(context=ctx)
                s.login(user, os.environ["SMTP_PASSWORD"])
                s.send_message(msg)
    except Exception as e:   # 寄信失敗只記錄，不讓使用者看到錯誤細節
        print(f"[MAIL] 寄給 {to} 失敗：{e}")


def send(to: str, subject: str, body: str) -> None:
    """在背景寄信，避免拖慢 API 回應（也避免從回應時間猜出帳號是否存在）。"""
    if not configured():
        print(f"[MAIL] 未設定 SMTP，以下信件未寄出\n收件人：{to}\n主旨：{subject}\n{body}\n[MAIL] ----")
        return
    threading.Thread(target=_send, args=(to, subject, body), daemon=True).start()
