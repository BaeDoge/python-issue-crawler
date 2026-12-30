"""
Publish generated MDX to any number of configured Git repositories.
Targets are defined in the single PUBLISH_TARGETS JSON environment variable.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from config import AUTO_PUSH, PUBLISH_TARGETS, ALLOW_REBASE_ON_DIVERGENCE
from verify.mdx import normalize_mdx_text


# Avoid repeating the same known merge conflict for every article in one batch.
# A changed local or remote commit produces a new key and permits a fresh attempt.
_SYNC_FAILURE_CACHE: dict[tuple[str, str, str, str], str] = {}


class PublishError(Exception):
    """A publishing error with machine-readable command diagnostics."""

    def __init__(
        self,
        message: str,
        *,
        stage: str = "unknown",
        command: list[str] | None = None,
        returncode: int | None = None,
        stdout: str = "",
        stderr: str = "",
    ):
        super().__init__(message)
        self.stage = stage
        self.command = command or []
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _redact(text: str) -> str:
    """Avoid printing credentials if a remote URL unexpectedly embeds them."""
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text)


def _run_git(repo_path: Path, *args: str, stage: str = "Git 명령") -> str:
    command = ["git", *args]
    try:
        result = subprocess.run(
            command,
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        rendered = " ".join(command)
        raise PublishError(
            f"{stage} 단계에서 명령 실행 시간이 90초를 초과했습니다. "
            f"명령: {rendered}",
            stage=stage,
            command=command,
            stdout=_redact(stdout),
            stderr=_redact(stderr),
        ) from exc
    except OSError as exc:
        raise PublishError(
            f"{stage} 단계에서 Git 명령을 실행하지 못했습니다: "
            f"{type(exc).__name__}: {exc}",
            stage=stage,
            command=command,
        ) from exc

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    if result.returncode != 0:
        detail_parts = [
            f"단계: {stage}",
            f"명령: {' '.join(command)}",
            f"종료 코드: {result.returncode}",
        ]
        if stderr:
            detail_parts.append(f"stderr:\n{_redact(stderr)}")
        if stdout:
            detail_parts.append(f"stdout:\n{_redact(stdout)}")
        if not stderr and not stdout:
            detail_parts.append("오류 출력이 비어 있습니다.")
        raise PublishError(
            "\n".join(detail_parts),
            stage=stage,
            command=command,
            returncode=result.returncode,
            stdout=_redact(stdout),
            stderr=_redact(stderr),
        )
    return stdout


def _sync_branch(repo_path: Path, branch: str) -> None:
    """Fetch and safely sync the local branch before publishing.

    Fast-forward when possible. If both sides contain unique commits, merge by
    default so existing commit IDs are preserved. Rebase remains an explicit opt-in
    through ALLOW_REBASE_ON_DIVERGENCE.
    """
    remote_ref = f"origin/{branch}"
    counts_text = _run_git(
        repo_path, "rev-list", "--left-right", "--count", f"HEAD...{remote_ref}",
        stage="원격 브랜치와 로컬 브랜치 비교",
    )
    try:
        local_only, remote_only = (int(value) for value in counts_text.split())
    except (ValueError, TypeError) as exc:
        raise PublishError(
            f"{branch}와 {remote_ref}의 커밋 차이를 해석할 수 없습니다: {counts_text!r}",
            stage="원격 브랜치와 로컬 브랜치 비교",
        ) from exc

    if remote_only == 0:
        return

    if local_only == 0:
        _run_git(
            repo_path, "merge", "--ff-only", remote_ref,
            stage="원격 변경사항 fast-forward 반영",
        )
        return

    local_head = _run_git(repo_path, "rev-parse", "HEAD", stage="로컬 HEAD 확인")
    remote_head = _run_git(repo_path, "rev-parse", remote_ref, stage="원격 HEAD 확인")
    sync_mode = "rebase" if ALLOW_REBASE_ON_DIVERGENCE else "merge"
    failure_key = (str(repo_path.resolve()), branch, local_head, remote_head)
    # Discard stale entries once either side advances; the key describes the
    # exact repository/branch state, not a permanent ban on that branch.
    for cached_key in tuple(_SYNC_FAILURE_CACHE):
        if cached_key[:2] == failure_key[:2] and cached_key != failure_key:
            _SYNC_FAILURE_CACHE.pop(cached_key, None)
    previous_failure = _SYNC_FAILURE_CACHE.get(failure_key)
    if previous_failure and sync_mode == "merge":
        raise PublishError(
            f"{repo_path.name}: 동일한 로컬/원격 커밋 조합에서 앞선 발행 작업이 merge 충돌을 만났습니다. "
            "중복 시도를 건너뜁니다. 충돌을 해결하고 새 커밋을 만든 뒤 다시 발행하세요.\n"
            f"이전 충돌: {previous_failure}",
            stage="분기된 브랜치 안전 merge",
        )

    if ALLOW_REBASE_ON_DIVERGENCE:
        print(
            f"{repo_path.name}: 로컬 {branch}와 {remote_ref}가 분기되어 있습니다 "
            f"(로컬 전용 {local_only}개, 원격 전용 {remote_only}개). "
            "명시적 설정에 따라 로컬 커밋을 rebase합니다."
        )
        try:
            _run_git(repo_path, "rebase", remote_ref, stage="분기된 브랜치 rebase")
        except PublishError as exc:
            try:
                abort = subprocess.run(
                    ["git", "rebase", "--abort"],
                    cwd=str(repo_path),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=90,
                )
                abort_detail = (
                    "자동 rebase를 취소해 원래 로컬 커밋 상태로 복구했습니다."
                    if abort.returncode == 0
                    else "자동 rebase 취소도 완료되지 않았습니다. git status로 상태를 확인하세요."
                )
            except (OSError, subprocess.SubprocessError) as abort_exc:
                abort_detail = f"자동 rebase 취소 중 추가 오류가 발생했습니다: {abort_exc}"

            git_output = "\n".join(part for part in (exc.stdout, exc.stderr) if part)
            is_conflict = (
                "conflict" in git_output.casefold()
                or "could not apply" in git_output.casefold()
            )
            failure_message = (
                "자동 rebase에 충돌이 발생했습니다."
                if is_conflict
                else "자동 rebase에 실패했습니다."
            )
            raise PublishError(
                f"{branch}와 {remote_ref}의 {failure_message} {abort_detail}\n"
                f"원인:\n{exc}\n"
                "확인 명령: git log --oneline --left-right --graph "
                f"HEAD...{remote_ref}",
                stage="분기된 브랜치 rebase",
                command=exc.command,
                returncode=exc.returncode,
                stdout=exc.stdout,
                stderr=exc.stderr,
            ) from exc
        return

    # Merge is the safe default for divergent histories: it preserves both
    # local and remote commit IDs instead of rewriting local history.
    print(
        f"{repo_path.name}: 로컬 {branch}와 {remote_ref}가 분기되어 있습니다 "
        f"(로컬 전용 {local_only}개, 원격 전용 {remote_only}개). "
        "커밋을 재작성하지 않는 merge 방식으로 양쪽 이력을 통합합니다."
    )
    try:
        _run_git(
            repo_path,
            "merge", "--no-edit", "--no-ff", remote_ref,
            stage="분기된 브랜치 안전 merge",
        )
    except PublishError as exc:
        abort_succeeded = False
        try:
            abort = subprocess.run(
                ["git", "merge", "--abort"],
                cwd=str(repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            abort_succeeded = abort.returncode == 0
            abort_detail = (
                "충돌한 merge를 취소해 merge 전 HEAD와 작업 트리로 복구했습니다."
                if abort_succeeded
                else "merge 취소가 완료되지 않았습니다. 추가 Git 명령을 실행하지 말고 git status로 상태를 확인하세요."
            )
        except (OSError, subprocess.SubprocessError) as abort_exc:
            abort_detail = f"merge 취소 중 추가 오류가 발생했습니다: {abort_exc}"

        git_output = "\n".join(part for part in (exc.stdout, exc.stderr) if part)
        is_conflict = (
            "conflict" in git_output.casefold()
            or "automatic merge failed" in git_output.casefold()
            or "fix conflicts" in git_output.casefold()
        )
        failure_message = (
            "자동 merge에 충돌이 발생했습니다."
            if is_conflict
            else "자동 merge에 실패했습니다."
        )
        if is_conflict and abort_succeeded:
            _SYNC_FAILURE_CACHE[failure_key] = str(exc)[:1200]
        raise PublishError(
            f"{branch}와 {remote_ref}의 {failure_message} {abort_detail}\n"
            f"원인:\n{exc}\n"
            "확인 명령: git log --oneline --left-right --graph "
            f"HEAD...{remote_ref}",
            stage="분기된 브랜치 안전 merge",
            command=exc.command,
            returncode=exc.returncode,
            stdout=exc.stdout,
            stderr=exc.stderr,
        ) from exc

    print(
        f"{repo_path.name}: 로컬 전용 {local_only}개와 원격 전용 {remote_only}개 커밋을 "
        "기존 커밋 해시를 유지한 채 통합했습니다."
    )


def _run_project_build(repo_path: Path) -> dict:
    """Install locked dependencies and run the target repository's production build."""
    package_file = repo_path / "package.json"
    if not package_file.is_file():
        return {
            "ok": True,
            "skipped": True,
            "stage": "빌드 검사 생략",
            "message": f"{repo_path.name}: package.json이 없어 애플리케이션 빌드를 생략했습니다.",
        }

    try:
        package = json.loads(package_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "stage": "package.json 확인",
            "message": f"{repo_path.name}: package.json을 읽거나 파싱하지 못했습니다: {exc}",
        }

    scripts = package.get("scripts") if isinstance(package, dict) else {}
    if not isinstance(scripts, dict) or not scripts.get("build"):
        return {
            "ok": True,
            "skipped": True,
            "stage": "빌드 검사 생략",
            "message": f"{repo_path.name}: package.json에 build 스크립트가 없어 빌드를 생략했습니다.",
        }

    npm = "npm.cmd" if os.name == "nt" else "npm"
    install_command = (
        [npm, "ci", "--no-audit", "--no-fund"]
        if (repo_path / "package-lock.json").is_file()
        or (repo_path / "npm-shrinkwrap.json").is_file()
        else [npm, "install", "--no-audit", "--no-fund"]
    )
    commands = [
        ("의존성 설치", install_command),
        ("프로덕션 빌드", [npm, "run", "build"]),
    ]

    for stage, command in commands:
        try:
            command_to_run = (
                subprocess.list2cmdline(command) if os.name == "nt" else command
            )
            completed = subprocess.run(
                command_to_run,
                cwd=str(repo_path),
                shell=(os.name == "nt"),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1200,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            detail = "\n".join(part for part in (stdout, stderr) if part)[-12000:]
            return {
                "ok": False,
                "stage": stage,
                "command": " ".join(command),
                "message": (
                    f"{repo_path.name}: {stage} 단계가 20분 제한을 초과했습니다.\n"
                    f"명령: {' '.join(command)}\n{detail}"
                ),
            }
        except OSError as exc:
            return {
                "ok": False,
                "stage": stage,
                "command": " ".join(command),
                "message": (
                    f"{repo_path.name}: {stage} 명령을 실행하지 못했습니다 "
                    f"({type(exc).__name__}: {exc})."
                ),
            }

        output = "\n".join(
            part.strip() for part in (completed.stdout, completed.stderr) if part and part.strip()
        )[-12000:]
        if completed.returncode != 0:
            return {
                "ok": False,
                "stage": stage,
                "command": " ".join(command),
                "returncode": completed.returncode,
                "output": output,
                "message": (
                    f"{repo_path.name}: {stage} 단계가 실패했습니다 "
                    f"(종료 코드 {completed.returncode}).\n"
                    f"명령: {' '.join(command)}\n{output}"
                ),
            }

    return {
        "ok": True,
        "skipped": False,
        "stage": "프로덕션 빌드 통과",
        "message": f"{repo_path.name}: 의존성 설치와 프로덕션 빌드가 모두 통과했습니다.",
    }


def deploy_pending_commits(target_names: list[str] | None = None) -> dict:
    """Build every target with unpublished commits, then push only if all builds pass.

    The operation has two phases: synchronize and validate every target first;
    push is a separate second phase. A dirty worktree, Git synchronization error,
    dependency installation error, or application build error blocks all pushes.
    """
    if not PUBLISH_TARGETS:
        return {
            "ok": False,
            "pushed": False,
            "targets": [],
            "message": "PUBLISH_TARGETS가 비어 있습니다. 배포할 저장소가 없습니다.",
        }

    if target_names is None:
        selected_targets = list(PUBLISH_TARGETS)
    else:
        requested_names = list(dict.fromkeys(
            str(name).strip() for name in target_names if str(name).strip()
        ))
        known_names = {target["name"] for target in PUBLISH_TARGETS}
        unknown_names = [name for name in requested_names if name not in known_names]
        if unknown_names:
            return {
                "ok": False,
                "pushed": False,
                "targets": [],
                "message": "알 수 없는 발행 대상입니다: " + ", ".join(unknown_names),
            }
        selected_set = set(requested_names)
        selected_targets = [
            target for target in PUBLISH_TARGETS if target["name"] in selected_set
        ]

    if not selected_targets:
        return {
            "ok": False,
            "pushed": False,
            "targets": [],
            "message": "선택된 배포 대상이 없습니다.",
        }

    results: list[dict] = []
    for target in selected_targets:
        name = target["name"]
        repo_path = target["repo_path"]
        branch = target["branch"]
        row = {
            "target": name,
            "ok": False,
            "pushed": False,
            "pending_commits": 0,
            "stage": "Git 사전 검사",
            "message": "",
        }
        results.append(row)

        try:
            if not (repo_path / ".git").exists():
                raise PublishError(
                    f"{name}: {repo_path}가 Git 저장소가 아닙니다.",
                    stage="Git 저장소 확인",
                )

            dirty = _run_git(repo_path, "status", "--porcelain", stage="작업 트리 상태 확인")
            if dirty:
                raise PublishError(
                    f"{name}: 미커밋 변경사항이 있어 배포를 중단했습니다. "
                    "작업 파일을 먼저 커밋하거나 정리해주세요.\n변경 파일:\n" + dirty,
                    stage="작업 트리 상태 확인",
                )

            _run_git(repo_path, "checkout", branch, stage="배포 브랜치 checkout")
            _run_git(repo_path, "fetch", "origin", branch, stage="원격 저장소 fetch")
            _sync_branch(repo_path, branch)

            counts_text = _run_git(
                repo_path,
                "rev-list", "--left-right", "--count", f"HEAD...origin/{branch}",
                stage="원격 배포 대기 커밋 확인",
            )
            try:
                local_only, remote_only = (int(value) for value in counts_text.split())
            except (ValueError, TypeError) as exc:
                raise PublishError(
                    f"{name}: 원격 커밋 차이를 해석할 수 없습니다: {counts_text!r}",
                    stage="원격 배포 대기 커밋 확인",
                ) from exc

            if remote_only:
                raise PublishError(
                    f"{name}: 원격 브랜치가 로컬보다 앞서 있어 안전한 배포를 중단했습니다.",
                    stage="원격 브랜치 동기화 확인",
                )

            row["pending_commits"] = local_only
            row["ok"] = True
            row["stage"] = "배포 대기 커밋 확인"
            row["message"] = (
                f"{name}: 원격 배포 대기 커밋 {local_only}개"
                if local_only
                else f"{name}: 원격과 동일합니다. 배포 대기 커밋이 없습니다."
            )
        except (PublishError, OSError, subprocess.SubprocessError) as exc:
            row["stage"] = getattr(exc, "stage", row["stage"])
            row["message"] = f"{name}: 배포 사전 검사 실패\n{exc}"

    preparation_failed = any(not row["ok"] for row in results)
    pending_rows = [row for row in results if row["ok"] and row["pending_commits"] > 0]

    if preparation_failed:
        for row in results:
            if row["ok"] and row["pending_commits"] > 0:
                row["ok"] = False
                row["stage"] = "전체 대상 사전 검사"
                row["message"] += "\n다른 대상의 사전 검사 실패로 전체 배포를 취소했습니다."
        return {
            "ok": False,
            "pushed": False,
            "targets": results,
            "message": "\n".join(row["message"] for row in results),
        }

    if not pending_rows:
        return {
            "ok": True,
            "pushed": False,
            "targets": results,
            "message": "\n".join(row["message"] for row in results)
            + "\n모든 저장소가 원격과 동일합니다. 새 배포를 시작하지 않았습니다.",
        }

    # Validate all pending targets before pushing any repository.
    build_failed = False
    for row in pending_rows:
        target = next(item for item in selected_targets if item["name"] == row["target"])
        build = _run_project_build(target["repo_path"])
        row["build"] = {
            key: value for key, value in build.items() if key not in {"output"}
        }
        row["stage"] = build.get("stage", "프로덕션 빌드")
        row["message"] += "\n" + build.get("message", "")
        if not build.get("ok"):
            row["ok"] = False
            build_failed = True

    if build_failed:
        for row in pending_rows:
            if row["ok"]:
                row["ok"] = False
                row["stage"] = "전체 대상 빌드 검사"
                row["message"] += "\n다른 저장소의 빌드 실패로 모든 원격 push를 취소했습니다."
        return {
            "ok": False,
            "pushed": False,
            "targets": results,
            "message": "빌드 검사 실패로 원격 push를 하나도 실행하지 않았습니다.\n"
            + "\n".join(row["message"] for row in results),
        }

    # All builds passed. Push once per repository, which coalesces all local article
    # commits into one Git push and therefore one Vercel deployment trigger per target.
    for row in pending_rows:
        target = next(item for item in selected_targets if item["name"] == row["target"])
        try:
            _run_git(
                target["repo_path"],
                "push", "origin", target["branch"],
                stage="수동 배포 Git push",
            )
            row["pushed"] = True
            row["ok"] = True
            row["stage"] = "원격 push 완료"
            row["message"] += (
                f"\n{row['target']}: {row['pending_commits']}개 로컬 커밋을 "
                "한 번의 push로 원격에 반영했습니다."
            )
        except (PublishError, OSError, subprocess.SubprocessError) as exc:
            row["ok"] = False
            row["stage"] = getattr(exc, "stage", "수동 배포 Git push")
            row["message"] += f"\n{row['target']}: 원격 push 실패\n{exc}"

    return {
        "ok": all(row["ok"] for row in results),
        "pushed": any(row["pushed"] for row in results),
        "targets": results,
        "message": "\n".join(row["message"] for row in results),
    }



def _safe_relative(value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise PublishError(
            f"저장소 내부의 안전한 상대 경로가 아닙니다: {value}",
            stage="발행 경로 검증",
        )
    return path



def _english_post_destination(
    repo_path: Path,
    en_posts_dir: str | Path,
    category: str,
    category_subdirs: bool,
    filename: str,
) -> Path:
    """Resolve the English MDX target, mirroring the Korean category layout when enabled."""
    relative = _safe_relative(en_posts_dir)
    if category_subdirs:
        relative = relative / _safe_relative(category)
    safe_filename = Path(filename).name
    if safe_filename != filename:
        raise PublishError(
            f"안전하지 않은 영문 파일명입니다: {filename}",
            stage="영문 게시글 경로 검증",
        )
    return repo_path / relative / safe_filename


def _publish_to_repo(
    *,
    target: dict,
    note_path: Path,
    title: str,
    content_type: str,
    image_files: list | None,
    category: str,
    overwrite_existing: bool = True,
    preflight_only: bool = False,
    require_english: bool = True,
) -> dict:
    name = target["name"]
    repo_path = target["repo_path"]
    branch = target["branch"]
    result = {
        "target": name,
        "ok": False,
        "committed": False,
        "pushed": False,
        "stage": "",
        "command": "",
        "returncode": None,
        "stdout": "",
        "stderr": "",
        "message": "",
    }
    stage = "사전 확인"

    if not (repo_path / ".git").exists():
        result["stage"] = stage
        result["message"] = f"{name}: {repo_path}가 Git 저장소가 아닙니다."
        return result
    if not note_path.is_file():
        result["stage"] = stage
        result["message"] = f"{name}: 생성된 MDX 파일을 찾을 수 없습니다: {note_path}"
        return result

    en_posts_dir = target.get("en_posts_dir")
    en_note_path = note_path.parent / "en" / note_path.name
    if en_posts_dir and require_english and not en_note_path.is_file():
        result["stage"] = "영문 MDX 사전 확인"
        result["message"] = (
            f"{name}: 영문 MDX가 없어 발행을 중단했습니다: {en_note_path}. "
            "이 대상은 한국어·영어 파일이 모두 준비된 경우에만 발행합니다."
        )
        return result

    try:
        stage = "작업 트리 상태 확인"
        dirty = _run_git(repo_path, "status", "--porcelain", stage=stage)
        if dirty:
            result["stage"] = stage
            result["message"] = (
                f"{name}: 작업 트리에 미커밋 변경이 있어 발행을 중단했습니다. "
                "대상 저장소의 변경사항을 먼저 커밋하거나 정리해주세요.\n"
                f"변경 파일:\n{dirty}"
            )
            return result

        stage = "원격 저장소 fetch"
        _run_git(repo_path, "fetch", "origin", branch, stage=stage)
        stage = "발행 브랜치 checkout"
        _run_git(repo_path, "checkout", branch, stage=stage)
        stage = "원격 브랜치 동기화"
        _sync_branch(repo_path, branch)

        stage = "게시글 경로 준비"
        posts_dir = _safe_relative(target["posts_dir"])
        if target["category_subdirs"]:
            posts_dir = posts_dir / category
        dest_path = repo_path / posts_dir / note_path.name
        en_dest_path = None
        if en_posts_dir:
            en_dest_path = _english_post_destination(
                repo_path,
                en_posts_dir,
                category,
                bool(target["category_subdirs"]),
                note_path.name,
            )

        image_url_prefix = target["image_url_prefix"]
        note_content = note_path.read_text(encoding="utf-8")
        note_content, _ = normalize_mdx_text(note_content)
        if image_url_prefix != "/blogs":
            note_content = note_content.replace("/blogs/", image_url_prefix + "/")

        en_content = None
        if en_dest_path is not None and en_note_path.is_file():
            en_content = en_note_path.read_text(encoding="utf-8")
            en_content, _ = normalize_mdx_text(en_content)
            if image_url_prefix != "/blogs":
                en_content = en_content.replace("/blogs/", image_url_prefix + "/")

        # Prepare every destination first. This prevents a conflict in the English
        # file or an image from leaving only part of a bilingual post overwritten.
        pending_text: list[tuple[Path, str]] = []
        pending_bytes: list[tuple[Path, Path]] = []

        def queue_text(destination: Path, content: str, language: str) -> None:
            if destination.exists():
                try:
                    existing = destination.read_text(encoding="utf-8")
                    existing, _ = normalize_mdx_text(existing)
                except (OSError, UnicodeError) as exc:
                    raise PublishError(
                        f"{name}: 기존 {language} 게시글을 읽지 못했습니다: {destination} ({exc})",
                        stage="기존 게시글 충돌 확인",
                    ) from exc
                if existing.strip() == content.strip():
                    return
                if not overwrite_existing:
                    raise PublishError(
                        f"{name}: 같은 경로에 다른 내용의 {language} 게시글이 이미 있습니다. "
                        f"기존 파일은 덮어쓰지 않았습니다: {destination.relative_to(repo_path)}",
                        stage="기존 게시글 충돌 확인",
                    )
            pending_text.append((destination, content))

        queue_text(dest_path, note_content, "한국어")
        if en_dest_path is not None and en_content is not None:
            queue_text(en_dest_path, en_content, "영문")

        images_dir = _safe_relative(target["images_dir"])
        for image in image_files or []:
            src = Path(image.get("local_path", ""))
            if not src.is_file():
                continue
            filename = Path(image.get("repo_path", "")).name
            if not filename or filename in (".", ".."):
                continue
            image_dest = repo_path / images_dir / filename
            if image_dest.exists():
                try:
                    identical = image_dest.read_bytes() == src.read_bytes()
                except OSError as exc:
                    raise PublishError(
                        f"{name}: 기존 이미지 파일을 비교하지 못했습니다: {image_dest} ({exc})",
                        stage="기존 이미지 충돌 확인",
                    ) from exc
                if identical:
                    continue
                if not overwrite_existing:
                    raise PublishError(
                        f"{name}: 같은 이름의 다른 이미지가 이미 있습니다. 기존 파일은 덮어쓰지 않았습니다: "
                        f"{image_dest.relative_to(repo_path)}",
                        stage="기존 이미지 충돌 확인",
                    )
            pending_bytes.append((image_dest, src))

        if preflight_only:
            result["ok"] = True
            result["stage"] = "발행 경로 사전 검사"
            result["message"] = f"{name}: 게시글·영문·이미지 충돌 사전 검사 통과."
            return result

        # Only now modify the target working tree.
        stage = "게시글/이미지 파일 반영"
        changed_paths = []
        for destination, content in pending_text:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8", newline="\n")
            changed_paths.append(destination.relative_to(repo_path))
        for destination, source in pending_bytes:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            changed_paths.append(destination.relative_to(repo_path))

        if not changed_paths:
            if AUTO_PUSH:
                # A prior run may have committed locally but failed during push.
                # Push even when the worktree is identical so that such a commit
                # is not silently treated as already published.
                stage = "Git push (기존 커밋 동기화)"
                _run_git(repo_path, "push", "origin", branch, stage=stage)
                result["ok"] = True
                result["pushed"] = True
                result["stage"] = stage
                result["message"] = f"{name}: 동일한 게시글을 확인했고 원격 브랜치 동기화를 완료했습니다."
            else:
                result["ok"] = True
                result["stage"] = "동일 게시글 확인"
                result["message"] = f"{name}: 한국어/영문 게시글과 이미지가 동일해 변경 없이 건너뛰었습니다."
            return result

        stage = "Git staging"
        _run_git(
            repo_path, "add", "--", *[str(path) for path in changed_paths], stage=stage
        )
        staged = _run_git(
            repo_path, "diff", "--cached", "--name-only", stage="staging 결과 확인"
        )
        if not staged:
            result["ok"] = True
            result["stage"] = "변경사항 확인"
            result["message"] = f"{name}: 변경사항 없음"
            return result

        stage = "Git commit"
        _run_git(
            repo_path, "commit", "-m",
            f"chore(blog): add {content_type} post - {title}",
            stage=stage,
        )
        result["committed"] = True
        if not AUTO_PUSH:
            result["ok"] = True
            result["stage"] = stage
            result["message"] = f"{name}: 로컬 커밋 완료 (AUTO_PUSH=false)"
            return result

        stage = "Git push"
        _run_git(repo_path, "push", "origin", branch, stage=stage)
        result["ok"] = True
        result["pushed"] = True
        result["stage"] = stage
        result["message"] = (
            f"{name}: push 완료 — 배포 자동화가 시작됩니다 "
            f"({dest_path.relative_to(repo_path)})"
        )
        return result

    except (PublishError, OSError, shutil.Error, subprocess.SubprocessError) as exc:
        result["stage"] = getattr(exc, "stage", stage)
        result["command"] = " ".join(getattr(exc, "command", []))
        result["returncode"] = getattr(exc, "returncode", None)
        result["stdout"] = getattr(exc, "stdout", "") or ""
        result["stderr"] = getattr(exc, "stderr", "") or ""
        result["message"] = (
            f"{name}: 발행 실패\n"
            f"단계: {result['stage']}\n"
            f"오류 유형: {type(exc).__name__}\n"
            f"명령: {result['command'] or '(Git 명령 외 작업)'}\n"
            f"종료 코드: {result['returncode'] if result['returncode'] is not None else '(해당 없음)'}\n"
            f"오류 내용: {exc}"
        )
        return result


def preflight_note(
    note_path: Path,
    *,
    title: str,
    content_type: str,
    image_files: list | None = None,
    require_english: bool = True,
) -> dict:
    """Check every configured destination without writing files or creating commits."""
    category = {
        "algorithm": "algorithm",
        "troubleshooting": "troubleshooting",
        "paper-review": "paper",
        "paper": "paper",
        "opensource": "opensource",
    }.get((content_type or "troubleshooting").strip().lower(), "troubleshooting")
    results = [
        _publish_to_repo(
            target=target,
            note_path=note_path,
            title=title,
            content_type=content_type,
            image_files=image_files,
            category=category,
            overwrite_existing=False,
            preflight_only=True,
            require_english=require_english,
        )
        for target in PUBLISH_TARGETS
    ]
    conflicts = [
        item for item in results
        if (
            item.get("stage") == "기존 게시글 충돌 확인"
            and "같은 경로에 다른 내용" in str(item.get("message") or "")
        ) or (
            item.get("stage") == "기존 이미지 충돌 확인"
            and "같은 이름의 다른 이미지" in str(item.get("message") or "")
        )
    ]
    return {
        "ok": bool(results) and all(item.get("ok") for item in results),
        "targets": results,
        "conflicts": conflicts,
        "message": "\n".join(str(item.get("message") or "") for item in results),
    }


def publish_note(
    note_path: Path,
    *,
    title: str,
    content_type: str,
    image_files: list | None = None,
    overwrite_existing: bool = True,
    target_names: list[str] | None = None,
) -> dict:
    """Publish a note to selected targets, or all configured targets by default."""
    category = {
        "algorithm": "algorithm",
        "troubleshooting": "troubleshooting",
        "paper-review": "paper",
        "paper": "paper",
        "opensource": "opensource",
    }.get(
        (content_type or "troubleshooting").strip().lower(),
        "troubleshooting"
    )
    if not PUBLISH_TARGETS:
        return {
            "ok": False, "committed": False, "pushed": False, "targets": [],
            "message": "PUBLISH_TARGETS가 비어 있습니다. .env에 발행 대상을 하나 이상 설정해주세요.",
        }

    if target_names is None:
        selected_targets = list(PUBLISH_TARGETS)
    else:
        requested_names = list(dict.fromkeys(
            str(name).strip() for name in target_names if str(name).strip()
        ))
        known_names = {target["name"] for target in PUBLISH_TARGETS}
        unknown_names = [name for name in requested_names if name not in known_names]
        if unknown_names:
            return {
                "ok": False, "committed": False, "pushed": False, "targets": [],
                "message": "알 수 없는 발행 대상입니다: " + ", ".join(unknown_names),
            }
        selected_set = set(requested_names)
        selected_targets = [target for target in PUBLISH_TARGETS if target["name"] in selected_set]
    if not selected_targets:
        return {
            "ok": False, "committed": False, "pushed": False, "targets": [],
            "message": "선택된 발행 대상이 없습니다.",
        }

    if not overwrite_existing:
        # Backlog publication must not leave repositories with different versions
        # when one destination already contains a conflicting post.
        preflight_results = [
            _publish_to_repo(
                target=target,
                note_path=note_path,
                title=title,
                content_type=content_type,
                image_files=image_files,
                category=category,
                overwrite_existing=False,
                preflight_only=True,
            )
            for target in selected_targets
        ]
        if any(not item["ok"] for item in preflight_results):
            blocked_results = []
            for item in preflight_results:
                if item["ok"]:
                    blocked_results.append({
                        **item,
                        "ok": False,
                        "committed": False,
                        "pushed": False,
                        "stage": "전체 대상 사전 검사",
                        "message": (
                            f"{item['target']}: 다른 발행 대상에서 충돌이 발견되어 "
                            "이번 게시글의 전체 발행을 취소했습니다."
                        ),
                    })
                else:
                    blocked_results.append(item)
            return {
                "ok": False,
                "committed": False,
                "pushed": False,
                "targets": blocked_results,
                "preflight_aborted": True,
                "message": "\n".join(item["message"] for item in blocked_results),
            }

    results = [
        _publish_to_repo(
            target=target,
            note_path=note_path,
            title=title,
            content_type=content_type,
            image_files=image_files,
            category=category,
            overwrite_existing=overwrite_existing,
        )
        for target in selected_targets
    ]
    successes = [item for item in results if item["ok"]]
    return {
        "ok": len(successes) == len(results),
        "committed": any(item["committed"] for item in results),
        "pushed": any(item["pushed"] for item in results),
        "targets": results,
        "message": "\n".join(item["message"] for item in results),
    }
