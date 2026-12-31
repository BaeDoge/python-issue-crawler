# Python Issue Crawler

[한국어 문서](README.ko.md)

Python Issue Crawler is a content pipeline for researching, drafting, validating, translating, and publishing technical articles. It supports troubleshooting notes, algorithm solutions, GitHub open-source reviews, and academic paper reviews.

## Features

- Separate pipelines for troubleshooting, algorithms, open-source projects, and paper reviews.
- Review new candidates against published articles and prior drafts before approving one topic for generation.
- Source collection from technical Q&A sites, GitHub, LeetCode, OpenAlex, arXiv, and configured web sources.
- Bounded retries for transient network failures and upstream rate limits, so temporary outages are reported separately from empty search results.
- An arXiv fallback for paper discovery when OpenAlex is unavailable, with unavailable citation and affiliation metrics kept explicitly unknown.
- A GitHub Contents API fallback when raw source-file downloads are unavailable.
- Role-based LLM workflow for topic selection, writing, reviewing, translation, and optional repair through an OpenAI-compatible endpoint such as OmniRoute.
- Shared evidence bundles so the writer and reviewer can evaluate the same collected source material.
- Structural MDX validation, code-block checks, source tracking, and duplicate-topic detection.
- Language-aware troubleshooting code checks, including technology-specific code, command, and configuration blocks.
- Per-draft review and translation diagnostics, plus timestamped JSON reports for each generation batch.
- Retry progression based on changed draft content and validation issues; repeated identical failures are stopped instead of retried indefinitely.
- Runtime execution checks for algorithm solutions and consistency checks for troubleshooting reproductions and fixes.
- Optional visual review for sourced images. Images are omitted when a configured vision model cannot approve them.
- Korean and English MDX output with matching slugs.
- Configurable Git publishing to one or more repositories.
- Backlog maintenance, publication status reports, and local draft quarantine/recovery.
- Daily scheduled maintenance and content generation.

## Workflow

![Article generation and publishing workflow](docs/diagrams/article-publishing-pipeline.svg)

## Requirements

- Python 3.11 or later
- uv
- An OpenAI-compatible LLM endpoint and API key (OmniRoute is supported)
- Network access for the selected research sources
- A local clone and Git credentials for each publication target

## Installation

Clone the repository and install its dependencies:

~~~bash
git clone https://github.com/BaeDoge/python-issue-crawler.git
cd python-issue-crawler
uv sync
~~~

Create a local environment file:

~~~bash
cp .env.example .env
~~~

On Windows Command Prompt:

~~~bat
copy .env.example .env
~~~

At minimum, configure the LLM endpoint and key:

~~~dotenv
OMNIROUTE_BASE_URL=http://127.0.0.1:20128/v1
OMNIROUTE_API_KEY=your_api_key
~~~

Optional model IDs can be set separately for Scout, Writer, Verifier, Translator, and Repairer. See .env.example for the complete configuration.

Set `BACKLOG_MAX_PER_RUN` to control how many existing drafts are translated or maintained in one run (default: 1). Set `CREW_VERBOSE=false` to hide long prompts and intermediate agent output. With `DETAILED_LOGS=false`, the console shows progress and a compact result summary while detailed validation issues and model metadata remain in JSON logs; set it to `true` only when debugging. GitHub HTTPS certificate verification is enabled by default (`GITHUB_SSL_VERIFY=true`). For corporate TLS inspection, configure `REQUESTS_CA_BUNDLE` or `SSL_CERT_FILE` instead of disabling verification.

## Configure publication targets

PUBLISH_TARGETS is a JSON array in .env. Each entry identifies a local Git clone and the paths used for Korean articles, English articles, images, and the target branch.

Example for a Next.js content repository:

~~~json
[
  {
    "name": "baejoon",
    "repo_path": "C:/path/to/nextjs-tech-blog",
    "posts_dir": "content",
    "en_posts_dir": "content/en",
    "category_subdirs": true,
    "images_dir": "public/blogs",
    "image_url_prefix": "/blogs",
    "branch": "main"
  }
]
~~~

When category_subdirs is true, articles are written below category folders such as troubleshooting, algorithm, paper, and opensource. The English edition uses the same slug under the configured English directory.

Recommended first-run settings:

~~~dotenv
AUTO_PUSH=false
HOLD_THIRD_PARTY=true
~~~

With AUTO_PUSH disabled, generated articles remain local for review. Enable automatic pushes only after confirming the target paths, branch, and publication workflow. HOLD_THIRD_PARTY keeps articles that rely on third-party materials from being published automatically until their rights have been reviewed.

## Run

Open the interactive menu:

~~~bash
uv run engine.py
~~~

The interactive menu asks how many new articles to create and where to publish them: all configured repositories, one selected repository, or local-only output. From the command line, use `--count` and `--publish-target`; omitting `--publish-target` preserves the default behavior of publishing to every configured target.

Create articles from the command line:

~~~bash
# One troubleshooting article
uv run engine.py --topic troubleshooting

# One algorithm article
uv run engine.py --topic algorithm

# One article for each of the two topics
uv run engine.py --topic both

# One article for every registered topic
uv run engine.py --topic all

# Three articles for the selected topic
uv run engine.py --topic algorithm --count 3

# Publish only to one configured target (use its PUBLISH_TARGETS name)
uv run engine.py --topic algorithm --count 2 --publish-target baejoon

# Generate locally without publishing
uv run engine.py --topic both --no-publish
~~~

The open-source workflow supports candidate discovery before article generation:

~~~bash
uv run engine.py --discover-opensource
~~~

