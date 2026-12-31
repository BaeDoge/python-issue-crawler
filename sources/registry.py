"""
소스 레지스트리 — 트러블슈팅 / 알고리즘 두 주제의 소재 설정
========================================================
여기 값만 바꾸면 후보 풀이 바로 반영됩니다.
"""

# ---------------------------------------------------------------------
# 트러블슈팅 — 파이썬/라이브러리에서 흔하게 만나는 에러
# ---------------------------------------------------------------------
# 이 목록에서 무작위로 몇 개를 골라 StackOverflow에서 "채택 답변이 있고 추천 수가 높은"
# 질문을 찾습니다. 흔하고 답이 분명한 에러만 다루려고 직접 큐레이션한 시드입니다.
# 에러 메시지(영어)나 "라이브러리명 + 증상"을 자유롭게 추가/삭제하세요.
TROUBLESHOOTING_SEEDS = [
    "ModuleNotFoundError: No module named",
    "ImportError: cannot import name",
    "ImportError: attempted relative import with no known parent package",
    "IndentationError: unexpected indent",
    "SyntaxError: invalid syntax",
    "TypeError: 'NoneType' object is not subscriptable",
    "TypeError: unhashable type",
    "TypeError: can only concatenate str (not \"int\") to str",
    "TypeError: missing 1 required positional argument",
    "TypeError: object is not callable",
    "IndexError: list index out of range",
    "KeyError",
    "AttributeError: 'NoneType' object has no attribute",
    "UnboundLocalError: local variable referenced before assignment",
    "NameError: name is not defined",
    "ValueError: invalid literal for int() with base 10",
    "ValueError: too many values to unpack",
    "ValueError: The truth value of an array with more than one element is ambiguous",
    "FileNotFoundError: [Errno 2] No such file or directory",
    "PermissionError: [Errno 13] Permission denied",
    "UnicodeDecodeError: 'utf-8' codec can't decode byte",
    "UnicodeDecodeError: 'cp949' codec can't decode byte",
    "UnicodeEncodeError: 'cp949' codec can't encode character",
    "RecursionError: maximum recursion depth exceeded",
    "RuntimeError: dictionary changed size during iteration",
    "json.decoder.JSONDecodeError: Expecting value",
    "pip externally-managed-environment",
    "pip is not recognized as an internal or external command",
    "SSL: CERTIFICATE_VERIFY_FAILED",
    "requests.exceptions.ConnectionError",
    "pandas SettingWithCopyWarning",
    "pandas KeyError column not in index",
    "numpy shapes not aligned",
    "matplotlib Korean font glyph missing",
    "venv activate disabled running scripts is disabled on this system",
    "RuntimeError: asyncio.run cannot be called from a running event loop",
    "RuntimeError: Event loop is closed",
    "TypeError: object NoneType can't be used in await expression",
    "RuntimeError: This event loop is already running",
    "requests.exceptions.ReadTimeout",
    "requests.exceptions.SSLError",
    "urllib3.exceptions.MaxRetryError",
    "aiohttp ClientSession is closed",
    "asyncio Task was destroyed but it is pending",
    "pandas DataFrame columns overlap but no suffix specified",
    "pandas cannot reindex on an axis with duplicate labels",
    "pandas SettingWithCopyError",
    "numpy operands could not be broadcast together",
    "numpy module has no attribute",
    "torch CUDA out of memory",
    "torch RuntimeError expected scalar type",
    "torch tensor size mismatch",
    "tensorflow input shape incompatible",
    "tensorflow resource exhausted",
    "sklearn feature names mismatch",
    "sklearn Found input variables with inconsistent numbers of samples",
    "matplotlib RuntimeError main thread is not in main loop",
    "opencv cv2 imread returns None",
    "PIL UnidentifiedImageError",
    "FastAPI response validation error",
    "FastAPI Form data requires python-multipart",
    "Django ImproperlyConfigured settings",
    "Django AppRegistryNotReady",
    "SQLAlchemy detached instance",
    "SQLAlchemy QueuePool limit overflow",
    "sqlite database is locked",
    "psycopg2 UndefinedColumn",
    "pydantic ValidationError field required",
    "pydantic model_type validation error",
    "ModuleNotFoundError: No module named cv2",
    "ModuleNotFoundError: No module named torch",
    "Circular import cannot import name",
    "multiprocessing pickle AttributeError",
    "TypeError cannot pickle local object",
    "RuntimeError maximum recursion depth exceeded in comparison",
    "json.decoder JSONDecodeError Extra data",
    "UnicodeDecodeError invalid continuation byte",
    "LookupError unknown encoding",
    "zipfile BadZipFile File is not a zip file",
    "subprocess CalledProcessError returned non-zero exit status",
    "subprocess FileNotFoundError executable",
    "pip dependency resolver conflicts",
    "pip ResolutionImpossible",
    "ModuleNotFoundError distutils",
    "ImportError libstdc++ shared object file not found",
    "OSError [Errno 28] No space left on device",
    "PermissionError WinError 5 Access is denied",
    "FileNotFoundError Windows path backslash",
    "ConnectionError name or service not known",
    "TimeoutError operation timed out",
    "RuntimeWarning coroutine was never awaited",
    "KeyError 'id' dictionary",
    "AttributeError object has no attribute",
]

