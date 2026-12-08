"""
통합 엔진 — 주제 생성 -> 검증 -> 포트폴리오 레포에 발행
========================================================================
수동 실행(원할 때마다):
    uv run pipeline/engine.py                       # 메뉴에서 선택
    uv run pipeline/engine.py --topic troubleshooting
    uv run pipeline/engine.py --topic algorithm
    uv run pipeline/engine.py --topic both           # 트러블슈팅 + 알고리즘
    uv run pipeline/engine.py --topic all            # 등록된 모든 주제 한 편씩
    uv run pipeline/engine.py --topic algorithm --count 3  # 알고리즘 3편 생성
    uv run pipeline/engine.py --topic both --count 2      # 각 주제 2편씩, 총 4편

후보가 안 나오거나 생성이 실패할 때(접속 문제 점검):
    uv run pipeline/engine.py --diagnose

보류된 초안 발행(원저작자 허가 확인 후):
    uv run pipeline/engine.py --publish-draft output_files/troubleshooting/xxx.mdx

자동 반복 실행(하루 1회)은 scheduler.py를 쓰세요:

발행 규칙:
- 검증을 최종 통과하지 못한 글은 자동 발행하지 않고 로컬에만 남깁니다.
- 다른 사람의 이미지(스크린샷)나 블로그 글을 참고한 글은 AUTO_PUSH 설정과 무관하게
  자동 발행하지 않고 로컬에만 남깁니다(HOLD_THIRD_PARTY=true일 때) — 원저작자 허가를 받은
  뒤 --publish-draft로 직접 발행해주세요.
- --no-publish를 붙이면 어떤 경우든 발행하지 않습니다.
"""

import argparse
import json
import sys
from pathlib import Path
from datetime import datetime

from config import AUTO_PUSH, HOLD_THIRD_PARTY, LOG_DIR, PUBLISH_TARGETS, BACKLOG_MAX_PER_RUN
from topics import TOPICS, topic_choices
from publish.git_publish import publish_note


def _parse_args():
    parser = argparse.ArgumentParser(description="기술 콘텐츠를 생성하고 설정된 저장소에 발행합니다")
    parser.add_argument("--topic", choices=[*TOPICS.keys(), "both", "all"], help="생성할 주제 (생략하면 메뉴가 뜸)")
    parser.add_argument("--discover-opensource", action="store_true", help="GitHub 인기/최근 활동 후보만 탐색하고 목록을 출력 (글 생성/발행 안 함)")
    parser.add_argument("--count", type=int, default=1,
                        help="주제별 생성 편수 (기본값: 1, --topic both이면 각 주제에 적용)")
    parser.add_argument("--publish-target", action="append",
                        choices=[target["name"] for target in PUBLISH_TARGETS] or None,
                        metavar="NAME", help="발행할 저장소 이름. 여러 번 지정 가능하며, 생략하면 전체 대상에 발행")
    parser.add_argument("--stop-on-error", action="store_true",
                        help="한 편 생성에 실패하면 남은 반복을 중단")
    parser.add_argument("--no-publish", action="store_true", help="생성만 하고 발행 대상 저장소에는 올리지 않음")
    parser.add_argument("--diagnose", action="store_true",
                        help="자료 수집 소스와 LLM 모델 연결을 함께 진단")
    parser.add_argument("--llm-diagnose", action="store_true",
                        help="OmniRoute를 통해 역할별/추가 지정 모델의 실제 생성 호출을 테스트")
    parser.add_argument("--publish-draft", metavar="MDX_PATH",
                        help="이미 생성된(보류 중인) mdx 초안을 포트폴리오 레포에 발행")
    parser.add_argument("--status", action="store_true",
                        help="로컬 초안, PUBLISH_TARGETS 게시글, 중복 소재 및 이력 Git 추적 상태를 점검")
    parser.add_argument("--status-refresh", action="store_true",
                        help="원격 저장소의 최신 origin/<branch>를 가져온 뒤 게시 상태 비교 (원격 변경이 없으면 결과는 동일)")
    parser.add_argument("--status-json", nargs="?", const="",
                        metavar="PATH",
                        help="상태 점검 상세 JSON을 추가 저장 (경로 생략 시 output_files/reports/content_status_latest.json)")
    parser.add_argument("--cleanup", action="store_true",
                        help="로컬 실패/중복/검수 미통과 초안 정리 및 복구 메뉴 실행")
    parser.add_argument("--cleanup-preview", action="store_true",
                        help="로컬 정리 후보만 확인하고 파일은 이동하지 않음")
    parser.add_argument("--translate-pending", action="store_true",
                        help="검수 통과 초안 중 영문 MDX 누락/실패분만 다시 번역 (발행하지 않음)")
    parser.add_argument("--publish-ready", action="store_true",
                        help="이미 한국어 검수를 통과하고 최신 영문 번역까지 준비된 초안만 재검수 없이 발행")
    parser.add_argument("--publish-backlog", action="store_true",
                        help="--maintenance의 이전 이름과 호환되는 별칭 (누적 초안 재검수/번역/발행)")
    parser.add_argument("--maintenance", action="store_true",
                        help="누적 미발행 초안을 원문 기반으로 재검수/수정하고 필요한 영문 번역 후 자동 발행")
    parser.add_argument("--backlog-limit", type=int, default=None,
                        help="한 번에 처리할 누적 초안 수 (기본: BACKLOG_MAX_PER_RUN 환경변수 또는 8)")
    return parser.parse_args()


