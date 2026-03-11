# Comment Analysis Feature - Full Product and Execution Document

## 1) Document Meta
- Feature name: `comment_analysis`
- Parent app: `youtube_helper`
- Proposed mount path: `/features/comment-analysis/`
- Date: 2026-02-24
- Status: Planning ready for implementation

## 2) Purpose and Product Vision
`comment_analysis` helps a YouTuber understand audience feedback without manually reading every comment.  
The feature should convert raw comments into:
- audience sentiment,
- recurring themes,
- concrete requests/questions,
- prioritized comments worth replying to,
- action items for the next video.

## 3) Primary Users
- Channel owner (solo creator)
- Channel editor/content strategist
- Community manager

## 4) Jobs To Be Done
- "Tell me what people liked and disliked in this video."
- "Show me what viewers are confused about."
- "Show me what video they want next."
- "Show me which comments I should reply to first."
- "Compare comment quality between recent videos."

## 5) Problem Statements
- Comment volume grows quickly; manual review does not scale.
- Important feedback is buried in noise/spam/short comments.
- Creators do not have a structured way to identify trends.
- Reply prioritization is ad-hoc and inconsistent.

## 6) Goals and Non-Goals
### Goals
- Reduce comment-reading time by at least 50%.
- Provide usable insights within 30 seconds after sync/analysis for a single video.
- Produce actionable audience intelligence for content planning.
- Support per-video and multi-video analysis.

### Non-Goals (MVP)
- Competitor channel analysis.
- Predictive growth forecasting.
- Full multilingual semantic parity at launch.
- Auto-posting replies to YouTube (draft suggestions only).

## 7) Success Metrics (KPIs)
- Insight latency:
  - Time from "Run analysis" to dashboard ready.
- Usefulness score:
  - Creator rating for summary usefulness (1-5).
- Actionability:
  - % of videos where at least one action item is generated.
- Engagement impact:
  - Reply rate improvement on high-priority comments.
- Reliability:
  - Analysis job success rate.

## 8) Feature Scope
### MVP (Phase 1)
- Select one or more videos from channel.
- Sync top-level comments + replies.
- Classify sentiment and audience intent.
- Extract themes, top questions, and top requests.
- Show "priority comments to reply."
- Provide export (CSV and JSON).

### Phase 2
- Cross-video trend view (time series).
- Weekly digest report.
- Stronger spam/toxicity handling.
- Better multilingual handling.

### Phase 3
- Viewer cohort insights (new vs returning commenters, frequent commenters).
- "Next video idea score" from comment demand.
- Smart alerts (sudden negative spikes or repeated confusion themes).

## 9) Creator-Centric Feature Details
### 9.1 Dashboard Overview
- Total comments analyzed.
- Sentiment distribution:
  - positive, neutral, negative.
- Intent distribution:
  - praise, question, request, complaint, confusion, spam.
- Top 5 themes.
- Top 5 audience questions.
- Top 5 audience requests.
- "What to improve next" action panel.

### 9.2 Video-Level Deep Dive
- Filter by one video.
- Analyze first 24h / 7d / 30d windows.
- Show representative comments per theme/intent.

### 9.3 Cross-Video Comparison
- Compare selected videos on:
  - sentiment mix,
  - question volume,
  - complaint ratio,
  - request density.

### 9.4 Reply Assistant
- Priority score per comment.
- Suggested reply draft (tone: helpful, concise, creator voice).
- Track state:
  - pending, reviewed, replied.

### 9.5 Filters and Search
- Filters:
  - date range,
  - video,
  - sentiment,
  - intent,
  - minimum likes,
  - include/exclude spam.
- Full-text search within comment body.

### 9.6 Reporting and Export
- Export raw analyzed rows.
- Export summary report.
- Download formats:
  - CSV, JSON.

## 10) Functional Requirements
### FR-1: Video selection
- User can choose one or more uploaded channel videos.

### FR-2: Comment sync
- System fetches comments with pagination.
- Incremental sync supported by timestamp/bookmark.
- Duplicate-safe by `comment_id`.

### FR-3: Preprocessing
- Normalize text (trim, URL placeholder, emoji handling, whitespace cleanup).
- Language detection flag.

### FR-4: Classification
- Sentiment label + confidence.
- Intent label + confidence.

### FR-5: Theme extraction
- Cluster comments into semantic themes.
- Return top keywords and representative comments.

### FR-6: Question/request mining
- Detect direct audience questions.
- Detect explicit request statements:
  - "make part 2", "compare X vs Y", "tutorial on Z", etc.

### FR-7: Action item synthesis
- Create concise recommendations:
  - "Fix audio levels"
  - "Add timestamps"
  - "Clarify setup step"

### FR-8: Priority queue
- Rank comments by response priority.