# StackOverflow 필터 — 추천 수 하한(흔하고 검증된 Q&A만), 파이썬2 글 제외
TROUBLESHOOTING_MIN_SCORE = 20
TROUBLESHOOTING_EXCLUDED_TAGS = "python-2.7;python-2.x;python-2.6"
# 시드 몇 개를 뽑아 후보를 만들지 / 시드당 몇 건을 가져올지
TROUBLESHOOTING_SEEDS_PER_RUN = 4  # 엄격한 시드 검색 수
TROUBLESHOOTING_MAX_SEED_QUERIES = 18  # 시드 검색을 넓히고 후보 부족분은 전체 질문 검색으로 보충
TROUBLESHOOTING_TARGET_CANDIDATES = 36  # 기존 승인 소재를 제외한 Scout 후보 목표
TROUBLESHOOTING_BROAD_PAGESIZE = 100  # Stack Exchange API 최대 페이지 크기
TROUBLESHOOTING_BROAD_MIN_SCORE = 5  # 전체 검색의 최소 추천 점수
TROUBLESHOOTING_BROAD_LANES = ("votes", "activity", "creation")
TROUBLESHOOTING_PER_SEED = 6

# Stack Overflow 후보가 부족할 때 해결 상태가 명확한 GitHub closed issue를 보조 후보로 사용합니다.
# comments/reactions 기준과 트러블슈팅 적합성 검사를 통과한 후보만 추가하며,
# 세부 해결 내용이 충분하지 않으면 기존 Writer/Verifier 단계에서 발행을 보류합니다.
TROUBLESHOOTING_USE_GITHUB = True
TROUBLESHOOTING_GITHUB_QUERY = "error+in:title+type:issue+is:closed+comments:3..150+reactions:>3"
TROUBLESHOOTING_GITHUB_MAX_CANDIDATES = 8
TROUBLESHOOTING_MAX_AGE_YEARS = 4   # GitHub 후보의 검색 기간

# ---------------------------------------------------------------------
# 한국어 블로그(티스토리/velog) 참고 — 선택한 에러에 대한 한국어 설명·스크린샷을 보조로 가져옴
# ---------------------------------------------------------------------
BLOG_DOMAINS = ["tistory.com", "velog.io"]
# 한 주제당 최대 참고 문서 수와 검색 결과 확인 범위
BLOG_MAX_ARTICLES = 3
BLOG_SEARCH_RESULTS = 18