All topic types also support a candidate review flow. It gathers new topics, removes known duplicates, shows similar existing articles and source details, then sends only the explicitly approved candidate into the existing writing and review pipeline.

~~~bash
# Choose a topic interactively
uv run engine.py --review-candidates

# Review candidates for a specific topic
uv run engine.py --review-candidates troubleshooting
uv run engine.py --review-candidates algorithm
~~~

Connection diagnostics:

~~~bash
uv run engine.py --diagnose
uv run engine.py --llm-diagnose
~~~

## Review and publication management

The pipeline includes commands for checking and maintaining existing drafts:

~~~bash
# Check local drafts and configured publication repositories
uv run engine.py --status

# Fetch the latest remote branch state before checking
uv run engine.py --status --status-refresh

# Translate reviewed Korean drafts that still need an English edition
uv run engine.py --translate-pending

# Publish drafts that already passed review and have a current English edition
uv run engine.py --publish-ready

# Re-review and maintain accumulated drafts
uv run engine.py --maintenance

# Preview local cleanup candidates without moving files
uv run engine.py --cleanup-preview

# Open the cleanup and recovery menu
uv run engine.py --cleanup

# Process at most four drafts in one maintenance run (overrides the .env default)
uv run engine.py --maintenance --backlog-limit 4

# Retry only drafts marked failed or held in an earlier maintenance run
uv run engine.py --retry-failed --backlog-limit 40
~~~

The status report compares local drafts with files on configured remote branches. It does not verify that a downstream Vercel deployment has completed.

## Scheduling

Run the daily scheduler:

~~~bash
uv run scheduler.py
~~~

The default schedule is 09:00 local machine time. It creates one new article per day, rotating through troubleshooting, algorithm, open-source, and paper-review topics. Set SCHEDULE_TOPICS in .env to choose a smaller rotation list. The separate batch.py command defaults to one troubleshooting and one algorithm article per run; pass explicit counts when a larger local batch is needed. The scheduler performs backlog maintenance before generating that day's article.

## Quality and source handling

- Troubleshooting candidates must describe an observable error, failed operation, unexpected result, or concrete performance/resource problem.
- Algorithm solutions include structured test cases and are executed in isolated Python child processes with timeouts and restricted imports.
- Troubleshooting checks compare the reported problem, reproduction, cause, and correction.
- The writer and reviewer receive a shared evidence bundle with source metadata and content hashes.
- English translation checks preserve technical identifiers, code, versions, exception names, and command-line options.
- Translation integrity checks also preserve technical anchors and the original MDX component structure and emphasis, while allowing explanatory Korean labels in inline pseudocode where appropriate.
- Optional image review requires a vision-capable model. If it is unavailable or the review is inconclusive, the article is produced without the image.
- Paper reviews prefer OpenAlex metadata and abstracts, supplement smaller candidate pools with recent arXiv records, and use accessible arXiv or publisher pages for additional content. When the arXiv fallback is used, citation and affiliation metadata remain unknown rather than being inferred. Full PDF parsing is not part of the current pipeline.

Automated checks reduce common formatting and consistency errors, but generated articles should still be reviewed before publication.

Generation summaries keep separate counts for review failures, incomplete or blocked publication, translation failures, and third-party rights holds. Detailed diagnostics retain the review findings and translation route/model information so an unsuccessful run can be investigated without relying only on terminal output.

## Output and repository state

- Local MDX drafts and metadata are written under output_files/.
- Generated logs and reports are written under logs/.
- Published-content and attempt history are stored under state/.
- Approved article images are copied to the configured image directory in the target repository.

The state history files are intentionally version-controlled so topic deduplication can be shared between development environments. Local drafts, logs, credentials, caches, and temporary artifacts should remain untracked.

## Security

- Keep .env, API keys, Git credentials, and local repository paths out of commits.
- Use HTTPS certificate verification for external GitHub requests. If a company network uses TLS inspection, configure the trusted corporate CA certificate rather than disabling verification.
- Do not put private source documents or customer data into external LLM prompts.
- Review source attribution and usage rights before publishing third-party text or images.
- Use a dedicated Git credential with access limited to the publication repositories.

## Repository layout

~~~text
engine.py, batch.py, scheduler.py     Entry points, CLI, and workflow orchestration
topics/                              Topic-specific discovery, writing, and translation
sources/                             Source adapters, shared HTTP, and evidence bundles
verify/                              Content, MDX, code, consistency, and safety checks
output/                              Korean and English MDX rendering
publish/                             Git publication and pending-commit deployment
state/                               Versioned topic and attempt history
tests/                               Regression tests for pipeline behaviour
~~~

## Code map and regression checks

The pipeline is divided by responsibility: source adapters collect evidence, topic modules define each article type, shared topic orchestration runs the writer/reviewer loop, validators enforce publication gates, and the output/publish layers create and deliver MDX files. Keep new source-specific parsing in `sources/`, article-type rules in `topics/`, and reusable quality checks in `verify/`; avoid adding another parallel implementation when a shared helper already exists.

Run the focused source and rendering regression tests after changing those boundaries:

~~~bash
uv run python tests/test_note_sources.py
uv run python tests/test_research_source_resilience.py
uv run python tests/test_candidate_review.py
~~~

The pull-request workflow runs the broader regression suite, including retry progression, candidate review, MDX validation, algorithm execution, translation integrity, and publication behaviour. A passing test suite is still not a substitute for reviewing generated content before publication.

## License

This repository currently has no `LICENSE` file. Reuse and redistribution terms are therefore not explicitly granted by a repository license; contact the repository owner before reusing code or generated content.
