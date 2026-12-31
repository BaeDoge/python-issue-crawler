"""
공통 설정 — .env 로딩 + OmniRoute LLM 라우팅 + 배포 대상 설정
================================================================
.env에 최소 이것만 있으면 동작합니다:
  OMNIROUTE_BASE_URL   (기본값 http://127.0.0.1:20128/v1)
  OMNIROUTE_API_KEY
  PUBLISH_TARGETS      (발행 대상 저장소 목록을 담은 JSON 환경변수)
"""

import os
import re
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

PROJECT_ROOT = Path(__file__).parent

# 회사 보안 프로그램이 HTTPS를 가로채는 환경에서는 파이썬이 OS(Windows) 인증서 저장소를
# 못 봐서 SSL 오류가 납니다. truststore가 설치돼 있으면 OS 저장소를 쓰게 합니다
# (설치 안 돼 있으면 아무 일도 안 함: `uv add truststore`). 끄려면 USE_SYSTEM_CERTS=false.
SYSTEM_CERTS_ACTIVE = False
if os.getenv("USE_SYSTEM_CERTS", "true").strip().lower() in ("1", "true", "yes"):
    try:
        import truststore
        truststore.inject_into_ssl()
        SYSTEM_CERTS_ACTIVE = True
    except Exception:
        pass
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(PROJECT_ROOT / ".tiktoken_cache"))

from crewai import LLM
from crewai.utilities.exceptions.context_window_exceeding_exception import (
    CONTEXT_LIMIT_ERRORS,
)
_LLAMA_SERVER_CONTEXT_ERROR_PHRASE = "exceeds the available context size"
if _LLAMA_SERVER_CONTEXT_ERROR_PHRASE not in CONTEXT_LIMIT_ERRORS:
    CONTEXT_LIMIT_ERRORS.append(_LLAMA_SERVER_CONTEXT_ERROR_PHRASE)

# -----------------------------------------------------------------------
# OmniRoute
# -----------------------------------------------------------------------
OMNIROUTE_BASE_URL = os.getenv("OMNIROUTE_BASE_URL", "http://127.0.0.1:20128/v1").strip()
OMNIROUTE_API_KEY = os.getenv("OMNIROUTE_API_KEY", "").strip()

if not OMNIROUTE_API_KEY:
    raise ValueError("OMNIROUTE_API_KEY가 비어있어요. .env에 OmniRoute용 토큰을 넣어주세요.")


def _role_model(env_name: str, default: str) -> str:
    return (os.getenv(env_name, "") or default).strip() or default


def _omni_llm(model_alias: str, **overrides) -> LLM:
    return LLM(
        model=f"openai/{model_alias}",
        base_url=OMNIROUTE_BASE_URL,
        api_key=OMNIROUTE_API_KEY,
        **overrides,
    )


SCOUT_MODEL = _role_model("OMNIROUTE_MODEL_SCOUT", "auto")
WRITER_MODEL = _role_model("OMNIROUTE_MODEL_WRITER", "auto/quality")
VERIFIER_MODEL = _role_model("OMNIROUTE_MODEL_VERIFIER", "auto/quality")
# CrewAI verbose output includes full prompts and intermediate agent output; disabled by default.
CREW_VERBOSE = os.getenv("CREW_VERBOSE", "false").strip().lower() in ("1", "true", "yes", "on")
# Show per-round validation issues, model metadata, and low-level source errors in the console.
DETAILED_LOGS = os.getenv("DETAILED_LOGS", "false").strip().lower() in ("1", "true", "yes", "on")
REPAIRER_MODEL = _role_model("OMNIROUTE_MODEL_REPAIRER", VERIFIER_MODEL)
TRANSLATOR_MODEL = _role_model("OMNIROUTE_MODEL_TRANSLATOR", WRITER_MODEL)
_TRANSLATOR_FALLBACKS_RAW = os.getenv("OMNIROUTE_MODEL_TRANSLATOR_FALLBACKS", "")
TRANSLATOR_FALLBACK_MODELS = tuple(dict.fromkeys(
    item.strip()
    for item in re.split(r"[,;\n]", _TRANSLATOR_FALLBACKS_RAW)
    if item.strip() and item.strip() != TRANSLATOR_MODEL
))
TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS = max(
    0, int(os.getenv("TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS", "300"))
)
CLOUD_REPAIR_ENABLED = os.getenv("CLOUD_REPAIR_ENABLED", "false").strip().lower() in ("1", "true", "yes")