# ---------------------------------------------------------------------
# 알고리즘 — LeetCode. 난이도는 "EASY","MEDIUM","HARD" 중 골라서 리스트로.
# ---------------------------------------------------------------------
ALGORITHM_DIFFICULTY = ["EASY", "MEDIUM"]

# LeetCode GraphQL 호출이 실패했을 때(차단, 네트워크 문제 등) 쓸 폴백 풀.
# titleSlug(URL의 마지막 부분, 예: leetcode.com/problems/two-sum/ -> "two-sum")를
# 자유롭게 추가/삭제하면 됩니다.
ALGORITHM_FALLBACK_SLUGS = [
    "two-sum", "valid-parentheses", "merge-two-sorted-lists",
    "best-time-to-buy-and-sell-stock", "maximum-subarray",
    "climbing-stairs", "symmetric-tree", "maximum-depth-of-binary-tree",
    "single-number", "majority-element", "reverse-linked-list",
    "contains-duplicate", "invert-binary-tree", "valid-anagram",
    "binary-search", "flood-fill", "linked-list-cycle",
    "middle-of-the-linked-list", "move-zeroes", "two-city-scheduling",
    "group-anagrams", "product-of-array-except-self",
    "longest-substring-without-repeating-characters",
    "3sum", "container-with-most-water", "search-in-rotated-sorted-array",
    "merge-sorted-array", "remove-duplicates-from-sorted-array", "remove-element",
    "find-the-index-of-the-first-occurrence-in-a-string", "search-insert-position",
    "plus-one", "sqrtx", "powx-n", "reverse-integer", "palindrome-number",
    "roman-to-integer", "longest-common-prefix", "3sum-closest",
    "combination-sum", "subsets", "permutations", "rotate-image",
    "spiral-matrix", "set-matrix-zeroes", "search-a-2d-matrix", "sort-colors",
    "subarray-sum-equals-k", "top-k-frequent-elements", "kth-largest-element-in-an-array",
    "daily-temperatures", "next-greater-element-i", "min-stack",
    "implement-queue-using-stacks", "binary-tree-inorder-traversal", "same-tree",
    "path-sum", "balanced-binary-tree", "diameter-of-binary-tree",
    "number-of-islands", "rotting-oranges", "course-schedule", "coin-change",
    "house-robber", "unique-paths", "longest-palindromic-substring",
    "word-break", "decode-ways", "partition-equal-subset-sum",
    "find-minimum-in-rotated-sorted-array", "koko-eating-bananas",
    "minimum-size-subarray-sum", "subsets-ii",
]


# ---------------------------------------------------------------------
# 다중 기술 스택 트러블슈팅 — Python 외 분야도 순환 탐색
# ---------------------------------------------------------------------
# Stack Exchange의 실제 태그를 한 번에 하나씩 검색한다. 프로필/태그 순서는
# state/troubleshooting_discovery_state.json에 저장되어 실행할 때마다 다음 분야로 이동한다.
TROUBLESHOOTING_TECH_TAG_PROFILES = {
    "웹·프런트엔드": ("javascript", "typescript", "reactjs", "next.js", "vue.js"),
    "백엔드·언어": ("java", "spring-boot", "node.js", "go", "rust", "c#"),
    "인프라·운영": ("docker", "kubernetes", "linux", "nginx", "git"),
    "데이터베이스": ("postgresql", "mysql", "redis", "mongodb", "elasticsearch"),
    "네트워크·보안": ("http", "ssl", "oauth-2.0", "cors", "tcp"),
    "클라우드·자동화": ("amazon-web-services", "azure", "google-cloud-platform", "terraform", "github-actions"),
    "AI·데이터": ("pytorch", "tensorflow", "machine-learning", "scikit-learn", "numpy"),
}
TROUBLESHOOTING_TECH_PROFILES_PER_RUN = 4
TROUBLESHOOTING_TECH_CANDIDATES_PER_TAG = 6
