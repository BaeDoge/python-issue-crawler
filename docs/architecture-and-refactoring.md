# Pipeline architecture and safe refactoring notes

## Current responsibilities

| Area | Responsibility |
| --- | --- |
| \`engine.py\`, \`batch.py\`, \`scheduler.py\` | CLI entry points, command selection, and run orchestration |
| \`topics/\` | Topic-specific candidate discovery, prompts, context building, and translation |
| \`topics/_common.py\` | Shared topic execution, evidence hand-off, writing/review progression, and rendering orchestration |
| \`sources/\` | External source adapters, shared HTTP requests, and evidence bundles |
| \`verify/\` | Deterministic content, code, MDX, translation, safety, and readability checks |
| \`output/\` | Korean and English MDX serialization and approved-image handling |
| \`publish/\` | Local repository updates, Git checks, and publication |
| \`history.py\`, \`state/\` | Topic deduplication and attempt/cooldown history |

## Changes consolidated in this refactoring

- Korean and English note frontmatter now use one serializer, so dates, quoting, tags, and optional metadata follow the same implementation.
- Source citation rendering now has one language-aware implementation. The former English helper remains as a compatibility wrapper while the renderer uses the shared helper directly.
- The citation rendering regression test is now part of the pull-request workflow rather than being an unexecuted standalone test.
- README guidance now describes bounded network retries, the OpenAlex-to-arXiv fallback, and the GitHub Contents API fallback, and explains the main module boundaries.
- The repository has no \`LICENSE\` file. Documentation now states that no repository license has been granted instead of pointing to a missing file.

## Behaviour-preservation rules

1. Keep publication gates intact: failed Korean review, failed English translation, and unresolved third-party rights must continue to block automatic publishing.
2. Preserve state/history semantics. A failed source attempt can be cooled down without being treated as a successful article.
3. Preserve source attribution and language-specific wording in rendered MDX.
4. Keep provider outages distinct from an actually empty candidate pool.
5. Run focused regression tests for every extracted helper, then rely on the full PR workflow before merging.

## Follow-up candidates (not changed here)

- \`engine.py\` and \`topics/_common.py\` are large orchestration modules. Their responsibilities can be extracted into command handlers and pipeline-stage modules, but only after each command and stage has characterization tests covering its current side effects, exit codes, state updates, and publish decisions.
- \`verify/quality.py\` contains the review/refinement loop. Separate pure parsing, comparison, and reporting helpers only where the current retry progression and LLM call order can be proven unchanged.
- Avoid a broad import or directory reorganisation in the same change as a behavioural fix. Use small, independently testable extractions so regressions can be bisected and rolled back.