def _resolve_via_inquirer() -> str:
    """Show a small task-oriented menu, then reveal details only within a category."""
    import inquirer

    topic_labels = {f"{label} ({key})": key for key, label in topic_choices()}

    while True:
        category = inquirer.list_input(
            "어떤 작업을 할까요?",
            choices=[
                "신규 게시글 작성",
                "기존 초안 번역/발행 관리",
                "게시 현황 확인",
                "로컬 초안 정리/복구",
                "연결 및 모델 진단",
                "검수 완료 초안 직접 발행",
                "종료",
            ],
        )

        if category == "종료":
            return "exit"

        if category == "신규 게시글 작성":
            choice = inquirer.list_input(
                "작성할 게시글 유형을 선택하세요.",
                choices=[
                    *topic_labels.keys(),
                    "트러블슈팅 + 알고리즘 (both)",
                    "전체 주제 한 편씩 (all)",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            if choice.startswith("트러블슈팅 + 알고리즘"):
                return "both"
            if choice.startswith("전체 주제"):
                return "all"
            return topic_labels[choice]

        if category == "기존 초안 번역/발행 관리":
            choice = inquirer.list_input(
                "기존에 생성된 로컬 초안에 어떤 작업을 할까요?",
                choices=[
                    f"영문 번역만 처리 (발행하지 않음, 기본 최대 {BACKLOG_MAX_PER_RUN}편/회)",
                    f"번역 완료 + 한국어 검수 통과 글만 발행 (재검수 없음, 기본 최대 {BACKLOG_MAX_PER_RUN}편/회)",
                    f"누적 미발행 초안 전체 정비 (재검수 + 필요한 번역 + 발행, 기본 최대 {BACKLOG_MAX_PER_RUN}편/회)",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            if choice.startswith("영문 번역만"):
                return "translate-pending"
            if choice.startswith("번역 완료"):
                return "publish-ready"
            return "maintenance"

        if category == "게시 현황 확인":
            choice = inquirer.list_input(
                "원격 저장소 기준으로 게시 상태를 어떻게 확인할까요?",
                choices=[
                    "마지막으로 가져온 원격 정보로 빠르게 확인",
                    "원격 최신 정보 fetch 후 확인 (변경이 없으면 결과 동일)",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            return "status-refresh" if choice.startswith("원격 최신 정보") else "status"

        if category == "로컬 초안 정리/복구":
            return "cleanup"

        if category == "연결 및 모델 진단":
            choice = inquirer.list_input(
                "어떤 진단을 실행할까요?",
                choices=[
                    "자료 수집 소스 + LLM 연결 전체 진단",
                    "LLM 모델 호출만 테스트",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            return "llm-diagnose" if choice.startswith("LLM 모델") else "diagnose"

        if category == "검수 완료 초안 직접 발행":
            return "manual-publish"



def _publication_status(publish_result: dict) -> str:
    targets = publish_result.get("targets") or []
    if publish_result.get("ok"):
        if targets and all(item.get("pushed") for item in targets):
            return "pushed"
        if targets and all(item.get("committed") or item.get("ok") for item in targets):
            return "committed_or_already_present"
        return "published"
    if any(item.get("committed") for item in targets):
        return "partial_publish_failure"
    return "publish_failed"


def _save_publication_state(meta_path, status: str, *,
                            publish_result: dict | None = None,
                            reason: str = "") -> None:
    """Persist why a generated local note was or was not sent to publish targets."""
    if not meta_path:
        return
    path = Path(meta_path)
    if not path.is_file():
        return
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("메타데이터 최상위 값이 JSON 객체가 아닙니다.")
        target_rows = []
        for item in (publish_result or {}).get("targets", []) or []:
            target_rows.append({
                "target": item.get("target", ""),
                "ok": bool(item.get("ok")),
                "committed": bool(item.get("committed")),
                "pushed": bool(item.get("pushed")),
                "stage": item.get("stage", ""),
                "message": item.get("message", ""),
            })
        meta["publication"] = {
            "status": status,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "auto_push": AUTO_PUSH,
            "reason": reason,
            "targets": target_rows,
        }
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"발행 상태를 메타데이터에 기록하지 못했습니다: {path} ({exc})")


def run_one(topic_key: str, publish: bool, target_names: list[str] | None = None) -> dict:
    print(f"\n{'=' * 60}\n[{topic_key}] 생성 시작\n{'=' * 60}")
    result = TOPICS[topic_key].run()
    if not result.get("ok"):
        print(f"[{topic_key}] 생성 실패/스킵: {result.get('reason')}")
        return result

    if result.get("english_translation_failed"):
        _save_publication_state(
            result.get("meta_path"), "blocked_english_translation",
            reason="필수 영문 MDX가 준비되지 않아 이중언어 발행을 보류했습니다.",
        )
        print(f"[{topic_key}] 한국어 검수는 통과했지만 영문 번역이 준비되지 않아 발행을 보류합니다.")
        for attempt in result.get("english_translation_diagnostics", []):
            if not attempt.get("passed"):
                print(f"  번역 {attempt.get('attempt')}: {'; '.join(attempt.get('issues', []))}")
        return result

    if not publish:
        _save_publication_state(
            result.get("meta_path"), "skipped_no_publish",
            reason="발행 대상 선택 또는 실행 옵션에 따라 발행 단계를 건너뛰었습니다.",
        )
        print(f"[{topic_key}] 발행 설정에 따라 발행은 건너뜀. 파일: {result['path']}")
        return result

    if not result.get("passed"):
        _save_publication_state(
            result.get("meta_path"), "blocked_review",
            reason="한국어 검수 또는 최종 MDX 검증을 통과하지 못했습니다.",
        )
        print(f"[{topic_key}] ⚠️ 검증을 최종 통과하지 못한 결과물입니다. "
              "자동 발행을 건너뛰고 로컬 파일만 남깁니다 — 직접 검토 후 수동으로 올려주세요.")
        print(f"파일: {result['path']}")
        return result

    if HOLD_THIRD_PARTY and result.get("has_third_party"):
        print(f"[{topic_key}] 다른 사람의 이미지/블로그 글을 참고한 글이라 자동 발행을 보류합니다. "
              "원저작자 허가를 받으신 뒤 아래 명령으로 발행해주세요:")
        print(f"  uv run pipeline/engine.py --publish-draft \"{result['path']}\"")
        result["held_for_permission"] = True
        _save_publication_state(
            result.get("meta_path"), "held_for_permission",
            reason="제3자 자료의 사용 허가 확인 전까지 자동 발행을 보류합니다.",
        )
        return result

    pub = publish_note(
        result["path"], title=result.get("title", ""), content_type=topic_key,
        image_files=result.get("image_files"), target_names=target_names,
    )
    print(f"[{topic_key}] 발행 결과:\n{pub['message']}")
    result["publish"] = pub
    _save_publication_state(
        result.get("meta_path"), _publication_status(pub), publish_result=pub,
        reason=pub.get("message", ""),
    )
    return result


def publish_draft(mdx_path: str) -> dict:
    """보류 중이던 초안을 발행한다. 같은 폴더의 .meta.json에서 제목/타입/이미지
    목록을 읽어온다."""
    path = Path(mdx_path)
    meta_path = path.with_suffix(".meta.json")
    if not path.exists():
        print(f"파일을 찾을 수 없습니다: {path}")
        return {"ok": False}
    if not meta_path.exists():
        print(f"메타 파일이 없습니다: {meta_path} (같은 폴더에 있어야 합니다)")
        return {"ok": False}

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    pub = publish_note(path, title=meta.get("title", ""), content_type=meta.get("content_type", "note"),
                       image_files=meta.get("image_files", []))
    _save_publication_state(
        meta_path, _publication_status(pub), publish_result=pub,
        reason=pub.get("message", ""),
    )
    print(f"발행 결과:\n{pub['message']}")
    return pub



def run_status_report(*, refresh_remote: bool = False, json_destination=None) -> dict:
    from status_report import (
        build_status_report,
        print_status_report,
        write_status_files,
        write_status_json,
    )

    if refresh_remote:
        print(
            "원격 새로고침은 각 게시 대상 저장소에서 origin/<branch>의 최신 정보를 가져오는 작업입니다. "
            "원격에 새 커밋이 없으면 게시 현황 결과는 이전과 동일합니다. 작업 중인 파일이나 브랜치는 변경하지 않습니다."
        )
    report = build_status_report(refresh_remote=refresh_remote)
    files = write_status_files(report)
    print_status_report(report)
    print(f"상세 보고서: {files['markdown']}")
    print(f"JSON 보고서: {files['json']}")
    if json_destination is not None:
        custom_path = write_status_json(report, json_destination or None)
        if custom_path.resolve() != files["latest_json"].resolve():
            print(f"추가 JSON 보고서: {custom_path}")
    if any(item.get("kind") == "history_integrity" for item in report.get("errors", [])):
        raise SystemExit("소재 이력 파일이 손상되었습니다. 원본을 보존하고 JSON을 복구해주세요.")
    return report



def run_backlog_maintenance(*, mode: str = "all", limit: int | None = None) -> dict:
    from backlog import run_backlog_maintenance as run_manager

    return run_manager(mode=mode, limit=limit, refresh_remotes=True)


def run_cleanup_manager(*, preview_only: bool = False) -> dict:
    from cleanup_manager import run_cleanup_manager as run_manager

    return run_manager(preview_only=preview_only)


def _prompt_generation_settings(default_count: int = 1, *, force_no_publish: bool = False):
    """Select the article count and publication target from the interactive menus."""
    import inquirer

    count_values = list(dict.fromkeys([default_count, 1, 2, 3, 5, 10]))
    count_labels = {f"{value}편": value for value in count_values}
    count_labels["직접 입력"] = None
    selected_count = inquirer.list_input(
        "주제별 신규 게시글 생성 편수를 선택하세요.",
        choices=list(count_labels),
    )
    count = count_labels[selected_count]
    if count is None:
        while True:
            raw_count = input("생성할 편수를 입력하세요: ").strip()
            try:
                count = int(raw_count)
            except ValueError:
                print("편수는 정수로 입력해주세요.")
                continue
            if count < 1:
                print("1편 이상의 숫자를 입력해주세요.")
                continue
            break

    if force_no_publish:
        return count, False, None
    if not PUBLISH_TARGETS:
        print("ℹ️ PUBLISH_TARGETS가 없어 생성한 글은 로컬에만 저장됩니다.")
        return count, False, None

    labels = {
        "전체 등록 저장소에 발행": None,
        "발행하지 않고 로컬에만 저장": [],
    }
    for target in PUBLISH_TARGETS:
        labels[f"{target['name']} ({target['branch']})"] = [target["name"]]

    selected = inquirer.list_input(
        "신규 게시글을 발행할 저장소를 선택하세요.",
        choices=list(labels),
    )
    target_names = labels[selected]
    return count, bool(target_names is None or target_names), target_names


def _run_selected_topic(args, topic_key: str, *, interactive: bool = False) -> None:
    """Execute one selected menu action; the caller controls the return to the menu."""
    if topic_key == "exit":
        return
    if topic_key in {"status", "status-refresh"}:
        run_status_report(refresh_remote=(topic_key == "status-refresh"))
        return
    if topic_key == "cleanup":
        run_cleanup_manager()
        return
    if topic_key == "translate-pending":
        run_backlog_maintenance(mode="translate", limit=args.backlog_limit)
        return
    if topic_key == "publish-ready":
        run_backlog_maintenance(mode="publish", limit=args.backlog_limit)
        return
    if topic_key in {"publish-backlog", "maintenance"}:
        run_backlog_maintenance(mode="all", limit=args.backlog_limit)
        return
    if topic_key == "manual-publish":
        mdx_path = input("발행할 한국어 MDX 초안 경로를 입력하세요: ").strip().strip('"')
        if not mdx_path:
            print("경로가 입력되지 않아 발행을 취소했습니다.")
            return
        publish_draft(mdx_path)
        return
    if topic_key == "diagnose":
        from diagnose import run_diagnose
        from llm_diagnostics import run_llm_diagnose
        run_diagnose()
        if not run_llm_diagnose():
            raise SystemExit(1)
        return
    if topic_key == "llm-diagnose":
        from llm_diagnostics import run_llm_diagnose
        if not run_llm_diagnose():
            raise SystemExit(1)
        return

    count = args.count
    publish = not args.no_publish
    target_names = args.publish_target or None
    if interactive:
        count, publish, target_names = _prompt_generation_settings(
            default_count=args.count,
            force_no_publish=args.no_publish,
        )

    if publish and not PUBLISH_TARGETS:
        print("ℹ️ .env에 PUBLISH_TARGETS가 없어 발행은 건너뜁니다 (파일은 output_files/ 에 저장됨).")
        publish = False

    if topic_key == "both":
        keys = [key for key in ("troubleshooting", "algorithm") if key in TOPICS]
    elif topic_key == "all":
        keys = list(TOPICS.keys())
    else:
        keys = [topic_key]
    invalid_topics = [key for key in keys if key not in TOPICS]
    if invalid_topics:
        raise SystemExit(f"알 수 없는 주제입니다: {', '.join(invalid_topics)}")

    summary = []
    total_runs = len(keys) * count
    target_label = (
        "전체 저장소" if target_names is None and publish
        else ", ".join(target_names) if target_names
        else "로컬 저장"
    )
    print(
        f"\n생성 계획: {', '.join(keys)} / 주제별 {count}편 / 총 {total_runs}회"
        f" / 발행 대상: {target_label}"
    )
    for key in keys:
        for index in range(1, count + 1):
            print(f"\n[{key}] {index}/{count}편 시작")
            try:
                result = run_one(key, publish=publish, target_names=target_names)
            except KeyboardInterrupt:
                print("\n사용자 요청으로 중단했습니다.")
                raise
            except Exception as exc:
                result = {"ok": False, "reason": f"{type(exc).__name__}: {exc}"}
                print(f"[{key}] 예외로 실패: {result['reason']}")

            generated = bool(result.get("ok"))
            review_passed = bool(result.get("passed")) if generated else False
            publish_result = result.get("publish") or {}
            publish_attempted = "publish" in result
            publish_ok = bool(publish_result.get("ok")) if publish_attempted else False
            held = bool(result.get("held_for_permission"))
            success = (
                generated and review_passed and not held
                and not bool(result.get("english_translation_failed", False))
                and (not publish or publish_ok)
            )
            summary.append({
                "topic": key,
                "index": index,
                "ok": success,
                "generated": generated,
                "review_passed": review_passed,
                "publish_attempted": publish_attempted,
                "publish_ok": publish_ok,
                "title": result.get("title", ""),
                "path": str(result.get("path", "")),
                "reason": result.get("reason", ""),
                "publish_message": publish_result.get("message", ""),
                "publish_targets": publish_result.get("targets", []),
                "held": held,
                "english_translation_failed": bool(result.get("english_translation_failed", False)),
                "english_translation_diagnostics": result.get("english_translation_diagnostics", []),
            })
            if result.get("reason") == "all_candidates_duplicate":
                print(
                    f"[{key}] 기존 발행 글과 보류 초안을 제외한 신규 후보가 소진되어 "
                    "남은 생성 횟수를 건너뜁니다."
                )
                break
            if not success and args.stop_on_error:
                print("--stop-on-error 옵션에 따라 남은 생성 작업을 중단합니다.")
                break
        if args.stop_on_error and summary and not summary[-1]["ok"]:
            break

    succeeded = sum(1 for item in summary if item["ok"])
    generated_count = sum(1 for item in summary if item["generated"])
    review_passed_count = sum(1 for item in summary if item["review_passed"])
    publish_success_count = sum(1 for item in summary if item["publish_attempted"] and item["publish_ok"])
    english_translation_failed_count = sum(1 for item in summary if item["english_translation_failed"])
    held_count = sum(1 for item in summary if item["held"])
    failed = len(summary) - succeeded
    print("\n" + "=" * 60)
    print(f"작업 성공(검수 통과 및 요청된 발행 단계 완료): {succeeded}/{len(summary)}")
    print(f"MDX 생성: {generated_count}/{len(summary)}")
    print(f"검수 통과: {review_passed_count}/{generated_count if generated_count else 0}")
    if publish:
        print(f"발행 단계 성공: {publish_success_count}회")
    if english_translation_failed_count:
        print(f"영문 번역 실패: {english_translation_failed_count}회")
    print(f"검수/발행 보류: {held_count}회")
    print(f"실패 또는 미통과: {failed}회")
    for item in summary:
        if item["held"]:
            status = "초안 보류(제3자 자료 확인 필요)"
        elif not item["generated"]:
            status = "생성 실패"
        elif not item["review_passed"]:
            status = "검수 미통과(파일 저장, 자동 발행 안 함)"
        elif item["english_translation_failed"]:
            status = "영문 번역 실패(이중언어 발행 보류)"
        elif item["publish_attempted"] and not item["publish_ok"]:
            status = "발행 실패"
        elif not publish:
            status = "생성/검수 완료(발행 생략)"
        else:
            status = "성공"
        print(f"- [{item['topic']}] {item['index']}/{count}: {status}")
        if item["english_translation_failed"]:
            for attempt in item.get("english_translation_diagnostics", []):
                if not attempt.get("passed"):
                    print(f"  번역 {attempt.get('attempt')}: {'; '.join(attempt.get('issues', []))}")
        elif item["publish_attempted"] and not item["publish_ok"]:
            print(item["publish_message"] or "발행 실패: 상세 메시지가 반환되지 않았습니다.")
        else:
            detail = item["title"] or item["reason"] or item["path"]
            if detail:
                print(f"  상세: {detail}")
    print("=" * 60)
    if failed:
        raise SystemExit(1)


def main():
    args = _parse_args()
    if args.backlog_limit is not None and args.backlog_limit < 1:
        raise SystemExit("--backlog-limit은 1 이상의 정수여야 합니다.")
    if args.translate_pending:
        run_backlog_maintenance(mode="translate", limit=args.backlog_limit)
        return
    if args.publish_ready:
        run_backlog_maintenance(mode="publish", limit=args.backlog_limit)
        return
    if args.publish_backlog or args.maintenance:
        run_backlog_maintenance(mode="all", limit=args.backlog_limit)
        return
    if args.cleanup or args.cleanup_preview:
        run_cleanup_manager(preview_only=args.cleanup_preview)
        return
    if args.status or args.status_refresh or args.status_json is not None:
        run_status_report(
            refresh_remote=args.status_refresh,
            json_destination=args.status_json if args.status_json is not None else None,
        )
        return
    if args.diagnose:
        from diagnose import run_diagnose
        from llm_diagnostics import run_llm_diagnose
        run_diagnose()
        if not run_llm_diagnose():
            raise SystemExit(1)
        return
    if args.llm_diagnose:
        from llm_diagnostics import run_llm_diagnose
        if not run_llm_diagnose():
            raise SystemExit(1)
        return
    if args.discover_opensource:
        from sources.github_trending import discover_github_candidates, print_candidates
        payload = discover_github_candidates()
        print_candidates(payload)
        return
    if args.publish_draft:
        publish_draft(args.publish_draft)
        return

    if args.count < 1:
        raise SystemExit("--count는 1 이상의 정수여야 합니다.")
    if args.topic:
        _run_selected_topic(args, args.topic, interactive=False)
        return
    if not sys.stdin.isatty():
        print("⚠️ 비대화형 환경에서는 --topic을 지정해주세요 (troubleshooting | algorithm | opensource | paper-review | both | all)")
        raise SystemExit(1)

    while True:
        try:
            topic_key = _resolve_via_inquirer()
            if topic_key == "exit":
                return
            _run_selected_topic(args, topic_key, interactive=True)
        except KeyboardInterrupt:
            print("\n사용자 요청으로 메뉴를 종료합니다.")
            return
        except SystemExit as exc:
            if exc.code not in (None, 0):
                print(f"\n작업이 종료되었습니다: {exc}")
            continue
        except Exception as exc:
            print(f"\n작업 중 오류가 발생했습니다: {type(exc).__name__}: {exc}")
            print("메인 메뉴로 돌아갑니다.")
            continue


if __name__ == "__main__":
    main()