# Thinking mode consumes part of max_tokens, so Scout needs room for both analysis and its selected title.
llm_scout = _omni_llm(SCOUT_MODEL, temperature=0.4, max_tokens=6144)
# 추론 모델은 <think> 토큰도 max_tokens에 포함돼서, 값이 작으면 글이 중간에 끊깁니다.
WRITER_MAX_TOKENS = max(2048, int(os.getenv("OMNIROUTE_WRITER_MAX_TOKENS", "10000")))
VERIFIER_MAX_TOKENS = max(1024, int(os.getenv("OMNIROUTE_VERIFIER_MAX_TOKENS", "6144")))
# 검수 사이클 횟수. 장문 오픈소스 주제는 비용/지연 방지를 위해 별도로 최대 2회 시도를 사용합니다.
QUALITY_ATTEMPTS = max(1, int(os.getenv("QUALITY_ATTEMPTS", "3")))
# Maximum number of existing drafts handled by one translation/publication maintenance run.
try:
    BACKLOG_MAX_PER_RUN = max(1, int(os.getenv("BACKLOG_MAX_PER_RUN", "1")))
except ValueError:
    BACKLOG_MAX_PER_RUN = 1
# Shared MDX components supported by both nextjs-tech-blog and nextjs-portpolio.
# Figure/Media/ImageGrid remain excluded: images are inserted only after visual review.
_SHARED_MDX_COMPONENTS = (
    "Callout", "Spoiler", "Steps", "Step", "Compare", "ComparePanel", "Checklist",
    "StatGrid", "Stat", "Terminal", "FileTree", "Timeline", "TimelineItem",
)
_mdx_components_raw = os.getenv("MDX_ALLOWED_COMPONENTS", "").strip()
if _mdx_components_raw.casefold() == "none":
    MDX_ALLOWED_COMPONENTS = frozenset()
else:
    _mdx_components = _mdx_components_raw or ",".join(_SHARED_MDX_COMPONENTS)
    # Spoiler is used for progressive algorithm hints; "none" remains an explicit opt-out.
    _mdx_component_names = {
        item.strip() for item in _mdx_components.split(",") if item.strip()
    }
    _mdx_component_names.add("Spoiler")
    MDX_ALLOWED_COMPONENTS = frozenset(_mdx_component_names)
# Qwen3.6 thinking-mode settings for technical writing: balanced creativity with coding precision.
# Values can be overridden per environment when a different writer model is routed.
WRITER_TEMPERATURE = float(os.getenv("OMNIROUTE_WRITER_TEMPERATURE", "0.6"))
WRITER_TOP_P = float(os.getenv("OMNIROUTE_WRITER_TOP_P", "0.95"))
WRITER_PRESENCE_PENALTY = float(os.getenv("OMNIROUTE_WRITER_PRESENCE_PENALTY", "0.0"))
llm_writer = _omni_llm(
    WRITER_MODEL,
    temperature=WRITER_TEMPERATURE,
    top_p=WRITER_TOP_P,
    presence_penalty=WRITER_PRESENCE_PENALTY,
    max_tokens=WRITER_MAX_TOKENS,
)
# Translation uses its own optional model route and can fall back to explicitly configured
# OmniRoute model IDs when a provider circuit breaker is open.
llm_translator = _omni_llm(TRANSLATOR_MODEL, temperature=0.2, max_tokens=WRITER_MAX_TOKENS)
llm_translator_fallbacks = tuple(
    _omni_llm(model, temperature=0.2, max_tokens=WRITER_MAX_TOKENS)
    for model in TRANSLATOR_FALLBACK_MODELS
)
# More room prevents a thinking model from truncating structured review JSON after spending tokens on reasoning.
llm_verifier = _omni_llm(VERIFIER_MODEL, temperature=0.0, max_tokens=VERIFIER_MAX_TOKENS)
REPAIRER_MAX_TOKENS = max(2048, int(os.getenv("OMNIROUTE_REPAIRER_MAX_TOKENS", "6000")))
llm_repairer = _omni_llm(REPAIRER_MODEL, temperature=0.15, max_tokens=REPAIRER_MAX_TOKENS)

# -----------------------------------------------------------------------
# 출력 / 로그
# -----------------------------------------------------------------------
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR") or str(PROJECT_ROOT / "output_files"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

# -----------------------------------------------------------------------
# 발행 대상 — PUBLISH_TARGETS JSON 배열로 대상 저장소를 확장 가능하게 설정
# -----------------------------------------------------------------------
import json