### FR-9: UI refresh and job states
- Idle, running, completed, error states.
- Polling endpoint for live status.

### FR-10: Export
- CSV/JSON download for selected scope and filters.

## 11) Non-Functional Requirements
- Reliability:
  - Job retry with exponential backoff.
- Performance:
  - Support at least 5,000 comments per run in MVP target.
- Observability:
  - Structured logs for sync and analysis jobs.
- Security:
  - Respect YouTube OAuth scope and local credential storage pattern.
- Maintainability:
  - Follow existing feature modular architecture.

## 12) Proposed Architecture in This Repo
### 12.1 Parent app integration
- Add feature registration in:
  - `youtube_helper/features/registry.py`
- Add feature manifest module:
  - `youtube_helper/features/comment_analysis.py`

### 12.2 New feature package
- `yt_comment_analysis/main.py`
- `yt_comment_analysis/api/router.py`
- `yt_comment_analysis/api/routes/web.py`
- `yt_comment_analysis/core/config.py`
- `yt_comment_analysis/core/logging.py`
- `yt_comment_analysis/models/comment.py`
- `yt_comment_analysis/models/analysis.py`
- `yt_comment_analysis/repositories/comment_repository.py`
- `yt_comment_analysis/services/youtube_comments_service.py`
- `yt_comment_analysis/services/comment_analysis_service.py`
- `yt_comment_analysis/services/report_service.py`
- `yt_comment_analysis/workers/analysis_workers.py`
- `templates/comment_analysis.html`

### 12.3 Reuse from existing uploader feature
- OAuth credential path conventions.
- Session/cookie workflow style.
- Background worker pattern.
- Status polling approach.

## 13) Data Model (Initial)
### 13.1 `comments`
- `comment_id` (PK)
- `video_id`
- `parent_comment_id` (nullable)
- `author_channel_id` (nullable)
- `author_display_name`
- `text_original`
- `published_at`
- `updated_at`
- `like_count`
- `reply_count`
- `is_reply`
- `language_code` (nullable)
- `synced_at`

### 13.2 `comment_analysis`
- `comment_id` (PK/FK)
- `video_id`
- `sentiment_label`
- `sentiment_confidence`
- `intent_label`
- `intent_confidence`
- `theme_label` (nullable)
- `priority_score`
- `spam_score` (nullable)
- `toxicity_score` (nullable)
- `analysis_model`
- `analyzed_at`

### 13.3 `analysis_runs`
- `run_id` (PK)
- `scope_type` (`video` | `channel_selection`)
- `scope_value`
- `status`
- `started_at`
- `completed_at` (nullable)
- `error_message` (nullable)
- `total_comments`
- `processed_comments`

### 13.4 `reply_suggestions`
- `comment_id` (PK/FK)
- `suggested_reply_text`
- `tone_profile`
- `status` (`pending` | `reviewed` | `replied`)
- `generated_at`

## 14) Analysis Logic (MVP Heuristics + LLM)
### 14.1 Sentiment
- First pass: rule/lightweight model.
- Optional LLM verification for ambiguous comments.

### 14.2 Intent taxonomy
- `praise`
- `question`
- `request`
- `complaint`
- `confusion`
- `spam`

### 14.3 Priority score formula (initial)
- Base weights:
  - complaint/confusion/question higher.
- Boosters:
  - higher like count,
  - creator mention,
  - detailed feedback length.
- Penalties:
  - spam probability,
  - very short low-information comments.

### 14.4 Theme extraction
- Embedding or keyword clustering.
- Group into top `N` themes with representative examples.

### 14.5 Action synthesis
- LLM summarizes:
  - strengths,
  - weaknesses,
  - audience asks,
  - next-video opportunities.

## 15) API Contract (Draft)
### 15.1 Web routes
- `GET /features/comment-analysis/`
- `GET /features/comment-analysis/status`

### 15.2 Sync and analysis
- `POST /features/comment-analysis/sync-comments`
- `POST /features/comment-analysis/run-analysis`

### 15.3 Data retrieval
- `GET /features/comment-analysis/insights`
- `GET /features/comment-analysis/comments`
- `GET /features/comment-analysis/themes`
- `GET /features/comment-analysis/questions`
- `GET /features/comment-analysis/requests`
- `GET /features/comment-analysis/priority-comments`

### 15.4 Reply suggestions
- `POST /features/comment-analysis/generate-replies`
- `POST /features/comment-analysis/mark-reply-status`

### 15.5 Export
- `GET /features/comment-analysis/export.csv`
- `GET /features/comment-analysis/export.json`

## 16) UI/UX Plan
### 16.1 Main page sections
- Configuration + sync controls.
- Scope selector (video/date).
- KPI cards.
- Sentiment and intent charts.
- Theme list.
- Questions and requests panels.
- Priority comments panel with reply drafts.
- Export panel.

