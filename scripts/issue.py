"""同一期只发布一对完整日报，已有产物永不覆盖。"""

import json
import os
import sys
from datetime import datetime, timezone
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = Path("/tmp/dailydawn-summary.json")
LANGS = ("zh", "en")


class IssueError(ValueError):
    """仅使用固定错误标识，不向 Actions 输出响应正文或敏感配置。"""


def current_issue(requested, created, now):
    """重跑沿用第一次创建时间，防止积压任务借用次日期次。"""
    start = datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone(timezone.utc)
    day = start.date().isoformat()
    # 原生后备若在当天计划前才被创建，只可能属于旧期次。
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and start.hour == 0 and start.minute < 37:
        raise IssueError("early_schedule")
    if (requested and requested != day) or day != now.date().isoformat() or start > now:
        raise IssueError("issue_date_mismatch")
    if day < "2026-12-31" or now.hour >= 16:
        raise IssueError("issue_window_closed")
    return day


def today():
    now = datetime.now(timezone.utc)
    return current_issue(os.getenv("ISSUE_DATE"), os.environ["RUN_CREATED_AT"], now)


def paths(root, day):
    return [root / lang / day[:4] / f"{day}.md" for lang in LANGS]


def published(root, day):
    """不完整或损坏的产物需人工核查，不能覆盖另一语言。"""
    files = paths(root, day)
    if not any(path.exists() or path.is_symlink() for path in files):
        return False
    if not all(not path.is_symlink() and path.is_file() and path.read_text(encoding="utf8").strip()
               for path in files):
        raise IssueError("partial_issue")
    return True


def validate(reports):
    if not all(((reports.get(lang) or {}).get("markdown") or "").strip() for lang in LANGS):
        raise IssueError("incomplete_generation")


def check_receipt(receipt):
    """Git 的空格标记代表快进。无变化、强推、分支新建或回执不明均不能通知。"""
    updates = [line.split("\t") for line in receipt.splitlines() if "\t" in line]
    if len(updates) != 1 or len(updates[0]) != 3:
        raise IssueError("ambiguous_push_receipt")
    flag, refs, summary = updates[0]
    if flag != " " or refs.split(":")[-1] != "refs/heads/main" or not summary:
        raise IssueError("no_new_push")


def notify(day):
    """仅从受信任的生产地址接受明确回执，超时不自动重投。"""
    url = urlsplit(os.environ["WEBHOOK_URL"])
    secret = os.environ["WEBHOOK_SECRET"]
    if (url.scheme != "https" or url.netloc not in {"dailydawn.dev", "dailydawn.t-ac5.workers.dev"}
            or url.path != "/api/webhook/new-report" or url.query or url.fragment or not secret):
        raise IssueError("invalid_webhook")
    payload = json.loads(SUMMARY.read_bytes()) if SUMMARY.is_file() else {"date": day}
    if payload.get("date") != day or payload.get("refresh_only"):
        raise IssueError("wrong_payload")
    conn = HTTPSConnection(url.netloc, timeout=30)
    try:
        conn.request("POST", url.path, json.dumps(payload).encode(),
                     {"X-Webhook-Secret": secret, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise IssueError("unconfirmed_webhook")
        queued = json.loads(response.read(4096)).get("queued")
        if type(queued) is not int or queued < 0:
            raise IssueError("invalid_receipt")
        print(f"daily-notify date={day} queued={queued}")
    finally:
        conn.close()


def main(action):
    day = today()
    exists = published(ROOT, day)
    if action == "gate":
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
            print(f"generate={str(not exists).lower()}", file=output)
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf8") as output:
            print(f"ISSUE_DATE={day}", file=output)
    elif not exists:
        raise IssueError("missing_outputs")
    elif action == "receipt":
        check_receipt(sys.stdin.read())
    elif action == "notify":
        notify(day)
    elif action != "check":
        raise IssueError("invalid_action")


if __name__ == "__main__":
    stage = sys.argv[1]
    try:
        main(stage)
    except Exception as error:
        reason = str(error) if isinstance(error, IssueError) else type(error).__name__
        sys.exit(f"::error::daily-report stage={stage} error={reason}")