def _load_publish_targets() -> list[dict]:
    raw = os.getenv("PUBLISH_TARGETS", "").strip()
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "PUBLISH_TARGETS는 JSON 배열이어야 합니다. .env.example의 형식을 확인해주세요."
        ) from exc
    if not isinstance(items, list):
        raise ValueError("PUBLISH_TARGETS 최상위 값은 JSON 배열이어야 합니다.")

    targets = []
    names = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"PUBLISH_TARGETS[{index}]는 객체여야 합니다.")
        name = str(item.get("name", f"target-{index + 1}")).strip()
        repo_raw = str(item.get("repo_path", "")).strip()
        posts_dir = str(item.get("posts_dir", "")).strip()
        if not repo_raw or not posts_dir:
            raise ValueError(
                f"PUBLISH_TARGETS[{index}]에는 repo_path와 posts_dir가 필요합니다."
            )
        if name in names:
            raise ValueError(f"PUBLISH_TARGETS에 중복된 name이 있습니다: {name}")
        names.add(name)

        en_posts_raw = str(item.get("en_posts_dir", "")).strip()
        relative_paths = {
            "posts_dir": posts_dir,
            "images_dir": str(item.get("images_dir", "public/blogs")).strip(),
        }
        if en_posts_raw:
            relative_paths["en_posts_dir"] = en_posts_raw
        for key, value in relative_paths.items():
            path = Path(value)
            if not value or path.is_absolute() or ".." in path.parts:
                raise ValueError(
                    f"PUBLISH_TARGETS[{index}].{key}는 저장소 내부의 상대 경로여야 합니다."
                )

        image_url_prefix = str(item.get("image_url_prefix", "/blogs")).strip()
        if image_url_prefix and not image_url_prefix.startswith("/"):
            raise ValueError(
                f"PUBLISH_TARGETS[{index}].image_url_prefix는 /로 시작해야 합니다."
            )
        targets.append({
            "name": name,
            "repo_path": Path(repo_raw).expanduser(),
            "posts_dir": Path(relative_paths["posts_dir"]),
            "en_posts_dir": Path(relative_paths["en_posts_dir"]) if en_posts_raw else None,
            "category_subdirs": bool(item.get("category_subdirs", False)),
            "images_dir": Path(relative_paths["images_dir"]),
            "image_url_prefix": image_url_prefix.rstrip("/"),
            "branch": str(item.get("branch", os.getenv("GIT_BRANCH", "main"))).strip() or "main",
        })
    return targets


def select_publish_targets(
    targets: list[dict],
    selection: str | None = None,
) -> list[dict]:
    """Select configured publish repositories; default to the primary baejoon blog only."""
    if not targets:
        return []
    raw = (selection if selection is not None else os.getenv("PUBLISH_TARGET_NAMES", "baejoon")).strip()
    raw = raw or "baejoon"
    if raw == "*":
        return list(targets)

    requested = {name.strip().casefold() for name in re.split(r"[,;]", raw) if name.strip()}
    available = {str(item.get("name") or "").casefold() for item in targets}
    missing = sorted(requested - available)
    if missing:
        raise ValueError(
            "PUBLISH_TARGET_NAMES에 설정한 발행 대상이 PUBLISH_TARGETS에 없습니다: "
            + ", ".join(missing)
        )
    return [
        item for item in targets
        if str(item.get("name") or "").casefold() in requested
    ]


PUBLISH_TARGETS = select_publish_targets(_load_publish_targets())
ALLOW_REBASE_ON_DIVERGENCE = (
    os.getenv("ALLOW_REBASE_ON_DIVERGENCE", "false").strip().casefold()
    in {"1", "true", "yes", "on"}
)

# true면 각 대상 레포에 commit 후 push. Vercel이 GitHub push를 감지해 배포합니다.
AUTO_PUSH = os.getenv("AUTO_PUSH", "false").strip().lower() in ("1", "true", "yes")

# 다른 사람의 자료/이미지에 의존한 노트는 허가 전 자동 발행하지 않음
HOLD_THIRD_PARTY = os.getenv("HOLD_THIRD_PARTY", "true").strip().lower() in ("1", "true", "yes")

if __name__ == "__main__":
    print(f"OmniRoute base_url = {OMNIROUTE_BASE_URL}")
    print(f"writer   -> {llm_writer.model}")
    print(f"verifier -> {llm_verifier.model}")
    print(f"output   -> {OUTPUT_DIR}")
    print(f"publish targets -> {[target['name'] for target in PUBLISH_TARGETS]}")
    print(f"auto push -> {AUTO_PUSH}")