### 16.2 Interaction design
- Async jobs for sync/analysis.
- Auto-poll status every 2 seconds.
- Show run duration and progress.
- Preserve filters in query params.

### 16.3 Empty and error states
- No videos found.
- No comments synced.
- API quota/rate-limit errors.
- Partial analysis failure with fallback summaries.

## 17) Configuration and Env Variables (Planned)
- `COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN=5000`
- `COMMENT_ANALYSIS_DEFAULT_LOOKBACK_DAYS=30`
- `COMMENT_ANALYSIS_ENABLE_REPLY_DRAFTS=true`
- `COMMENT_ANALYSIS_SUMMARY_MODEL=<openrouter-model>`
- `COMMENT_ANALYSIS_INTENT_MODEL=<openrouter-model>`
- `COMMENT_ANALYSIS_LANGUAGE_FALLBACK=en`

## 18) Security, Privacy, and Compliance
- Use least-privilege YouTube scopes.
- Do not store unnecessary personal data.
- Mask secrets in logs.
- Add retention policy for raw comments and generated artifacts.
- Add optional "delete synced data for video" operation.

## 19) Logging and Monitoring
- Log categories:
  - sync,
  - classification,
  - summarization,
  - export.
- Metrics:
  - comments fetched,
  - comments analyzed,
  - average processing time per comment,
  - job failure reasons.

## 20) Test Strategy
### 20.1 Unit tests
- Text normalization.
- Sentiment/intent classification adapters.
- Priority scoring function.
- Theme grouping utility.

### 20.2 Integration tests
- YouTube comment fetch flow.
- End-to-end analysis job.
- Export output validity.

### 20.3 Manual QA checklist
- Tutorial-style video sample.
- Entertainment-style video sample.
- Mixed language comments.
- High-volume and low-volume comment sets.

## 21) Rollout Plan and Milestones
### Milestone A - Foundation (Week 1)
- Feature scaffold + registration + base route.
- Comment sync service + persistence.
- Basic UI with scope selection.

### Milestone B - Insights MVP (Week 2)
- Sentiment + intent + theme extraction.
- Dashboard cards + lists.
- Job status polling.

### Milestone C - Creator Action Layer (Week 3)
- Priority queue and reply drafts.
- Action item synthesis.
- CSV/JSON export.

### Milestone D - Hardening (Week 4)
- Performance optimization.
- Tests + bug fixes.
- Documentation + release checklist.

## 22) Implementation Backlog (Execution Ready)
### 22.1 App shell and routing
- Add `comment_analysis` feature manifest and mount in helper registry.
- Add shortcut route `/comment-analysis` -> `/features/comment-analysis/`.

### 22.2 Core feature scaffolding
- Create `yt_comment_analysis` package with app factory.
- Add router and template wiring.

### 22.3 YouTube comment ingestion
- Implement comment list retrieval with pagination.
- Add sync worker and run status tracking.
- Persist raw comments.

### 22.4 Analysis engine
- Build preprocessing pipeline.
- Implement sentiment and intent classification adapters.
- Add theme extraction + representative comment selection.
- Implement action summary generation.

### 22.5 Priority + replies
- Implement priority score computation.
- Generate reply draft suggestions with configurable tone.

### 22.6 UI dashboard
- Add sections for KPIs, themes, questions, requests, priority comments.
- Add filters and sorting.
- Add export buttons.

### 22.7 Validation and release
- Add unit/integration tests.
- Run manual QA scenarios.
- Finalize docs and ship MVP.

## 23) Acceptance Criteria for MVP Sign-off
- User can select a video and sync comments successfully.
- User can run analysis and see sentiment + intent + themes.
- Dashboard shows top questions and top requests.
- Priority comment list is generated with stable sorting.
- Export works for CSV and JSON.
- Feature works under `/features/comment-analysis/` with no hardcoded root path issues.

## 24) Key Risks and Mitigations
- Risk: YouTube API quotas.
  - Mitigation: incremental sync, caching, and quota-aware backoff.
- Risk: Misclassification quality.
  - Mitigation: confidence thresholds and periodic manual calibration.
- Risk: Long processing time on large videos.
  - Mitigation: chunked processing and background job progress updates.
- Risk: Spam dominance in noisy channels.
  - Mitigation: spam filtering and configurable minimum quality thresholds.

## 25) Open Questions Before Build
- Do you want channel-wide default view or video-first default view?
- Should replies be generated in one fixed brand tone or selectable tones?
- Should exports include raw comments by default, or summary only by default?
- Should multilingual comments be translated to one language before analysis?

## 26) Definition of Done
- Feature mounted in parent app and discoverable from home.
- End-to-end comment sync and analysis jobs functioning.
- Dashboard and export paths stable.
- Tests added for critical paths.
- User-facing docs and config docs complete.

