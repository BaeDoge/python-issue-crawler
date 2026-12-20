"""
스케줄러 — 매일 한 가지 주제를 골라 글 한 편만 생성·발행합니다.
========================================================================
기본 주제는 troubleshooting → algorithm → opensource → paper-review 순으로
하루에 하나씩 돌아갑니다. 여러 주제를 매일 생성하지 않아 게시물이 한꺼번에
쌓이는 일을 줄입니다.

실행:
    uv run scheduler.py

껐다 켜도 날짜를 기준으로 순서를 계산하므로 밀린 실행을 몰아서 하지 않습니다.
SCHEDULE_TIME(기본 "09:00")으로 실행 시각을 바꾸고, SCHEDULE_TOPICS로 순환할
주제 목록을 좁힐 수 있습니다.
"""

import os
import time
import traceback
from datetime import date, datetime

import schedule

from config import LOG_DIR
from engine import run_one
from backlog import run_backlog_maintenance
from topics import TOPICS

SCHEDULE_TIME = os.getenv("SCHEDULE_TIME", "09:00").strip()
LOG_PATH = LOG_DIR / "scheduler.log"


def _scheduled_topics(today: date | None = None) -> list[str]:
    """Pick one topic per calendar day, rotating through the configured list."""
    raw = os.getenv("SCHEDULE_TOPICS", "").strip()
    configured = (
        [item.strip() for item in raw.split(",") if item.strip()]
        if raw
        else list(TOPICS.keys())
    )
    if not configured:
        return []
    unknown = [topic for topic in configured if topic not in TOPICS]
    if unknown:
        raise ValueError(
            "SCHEDULE_TOPICS에 등록되지 않은 주제가 있습니다: "
            + ", ".join(unknown)
        )
    current = today or datetime.now().date()
    index = (current.toordinal() - 1) % len(configured)
    return [configured[index]]


def _log(msg: str):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def daily_job():
    _log("=== 일일 자동 생성 시작 ===")
    # Recover previously generated drafts before spending the run on a new topic.
    try:
        backlog = run_backlog_maintenance(mode="all", refresh_remotes=True)
        _log(
            "[누적 초안 정비] "
            f"처리 {backlog.get('selected', 0)}건 / 완료 {backlog.get('completed', 0)}건 / "
            f"보류 {backlog.get('held', 0)}건 / 실패 {backlog.get('failed', 0)}건 / "
            f"잔여 {backlog.get('remaining', 0)}건"
        )
        if backlog.get("reason"):
            _log(f"[누적 초안 정비] {backlog['reason']}")
    except Exception:
        _log(f"[누적 초안 정비] 예외 발생:\n{traceback.format_exc()}")

    try:
        selected_topics = _scheduled_topics()
    except ValueError as exc:
        _log(f"[주제 선택] {exc}")
        _log("=== 일일 자동 생성 종료 ===\n")
        return

    _log("[오늘 생성할 주제] " + (selected_topics[0] if selected_topics else "없음"))
    for key in selected_topics:
        try:
            result = run_one(key, publish=True)
            status = "성공" if result.get("ok") else "실패"
            _log(f"[{key}] {status}: {result.get('path', result.get('reason'))}")
        except Exception:
            _log(f"[{key}] 예외 발생:\n{traceback.format_exc()}")
    _log("=== 일일 자동 생성 종료 ===\n")


def main():
    schedule.every().day.at(SCHEDULE_TIME).do(daily_job)
    _log(
        f"스케줄러 시작 — 매일 {SCHEDULE_TIME}에 한 가지 주제만 순환 실행합니다. "
        "(Ctrl+C로 종료)"
    )
    _log("로그 파일: " + str(LOG_PATH))

    while True:
        schedule.run_pending()
        time.sleep(30)


if __name__ == "__main__":
    main()
