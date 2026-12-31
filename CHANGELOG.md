# Changelog

All notable changes to **agentic-orchestration** are documented here.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).  
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html) (`VERSION` at repo root).

## [Unreleased]

## [2.29.1] - 2026-12-31

### Added

- **Chatterbox TTS (#213)** — ship `tts_server_chatterbox.py` and the `tts_chatterbox_en` catalog provider (`AGENTIC_SPEECH_CHATTERBOX_URL`). English Quill narration uses the GPU sidecar; there is no silent fallback to another engine.
- **Chatterbox name sheet (#214)** — `speech/name_sheet.py` writes one WAV per lexicon place name (respelling and as-written) so pronunciation can be checked by ear.

### Fixed

- **CJK strip is target-aware (#215 related)** — `strip_unexpected_cjk` no longer replaces Korean or Chinese translations with `LANGUAGE_LEAK_FALLBACK`. Direct-agent calls pass `replyLocale` / `targetLanguage`; translator prompts such as `to Korean (ko)` are inferred when that field is omitted. English and other Latin targets still strip Qwen CJK drift.
- **Shorts motion, captions, and loudness (#212)** — `media_render_short` zoompan, caption, and audio loudness fixes from the Ada Quill pass; Kokoro voice names map onto speaker ids.
- **Chatterbox pace (#214)** — default `CHATTERBOX_CFG_WEIGHT` is `0.35`; takes faster than `CHATTERBOX_MIN_S_PER_CHAR` are retried and the longest usable take is kept.
- **Admin behind Traefik/Warpgate + k3s NodePort** — document that `AGENTIC_WEB_TRUSTED_PROXIES` must include the kube CNI gateway peer (`10.42.0.1`) the coordinator pod actually sees, not only the Traefik SNAT IP.

## [2.29.0] - 2026-11-25

### Fixed

- **Shorts mux end-hold (#179/#183)** — `media_render_short` no longer uses ffmpeg `-shortest`; narration is `apad`'d to the silent video length, and `_apply_duration_rules` keeps a planned `narration + end_hold_s` (default 3s) instead of trimming to `narr+0.5`.
- **Kokoro TTS wiring (#180/#184)** — ship `tts_kokoro_en` (endpoint `AGENTIC_SPEECH_KOKORO_URL`, Piper fallback); document durable secret sync so engine restarts do not drop the URL.
- **Engine memory floor (#182)** — `agentic-engine` requests/limits (`2Gi`/`8Gi`) so the pod is Burstable, not BestEffort, beside ComfyUI's 24Gi memcg.
- **Orpheus unset URL (#185)** — preferred TTS endpoints fail closed when their env is unset (no silent Piper); Piper fallback remains when the preferred URL is set but the sidecar returns 5xx.
- **Client-file upload probes (#188)** — allow `text/plain` and `application/octet-stream` so trivial health/smoke uploads are not rejected with 415.
- **Comfy VRAM attribution (#153)** — cache Comfy `/system_stats` (~2s, 1s timeout) so Admin `ao_resources` does not drop gpu-residents mid-generation; raise Admin residents fetch to 6s; label active video leases as `ComfyUI · <provider>`.
- **Engine kube probes (#181/#186/#187)** — readiness/liveness/startup stay on shallow HTTPS `/ready` (alias `/health/live`); `jetson-enable-engine.sh` refuses TCP and `/health` probe paths so Ada cannot re-apply the LTX-killing config.

Whole-repo review and fix pass. **Read "Upgrade notes" before deploying**: several defaults are now closed that used to be open.

### Upgrade notes

- **Rotate the chat-completions API key.** A key was committed in a root note and a smoke script. Both are removed, but the key remains in git history.
- **Proxied web deployments need `AGENTIC_WEB_TRUSTED_PROXIES`.** The Admin and Chat pages get `403 web_auth_untrusted_source` on the token fetch until the proxy's IP/CIDR is listed (or `AGENTIC_WEB_AUTH_BOOTSTRAP=open`). A plain local `npm start` needs nothing.
- **Coordinator and engine in different pods need `AGENTIC_SERVE_ADMIN_TOKEN`** on both. `jetson-sync-k8s-secret.sh` generates one into the Secret when `.env` has none.
- **Rebuild images for this release.** The Jetson hotfix path still works (it now mounts the new modules), but the coordinator and delegation broker only get the Kubernetes Job, warm-pool and delegation fixes from a rebuilt image.
- **Settings that were silently inert now take effect** where the execution queue is enabled (`config/env.jetson`): host CPU headroom (`AGENTIC_EXEC_QUEUE_HOST_HEADROOM_CPU_PCT`, default 20; `0` disables), preemption while waiting, and warm-pool autoscale (`AGENTIC_EXEC_QUEUE_AUTOSCALE_ENABLED=0` keeps the pool fixed).
- **Fresh k3s installs need `INSTALL_K3S_VERSION`** (or `AGENTIC_K3S_ALLOW_UNPINNED=1`). Manual steps for existing hosts (kubeconfig mode, run-store directory mode, Ollama NodePort) are in `agentic-orchestration-tool/deploy/k8s/README.md`.
- **Identified engine clients get new session slugs** (`u-<hash>-<id>`) and are capped at priority 75 unless configured; the fetch tool no longer reaches private addresses by default (`AGENTIC_FETCH_URL_ALLOW_PRIVATE=1`).
- **`publish-github.sh` / `.ps1` and `.tools/kind.exe` are no longer tracked** (they were already in `.gitignore`). Pulling this change deletes your working copies; restore with `git show <previous-commit>:<path> > <path>` if you still use them.

### Security

- **Web server:** the UI token is only handed to a trusted source; UI tokens are refused on the Bearer API routes; Origin and Host checks; admin WebSocket message types require the `ao-web` token; prompts can no longer be parsed as `main.py` options; malformed requests and frames no longer crash the process; broader secret redaction in the effective-config view; the per-app agent allowlist no longer fails open; a proxy-supplied session id wins over the client's; WebSocket auth moves from the URL to the `Sec-WebSocket-Protocol` header.
- **Engine daemon:** operator credential on every `/api/v1/admin/*` route (also under mTLS); enrollment tokens are bound to their client name; Origin and Host checks; a session-supplied provider base URL is never combined with the engine's API key; `${VAR}` in client MCP entries is not expanded from the engine environment; loopback sandbox URLs are parsed and ownership-checked; knowledge-base search, upsert and delete are scoped by user, deal and role; uploads are size-limited before buffering; path traversal through user ids and tool ids is closed; mTLS registries are written atomically and fail closed; the fetch tool refuses internal addresses.
- **Kubernetes and deploy:** secret-like variables are no longer copied as literals into Job specs; step spec files keep `${VAR}` placeholders instead of resolved secrets and are written 0600; root systemd units run root-owned copies of their scripts; the host-control directory is no longer world-writable; k3s kubeconfig is group-restricted on new installs; `allowPrivilegeEscalation: false` on the main workloads; the Ollama NodePort is opt-in; an opt-in namespace NetworkPolicy is provided.
- **Admin console:** Mermaid is bundled instead of loaded from a CDN at runtime and runs in strict mode; the token is kept in memory only and cleared on logout.
- **CI and releases:** `:latest` images move only on pushed release tags; the release workflow checks the tag against `VERSION`; workflow inputs are no longer interpolated into shell; `litellm` is pinned and other open-ended Python dependencies are bounded.

### Fixed

- **RAG was silently dropped on the default in-process path** (`execution_dispatch.py` did not pass the RAG catalog).
- **Worker fast paths never substituted the goal** (`{{topic}}` vs `{topic}`).
- **Concurrent runs could leave `sys.stdout`/`sys.stderr` closed** for the whole daemon; quiet kickoff is now thread-aware.
- **Planner knowledge-base context leaked across users**; it is now scoped to the caller.
- **Execution queue:** a step lease no longer double-charges its own run's budget; preemption and quota are evaluated while waiting and at grant; cancelled leases no longer skew tenant counts; file-backend tickets are cleaned up; the host CPU headroom check reads the right metric.
- **Ollama resource manager and GPU residency:** double grants, stuck waiters and unload-during-use races.
- **Run store:** stale step results are cleared before each attempt (retries and iterative rounds on S3/Redis returned the first attempt's result).
- **Kubernetes backend:** Jobs get per-attempt names, `activeDeadlineSeconds` and are deleted on timeout; a Job that succeeds without `result.json` is a failure; warm-pool and delegation files are written atomically with reclaim of dead claims; delegated children no longer deadlock the warm pool; autoscale uses the API instead of a `kubectl` binary the image never had.
- **Planner:** tolerant JSON extraction inside the repair path; controller errors no longer abort a multi-round run; strict id checks apply in quiet mode; exact 429 retry counts; the planner call has a default timeout.
- **State files:** session, learning and token files are written atomically under a lock; corrupt files are quarantined instead of failing every later turn.
- **Config parsing:** an empty or malformed numeric `AGENTIC_*` value falls back to its default instead of failing every run.
- **Web server:** orchestrator processes are tracked, bounded and killed on disconnect, deadline and shutdown; `/api/v1/orchestrate` no longer resets the session on short prompts; long prompts are streamed over stdin (`main.py --task-file`).
- **Admin console:** live-socket subscriptions are tracked per page and released; reconnect uses backoff and refreshes auth; stale responses no longer overwrite fresh ones; failed loads show an error instead of an empty state; keyboard and screen-reader access to icon buttons, rows and topology nodes.
- **Engine probes** use HTTP when the daemon has no TLS material configured.
- **GitLab CI and `requirements-test.txt`** install the dependencies the unit tier actually needs.
- **`extras/plant-knowledge-mcp`:** the Dockerfile's unquoted `mcp>=1.2.0`, reload safety, ET0 validation and an ignored `pytest.ini`.

### Changed

- **CI** now runs the Node web tests, the admin lint/test/build (failing on a stale committed bundle), the landing-site lint/build and the `plant-knowledge-mcp` tests.
- **Admin console dependencies:** all `@angular/*` packages aligned on 22.3.0; Dependabot groups them.
- **Installers** default to `127.0.0.1` and run the service as the checkout's owner instead of root; `agentic-orchestration-web/.env.example` no longer enables `0.0.0.0`.
- **Custom tools** start with a minimal environment instead of inheriting the daemon's.

### Removed

- Stray tracked files: the root Cursor task note, `.ha-write-args.json`, `scripts/_tmp_ada_ha_venv_fix.sh`, the admin console's committed `out-tsc/` output and emitted config twins, and 14 unreachable admin modules.

## [2.28.0] - 2026-11-23

### Added

- **Engine shallow `/ready` (#148)** — kube readiness/liveness probe HTTPS `/ready` (no Comfy/hardware work); full `/health` remains for Admin/Quill. Documents hybrid 6119 Ada ops (temp TCP probes reverted).
- **ComfyUI CUDA 13 base (#149)** — `Dockerfile.comfyui` default `pytorch/pytorch:2.9.1-cuda13.0-cudnn9-runtime` (cu130) for Ada sm_89.

### Fixed

- **Client-file download race (#150)** — provider outputs use a longer TTL (48h default); cleanup skips download-pinned and young files; `GET /api/v1/files/{id}` pins + extends TTL for the stream.
- **ComfyUI memory headroom (#148)** — raise pod memory limit **16Gi → 24Gi** so Wan/LTX no longer memcg-OOM while VRAM is free.

## [2.27.0] - 2026-11-23

### Added

- **Admin per-provider VRAM/RAM (#146)** — Host utilization merges engine `/api/v1/gpu-residents` (ComfyUI/video, TTS, STT) into `ao_resources` alongside Ollama `/api/ps`; unreachable video rows stay visible with `videoGeneration.ready` / `missing[]`; active video leases refresh VRAM/RAM from Comfy `/system_stats`.

### Fixed

- **ComfyUI cancel + host RAM safety (#130/#143/#144)** — Reach WS `video_generation` now forwards `cancel_event` so disconnect/`cancel` POSTs `/interrupt` and clears the ComfyUI queue entry; LTX text encoder stays on GPU (`device: default`); drop `--lowvram`; hard-cap the ComfyUI pod at **16Gi** so memcg OOM fails the clip instead of thrashing AO TLS/SSH.

## [2.26.0] - 2026-11-22

### Added

- **Managed in-cluster ComfyUI (#128)** — AO-owned `Dockerfile.comfyui` (pinned ComfyUI + LTXVideo + RES4LYF commits, `--disable-smart-memory --lowvram`), ClusterIP `agentic-comfyui:8188`, Ada-only opt-in `AGENTIC_JETSON_ENABLE_COMFYUI` (refuses aarch64), weight download with checksums + NVMe free-space check, native Wan 2.2 TI2V-5B API workflow, LTX Ada profile = distilled FP8 + Gemma FP4 (pruned `output_D` graph), `/health.videoGeneration` `configured` vs `ready` + `missing[]`, delete Comfy output after AO stores the clip, idle ComfyUI CUDA in gpu-residents.

## [2.25.1] - 2026-11-22

### Fixed

- **media_render_short ffmpeg on edge (#125)** — resolve `ffmpeg`/`ffprobe` via env, PATH, and common host paths; mount host binaries into engine/warm-pool (`jetson-mount-ffmpeg.sh`); ship `ffmpeg` in coordinator/worker images; `/health.mediaRender` reports discovery.

## [2.25.0] - 2026-11-22

### Added

- **Shared GPU residency manager (#121)** — `orchestration/gpu_residency.py` admits TTS/STT/video (and coordinates with Ollama idle unload) against `min_vram_gb`, never evicts an active lease, idle-unloads backends, exposes `/api/v1/gpu-residents` + `/health.gpuResidents`, and `ao_gpu_*` Prometheus metrics.
- **tts_orpheus_en (#122)** — Orpheus 3B managed English narrator with emotion tags, sentence-chunked synthesis, Piper fallback (`fallback_endpoint_env`), and `speech/orpheus_server.py` + Ada setup notes.
- **video_wan22_i2v (#123)** — Wan 2.2 image-to-video ComfyUI provider next to LTX; catalog `quality_tier` / `speed_tier` (Wan=high/slow, LTX=fast/fast); peak VRAM in clip timings; ComfyUI setup docs updated.

## [2.24.0] - 2026-11-21

### Added

- **Real LTX-2.3 distilled ComfyUI workflows (#115)** — shipped API-format graphs from Lightricks single-stage distilled export with real node bindings (no `<id>` placeholders); converter script under `scripts/convert_ltx_ui_workflow_to_api.py`.
- **ComfyUI on GPU host docs + systemd unit (#116)** — `deploy/systemd/agentic-comfyui.service` and `scripts/ada-comfyui-setup.md` for loopback ComfyUI + `AGENTIC_VIDEO_COMFYUI_URL`.
- **Managed TTS/STT catalog providers (#118/#119)** — `type: tts` (`tts_piper_en`, Piper-only English) and `type: stt` (`stt_whisper`) reached via `direct_agent` / WS with client `file_id` I/O; `/health.speechProviders`; Qwen3-TTS rejected for the English provider.

### Fixed

- **Catalog omits unconfigured video_generation (#117)** — Reach `/api/v1/catalog` and credential filter drop providers whose `endpoint_env` is unset; `/health.videoGeneration.configured` checks each provider's own env name.

## [2.23.0] - 2026-11-21

### Added

- **video_generation / LTX-2.3 (#104)** — `type: video_generation` provider (`video_ltx23_distilled`) with ComfyUI runtime, planner omission, client-file I/O for start images/clips, and `/health.videoGeneration` (never exposes the GPU host URL).

## [2.22.0] - 2026-11-21

### Added

- **media_render_short (#108)** — deterministic ffmpeg vertical-short provider (`orchestration.media_render:render_short`) with `planner_exclude`, timeline JSON validation, captions, and client-file I/O; Reach calls it via `direct_agent`.

## [2.21.0] - 2026-11-20

### Added

- **TTS multi-voice + speed (#107)** — `speech/tts_server.py` accepts OpenAI-style `voice` / `speed` on `POST /v1/audio/speech`, caches Piper VITS models from `AGENTIC_SPEECH_TTS_VOICES_DIR`, and lists them on `GET /v1/audio/voices`; text-only clients keep the default voice.

## [2.20.0] - 2026-11-20

### Added

- **STT word timestamps (#106)** — `speech/stt_server.py` accepts OpenAI-style `response_format=verbose_json` + `timestamp_granularities=word` and returns `words` with start/end (seconds); default `{"text"}` responses unchanged.

## [2.19.0] - 2026-11-20

### Added

- **Client file routes (#105)** — authenticated `POST`/`GET`/`DELETE /api/v1/files` for Reach uploads and provider outputs (`orchestration.client_files`); identity-owned storage under `AGENTIC_FILES_DIR` with MIME allow-list, size/TTL limits, and hourly expiry cleanup.

## [2.18.0] - 2026-11-20

### Fixed

- **Jetson Admin unified memory display (#100)** — host metrics expose display-only `gpu.unified*` from tegrastats `ramText` while keeping portable `gpu.vram*` null; Admin Host utilization / Overview fall back to those fields and label the gauge **Unified** instead of blank VRAM.

## [2.17.0] - 2026-11-20

### Changed

- **Admin CPU/GPU chart window (#101)** — Overview sparks and Host utilization charts keep only the last ~10 live samples (`HISTORY_MAX`); older points drop off as newer ones arrive.

## [2.16.0] - 2026-11-20

### Fixed

- **direct_agent streamed Ollama errors (#98)** — read the HTTP body before `raise_for_status()` on streamed `/api/chat` so callers see Ollama's real status/body instead of httpx `ResponseNotRead`; classify Jetson NvMap/KV-cache load failures; retry once after a short pause (`AGENTIC_OLLAMA_LOAD_RETRY_DELAY_SEC`, default 2s) because those OOMs are often transient under unified-memory fragmentation.

## [2.15.1] - 2026-11-19

### Fixed

- **Jetson tegrastats sampler leak** — hard-kill process groups plus `pkill -P` after each timed-out sample, reap stragglers before each tick, and fall back to `/proc/meminfo`+sysfs when tegrastats is wedged in D-state so `jtop-metrics.json` keeps refreshing.

## [2.15.0] - 2026-11-19

### Fixed

- **Jetson `/health` false VRAM-full (#95)** — stop promoting tegrastats system `ramText` into portable `gpu.vram*` (unified memory is not discrete VRAM); ignore `jtop-metrics.json` older than 15s like NVIDIA/AMD host writers; tegrastats sampler uses one-shot process-group kills and systemd `KillMode=control-group` so hung children cannot freeze metrics for minutes. Model residency remains `resident.resourceSharing.usedGb`.

## [2.14.0] - 2026-11-16

### Fixed

- **CodeQL stack-trace exposure** — Ollama resource broker and web chat-completions health return fixed client error strings; exception details stay in server logs only (including `probeOllamaChatCompletionsHealth` catch path).
- **CodeQL email ReDoS** — `sanitize_email` uses an unambiguous character-class pattern instead of nested `[^\s@]+` quantifiers.
- **CodeQL incomplete URL sanitization in tests** — Reach multimodal Ollama base assertion compares `urlparse` scheme/netloc instead of `startswith`.

## [2.13.0] - 2026-11-16

### Fixed

- **Jetson NvMap memory tune default (#61)** — env.jetson enables AGENTIC_JETSON_MEMORY_TUNE=1 so deploy applies jetson-ollama-memory-tune.sh (sysctl only; drop_caches remains separately gated).
- **Jetson host-binary Ollama env (#61)** — jetson-enable-ollama.sh now exports OLLAMA_MAX_LOADED_MODELS=2, flash attention, and q8_0 KV cache to match the Ada managed_k8s daemon knobs.
- **Warm-pool CrashLoop after CrewAI 1.15 upgrade** — bootstrap now installs crewai==1.15.41 with the OpenTelemetry 1.45.2 set (not only FastAPI), so old worker images no longer mix CrewAI 1.12 exporters with API 1.45.
- **Direct-agent cancellation, MCP tunnel timeout, and strict tool schemas (#55, #57, #59)** — WebSocket cancellation now closes the in-flight JSON-mode Ollama HTTP request; tunnel deadlines are configurable with `AGENTIC_MCP_TUNNEL_TIMEOUT_S` and return HTTP 200 MCP tool-error results; CrewAI framework metadata is accepted separately, then stripped before dispatch to strict client MCP tools.
- **Warm-pool step tickets re-ran forever (#53)** — claim rename kept enqueue `mtime`, so `reclaim_stale_claims` (120s) stole live claims and completion only unlinked the claimed path. Claims now `utime` on claim, heartbeat every 30s while running, and unlink the pending base plus claim siblings on completion.
- **Irrigation `MINUTES:` ignored inside LaTeX** — `_normalize_line` now strips `\[ \]`, `\( \)`, and `$`/`$$` so `\[ MINUTES: 15 \]` parses.
- **Engine Kubernetes Job RBAC and worker image parity** — the engine Deployment now uses the coordinator ServiceAccount, receives the worker image and environment Secret settings required to create worker Jobs, and the Jetson enable script copies the live coordinator's worker image into the engine manifest.
- **Jetson Ollama JSON reliability** — JSON direct-agent calls disable thinking by
  default while honoring per-agent `think` overrides, CrewAI and LiteLLM calls
  use the configured Ollama chat timeout, and GPU model-load failures surface as
  `model_load_failed`. The Ollama deployment enables flash attention, quantized
  KV cache, and a two-model residency cap to reduce GPU allocation failures.
- **CI and dependency-update hygiene** — Dependabot now covers the Python, web, admin, and docs dependency manifests. Credentialed harness and live-LLM checks soft-skip when secrets are unavailable or rejected, and Dependabot does not attempt the connectivity probe.
- **Engine overlay register ImportError (`_ExtendedAttributes`)** — CrewAI is upgraded to 1.15.41, which supports OpenTelemetry ≥1.45.1 without the removed private symbol. Image and serve requirements align the complete OpenTelemetry set at 1.45.2, allow FastAPI ≥0.142, and runtime bootstraps repair drift to the compatible API version.

### Added

- **Opt-in Jetson Ollama memory tuning** — `jetson-ollama-memory-tune.sh` raises Linux VFS cache pressure and the free-memory reserve for unified-memory GPU/NvMap allocations. Deploy integration is gated by `AGENTIC_JETSON_MEMORY_TUNE=1`; cache dropping requires the separate `AGENTIC_JETSON_DROP_CACHES=1` gate plus low available memory or an explicit one-shot model-load recovery.
- **Raw direct-agent prompts (#60)** — agent YAML can set `prompt_mode: raw` to send caller context and text to Ollama as the sole user message, bypassing role/backstory instructions, CrewAI task wrappers, and tools while retaining broker routing, timeouts, cancellation, and optional native JSON formatting.
- **mirrord edge configs** — `agentic-orchestration-tool/.mirrord/{ada,jetson}-{engine,warm-pool}.json` for local debug against Ada/Jetson k3s.

## [2.12.1] - 2026-10-03

### Fixed

- **Warm pool CrashLoop after FastAPI bootstrap** — startup `pip install "fastapi>=0.115.0,<1"` resolved to 0.142, which requires `opentelemetry-api>=1.44` and replaced CrewAI 1.12.2's 1.34 API (`_ExtendedAttributes`). FastAPI stays below 0.142, and worker, engine, and Ollama bootstraps keep `opentelemetry-api~=1.34.0`.

## [2.12.0] - 2026-09-29

### Fixed

- **Social short-circuit still loaded COMSTAR tools** — `planner_short_circuit`
  correctly skipped the planner LLM, but `apply_overlay_client_tool_cap` treated
  explicit empty `mcp_providers: []` like "omitted" and reattached agent YAML
  tools (`home_assistant`, `client.google_workspace`). Hallway "How are you?"
  then ran qwen with ~8k tool tokens for minutes. Explicit `[]` now means no
  tools; social plans set per-step empty MCP/skill/RAG lists and strip again
  after materialization.

### Added

- **Admin deployed revision** — the sidebar, Overview, and Edge deploy page show the published `VERSION`. When the checkout is ahead of that tag, the label includes how many commits ahead it is and whether the target is a branch, a short commit id, or a pull request id. Edge deploy writes `public/admin/deploy-stamp.json` because the coordinator pod has no `.git`.
- **Planner contamination isolation** — hallway/social turns no longer feed the
  dynamic planner a replay of prior plan JSON, a 15k crew excerpt, or KB hits
  matched on the COMSTAR guard suffix. New helpers
  (`current_turn`, `social_turn`, `followup`, `plan_validation`): extract the
  real current utterance once; short-circuit social turns before the planner
  LLM; attach history/excerpt/KB only on follow-ups (goals-only replay by
  default); skip persisting social/garbled ASR into `planner_history`; reject
  contaminated plans and replan clean. Trace emits `planner_context` /
  `planner_short_circuit` / `plan_contamination_rejected`. Env:
  `AGENTIC_PLANNER_SOCIAL_SHORT_CIRCUIT` (default on),
  `AGENTIC_PLANNER_CONTEXT_MODE` (`followup`|`always`|`never`),
  `AGENTIC_PLANNER_HISTORY_REPLAY` (`goals`|`plans`),
  `AGENTIC_ORCHESTRATOR_MAX_PLANNER_TURNS_VOICE`,
  `AGENTIC_ORCHESTRATOR_EXCERPT_CHARS_VOICE`,
  `AGENTIC_PLAN_CONTAMINATION_MIN_FOREIGN`, `AGENTIC_SOCIAL_RESPONDER_ID`.
- **Closing / answer-to-assistant short-circuit** — treat declines and short
  answers ("No, I'm good for now.", "I'm fine") as social when the prior
  assistant turn asked a question (e.g. "How about you?"), so they never become
  research plans.
- **Admin object-detection UX** — Overview/Components `detection` row from engine
  `GET /health.detection` (ORT providers, preferred EP, weights cache); Topology
  `models/onnxruntime` node; Catalogs badges/detail for `object_detection`;
  `POST /api/v1/admin/detection/ensure-ready` (download + ORT warm) from Components
  **Ensure ready**; Runs Detection chip, pretty JSON, and box overlay when a capped
  frame preview is persisted on the detection run.

## [2.11.0] - 2026-09-13

### Added

- **Object detection provider (`type: object_detection`)** — first-class catalog
  provider for ONNX Runtime detectors (permissive weights e.g. YOLOX; no
  Ultralytics AGPL in the default tree). Engine-owned artifact cache with
  sha256 verify, warmup-before-ready, declared residency, TensorRT→CUDA→CPU
  execution providers, typed detection JSON (empty list = success), WS/image
  routing by agent type (detection vs vision), `direct_agent` / `execute_step`
  fast paths, session-overlay ensure, MCP `detect_objects` tool
  (`AGENTIC_MCP_DETECTION_ENABLED`), Reach overlay packer rules, harness
  profile `detection`, and opt-in live e2e (`AGENTIC_DETECTION_E2E=1`,
  `scripts/detection-e2e.ps1` / `.sh`). Answer cache bypasses detection JSON.
  GPU hosts: `requirements-detection-gpu.txt` installs
  `onnxruntime-gpu[cuda,cudnn]` (cuDNN 9 via pip); runtime calls
  `ort.preload_dlls()` before session create.
- **Jetson/Ada catalog** `detect_yolox_nano` — YOLOX-nano ONNX entry under
  `config/agent_providers_jetson/`.
- **HTTP `direct_agent` images** — `DirectAgentRequest.images` so detection (and
  vision) can run without WS-only payloads.

### Fixed

- **YOLOX ONNX postprocess** — top-left letterbox, 0–255 input (no `/255`), and
  official stride grid decode so live frames return boxes instead of empty lists.
- **WS image routing without catalog** — missing/unknown agent catalog falls through
  to the vision path instead of failing the run (detection only when entry resolves).
- **Reach vision empty/thinking replies** — coalesce `thinking` / `reasoning_content`
  when `content` is empty (Qwen3-VL); preserve JSON object/array answers instead of
  sanitizing them into prose.

## [2.10.1] - 2026-09-11

### Fixed

- **Reach multimodal vision LiteLLM 180s wall** — `client.map_target_vision` /
  image `direct_agent` used `AGENTIC_REACH_VISION_TIMEOUT_SECONDS` default **180**
  while COMSTAR waits 600s. Default is now **600**; resolution is YAML
  `chat_timeout_sec` → `AGENTIC_REACH_VISION_TIMEOUT_SECONDS` →
  `AGENTIC_OLLAMA_CHAT_TIMEOUT_SEC` → 600. LiteLLM/Ollama timeouts raise
  `TimeoutError` (`code=timeout`).

## [2.10.0] - 2026-09-10

### Added

- **Optional overlay Ollama VRAM prewarm** — agent YAML `prewarm: true` (or
  `AGENTIC_OLLAMA_OVERLAY_PREWARM=1`) runs a one-token `/api/generate` after
  tags/pull and emits first-class `agent_state: loading` before `ready`. Soft-fails
  on warmup errors so overlay still acks; chat timeout covers cold path.
- **Per-agent `chat_timeout_sec`** — optional on agent YAML (or
  `options.chat_timeout_sec`); falls through to `AGENTIC_OLLAMA_CHAT_TIMEOUT_SEC`
  then **600s**.

### Fixed

- **JSON `direct_agent` Ollama `/api/chat` hardcoded 120s wall** — cold load +
  constrained decode on shared GPUs routinely exceeded 120s while Reach clients
  waited 600s+. Timeout is now configurable (YAML → env → 600); timeouts raise
  `TimeoutError` (`code=timeout`) with `detail` on WS `error` / `run_end`.

## [2.9.0] - 2026-09-10

### Added

- **Admin Ollama model pull UI** — Models & hardware page lists tags from the configured Ollama runtime and can pull a model tag via `GET/POST /api/v1/admin/ollama/{tags,pull}`.

### Fixed

- **direct_ollama ignored overlay temperature / num_ctx** — JSON `/api/chat` path now forwards those options from overlay agent YAML so campaign_director pins take effect.

## [2.8.0] - 2026-09-10

### Fixed

- **Ollama resource-broker liveness under load** — `/health` no longer calls upstream
  `/api/ps` on the asyncio event loop (which caused kubelet `context deadline exceeded`
  and broker restarts while models were loading / chatting). Liveness uses shallow
  in-memory `/health`; readiness uses `/ready` (≤1s upstream ping). Session overlay
  ensure soft-retries Ollama health briefly across broker flaps.

### Added

- **Reach `agent_state` frames** — engine hello advertises `agentState: true` and emits
  per-overlay-agent lifecycle (`down` / `starting` / `pulling` / `ready` / `busy` /
  `stopping`). `pulling` is first-class (local Ollama ensure/pull only).
- **Topology mTLS clients** — enrolled (non-revoked) engine mTLS leaves appear on the Application band (e.g. `comstar-stocks`) without a Reach WebSocket session.
- **Topology custom-tool sandboxes** — Admin topology probes `GET /api/v1/admin/custom-tool-sandboxes` and `/health.customToolSandbox`, rendering `engine/custom-tool-sandbox` + `sandboxes/cluster` (and Application-band app nodes for sandbox-only appIds such as comstar-stocks market_data).

## [2.7.0] - 2026-08-27

### Added

- **Deterministic agent providers (`type: deterministic`)** — catalog agents that run a fixed Python `entrypoint` (`module:callable`) with no LLM. Factory accepts YAML without a model; `direct_agent` and `execute_step` take a fast path; CrewAI workflows use a BaseLLM shim so mixed plans still work. Planner prompt documents when to pick deterministic vs LLM types. Tests: `tests/test_deterministic_agent_provider.py`.

## [2.6.1] - 2026-08-19

### Fixed

- **Reach/COMSTAR chat after planning** — `_execute_planned_dynamic` called `emit_log` without importing it, surfacing `name 'emit_log' is not defined` on every dynamic execution phase (AO 2.6.0 regression).
- **CLI dynamic queue admission** — `main.py --dynamic`, `--dynamic-iterative` rounds, and synthesis now plan and execute through `run_with_execution_queue` (via `run_dynamic_plan_execute_queued`); disabled queue (`AGENTIC_EXECUTION_QUEUE_ENABLED=0`) keeps prior direct behavior.
- **`direct_agent` WebSocket execution lease** — `_execute_text` acquires an execution slot via `run_with_execution_only_queue` before `run_direct_agent`, with queue-wait status frames matching chat.
- **`--queue-priority` CLI flag** — pass a priority label or 0–100 (env `AGENTIC_EXEC_QUEUE_PRIORITY`) on dynamic CLI paths.
- **Edge execution-queue smoke HTTPS/mTLS** — smoke script defaults to HTTPS engine URL with `curl -k` for TLS (from post-2.6.0 edge work).

### Changed

- **Jetson/Ada execution queue** — enable preemption and warm-pool autoscale in `config/env.jetson` (conservative caps: min 1, max 3 replicas).
- **Edge Reach clone** — `edge-clone-reach.sh` clones/updates `agentic-orchestration-reach` during `jetson-deploy.sh` for full concurrent-priority smoke.

## [2.6.0] - 2026-08-19

### Added

- **Global execution queue** — installation-wide planning + execution admission with priority tiers (`realtime` / `high` / `normal` / `low` / `background`), per-tenant fair-share quotas, optional preemption, step sub-leases, warm-pool unify, and autoscale hooks. Default `AGENTIC_EXECUTION_QUEUE_ENABLED=0`; Jetson enables conservative settings in `config/env.jetson`.
- **Reach queue status** — `phase: queued` / `preempted` with `queuePosition`, `queueLength`, `queuePriority`, and `queuePhase` on engine WebSocket `status` frames.
- **`GET /api/agentic/execution-queue/status`** — pending/active counts, usage, and warm-pool worker snapshot.
- **Step DAG parallelization** — `StepCoordinator.run_dag()` executes independent workflow steps in parallel waves; materializer emits `depends_on` on `StepSpec`.
- **Edge smoke** — `scripts/edge-execution-queue-smoke.sh` validates queue status and Reach concurrent priority on Ada/Jetson.

### Fixed

- **Edge custom-tool smoke (Gate 2)** — `edge-custom-tool-smoke.sh` defaults to HTTPS engine URL, uses `curl -k` for TLS, resolves Reach repo from common Jetson paths, and invokes `mock_client_runner.py` with `--profile` / `--tunnel-only` instead of removed `--app-id` / `--sandbox-flag` args.

## [2.5.0] - 2026-08-19

### Added

- **Custom tool sandbox (opt-in)** — Reach can upload Python wheel + manifest packages via `POST /api/v1/custom-tools/upload`, activate them with `POST /api/v1/custom-tools/activate`, list with `GET /api/v1/custom-tools`, and delete with `DELETE /api/v1/custom-tools/{id}`. AO validates contract v1 manifests (`contractVersion`, `toolId`, `toolVersion`, `runtime: python`, wheel filename, `entrypoints.http_module` / `stdio_module`, `mcp.clientId` in the `client.*` namespace), installs each tool into an isolated venv under `_tool_sandbox/`, and exposes a loopback `streamable_http` MCP endpoint. Activated tools merge into session overlay MCP resolution when `AGENTIC_CUSTOM_TOOL_SANDBOX=1` (default **off**). Engine WebSocket `hello` advertises `customToolSandbox` when enabled. Includes mock echo fixture, pytest coverage, and `scripts/edge-custom-tool-smoke.sh` for Ada/Jetson validation.

### Fixed

- **COMSTAR commit/push died with thinking-only empty LLM** — Jetson run `aafdd81412ff48108ea96a86c7ba443b` (`qwen3.6:27b`) used filesystem tools then billed 499 completion tokens with no `message.content`. Ollama overlay agents with MCPs now send `think=false`, thinking coalesce also reads `thinking_blocks`, and a thinking-only call retries once with tools stripped instead of failing the Reach run.
- **AO footprint dial layout and centre text** — the RAM/VRAM share chart sits to the right of the AO RAM and AO VRAM figures instead of wrapping underneath, and the centre “RAM of host” / percent labels use a white fill (Apex SVG ignored CSS variables and painted them near-black).
- **COMSTAR “analyze my workspace” returned a live-e2e canned line** — AOReach clips long prompts with `…[truncated earlier context]`, which matched the overlay filesystem shortcut (`"truncat" in topic`). Shortcuts now use only the current `<user>` turn, so VS Code chats are not answered with “The filesystem MCP result looks truncated.”

## [2.4.0] - 2026-08-18

### Fixed

- **GitHub Python unit tests** — CI `pytest` now installs `pytest-asyncio` so WebSocket cancel/heartbeat tests run; Jetson Ollama render tests stub `uname -m` to `aarch64` instead of using the Ubuntu runner's `x86_64`; cancelling an HTTP `ollama pull` after the stream closes raises `OllamaPullCancelled` instead of treating EOF as success.

## [2.3.0] - 2026-08-18

### Added

- **Reach run heartbeats** — while a run executes, the engine WebSocket repeats the current phase as a `status` frame with the elapsed time every `AGENTIC_SERVE_HEARTBEAT_SECONDS` (default 10, `0` disables), tagged `heartbeat: true` with `elapsedMs`. Silent stretches (planning, a slow model call, warm-pool dispatch) emit no progress lines, so clients previously saw a dead-looking socket and cut runs off on their own deadlines.
- **Background activity (overlay / Ollama pull / MCP / planner)** — slow work before a `run_id` exists streams as Reach `status` (`processing: true`, `phase: preparing`, named `message` such as `Downloading qwen3.6:27b — 84%`). Host-metrics carries `backgroundActivity`; Reach sessions list a `prepare` object. Chat and Admin host-utilization show the same banner with a percent bar and **Cancel** on `model_pull`. `POST /api/v1/admin/background-activity/cancel` (and WS `background_activity_cancel`) abort the live `POST /api/pull` or `ollama pull` subprocess; Comstar Stop, overlay clear, and WS disconnect do the same. Partial blobs are left for resume; overlay is not acked until ensure finishes.
- **Reach multimodal turns (images on `chat` / `direct_agent`)** — WebSocket messages accept optional ordered `images: [{mimeType, dataBase64, name?}]` (`image/jpeg|png|webp|gif`). A non-empty list skips the planner and CrewAI and runs a single vision completion via LiteLLM (`orchestration/reach_multimodal.py`), streaming the plain-text answer over the usual `chunk` / `status` / `run_end` frames. Omitting the field keeps the existing text-only behavior. Model resolution: client `[model=…]` prefix → `AGENTIC_REACH_VISION_MODEL` → overlay agent `model` → `AGENTIC_MEDIA_VISION_MODEL` / `AGENTIC_VIDEO_VISION_MODEL` → `openai/gpt-4o-mini` when `OPENAI_API_KEY` is set. Text-only candidates are skipped at every level and a request with no vision model left fails with `vision_unavailable` rather than answering a camera prompt it never saw. Limits (`AGENTIC_REACH_MAX_IMAGES` 16, `AGENTIC_REACH_MAX_IMAGE_BYTES` 4 MiB, `AGENTIC_REACH_MAX_IMAGES_TOTAL_BYTES` 20 MiB) reject with `invalid_images` / `payload_too_large` before a run starts.
- **Jetson Ollama catalog expansion** — agent YAMLs for Gemma 4 (e2b/e4b/12b/26b), Qwen3.5 (4b/9b/27b), Llama 3.1 8B, muse-glimmer, Nemotron 3.5 Lightning, Qwen2.5 7B, Mistral NeMo, DeepSeek-R1 14B, GLM-4, Moondream, LFM2 24B, Granite 4.1 8B, Phi-4, Granite Code, LFM2.5 Thinking, and OLMo 2; batch pull via `scripts/jetson-pull-ollama-models.sh` into `/mnt/nvme/ollama/models`.
- **Traces · per-call token charges on sequence** — each `model_call` return arrow shows `prompt↑completion↓=total` (hover for full). New **Tokens** depth filter focuses the diagram on billed LLM calls; Crew depth also includes model spans.
- **Reach run status stream** — engine WebSocket emits `type: "status"` frames with `processing`, `phase`, and user-friendly `message` during chat / direct_agent (planning, warming agents, generating, steps, done/error). Errors include `code` + `processing: false`; clients decide how to handle. Legacy stderr `chunk` frames remain for compatibility.
- **Reach catalog API** — engine `GET /api/v1/catalog` returns stock agents, MCPs, skills, and harnesses with structured `requiredSecrets` (name, label, secret, required, anyOfGroup) for client enablement UIs. No secret values are returned.
- **Session MCP/skill allowlists** — `session_overlay_register` accepts `allowedMcpProviderIds` / `allowedSkillIds`; dynamic planner restricts catalogs accordingly (`client.*` overlays always kept).
- **Session env for MCP/skill secrets** — Reach `env` may include catalog-declared keys (e.g. `TAVILY_API_KEY`); MCP/skill credential checks and `${VAR}` substitution prefer session overlay env.
- **Traces · dynamic planning + crew log** — `request_start` records `runMode` / `dynamicPlanning`; plan/decision events include per-step agents with MCPs, skills, RAG, and harness. Admin Traces shows a Dynamic planning chip and an ordered Crew log beside the sequence diagram.

### Fixed

- **COMSTAR / CrewAI empty LLM on thinking models** — Qwen3.6 and similar can bill completion tokens while leaving `message.content` empty (`thinking` / `reasoning_content` / `<think>`). LiteLLM completions now copy that text into `content` before CrewAI’s `Invalid response from LLM call - None or empty` check; still-empty replies raise `model returned no text (context or thinking-only)`. Ollama agents retry once with tools stripped.
- **Overlay agents inherited the stock MCP catalog** — empty `allowedMcpProviderIds` meant unrestricted. Overlay sessions now plan against `client.*` (plus any explicit stock pin). `client.*` tasks drop stock tools such as `search_tavily` / host `filesystem_local` unless pinned. COMSTAR workspace tunnel stays `client.filesystem_local`. Planner keyword prune no longer strips packed `client.*` MCPs; empty planned MCP lists are filled from the overlay agent YAML. Steps that use the session MCP tunnel run in-process on the engine (the tunnel loopback is `localhost` and is unreachable from warm-pool workers). CrewAI prefixes that loopback URL into tool names until they hash past 64 characters; native MCP tools are renamed to the MCP original (`read_file`, `list_directory`, …) and Ollama overlay agents also get short CrewAI `read_file` / `list_directory` shims that JSON-RPC to the tunnel (same pattern as `fetch`). When the user names a file, execute_step reads it over the tunnel first and then summarizes, because qwen-class models often never invoke CrewAI tools. If the tunnel text already shows `return a - b` in `add()`, the engine names that subtraction bug without a thinking-model summarize (qwen3.6:27b otherwise spent the 20-minute live budget on three lines). Echo/truncation asks return the MCP text directly.
- **MCP tool results could refill the 16k Ollama context** — CrewAI tool `_run` output and long Reach user transcripts are clipped (`AGENTIC_TOOL_RESULT_CHARS` / `AGENTIC_REACH_PROMPT_CHARS`). Further tool rounds stop when prompt tokens are within 1024 of `AGENTIC_OLLAMA_CONTEXT_LENGTH` (still **16384** on Jetson and Ada; do not raise it — granite-code KV-cache OOM).
- **CrewAI identity-fill for Continue {workspaceName} chat text** — CrewAI interpolate_only treated brace placeholders in user chat (e.g. Continue {workspaceName}) as missing task-template variables and aborted kickoff. Kickoff now identity-fills unmatched {identifier} names in inputs so the LLM still sees the literal braces. New crewai_template.py is mounted via Jetson/Ada hostPath (ConfigMap hotfix is at 1 MiB).

- **Reach / Comstar `No module named 'fastapi'` on Jetson** — VS Code runs hit warm-pool workers executing CrewAI steps with MCP tools; litellm's MCP handler imports `fastapi`, but routine deploys only patched warm-pool volume mounts and never re-applied the fastapi bootstrap entrypoint. Added `jetson-sync-warm-pool.sh` (patch-only bootstrap + re-apply Jetson volume patches + rollout restart + import probe) and wired it into `jetson-deploy.sh`; warm-pool startup now uses `python -m pip` explicitly. The first version used a full `kubectl apply` of `warm-pool.yaml`, which wiped Jetson hotfix mounts and left the rollout stuck at `1 out of 2 new replicas`; fixed to patch command/args only via `warm-pool-fastapi-bootstrap-patch.yaml`. **Ada / single-node:** warm-pool `RollingUpdate` with `replicas: 2` could exceed `progressDeadlineSeconds` when old and new pods overlap — `jetson-warm-pool-rollout.sh` applies **Recreate** strategy and stale ReplicaSet cleanup (same pattern as coordinator). **Ada / Jetson warm-pool Python:** workers always use the *image* interpreter (`AGENTIC_PYTHON=python`), never the host `.venv` (Ada `/usr/bin/python3.12` vs image `/usr/local/bin/python`). Missing `fastapi` is pip-installed into the image; host venv `site-packages` is a fallback only if pip fails. Host `.venv` is mounted only when it already exists. Same bootstrap on Jetson (ARM) and Ada (x86).
- **AO footprint panel styling** — the share dial's centre printed the literal string `AO share` where the number belongs (`total.label` and `total.formatter` were swapped) so no percentage ever rendered; it now shows the RAM share of host. The breakdown chart left its category axis unstyled, which meant Apex's near-black default fill on the dark dashboard and labels clipped at 160px (`llama3.2:3b (ollama_l…`) — the axis now uses the same `--mat-sys-on-surface` colour as the CPU/GPU charts with room for long rows, and model rows list one agent plus a `+N` count. Also dropped the duplicate RAM/VRAM legend under the dial (the stat blocks carry colour dots instead), shrank the oversized dial, and moved the blue/green palette into shared constants so the panel cannot drift from the charts above. The dial now sits to the right of the AO RAM / AO VRAM figures, and its centre labels use explicit light/dark fills so Apex no longer paints them near-black.
- **Ollama resource-broker rollout took `:11434` down on Jetson and Ada** — the sidecar shipped with image `agentic-orchestrator-coordinator:local`, a dev-only tag that exists on no edge node, so the pod sat in `ImagePullBackOff`, `agentic-ollama` never became Ready, its Service had no endpoints, and every Ollama-backed agent lost `OLLAMA_API_BASE=http://agentic-ollama:11434`. `jetson-enable-ollama.sh` now resolves the sidecar image from the image that cluster's own `agentic-coordinator` runs (`AGENTIC_OLLAMA_BROKER_IMAGE` still overrides), mounts the git checkout's `orchestration/` at `/app/tool/orchestration` because the broker modules are newer than any pinned image, and installs `fastapi` at startup when the image predates it (`requirements-serve.txt` only). Added `AGENTIC_OLLAMA_RESOURCE_SHARING=0` to serve plain Ollama on `:11434` with no sidecar, `AGENTIC_OLLAMA_DRY_RUN=1` to print the rendered manifest without applying, and pod/container detail on a failed rollout instead of a bare `timed out waiting for the condition`.
- **Ollama daemon restarted every few minutes under the broker (image mode)** — the daemon binds `127.0.0.1:11435`, but its readiness/liveness probes had no `host`, so kubelet dialed the pod IP, got connection refused, and liveness killed the container in a loop. Probes now target `127.0.0.1`.
- **Models hostPath dropped sibling volumes** — with `AGENTIC_OLLAMA_MODELS_HOSTPATH` set, the script rebuilt the pod's `volumes:` list from scratch, discarding the NVIDIA device and orchestration-source volumes that containers still mount. It now inserts the models volume after `ollama-home`.
- **`/v1/chat/completions` answered image prompts with text-only models** — an OpenAI-shaped body carrying `image_url` / `input_image` parts is now rejected with `model_not_multimodal` when the requested model cannot accept images, and the Ollama 404 fallback (`AGENTIC_OLLAMA_PROXY_FALLBACK_MODEL`, typically a text instruct model) is skipped on multimodal requests instead of silently answering from the prompt text.
- **Session overlay agents pulled OpenAI models from Ollama** — a client entry declaring `type: ollama` with `model: gpt-4o-mini` made the engine retry `ollama pull gpt-4o-mini` forever. Overlay registration now coerces such entries to `type: openai`, and they are excluded from the Ollama ensure queue.
- **Warm-pool provider recovery returns stale failure** — on retry, `dispatch_step_via_warm_pool` reuses the same `step_id` and `wait_for_warm_pool_result` accepted the previous attempt's `result.json` immediately (~0.3 ms), discarding a successful re-execution. Now invalidates the prior result before enqueue and ignores results older than the enqueue timestamp.
- **Jetson granite-code OOM (128k KV cache)** — `granite-code` (Granite 3B Code Instruct 128k) sized a ~39 GiB KV cache and crashed the Ollama runner (`cudaMalloc failed` / `llama runner process has terminated`). Daemon now sets `OLLAMA_CONTEXT_LENGTH=16384` (overridable via `AGENTIC_OLLAMA_CONTEXT_LENGTH`); Jetson agent YAMLs can also set per-agent `num_ctx`, forwarded into the CrewAI/LiteLLM call. Corrected `ollama_lfm2_5_thinking` `min_vram_gb` from 14 → 4 (model is ~731 MB).
- **Chat agent dropdown ignored the active catalog** — the web "Select agent provider" list was hardcoded to the bundled `config/agent_providers`, so on Jetson it advertised desktop-only agents (e.g. `ollama_granite_code`, `ollama_lfm2_5_thinking`, `ollama_olmo2`) that the orchestrator's edge catalog never planned against; selecting them was silently dropped. `server.mjs` now resolves the dropdown catalog from `AGENTIC_AGENT_PROVIDERS_CATALOG` (relative to the tool root, matching `main.py`), so the UI matches what the planner uses. Added Jetson-tuned variants of those three agents (`selfcontained: false`, in-cluster host) plus their tags in `jetson-pull-ollama-models.sh`.
- **Dynamic planner hard-fails on stale agent chips** — when chat `selectedAgentProviderIds` name agents missing from the edge catalog (or filtered by hardware / unpulled models), the planner now keeps only survivors; if none survive it ignores the selection and uses the full filtered catalog instead of raising `No agent providers left after applying explicit agent selection`.
- **Planner Ollama ensure noise under managed_k8s** — `ensure_planner_runtime_if_ollama` no longer tries the host `ollama` binary at `127.0.0.1` when ownership is `external` / `managed_k8s`; it skips ensure and (when spawn is allowed) uses `OLLAMA_API_BASE` via `litellm_api_base_for_ollama`. Jetson mounts `runtime_bootstrap.py` / `ollama_catalog_filter.py` / `host_metrics.py` from the git hostPath (orchestration ConfigMap is at the 1 MiB limit).
- **Dynamic planner schedules unpulled Ollama models** — catalog entries whose `model` is missing from `OLLAMA_API_BASE` `/api/tags` are skipped (e.g. chat chips naming `ollama_mistral_nemo` when `mistral-nemo` is not pulled). Log: `skipping '…': model '…' not pulled`. Disable with `AGENTIC_DISABLE_OLLAMA_PULL_FILTER=1`.
- **Traces sequence labels client as app id** — Mermaid left lifeline shows `ao-chat` / Reach `appId` from `request_start` instead of the generic `client` label.
- **Warm-pool steps omit Token usage** — `execute_step` (k8s warm-pool / Jobs) kicked off CrewAI without installing the LiteLLM usage callback or recording crew token totals, so Jetson Admin Token usage stayed nearly empty aside from planner rows. Install the same hooks as in-process crew runs.
- **Warm-pool Admin Traces / usage hostPaths** — workers wrote `__orchestrator_run_traces__` and `__orchestrator_llm_usage__` into the ephemeral pod FS, so Jetson Admin Traces stayed empty. Mount the same host dirs as coordinator/engine by default (`warm-pool.yaml` + deploy patches).
- **Warm-pool / tool hotfix missing `agent_allowlist`** — hotfixed `dynamic_planner` / `dynamic_run` imported `orchestration.agent_allowlist` which was not in the ConfigMap or volume mounts, so Ada chat planning failed with `No module named 'orchestration.agent_allowlist'`. Also mount `session_env` + `catalog_credentials`.
- **Traces sequence shows executed spans only** — plan/decision no longer synthesize fake `select` / step call arrows to agents, MCPs, or skills. Planned choices stay as notes on the planner; lifelines and message arrows appear only when `agent_start` / `step_start` / `model_call` / `tool_call` / `mcp_call` (etc.) actually fire.
- **Traces sequence token help** — model_call arrows keep normal messages (model name outbound, `ok` return). A topology-style `?` chip to the right of each shows `prompt=…` on the outbound call and `completion=…` on the return (hover).
- **Engine warm-pool hang (Reach/Comstar)** — `agentic-engine` now mounts PVC `agentic-run-store` at `/run/store` and sets `AGENTIC_RUN_STORE_PATH=/run/store` (overriding the host-path value in the env Secret). Steps were enqueued into pod-local `/var/lib/agentic/run-store` while warm-pool workers polled the shared PVC, so runs stalled at `step_start` until the client timed out.
- **Dynamic planner domain suppression** — catalog filtering scores only the current user turn (`Current request:` / `User message:`), not Comstar/OpenClaw memory preambles, so `gpt_research` / `claude_research` are no longer dropped on research asks wrapped in hallway history.
- **Topology / engine probes with mTLS** — mount host `__orchestrator_mtls__/ca` into the coordinator so Admin can trust the engine HTTPS cert (`AGENTIC_SERVE_TLS_CA_FILE`). Missing CA made engine unreachable → Planner failed and Reach apps (e.g. Comstar) disappeared from Topology.
- **Topology Reach agents** — surface Reach `allowedAgentProviderIds` (stock allowlist) alongside packed `client.*` overlays under each app / Agents cluster.

### Changed

- **Chat agent picker is a searchable list** — the Agents `<select>` is now a combobox: free-text search across agent id, backend, role, and planner hint (all tokens must match), plus an **All** button that expands the entire active catalog grouped by backend. Selected agents move to chips and are excluded from the list; arrow keys + Enter add the highlighted entry, Escape collapses. The list expands in flow because the settings form sits in a scrollable rail/sheet that would clip an overlay.
- **Jetson Ollama pull script** — `jetson-pull-ollama-models.sh` pulls CORE models first (planner + common edge set), then OPTIONAL catalog tags; `AGENTIC_JETSON_PULL_OPTIONAL_MODELS=0` skips optional. Catalog README documents chip override vs env pin and pulled-model scheduling.
- **Jetson storage on NVMe** — project canonical path `/mnt/nvme/projects/agentic-orchestration` (symlink from `/var/projects/agentic-orchestration`); Ollama models on `/mnt/nvme/ollama/models` instead of NFS. One-time: `scripts/jetson-migrate-to-nvme.sh`.
- **Token usage by agent** — Admin Token dashboard donut is **By agent** (catalog agent provider id) instead of By model. Each model call is attributed to the active agent; historical rows fall back to run-trace `agent_start` / unique catalog model→agent maps when the ledger predates `agentProviderId`.
- **Shared model labels** — LiteLLM prefixes (`ollama/…`) are stripped in the usage ledger and Admin rollups so `ollama/qwen2.5:14b-instruct` and `qwen2.5:14b-instruct` count as one model.
- **Token usage time range** — default spend window is the rolling past **6 hours** (running totals on the chart). Toolbar filters: 6 hours, 1 day, 7 days, 15 days, 30 days. Short windows use 15-minute / hourly buckets; longer windows stay daily.

## [2.2.0] - 2026-08-13

### Added

- **Per-app agent allowlists + Reach session env** — enable stock agents (e.g. `gpt_research`) per `appId` via Admin prefs or Reach `allowedAgentProviderIds`; pass provider secrets (`OPENAI_API_KEY`, …) on `session_overlay_register.env` so Comstar can use its own keys without sharing Home Assistant’s host env. Session env is ContextVar-scoped (safe under concurrent WS runs).

### Changed

- **App prefs** — `allowedAgentProviderIds` sticky allowlist (empty = unrestricted); Admin Access UI field; HTTP/orchestrate intersects request pins with app allowlist.

## [2.1.0] - 2026-08-12

### Fixed

- **Token usage donuts** — charts fill their card width (square host), center labels use on-surface color (readable on dark theme) with smaller type on narrow breakpoints, and live WebSocket updates mutate Apex series in place instead of remounting (no more ~1–2s flicker).
- **In-process regression unpack** — `test_dynamic_workflow_path` expects the 4-tuple from `_run_dynamic_workflow_with_hf_fallback` (exit, text, cfg, execution).

### Added

- **Per-app dynamic planning** — sticky prefs keyed by `appId` (`app-prefs.json` beside API tokens): `dynamicPlanning` + `defaultRunMode`. Admin **Access → Dynamic planning by app**; `GET/PUT /api/v1/admin/app-prefs`. HTTP `/api/v1/orchestrate` and `/v1/chat/completions` resolve `runMode` as request → app prefs → default. Engine WS `chat` honors `runMode` / `appId` (Reach overlays supply `appId` when omitted). Reach clients call `SessionBridge.chat` / `runDynamic` for per-call planning.
- **Run-centric observability** — server-minted `run_id` on engine WS / web spawn (`AGENTIC_RUN_ID` / `--run-id`); structured `emit_log` on engine, in-process, subprocess, and K8s Job wait paths; Admin Runs surfaces step errors / outcome / `k8s_jobs`; sessions persist `last_run_id` / `last_exit_code` / `last_error` / `last_k8s_jobs`; Overview `?runId=` filters live logs and can follow worker pods; engine/coordinator K8s probes use HTTP `/health` and `/api/ping`; thin Prometheus `/metrics` on engine + web; opt-in Sentry via `AGENTIC_SENTRY_DSN` / `AGENTIC_WEB_SENTRY_DSN`.
- **Request traces (sequence)** — per-`run_id` JSONL under `__orchestrator_run_traces__/`; Admin **Traces** page (`/admin/traces`) renders a Mermaid sequence (planner → agents / MCP / skills); `GET /api/v1/admin/traces` and `…/traces/:runId` (also `…/runs/:id/trace`).
- **Engine probes over TLS** — `agentic-engine` readiness/liveness use `httpGet` with `scheme: HTTPS` so probes work when the daemon serves TLS (plain HTTP probes caused EOF / restarts).
- **Weather MCP** — shipped catalog `weather_mcp` (`npx @dangahagan/weather-mcp`); opt-in `AGENTIC_MCP_WEATHER_ENABLED`; Jetson worker stdio allowlist; smoke `workflow_weather_mcp_smoke.yaml`.
- **Ollama wiki guide** — canonical [[Ollama]] page for ownership modes: reuse existing (`external`), AO child `ollama serve` (`managed_process`), or in-cluster `agentic-ollama` (`managed_k8s`). Infrastructure / System-architecture / Configuration / Topology updated; edge lab defaults documented.
- **Topology wiki stubs** — dedicated anchors for Kubernetes inventory (`#k8s-node`, `#k8s-pod`, `#k8s-service`) and in-cluster Ollama (`#k8s-ollama`); Ollama model-runtime stub covers ownership modes; Topology help deep-links updated. `agentic-ollama` added to known k8s workload specs.
- **Ollama ownership modes** — `AGENTIC_OLLAMA_MODE=auto|external|managed_process|managed_k8s`. Auto uses a healthy `OLLAMA_API_BASE` as external (bring-your-own); otherwise spawns a child `ollama serve` on standalone or expects Deployment `agentic-ollama` on Kubernetes (`scripts/jetson-enable-ollama.sh`). Admin Control restarts only AO-owned Ollama.
- **Edge default: in-cluster Ollama** — `config/env.jetson` sets `AGENTIC_OLLAMA_MODE=managed_k8s` and `OLLAMA_API_BASE=http://agentic-ollama:11434`. Migrate with `scripts/jetson-migrate-ollama-to-k8s.sh`: Ada copies models into `var/ollama-models` and runs `ollama/ollama`; Jetson keeps NFS models and runs the host `ollama` binary via a privileged nsenter pod (avoids the ~6.7GiB dustynv image on a small rootfs).
- **Admin Control** — Operate → Control restarts allowlisted AO apps (coordinator, engine, warm-pool, broker, MCP sidecars, AO-owned Ollama), the Kubernetes stack (coordinator last), or the host. `POST /api/v1/admin/control/restart` with confirm `REBOOT` for the server. Host reboot uses sysrq; Ollama restart follows `AGENTIC_OLLAMA_MODE` (external instances are not restarted).
- **Reach app client IPs on Topology** — engine WebSocket peer IP (X-Forwarded-For / socket) is stored on session overlays and shown on Reach Application nodes + Connecting IPs in the node modal.
- **Kubernetes expand: nodes, pods, services, network paths** — expanding Kubernetes shows labeled containment frames: outer **Kubernetes**, per-**node** frames with pods nested tightly underneath, and a **Services** group. Hierarchy uses frames (not parent→child arrows); Service→Pod endpoint edges remain. Coordinator RBAC gains `services`/`endpoints` list plus optional ClusterRole for Nodes.
- **Topology full screen** — maximize on the canvas (and Full screen in the toolbar) expands the diagram over the Admin chrome; Esc or minimize exits. Works even when the page would otherwise force table view.

### Fixed

- **English-default reply locale / CJK leak guard** — Qwen-style mid-answer flips into Chinese (or full-CJK follow-ups) are stripped in `sanitize_user_facing_prose` / web `text-normalize` when `AGENTIC_REPLY_LOCALE=en` (default). Harness `forbids_regex` on general/voice/research/write/reason; impartial QA merges the same assertion (plus `config/impartial_qa_assertions.json` on edge). Qwen provider prompts and delivery-format suffix require matching the user language.
- **Voice JSON → prose** — when a Final Answer is a JSON object/array (common on COMSTAR / HA tool turns), `sanitize_user_facing_prose` unwraps speakable fields (`spoken`, `answer`, `text`, …) and blanks opaque machine dumps so TTS does not read braces aloud.
- **Topology never shows `unknown`** — idle SessionBridge (engine up, no Reach sessions) is healthy; disabled/unset/not-deployed nodes are offline; first-party UIs without a minted token are degraded. Question-mark glyph removed from the legend.
- **Topology edge routing** — wires never leave the canvas on the left (no more clipped arrows beside SessionBridge / Engine / Planner). Skip-level same-row edges (SessionBridge → LocalMcpHost / SpeechClient, Engine → non-adjacent endpoints) attach on the top and run in the inter-row gutter instead of a bundle of horizontals through OverlayPacker and neighbors.
- **`/v1/chat/completions` HA / OpenAI SDK routing** — stopped hard-wiring every completion through `main.py` (which broke ADA vision on missing Ollama and overloaded Jetson under sequential watering). Default **auto** backend: `gpt-*` / `o1*` → OpenAI cloud (`OPENAI_API_KEY`); Ollama `name:tag` → `OLLAMA_API_BASE` OpenAI-compat API (concurrency-capped); otherwise orchestrate. Override with `AGENTIC_CHAT_COMPLETIONS_BACKEND` or `agentic.backend` / `agentic.runMode`. Hotfix mounts include `chat-completions-backend.mjs`.
- **Topology Application family frames** — **Reach apps** / **Web API** group frames are hidden when that family has no apps (no more “No Reach clients” placeholder card).
- **Topology health glyphs** — each node status has its own mark: green check (healthy), yellow caution triangle (degraded), red X (failed), spinner (starting), down-arrow (draining), slashed circle (offline). Legend and table use the same icons.
- **Jetson web hotfix mounts `admin-k8s.mjs`** — expandable Kubernetes Topology imports this module; without the ConfigMap + volume mount the coordinator CrashLoopBackOff'd after hotfix.
- **Topology Reach / Application bands** — when the engine is up, Reach components (SessionBridge, OverlayPacker, …) always appear; Application shows a waiting placeholder until a Reach client registers a session overlay (mTLS enroll alone is not enough).

### Changed

- **API authentication always required** — `POST /api/v1/orchestrate`, `/v1/chat/completions`, and `/v1/responses` never accept anonymous calls. Minted Bearer tokens (or env shared-secret fallback) are mandatory. First-party UIs use reserved auto-assigned tokens: **`ao-web`** for Admin (`/admin`) and **`ao-chat`** for the chat page (`/`). Until each is minted, only Access bootstrap (and open chat until `ao-chat` is assigned) stays available. Minting auto-assigns the secret to that UI. Shared `/api/session` accepts either first-party token.
- **Topology “Owned by app”** — badge only on Application injection children (Client UI, Domain overlays, Local tools). Shared Reach / AO core (session bridge, mTLS enroller, planner, catalogs, speech endpoints, …) no longer claim app ownership; catalogs still list live `client.*` overlays by `appId`.
- **Topology live probes** — Ollama, speech STT/TTS, catalogs, planner, execution, storage/GPU, and engine endpoints are instrumented. Remote LLMs are not HTTP-probed (no paid-API pings): keys set → healthy, unset → offline. Declared in `capabilities.nodeProbes`. Speech probes prefer `AGENTIC_SPEECH_ADVERTISE_*` (and in-cluster `host.k3s.internal`) over pod-local `127.0.0.1`.
- **Expandable Topology panels** — Application and Kubernetes accordion headers use the wider panel width; Kubernetes expands with a group frame (same pattern as app folders). Wiki anchors: `#expandable-panels`, `#app-accordion`, `#platform-expand`, plus per-workload `#k8s-*`.
- **Topology band labels** — band 2 uses the AO mark + “Reach” (no text “AO”); band 3 shows the AO mark left of “Agentic Orchestration”.
- **Topology Live stamp** — locale-friendly medium date + short time instead of raw ISO.

### Added

- **Topology first-party Web UIs** — Application band splits into **Reach apps** (left) and **Web API** (right) families. **ao-web** / **ao-chat**, minted external **appId** tokens (one node per appId), and OpenClaw sit in Web API with **bypass** edges to Web UI. Node modals list connecting client IPs from the Access usage ledger. Healthy when the matching token was used recently (first-party: when assigned).
- **Admin API access tokens** — mint/revoke Bearer tokens on Access (`GET/POST/DELETE /api/v1/admin/tokens`) with hashed store under `__orchestrator_api_tokens__/` (hostPath `var/agentic-api-tokens` on edge). Orchestrate / chat / responses accept minted tokens or the env shared-secret fallback; usage ledger records appId, IP, path, status, latency.
- **mTLS per-client revoke** — deny one enrolled Reach client by cert serial or CN (`revoked.json`) without rotating the CA. Enforced on engine HTTP + WebSocket; Admin Access → mTLS clients; CLI `revoke-client` / `unrevoke-client`.
- **Admin mTLS enroll-token mint** — Access → mTLS clients → **Mint enroll token** (one-time Reach clients cert enroll; not an `ao_…` API token).
- **Topology Application band by appId** — each connected Reach client (stable client `appId`s) is a group with instance count plus Client UI / Domain overlays / Local tools. **Owned by app** on those injection children only; catalogs list live Reach overlay ids by `appId`.
- **Topology Application accordion panels** — apps start as minimized panels left-to-right; expand one to reveal its components while other apps grey out and stay collapsed.
- **Topology catalog app members** — Agents / MCP servers / Skills (and MCP sidecars) modals list live Reach overlay ids grouped by `appId` (which `client.*` agents/MCPs/skills each connected app registered).

## [2.0.0] - 2026-08-08

### Breaking

- **Reach `appId` required** — `session_overlay_register` must include `appId` / `app_id` (stable client id such as `myapp` or `field-client`). Missing or invalid values receive `session_overlay_denied` (`app_id_required` / `app_id_invalid`). Active session snapshots expose `appId`. Requires AO Reach ≥ 0.5.0.

### Added

- **Host CPU/GPU temperature (°C)** — `cpu.tempC` / `gpu.tempC` in host metrics (nvidia-smi, Jetson jtop/tegrastats, AMD hwmon, thermal zones). Admin Overview charts plot Temp on a right-hand Celsius axis beside utilization %.
- **Thermal operating-range library** — curated CSV at `assets/thermal-operating-ranges.csv` (raw GitHub URL) matching CPU/GPU names to min/max °C for chart axes; Overview Temp Y-axis stays stable (no 0–4 °C collapse) with continuous series (no gaps).
- **AO brand mark** — letter-A / orchestration-arrow lockup under `assets/brand/` (SVGs, favicons, BRAND.md). Wired into Admin, chat UI, GitHub Pages docs/landing, READMEs, and wiki.

### Fixed

- **Web UI Chrome slowdown on long-lived tabs** — pause host-metrics subscribe/paint while the tab is hidden; throttle chart redraws; shrink metrics history; cap crew-log text/SVG and in-memory chat transcript/DOM growth.
- **Per-platform GPU host metrics** — shared `var/agentic-metrics/` for Jetson (`jtop-metrics.json`), discrete CUDA (`nvidia-metrics.json`), and AMD (`amd-metrics.json`). Deploy auto-selects the writer via `install-host-gpu-metrics.sh`. Restores Ada/CUDA GPU util after the Jetson path remount.
- **Jetson GPU metrics** — writer falls back to `tegrastats` when jtop group/socket is unavailable; metrics JSON lives under `var/agentic-metrics` (user-writable) and is mounted into coordinator/engine instead of empty `/var/run/agentic`.
- **Admin topology engine probe** — check in-cluster `agentic-engine` / `host.k3s.internal` (not coordinator loopback); TLS health probes allow the cluster self-signed cert.
- **Admin toolbar notifications** — replaced Fuse demo notices with live topology attention items.
- **Admin effective values** — unset keys show code defaults instead of bare `UNSET`; TLS path keys are not masked as secrets; Kubernetes injected `*_SERVICE_*` / `*_PORT_*_TCP*` vars filtered from All settings by default.

### Changed

- **AO Admin Fuse-only UI** — Fuse theme defaults (`#1565C0`, system scheme), Orders status pills, Material cards/tables/settings shells only; removed custom AO tokens/colors and non-Fuse chrome.
- **Admin Overview** — attention-first triage, collapsed live logs, named healthy components, support-bundle export.

## [1.30.1] - 2026-08-08

### Fixed

- **Coordinator crash on `/api/session`** — `generateWebSessionId` now uses `node:crypto` so Node 18 images no longer throw `ReferenceError: crypto is not defined` (CrashLoopBackOff).
- **Admin fonts** — Geist `@font-face` URLs point at `/admin/fonts/...` so they load under the Admin base href.

## [1.30.0] - 2026-08-07

### Added

- **AO Admin Phase 0** — Fuse Angular Control Plane at `/admin/` (read-only). Web Admin API: `/api/v1/admin/config/effective`, `/catalogs/*`, `/health/topology`, `/storage`. Secrets never returned. Chat header links to Admin; Jetson/NVR mounts built SPA via hostPath.

### Fixed

- **Server cert IP SANs** — `issue-server --san 10.0.10.16` encodes an **IP Address** SAN (not `DNS:10.0.10.16`) so Dart/Reach clients can dial the engine by IP.

## [1.29.0] - 2026-08-07

### Added

- **Engine mTLS + Reach enrollment** — optional TLS on `python -m orchestration.serve` via `AGENTIC_SERVE_TLS_CERTFILE` / `KEYFILE` / `CA_FILE`. When a client CA is set, protected routes and `/ws` require a verified client certificate (enroll/CA/health stay server-TLS-only). Embedded CA + CLI: `python -m orchestration.serve.mtls init-ca|issue-server|mint-token`. `POST /api/v1/mtls/enroll` (token + CSR) and `GET /api/v1/mtls/ca`. Verified peer cert CN/SAN becomes user identity (wins over headers).

## [1.28.1] - 2026-08-04

### Fixed

- **`direct_agent` empty replies** — attaches agent-entry `skills` (and defaults `mcp_providers` when the caller omits `mcpProviderIds`), strips Reach-baked backstory skill text before catalog re-inject, recovers MCP tool-call leaks like `execute_step`, and raises `DirectAgentEmptyAnswerError` so WebSocket `run_end` / REST `ok: false` instead of silent success with no stdout.
- **Unusable CrewAI tool-stall prose** — answers that ask the user to “share the tool result” are treated as unusable and enter MCP recovery (same path as tool-call leaks).
- **K8s session-overlay MCPs** — `apply_kubernetes_mcp_catalog_policy` keeps all `client.*` catalog entries (HTTP and tunnel), not only `tunnel://session-mcp/` URLs.

### Added

- **`voice` agent harness profile** — `config/agent_harnesses/voice.yaml` for Reach clients agents with `harness_profile: voice`.

## [1.28.0] - 2026-08-03

### Added

- **Speech sidecars + hello advertisement** — optional OpenAI-compatible STT/TTS processes under `agentic-orchestration-tool/speech/` (faster-whisper + sherpa Piper). When `AGENTIC_SPEECH_ENABLED=1`, engine WebSocket `hello` includes a `speech` block with client-facing base URLs for AO Reach `SpeechClient`. Default off; existing overlays/tunnels unchanged.

## [1.27.4] - 2026-07-31

### Fixed

- **GPU monitor on k8s NVIDIA hosts** — engine pods without `/dev/nvidia*` now read live util + VRAM from a host `nvidia-smi` writer (`agentic-nvidia-metrics.service` → `/var/run/agentic/nvidia-metrics.json`, env `AGENTIC_NVIDIA_HOST_METRICS_PATH`). Client system monitors can show GPU % and used/total VRAM instead of assume-only totals.
- **Session-tunnel MCPs under k8s catalog policy** — `apply_kubernetes_mcp_catalog_policy` no longer strips `client.*` entries whose `streamable_http.url` starts with `tunnel://session-mcp/`, so `direct_agent` `mcpProviderIds` resolve after `session_overlay_ack`. Stock stdio allowlists unchanged; non-tunnel `client.*` HTTPS entries still require `AGENTIC_K8S_EXTRA_HTTP_MCPS`.

## [1.27.3] - 2026-07-30

### Fixed

- **REST direct-agent sees session overlays** — `POST /api/v1/direct-agent` binds overlay catalog context from identity headers so `client.*` agents registered over WS resolve on REST too.
- **Per-host env template** — `jetson-apply-env.sh` prefers `config/env.host` (gitignored) over `env.jetson` so non-Jetson k8s hosts are not forced onto Jetson catalogs.

## [1.27.2] - 2026-07-30

### Fixed

- **Jetson Ollama k8s fix on fresh hosts** — `jetson-fix-ollama-k8s.sh` no longer fails when `agentic-orchestration` namespace is not created yet.



## [1.27.1] - 2026-07-30

### Added

- **Session-overlay Ollama ensure** — on `session_overlay_register`, AO resolves each `client.*` ollama agent's API base from `OLLAMA_API_BASE` / `OLLAMA_HOST` when `ollama_host` is omitted or `workflow`, checks `/api/tags`, and HTTP-pulls missing models (no install/spawn in the engine pod). Bypasses the k8s `selfcontained` gate that previously skipped pulls. Also runs on first use for `client.*` agents. Disable with `AGENTIC_SERVE_SESSION_OVERLAY_ENSURE_OLLAMA=0`.

## [1.27.0] - 2026-07-30

### Added

- **Session overlay + MCP tunnel (opt-in)** — WebSocket clients can register ephemeral `client.*` agent/MCP/skill dicts (`session_overlay_register` / `clear`) when `AGENTIC_SERVE_SESSION_OVERLAY=1`. Session MCP entries use `tunnel://session-mcp/<alias>`; with `AGENTIC_SERVE_MCP_TUNNEL=1` the daemon proxies HTTP via `mcp_tunnel_request` / `mcp_tunnel_response` on the owning socket (loopback only — never dials the client LAN; stdio rejected in overlays). Evict on disconnect, clear, and TTL. Optional `mcpProviderIds` on REST + WS `direct_agent` forwards to `run_direct_agent`. Flags default off; Node `server.mjs` unchanged.

## [1.26.1] - 2026-07-30

### Fixed

- **Catalog VRAM filtering uses AMD/Intel too** — `filter_catalog_by_vram` only consulted `nvidia-smi`, so on a Mac with a Radeon (or Linux amdgpu) AO treated VRAM as unknown and kept oversized Ollama providers. It now uses `detect_vram_gb_available()` (NVIDIA → macOS AMD/Intel → Linux amdgpu → assume/env). Engine `/health` exposes a `hardware` snapshot (`architectures`, `vramGbAvailable`, `gpu.name` / vendor / VRAM) so AO and clients can see what the host actually is.

## [1.26.0] - 2026-07-30

### Added

- **AMD / Intel GPU metrics (alongside NVIDIA)** — `host_metrics.sample_gpu()` now also samples macOS AMD/Intel via `system_profiler` + IORegistry (`IOAccelerator`), Linux AMD via amdgpu sysfs (`mem_info_vram_*`, `gpu_busy_percent`), and a Linux Intel i915 identity stub. Prefers dedicated `VRAM (Total)` over dynamic Intel pools; never treats GART aperture as board VRAM. nvidia-smi stays first. Resident VRAM planning / architecture detection also see non-NVIDIA GPUs. Apple Silicon may report util only; unified-memory VRAM stays null/`assume`.

## [1.25.1] - 2026-07-30

### Fixed

- **macOS host metrics (Intel + Apple Silicon)** — Darwin no longer returns permanent `cpu.percent: null` or `memory.usedPercent: 100` with `availableBytes: 0`. CPU uses Mach `host_statistics` / `HOST_CPU_LOAD_INFO` (same idle/total delta as Linux/Windows; arch-agnostic, including Rosetta). Memory uses `sysctl hw.memsize` + `vm_stat` (page size from the header — 4096 or 16384). Apple Silicon `gpu.*` stays null/`assume` (no fake VRAM from unified memory). Linux `/proc`, Windows ctypes, and Jetson jtop paths unchanged.
- **Linux meminfo without MemAvailable** — when `MemTotal` is present but `MemAvailable` is missing, `usedPercent` is `null` instead of lying at 100% (same “don’t invent” policy as Darwin).

## [1.25.0] - 2026-07-30

### Added

- **Direct-agent JSON mode** — optional `responseFormat: { type: "json_object" }` and `jsonSchema` on `POST /api/v1/direct-agent` (and WS). Ollama uses `/api/chat` `format`; other providers use LiteLLM `response_format`. Success `text` is strict `json.loads` (no fence stripping); parse/schema failures return HTTP 200 with `ok: false` so clients can fall back. Documented that `AGENTIC_OLLAMA_KEEPALIVE_MODELS` may include the meeting-router model tag (same tag as meeting agents → VRAM once).

## [1.24.5] - 2026-07-30

### Fixed

- **Windows Ollama teardown verification** — stop path only force-kills the AO-registered spawn PID if it is still listening (never massacres foreign listeners on `:11434`). `register_serve` records the listen port for that check.

### Added

- **Ollama shutdown e2e** (`tests/test_ollama_serve_shutdown_e2e.py`, opt-in `AGENTIC_OLLAMA_SHUTDOWN_E2E=1`) — start AO-owned `ollama serve` on a dedicated port → query → `taskkill /T /F` the AO process → assert the dedicated Ollama is dead (Job Object path). Optional `AGENTIC_OLLAMA_SHUTDOWN_E2E_SERVE=1` covers start → query → force-stop.

## [1.24.4] - 2026-07-30

### Fixed

- **Windows: AO-started Ollama actually dies with AO** — `ollama serve` is no longer started with a detached session that orphans runners under `taskkill /F` of the sidecar. Children go in a Job Object with `KILL_ON_JOB_CLOSE` (ctypes, no pywin32); stop paths also `taskkill /T /F` the recorded PID. Console Ctrl handler + existing atexit/lifespan/SIGTERM still call `stop_all_serves`.

## [1.24.3] - 2026-07-30

### Added

- **Meeting-style concurrent residency** — `plan_resident_models(..., required_ids=)` packs a required provider set first and returns `fit: false` + `reason` when VRAM cannot hold it. Providers that share the same Ollama model tag only charge VRAM once (SE+BizDev on one 3b). Keepalive accepts `AGENTIC_OLLAMA_KEEPALIVE_MODELS` (comma-separated); engine lifespan starts/stops the loop; `/health` exposes `resident.keepaliveModels` / `keepaliveOk` / `vramGbAvailable` / `ollamaNumParallel`.
- **`OLLAMA_NUM_PARALLEL` when AO starts Ollama** — embedded `ollama serve` gets `AGENTIC_OLLAMA_NUM_PARALLEL` or `OLLAMA_NUM_PARALLEL` or default `2` so tagged parallel `direct_agent` runs are not serialized to one slot. Documented in `.env.example`.

### Fixed

- **AO-spawned Ollama shuts down with AO** — `ollama serve` processes started by this process are tracked in `orchestration.ollama_serve_lifecycle` and terminated on exit via `atexit`, Unix `SIGTERM` chaining, and the engine FastAPI lifespan shutdown. Pre-existing user/systemd Ollama is never touched (only PIDs we `Popen`'d are registered).

## [1.24.2] - 2026-07-30

### Fixed

- **Windows host metrics CPU/RAM** — `sample_cpu_percent()` uses `GetSystemTimes` instead of process-relative `os.times()` (which stuck at ~100%). `sample_memory()` uses `GlobalMemoryStatusEx` so `totalBytes` / `usedPercent` are real; unknown totals report `usedPercent: null` rather than fake `0.0`. `scope: "host"` only when a mounted proc root is actually readable (Windows default is `runtime`).

### Added

- **Portable GPU util + VRAM used/free** — top-level `gpu` now includes `percent`, `vramUsedGb`, `vramFreeGb`, and `name` from `nvidia-smi` (largest GPU), alongside existing `vramTotalGb` / `vramSource`. Jetson `jetson.gpu` unchanged. `AGENTIC_ASSUME_VRAM_GB` still overrides total (util/used may remain from smi or null).

## [1.24.1] - 2026-07-29

### Added

- **Direct-agent progress for daemon clients** — `run_direct_agent(on_progress=…)` emits ensure / start / generating lines; `build_workflow(on_progress=…)` forwards Ollama ensure messages; Ollama pull lines also fan out through `orchestration.progress_sink`. WebSocket `direct_agent` streams them as `chunk` frames with `stream: "stderr"` and `question_id` (same demux as dynamic `chat`), so clients can distinguish model download from generation. REST `POST /api/v1/direct-agent` remains final-answer JSON (no SSE in this slice).

## [1.24.0] - 2026-07-29

### Added

- **Host metrics portable GPU VRAM** — `sample_host_metrics()` / `GET /api/host-metrics` now include a top-level `gpu` block `{vramTotalGb, vramSource}` from `detect_max_nvidia_vram_gb()` (`nvidia-smi`, or `assume` when `AGENTIC_ASSUME_VRAM_GB` is set). Missing GPU → both fields `null`. Distinct from Jetson `jetson.gpu` (jtop utilization). Enables clients (e.g. client researcher tier pick) to size models without calling the dynamic planner's hardware filter.

- **Jetson Engine API daemon publish** — additive `agentic-engine` Deployment (`deploy/k8s/engine/`) runs `python -m orchestration.serve` beside the Node web UI. hostPort **8765** (Reach client Remote URL `http://<jetson>:8765`) plus NodePort **30765**; web UI stays on **30487**. `scripts/jetson-enable-engine.sh` (called from `jetson-deploy.sh` unless `AGENTIC_JETSON_ENABLE_ENGINE=0`) reuses the coordinator image, hostPath-mounts the git tool tree, and installs `requirements-serve.txt` on first start. Do not point Reach clients at `:30487` — `/api/v1/direct-agent` and `/api/v1/kb/*` exist only on the engine.

### Fixed

- **KB FTS5 search no longer 500s on commas / punctuation** — `sanitize_fts5_query()` strips FTS5 syntax characters (`,`, quotes, `:`, etc.) and boolean keywords before `MATCH`. `search()` and RAG sqlite-fts retrieve share the helper; residual `OperationalError` returns empty hits instead of an unhandled FastAPI Internal Server Error (client "Non-JSON response from AO").

## [1.23.0] - 2026-07-29

### Added

Engine API daemon (Reach client enablement), shipped as slices A–D. Everything here is **additive and
opt-in**: `python main.py` and `agentic-orchestration-web/server.mjs` are untouched defaults, FastAPI
and uvicorn live only in the new `requirements-serve.txt`, and every new on-disk layout dual-reads
the legacy one. See [Engine API daemon plan](docs/engine-daemon-plan/index.md).

**Slice A — daemon skeleton, identity, warm dynamic path**

- **`python -m orchestration.serve` — optional FastAPI + WebSocket daemon** (`orchestration/serve/`: `__main__.py`, `app.py`, `ws.py`). Warm and long-lived: the agent-provider catalog loads once at startup and is reported by `GET /health` (`{ok, version, catalogs}`), so a chat turn no longer pays for Python imports and catalog parsing. REST parity with the Node server (`GET /api/ping`, `GET /api/session`) plus `GET /api/host-metrics`. Binds `127.0.0.1:8765` by default (`AGENTIC_SERVE_HOST` / `AGENTIC_SERVE_PORT`); network binding is an explicit opt-in and prints a trust-boundary warning. `python -m orchestration.serve --check` verifies the extras and exits. Importing `orchestration.serve` is dependency-free — FastAPI is imported only when the app is actually built, and a missing extra raises an `ImportError` naming `requirements-serve.txt` instead of a bare module error.
- **WebSocket protocol port** (`ws://…/ws`) — client `ping`, `client_hello`, `host_metrics_subscribe`, `host_metrics_unsubscribe`, `chat`, `direct_agent`, `rate`; server `hello`, `pong`, `host_metrics`, `preflight`, `run_start`, `chunk`, `run_end`, `error`, `rated`. Message shapes follow `server.mjs` so existing frontends can migrate at no cost.
- **`orchestration/user_context.py` — identity from proxy-forwarded headers**, a port of `agentic-orchestration-web/lib/user-context.mjs` with the same sanitization rules (120-char display names, 128-char `[A-Za-z0-9._-]` session ids, control-char rejection) and the same `web-<12 hex>` fallback session id. `resolve_identity(headers)` returns a frozen `Identity` (`user_name`, `session_id`, `user_id`, `local`); with no headers it is the implicit local user (`user_id="local"`), and `AGENTIC_REQUIRE_IDENTITY=1` raises `IdentityRequiredError` instead — HTTP `401`, WebSocket close `1008` — so a misconfigured server deployment fails loudly rather than merging users. Header names stay configurable through the existing `AGENTIC_WEB_USER_NAME_HEADER` / `AGENTIC_WEB_SESSION_ID_HEADER`. `tests/test_user_context.py` mirrors the Node test module.
- **`orchestration/dynamic_run.py` — the dynamic path in-process.** `run_dynamic_goal()` runs plan → execute → persist through the existing `build_dynamic_workflow_config` and `execute_workflow_config_resolved`, without argparse, interactive prompts, or artifact saving, and streams planner/executor progress to the caller through an `on_progress` callback. `warm_catalogs()` backs the health payload.
- **Per-connection busy lock** for untagged `chat` (Node parity) and `requirements-serve.txt` (`fastapi`, `uvicorn[standard]`, `websockets`).

**Slice B — direct-agent fast path, concurrency, host metrics**

- **`orchestration/direct_agent.py` — "ask agent X, with this context, now."** `run_direct_agent()` bypasses the planner → JSON plan → sequential crew cycle entirely: the caller names the catalog agent and supplies pre-retrieved context, and a one-task `WorkflowConfig` is kicked off through the existing `build_workflow` (the same primitive a society turn uses — no second agent runtime). Reachable as `POST /api/v1/direct-agent` and as a WebSocket `direct_agent` message. The full dynamic planner remains the default for deep multi-step goals.
- **Question-tagged concurrent streaming** — a `question_id` on `chat` / `direct_agent` opts into concurrent runs and is echoed on every `chunk` / `run_end` so clients can demux interleaved answers. Untagged messages keep the one-run-per-connection lock, so nothing about the existing behavior changes. Bounded by `AGENTIC_SERVE_MAX_CONCURRENT_RUNS` (default `8`).
- **`orchestration/host_metrics.py`** — Python port of `agentic-orchestration-web/host-metrics.mjs` with identical payload keys: `/proc` sampling when available (`AGENTIC_HOST_METRICS_PROC_ROOT=/host/proc` for a mounted node `/proc`), memory, load average, and the optional Jetson jtop overlay (`AGENTIC_JETSON_JTOP_METRICS_PATH` → GPU percent/frequency, temperatures, power, `scope: "jetson"`). Served by `GET /api/host-metrics` and pushed every `AGENTIC_WEB_HOST_METRICS_PUSH_MS` (default `2000`) after `host_metrics_subscribe`.
- **Latency budgets as a test** (`tests/test_direct_agent_latency.py`, marker `latency`) — request→first-token and request→complete for the direct path, excluded from the default pytest run and skipped unless `AGENTIC_LATENCY_CI=1`. Budgets come from `AGENTIC_LATENCY_TTFT_MS` / `AGENTIC_LATENCY_COMPLETE_MS`, defaulting tight against a stubbed agent (measuring the fast path's own overhead) and generous under `AGENTIC_LATENCY_LIVE=1` on unknown hardware.

**Slice C — knowledge base as master of record, user dimension, deal scope**

- **Additive KB schema with an in-place migration** (`orchestration/knowledge_base.py`) — `ensure_schema()` now `ALTER`s `user_id`, `deal_id`, `scope`, `source_id`, `vintage`, and `content_hash` onto an existing `docs` table and backfills legacy rows to `scope='global'`, so a v1 `kb.sqlite3` keeps working untouched. FTS5 gains the delete/update triggers the append-only v1 schema did not need.
- **Two-tier scoping with deal precedence** — `search()` takes optional `scope` / `deal_id` / `user_id`; with none of them the behavior is exactly today's (all documents, bm25 order). Given a `deal_id`, deal hits are returned first and global-tier hits fill the remainder, so deal facts override company-tier documents on conflict; `scope="deal"` excludes the global tier. A `user_id` filter still shows unattributed (shared) rows.
- **Ingestion APIs** — `upsert_by_source()` for incremental re-sync (`inserted` / `updated` / `unchanged` by `content_hash`, replacing the row in place so stale text leaves the FTS index), `delete_by_scope(deal_id=…)` for deal lifecycle, `delete_by_source()` for source prune, and `fast_ingest()` for sub-second ad-hoc drops (index now, enrich later — `enqueue_enrich()` is a deliberate v1 no-op). `add_document()` gained the same optional kwargs and its default call is byte-for-byte the legacy insert.
- **Daemon KB routes** — `POST /api/v1/kb/ingest`, `POST /api/v1/kb/upsert`, `DELETE /api/v1/kb/scope/{deal_id}`, `GET /api/v1/kb/search?q=`.
- **User dimension across existing state, all opt-in and dual-read** — `session_file_path(tool_root, slug, user_id=…)` uses `__orchestrator_sessions__/users/<user_id>/<slug>.json` under `AGENTIC_SESSION_USER_NAMESPACE=1`, an existing legacy `<slug>.json` still wins, and `load_session()` falls back to the legacy file when the namespaced one was never written. `append_trace_event()` / `enqueue_user_rating()` accept an optional `user_id` and omit the field entirely when it is absent. `allocate_run_store_root()` accepts `user_id` and prefixes shared roots with `users/<user_id>/` under `AGENTIC_RUN_STORE_USER_NAMESPACE=1`.
- **`orchestration/deal_auth.py` — deal membership, the only authorization the engine owns.** A JSON store at `__orchestrator_deals__/members.json` maps deal → members → role (`viewer` < `editor` < `owner`); `check_deal_access()` gates the deal-scoped KB routes. Local mode is trivially permissive, requests without a deal id are never gated, and in server mode (`AGENTIC_REQUIRE_IDENTITY=1`, or `AGENTIC_DEAL_AUTH=1` on its own) an empty membership file denies everything — the safe default for a fresh deployment. Deals are keyed by user identity plus deal id, never by proxy session.

**Slice D — concurrent resident model planning**

- **`plan_resident_models()`** (`orchestration/hardware_profile.py`) moves hardware awareness from per-model *filtering* toward planning a **concurrently resident** set: providers are packed smallest-requirement-first up to `AGENTIC_VRAM_GB` (or the detected GPU) minus `AGENTIC_RESIDENT_HEADROOM_GB`, capped at `AGENTIC_MAX_RESIDENT_MODELS`, and every rejection comes back with a reason and its requirement. Providers with no VRAM requirement are always resident. Graceful degradation is explicit: an unknown budget keeps one resident local model and a too-small budget returns an empty selection rather than raising. `detect_vram_gb_available()` prefers the explicit `AGENTIC_VRAM_GB` budget (unified-memory boards where `nvidia-smi` lies or is absent) and otherwise reuses `nvidia-smi` detection with the existing `AGENTIC_MAX_VRAM_*` caps.

**Tests and smoke**

- New pytest modules: `test_user_context.py`, `test_serve_app.py` (REST + identity gating + the full WS protocol, skipped without FastAPI), `test_direct_agent.py`, `test_direct_agent_latency.py`, `test_host_metrics.py`, `test_knowledge_base_scopes.py`, `test_session_user_namespace.py`, `test_deal_auth.py`, `test_hardware_resident_models.py`.
- `scripts/smoke_serve.sh` / `smoke_serve.py` — offline by default and green on a CLI-only install: identity, KB two-tier, host metrics, direct-agent, and resident-planning checks always run, while the FastAPI checks skip with the install hint. `AGENTIC_SMOKE_SERVE_LIVE=1` binds a real uvicorn port and probes `/health`.

## [1.22.0] - 2026-07-29

### Added

- **Impartial QA gate now covers societies and routed static workflows** — the unified gate is no longer wired only into the dynamic paths. A finished `--society` run scores the panel's `final_recommendation_text` against the society goal (`orchestration/society_runtime.py`), with reports written as `society-<session>-<timestamp>.json`; a routed static workflow (`python main.py "goal"`) scores its final text against `TASK`. Both reuse the new shared `finalize_impartial_qa()` / `impartial_qa_gate_failed()` helpers in `orchestration/impartial_qa.py`, which `main.py`'s `_emit_final_qa` now also calls, so all four entry points produce the same `=== Impartial QA (unified gate) ===` block and the same report JSON. A society that produced no text is left alone, and the static path does **not** inherit the legacy standalone faithfulness block, so disabling the gate there restores the previous output exactly.

### Changed

- **Impartial QA gate is on by default, and advisory by default (`AGENTIC_IMPARTIAL_QA` `0` → `1`, `AGENTIC_IMPARTIAL_QA_FAIL` `1` → `0`)** — the gate now runs without being asked for, but it cannot break a run on its own: a failing report is printed and persisted while the exit code stays unchanged until you set `AGENTIC_IMPARTIAL_QA_FAIL=1` for a hard gate. `AGENTIC_IMPARTIAL_QA=0` disables it entirely. The two switches are independent so enabling reporting everywhere carries no rollout risk — in particular the Jetson deployment keeps its current exit codes.
- **Faithfulness now counts against the gate by default (`AGENTIC_IMPARTIAL_QA_FAITHFULNESS_FAIL` `0` → `1`)** — a `high` `hallucination_risk` from `faithfulness_qa_review` marks the report failed instead of being reported alongside a pass. `medium`, `low`, and `unknown` risk never fail, and `AGENTIC_IMPARTIAL_QA_FAITHFULNESS_FAIL=0` opts out. Combined with the advisory default this surfaces hallucination risk in the verdict without changing exit codes.
- **Gate soft-skips instead of claiming a pass when nothing could be checked** — if there are no assertions and no reviewer produced a result, the report is now marked `skipped` rather than `passed`. This is the edge profile in `config/env.jetson`, which turns the judge off (`AGENTIC_LEARNING_EVAL=0`) and faithfulness off (`AGENTIC_FINAL_QA=0`) for latency: the gate reports one skip line and never fails the run. A judge that errors or returns no score is still recorded in the report without failing it.

## [1.21.0] - 2026-07-29

### Added

- **Agent societies — K6.2 (message bus and turn protocols)** — panel members now talk over a threaded message bus instead of having the whole blackboard pasted into every prompt. Messages live under `__orchestrator_sessions__/societies/<slug>/messages/` (`{msg_id}.json` plus an `_index.jsonl` order file and `_cursors.json` read cursors) with `from_agent`, `to_agent` (an `agent_provider_id` or `broadcast`), `thread_id`, `content`, `refs[]`, and `ts` (`orchestration/society_messages.py`: `post_message`, `read_thread`, `list_messages`, `unread_for`, `mark_seen`). Three CrewAI tools are attached to every member turn (`orchestration/society_message_tools.py`): `society_post`, `society_read_thread`, `society_list_agents` — on by default, `AGENTIC_SOCIETY_MESSAGE_TOOLS=0` restores the K6.1 blackboard-excerpt behavior. Each turn description now carries a digest of the last N posts (`AGENTIC_SOCIETY_MESSAGE_SUMMARY_N`, default 8; `AGENTIC_SOCIETY_MESSAGE_SUMMARY_CHARS`, `AGENTIC_SOCIETY_MESSAGE_CHARS`) plus the mail addressed to that member, so prompt size no longer grows linearly with turn count; `blackboard.md` and `transcript.jsonl` stay as the audit trail and the controller's input, and every turn's output is broadcast to thread `main` automatically so the bus stays populated even when a model never calls the tools. New turn-protocol engine (`orchestration/society_protocols.py`) extends the charter `protocol` enum with `moderator_picks` (the facilitator hands the floor to the member it names, parsed from its last post) and `reactive` (whoever has unread directed mail speaks next, then unread broadcasts, oldest-silent first), keeping `round_robin` as the default and `hierarchical` as its alias; no protocol can hand the same member two consecutive turns. Both new protocols implement the phase exit criterion: once a member posts `ready_for_draft`, the seated `writer` (or `domain_expert`) takes the next turn. Charters may list the new tools and protocols (`config/schemas/society_charter.schema.json`, both research-panel example charters). Smoke: `scripts/smoke_society_lite.sh` gains offline message-bus, protocol-selection, and tool-attach checks.

## [1.20.0] - 2026-07-29

### Added

- **Run store backends: S3/MinIO and Redis (`AGENTIC_RUN_STORE_BACKEND`, default `filesystem`)** — the last deferred item from the Kubernetes execution upgrade run-store design. `orchestration/run_store_backends.py` adds `S3RunStore` (keys `{prefix}/{run_id}/{step_id}/result.json`; `AGENTIC_RUN_STORE_S3_BUCKET`, `AGENTIC_RUN_STORE_S3_PREFIX` default `agentic-runs`, `AGENTIC_RUN_STORE_S3_ENDPOINT` for MinIO / Ceph RGW, credentials from `AGENTIC_RUN_STORE_S3_*` or the standard `AWS_*` vars) and `RedisRunStore` (keys `{prefix}:run:{run_id}:step:{step_id}:result`; `AGENTIC_RUN_STORE_REDIS_URL`, `_PREFIX`, optional `_TTL_SECONDS`), selected through the new `run_store_from_env()` factory that `run_store_session()` now uses. Backends are **result** stores: step **specs** stay on the local/PVC workspace (`AGENTIC_RUN_STORE_PATH`) because subprocess workers and Kubernetes Jobs are handed a file path for `--execute-step`, so workers keep writing `result.json` on the shared volume and a worker-written result is promoted to the remote store on first read. `boto3` / `redis` are soft dependencies (`requirements-run-store.txt`) imported only when a remote backend is constructed — the default filesystem path is unchanged. `RunStore` gains `has_step_result()` and `local_root` so `StepCoordinator` and the runners no longer assume a filesystem path. Smoke: `scripts/smoke_run_store_backends.sh` (offline by default; `AGENTIC_SMOKE_RUN_STORE_S3_LIVE=1` / `AGENTIC_SMOKE_RUN_STORE_REDIS_LIVE=1` for live round-trips).

### Changed

- **Kubernetes execution upgrade docs** — S3/Redis run stores are no longer listed as deferred, and per-step Job retry (K3.4–3.5, `step_recovery.py` + `StepCoordinator` retry) is marked as shipped rather than "deferred post-MVP".

## [1.19.0] - 2026-07-29

### Added

- **Impartial QA gate v1 (`AGENTIC_IMPARTIAL_QA`, default off)** — first slice of a single pass/fail check over a *finished* deliverable, replacing the split between the learning-loop eval, harness assertions, and the faithfulness review. `orchestration/impartial_qa.py` scores the user goal plus the final output text by reusing what already exists: deterministic harness assertions (`agent_harness.run_assertions`), the LLM-as-judge score (`dynamic_planner.evaluate_run_quality`, with an optional rubric appended to the goal exactly like harness L3 capability scoring), and `faithfulness_qa_review` — which is reported but only fails the gate under `AGENTIC_IMPARTIAL_QA_FAITHFULNESS_FAIL=1` at high risk. Nothing is re-executed: no crews, no tools, no harness CLI change. When enabled, `--dynamic` and `--dynamic-iterative` finalization emit one `=== Impartial QA (unified gate) ===` block on stderr instead of the separate faithfulness block, persist the report to `__orchestrator_sessions__/impartial_qa/<slug>-<timestamp>.json`, and exit `1` on failure (`AGENTIC_IMPARTIAL_QA_FAIL=1`, after artifacts are saved). Configure with `AGENTIC_IMPARTIAL_QA_MIN_SCORE` (default `0.5`), `AGENTIC_IMPARTIAL_QA_EVAL=0` for assertions-only, `AGENTIC_IMPARTIAL_QA_RUBRIC` / `_RUBRIC_FILE`, `AGENTIC_IMPARTIAL_QA_ASSERTIONS_FILE`, and `AGENTIC_IMPARTIAL_QA_MODEL`. Smoke: `scripts/smoke_impartial_qa.sh` (offline by default; `AGENTIC_SMOKE_IMPARTIAL_LIVE=1` for a real judge pass).

## [1.18.0] - 2026-07-29

### Added

- **Agent societies — Phase 0 + K6.1 (society lite)** — multi-agent panels declared in YAML instead of re-planned every turn. A charter (`config/schemas/society_charter.schema.json`) names the roster (`agent_provider_id` + role), the turn protocol, hard budgets, and stop conditions; `python main.py --society CHARTER.yaml --goal "…"` runs it. Members take **round-robin** turns as single-agent crews (`orchestration/society_runtime.py`) with an append-only blackboard injected into each turn, and state persists under `__orchestrator_sessions__/societies/<slug>/` (`meta.json`, `blackboard.md`, `transcript.jsonl`; `orchestration/society_session.py`). The run stops on a charter `stop_when` phrase (e.g. `facilitator_posts: FINAL_RECOMMENDATION`), on the society controller (`orchestration/society_controller.py`, mirroring the iterative controller: `AGENTIC_SOCIETY_CONTROLLER_MODEL` → `AGENTIC_ITERATIVE_CONTROLLER_MODEL` → `AGENTIC_PLANNER_MODEL`), or on `max_turns` — whichever comes first. New in-process `delegate_task` tool (`orchestration/delegate_task_tool.py`) mirrors the `k8s_delegate_task` argument surface and runs the child inline, debited against `max_delegations` before it executes. Catalog entries opt in with `society_capable: true` (`allow_delegation` stays `false` except on the facilitator entry `ollama_hermes3`). Ships `docs/adr/0001-agent-societies-v1.md` (interaction-mode enum and v1 non-goals: no unbounded spend, no internet-facing societies without auth, no nested societies), the vertical example `examples/verticals/society_research_panel/` (local-Ollama panel plus a Jetson-sized variant, `--example society_research_panel`), a `process: hierarchical` reference workflow (`config/workflows/workflow_society_hierarchical_panel.yaml`), and smoke `scripts/smoke_society_lite.sh` (offline by default; `AGENTIC_SMOKE_SOCIETY_LIVE=1` for a real short run).

## [1.17.0] - 2026-07-29

### Added

- **Cloud anonymization Tier 3** — reversible token maps (`AGENTIC_ANONYMIZE_REVERSIBLE=1`, default) replace PII with unique, recoverable placeholders like `[EMAIL:1]` / `[PERSON:2]` instead of static `[EMAIL]`, backed by a session `TokenMap` (`orchestration/cloud_anonymize_tier3.py`; ContextVar + optional JSON under `__orchestrator_sessions__/anon_maps/<slug>.json`); `restore_tokens()` recovers originals. Optional Presidio NER pass (`AGENTIC_ANONYMIZE_NER=0` default) detects PERSON/LOCATION/NRP entities — soft dependency (`requirements-anonymize.txt`), never hard-fails when Presidio is missing. Tool-call output (fetched pages via `fetch_url_tool.py`, prior-step handoff via `step_context.py`) is now scrubbed before flowing into later steps (`AGENTIC_ANONYMIZE_TOOL_RESULTS=1`, default). Video-frame synopsis (`video_vision_synopsis.py`) prefers a local Ollama vision model (`AGENTIC_ANONYMIZE_VISION_LOCAL=1`, default; `AGENTIC_ANONYMIZE_VISION_MODEL=ollama/llava`) over cloud when anonymization is active, skipping the synopsis (rather than falling back to cloud) if the local model fails.

## [1.16.0] - 2026-07-29

### Added

- **Cloud anonymization (Tier 1+2)** — heuristic PII/secret scrubbing (`orchestration/cloud_anonymize.py`) before cloud planner/agent egress; attachment excerpts, session/KB persistence scrubbed when `AGENTIC_ANONYMIZE_CLOUD=1` (default). Privacy/offline/"use ollama" goals filter cloud catalog types (`AGENTIC_CLOUD_PROVIDER_TYPES`, default `openai,anthropic,huggingface`) and refuse a cloud planner model. Local providers skip redaction. Operators can add YAML regex scrubbers via `config/anonymize_patterns.yaml` / `AGENTIC_ANONYMIZE_PATTERNS_PATH` / `AGENTIC_EXTRA_ANONYMIZE_PATTERNS_PATH`. Heuristic only — not a HIPAA guarantee. Jetson smoke: `scripts/smoke_cloud_anonymize.sh`.

### Fixed

- **Jetson hotfix mounts** — include `cloud_anonymize.py` (and related session/KB modules) in coordinator/warm-pool ConfigMap mounts so orchestrate does not crash on import.
- **Dependabot** — bump docs `nokogiri` to 1.19.4 (Pages Ruby 3.3) and web `dompurify` to 3.4.12.

## [1.15.0] - 2026-07-22

### Added

- **RAG embedding + hybrid backends** — LiteLLM embeddings with a local SQLite vector index (`embedding`), and FTS+embedding reciprocal rank fusion (`hybrid`). Provider/index required at catalog load; embedding failures never silently fall back to FTS. Examples under `config/rag_sources/_examples/`.

## [1.14.0] - 2026-07-21

### Added

- **Bargo Congress Trades MCP** — opt-in Streamable HTTP catalog entry (`config/mcp_providers/bargo_congress.yaml`) gated on `BARGO_API_KEY` for read-only House/Senate STOCK Act trade disclosures.

### Fixed

- **OpenAI chat completions streaming** — orchestrated `POST /v1/chat/completions` accepts `stream: true`, opens SSE immediately (role chunk + keepalives), then emits the full answer as one content delta. Unblocks OpenClaw ≥ 2026.7, which always streams and aborts idle connections while waiting.
- **Jetson OpenClaw MCP bridge** — hostPath-mount OpenClaw-synced MCP YAML (`openclaw-mcp-providers`) and the OpenClaw workspace into coordinator/warm-pool; prepend `/openclaw/mcp-providers` on `AGENTIC_EXTRA_MCP_PROVIDERS_PATH`; allow `openclaw_*` ids in `AGENTIC_K8S_WORKER_STDIO_MCPS` so `openclaw_filesystem` is not stripped by the k8s MCP allowlist.
- **MCP tool-call leak harness** — detect CrewAI/tool-stub Final Answers (`{"name","parameters"}`, `npx_y_…`) without treating legitimate deliverable JSON as a leak; on filesystem MCP steps, recover via deterministic workspace list (`mcp_tool_leak_recovery.py`). Also catches meta echoes like `(Don't use past results here.)` after max iterations, and uses a direct list path for Ollama + “list workspace” goals.
- **OpenClaw MCP API smoke** — `scripts/smoke_openclaw_mcp.sh` (+ `smoke_openclaw_mcp_api.py` / `smoke_openclaw_mcp_cases.json`) posts orchestrate prompts for synced `openclaw_filesystem` (list/read) on Jetson NodePort `30487`; supports `--until-pass` recursive runs.

## [1.13.1] - 2026-07-16

### Fixed

- **CodeQL** — crew log sequence diagram no longer assigns user-derived HTML via `innerHTML` (DOM APIs + `textContent`); fetch_url HTML stripping matches forgiving `</script …>` closing tags (`py/bad-tag-filter`).

## [1.13.0] - 2026-07-16

### Added

- **GHCR multi-arch images** — GitHub Actions publishes `linux/amd64` + `linux/arm64` coordinator/worker images to `ghcr.io/zlatko-lakisic/agentic-orchestrator-*` on `v*` tags; Jetson can pull with `AGENTIC_USE_GHCR=1` instead of on-device `docker build`.
- **Runtime auto-bootstrap** — `AGENTIC_AUTO_ENSURE_RUNTIME=1` (default) ensures Python `.venv` + requirements and, for Ollama agents, install/serve/pull models (not only `selfcontained: true`). Kubernetes Ollama ensure stays gated unless `AGENTIC_AUTO_ENSURE_OLLAMA_IN_K8S=1`.
- **OpenClaw HTTP bridge** — `POST /api/v1/orchestrate` on the web server (`AGENTIC_ORCHESTRATE_API_KEY` or `AGENTIC_CHAT_COMPLETIONS_API_KEY`) for the ClawHub plugin `@zlatko-lakisic/openclaw-agentic-orchestration`.

### Fixed

- **Jetson k3s secret sync** — `jetson-k3s-deploy.sh` env-file awk now dedupes keys correctly (duplicate `AGENTIC_K8S_DELEGATION_ENABLED` no longer breaks `kubectl create secret`).

## [1.12.0] - 2026-07-15

### Added

- **Xquik MCP provider** — opt-in Streamable HTTP catalog entry (`config/mcp_providers/xquik.yaml`) gated on `XQUIK_API_KEY` for X data search, extraction, monitoring, and posting workflows.
- **Media grounding harness** — deterministic ffprobe/ffmpeg facts (scene cuts, audio levels) injected before media Q&A; confabulated answers that contradict evidence are rejected; fixed gate when extraction is unavailable.
- **Skill echo stripping** — `SKILL_ECHO_*` verification tokens removed from user-facing deliverables (audit log only).

### Changed

- Dynamic planner auto-attaches `media_understand` when attachment block lists image/audio/video categories.

### Fixed

- **HA LLM Vision** — vision proxy returns plain `PEOPLE` / `NOPEOPLE` text for Home Assistant image classification.
- **Jetson hotfix ConfigMaps** — replace large ConfigMaps without apply annotations that blocked coordinator rollouts.

## [1.11.0] - 2026-07-08

### Added

- **Upload preview UI** — drag & drop or paperclip attach with pending preview chips (image/video/audio or icon fallback) and per-file cancel before send.
- **Audio uploads** — dedicated byte cap (`AGENTIC_OPENAI_PROXY_MAX_AUDIO_BYTES`) and `audio` attachment category for routing.
- **Media understanding MCPs** — `media_understand`, `media_audio_transcribe`, and `media_video_analyze` (stdio; `python -m mcp_servers.media_understand`) for image describe, audio transcribe, and video frame analysis. Opt-in via `AGENTIC_MCP_MEDIA_ENABLED=1`.

### Changed

- Attachment planner block and dynamic planner hints document media MCP tools for deeper image/audio/video work.
- Jetson deploy mounts MCP provider YAML + `mcp_servers/` via hostPath; env enables media MCPs for worker stdio.

## [1.10.0] - 2026-07-06

### Added

- **Warpgate session headers** — orchestrator session ID from `X-Agentic-Session-Id` or `X-Warpgate-Session-Id` (configurable via `AGENTIC_WEB_SESSION_ID_HEADER`); auto-generated `web-*` fallback. Session field removed from the settings UI.
- **Host metrics over WebSocket** — subscribe with `host_metrics_subscribe`; server pushes samples every 2s (override with `AGENTIC_WEB_HOST_METRICS_PUSH_MS`) instead of polling `GET /api/host-metrics`.
- **Welcome message persistence** — planner greeting is saved in the tab transcript (`extraClasses: welcome`) and restored on refresh.
- **`jetson_irrigation` agent skill** — Home Assistant zone runtime prompts for edge irrigation control.

### Changed

- **Tab-scoped web sessions** — chat transcript and session ID use `sessionStorage` (cleared when the tab closes); legacy `localStorage` keys purged.
- **Composer UX** — prompt textarea, send, and attach controls disabled while the welcome message loads or an orchestrator run is in progress.
- **Jetson networking** — coordinator exposes NodePort `30487` only (no `hostPort: 80`); `Recreate` rollout strategy for single-node k3s.
- **WebSocket singleton** — browser patches the `WebSocket` constructor to prevent duplicate connections through Warpgate/Traefik.

### Fixed

- **Warpgate edge compatibility** — WebSocket keepalive pings, reconnect UX, credentialed PWA manifest fetch (`pwa-manifest-link.js`).
- **Coordinator rollout deadlocks** on single-node k3s (`Recreate` vs `hostPort` + `RollingUpdate`).
- **Empty PWA manifest** behind Warpgate auth redirect (307 login page).

## [1.9.0] - 2026-07-05

### Added

- **Web session persistence** — stable `web-*` session IDs and chat transcript restore from `localStorage`; auto-reconnect on tab resume with `client_hello` so the planner greeting is skipped when resuming.
- **PWA install** — `manifest.webmanifest`, service worker, and install banner for Android home-screen install.
- **Planner greeting** — LLM-generated welcome on first connect (`AGENTIC_WEB_PLANNER_GREET`); proxy user display name via `X-Agentic-User-Name` / `X-User-Name`.
- **Simple chat path** — short prompts bypass delegation for faster k8s-native replies on Jetson.
- **Crew log sequence diagram** — visual timeline of crew stderr in the web UI.
- **Jetson GPU metrics** — jtop-based GPU stats in host metrics; warm-pool Ollama keep-alive tuning.
- **Edge performance options** — UI toggles for simple-chat latency on edge deployments.
- **Git-only Jetson deploy** — `jetson-deploy.sh` workflow rule; never SCP tracked files to the device.

### Changed

- **Cleaner web output** — strip `(progress)` noise, workflow headers, and exit-code footers; failed runs styled in red.
- **Ollama keep-alive** — coordinator sets keep-alive on connect for edge chat responsiveness.

### Fixed

- **jtop metrics JSON** — serialize non-JSON-native values with `default=str`.
- **Single-agent edge plans** — planner no longer invents hallucinated provider IDs when only one agent is selected.

## [1.8.0] - 2026-07-03

### Added

- **Host resource monitor** — header sparkline (CPU + memory) with click-through modal; `GET /api/host-metrics` samples `/proc` on Linux.
- **Crew log timestamps** — each stderr line in the crew log panel is prefixed with local `[HH:MM:SS]`.
- **Edge platform detection** — `AGENTIC_EDGE_PLATFORM` (`jetson` / `auto`) and startup logging of platform + Ollama runtime backend.
- **Ollama runtime detection** — native vs `dustynv/ollama` container; `jetson-verify-ollama.sh`, `jetson-install-ollama.sh`.
- **Jetson env template** — git-tracked `config/env.jetson` with UI defaults, iterative caps, and `jetson-apply-env.sh`.
- **K8s host `/proc` mount** — optional `host-metrics-hostproc-patch.yaml` for node-level metrics from the coordinator pod.

### Changed

- **Jetson web hotfix** — `jetson-hotfix-web.sh` updates the coordinator UI via ConfigMap mounts (no docker rebuild).

### Fixed

- Jetson k8s secret creation deduplicates env keys and strips CRLF from `.env` lines.

## [1.7.0] - 2026-07-03

### Added

- **Web UI app-shell redesign** — top bar, collapsible settings rail, mobile bottom sheet, composer auto-grow, and mode pill.
- **Crew log panel** — verbose stderr is always collected; **Show crew log** toggles a dedicated panel without affecting the final answer bubble.
- **Jetson local-LLM catalog** — `config/agent_providers_jetson/` with host Ollama agents for edge deployment.
- **Jetson deploy scripts** — `jetson-local-llm-deploy.sh`, `jetson-fix-ollama-k8s.sh`, `jetson-sync-k8s-secret.sh`, `jetson-switch-llama3-2-3b.sh`, `jetson-patch-ollama-api-base.sh`.
- **`litellm_api_base_for_ollama()`** — planner and vision paths honor `OLLAMA_API_BASE` (LiteLLM ignores `OLLAMA_HOST` alone).

### Changed

- Jetson agents use **host Ollama** (`selfcontained: false`, `http://host.k3s.internal:11434`) instead of in-container workflow Ollama.
- Jetson reference catalog trimmed to **`llama3.2:3b`** (removed AgriLlama and Qwen 2.5 entries).
- README and GitHub Pages reframed around the **process-loop** product thesis.

### Fixed

- Planner **Ollama connection refused** on k3s — bind Ollama on `0.0.0.0:11434`, CoreDNS `host.k3s.internal`, and k8s secret `OLLAMA_API_BASE`.
- **k3s coordinator rollout** — Traefik vs `hostPort` 80 conflicts and deploy script reliability.
- Warm pool treats non-zero **`exit_code`** in `result.json` as step failure.
- Web server **error responses** no longer expose stack traces to HTTP/WebSocket clients.
- **pytest** bumped to `>=9.0.3` (CVE-2025-71176).
- CI workflows: explicit **`permissions`** for `GITHUB_TOKEN` (CodeQL).

## [1.6.0] - 2026-06-29

### Added

- **User harness Phase 4** — subprocess/Kubernetes backend parity in shared `run_harness_kickoff`; scenario `inputs.matrix` variant expansion; planner context via `user_harness_performance_summary` (`AGENTIC_USER_HARNESS_FEED_PLANNER`).

## [1.5.0] - 2026-06-29

### Added

- **User agent harnesses** — domain scenario packs per catalog `agent_provider_id` via `orchestration/user_agent_harness.py`.
- CLI: `--harness-dir`, `--user-harness-run-all` (with shared `--harness-agent`, `--harness-json`, `--harness-fail-fast`).
- Env: `AGENTIC_EXTRA_AGENT_HARNESS_DIRS`, `AGENTIC_USER_HARNESS_RECORD_STATS`.
- Healthcare reference pack: `examples/verticals/healthcare/harnesses/gpt_research/` (three scenarios).
- Vertical `--example` overlay merges `harnesses/` into harness discovery.
- Scripts: `scripts/run-user-harness.ps1`, `scripts/run-user-harness.sh`.
- `@pytest.mark.user_harness` tests; included in harness CI job alongside platform harness tests.
- User harness stats in `learning_store` (`user_harness_stats`).
- Public `run_assertions()` and `forbids_regex` assertion type shared with platform harness.

## [1.4.0] - 2026-06-29

### Added

- **Platform agent harness** — tiered per-catalog-agent verification (`static`, `connectivity`, `smoke`, `capability`) via `orchestration/agent_harness.py`.
- Harness profile templates under `config/agent_harnesses/` (`general`, `research`, `write`, `reason`, `coding`, `vision`).
- CLI: `--harness-agent`, `--harness-batch`, `--harness-tier`, `--harness-filter`, `--harness-json`, and related flags.
- Scripts: `scripts/run-agent-harness.ps1`, `scripts/run-agent-harness.sh`, `scripts/harness-report.py`.
- CI jobs: `agent-harness-static` (L0 full catalog), `agent-harness-connectivity` (L1 + unit tests); nightly workflow `agent-harness-smoke-nightly.yml` (L2).
- `harness_profile` / `harness.skip_live` on reference cloud agents (`gpt_*`, `claude_*`, `ollama_llama3`).
- Harness stats in `learning_store` (`harness_stats`) and planner context via `harness_performance_summary`.
- Optional `AgentProvider.run_harness_probe()` hook for custom provider classes.
- Subprocess backend support for smoke/capability tiers (`--harness-backend subprocess`).

### Changed

- Agent catalog generator adds **Harness** column (`docs/scripts/generate_agent_catalog_md.py`).
- Default pytest excludes `@pytest.mark.agent_harness` (run explicitly or in harness CI job).

## [1.3.0] - 2026-06-29

### Added

- **Agent skills catalog** (`config/agent_skills/`, `--agent-skills-catalog`) — YAML procedural playbooks injected into task descriptions or agent backstory; composes with MCP attachments.
- Shipped skills: `echo_skill`, `echo_backstory_skill`, `release_process`, `pr_review`; smoke workflow `workflow_agent_skills_smoke.yaml`.
- Dynamic planner `skill_ids` (workflow default + per-step), keyword goal-match augmentation, and relevance pruning (workflow and per-task).
- **Worker skills re-resolve** — `--execute-step` and distributed backends reload skills from `StepSpec.skills` + `paths.agent_skills_catalog`.
- **Kind CI skills e2e** — stub worker verifies skills spec handoff (`k8s_stub_skills`, `test_agent_skills_smoke_kind_kubernetes_workflow`).
- Catalog features: `content.summary`, `required_files` gating, `SKILL.md` frontmatter strip, bundle YAML, `AGENTIC_EXTRA_AGENT_SKILLS_PATH`.
- Combined **attachment fingerprint** (MCP + skills) for learning stats, KB writes, web UI ratings, and planner traces (`attachment_fingerprint` with legacy `mcp_fingerprint` alias).
- Web UI parses `(agentic) run_rating_meta` stderr for thumbs up/down envelope.

### Changed

- `learning_store` / `knowledge_base` APIs accept `attachment_fingerprint`; KB dynamic runs store per-task fingerprint on the final task.
- Stub worker Docker image embeds `config/agent_skills` for skills verification in kind e2e.

### Fixed

- Web ratings now record combined MCP+skill attachment digest instead of always `none`.

## [1.2.0] - 2026-06-29

### Added

- **Kubernetes execution** (`AGENTIC_EXECUTION_BACKEND=kubernetes`) — coordinator dispatches each workflow step to workers via shared run-store PVC; one-shot Jobs or warm pool.
- **In-cluster coordinator** (K3.7) — Deployment + RBAC; serves web UI and creates worker workloads.
- **Warm pool** (K5.1) — long-running worker pods dequeue steps from the PVC (`AGENTIC_K8S_WARM_POOL_ENABLED=1`).
- **Delegation RPC** (K5.5) — `k8s_delegate_task` CrewAI tool + delegation broker for child Jobs.
- **Structured K8s logging** — `AGENTIC_LOG_FORMAT=json` with `run_id` / `step_id` / `component` (see `deploy/k8s/LOGGING.md`).
- **MCP on K8s** — sidecar/gateway manifests (fetch, filesystem); pod-sidecar compatibility layer.
- **Docker images** — `Dockerfile.coordinator`, `Dockerfile.worker`; kind full-stack and Jetson k3s deploy scripts.
- **Web UI prose mode** — `AGENTIC_WEB_PROSE_DELIVERABLE` for chat runs; client unwraps JSON-shaped stdout.
- **Step recovery**, kind/kubernetes CI e2e, load-test scripts, GitHub Pages product site + docs hub.

### Changed

- Dual execution framework completed through F3: `StepCoordinator`, run store, `--execute-step` worker entrypoint, subprocess and kubernetes runners.
- Dynamic planner and synthesis steer toward readable prose when the web UI sets prose delivery.

### Fixed

- Warm pool run-store paths on Windows host dispatch.
- Coordinator image: correct `public/` path for web UI static assets.
- Jetson deploy: Traefik vs `hostPort` 80 conflict; NodePort web exposure and rollout reliability.

## [1.1.1] - 2026-06-28

### Added

- Mocked `@pytest.mark.backend_inprocess` regression tests for F1.4 (static, dynamic, and `CrewAIExecutionBackend` kickoff path) in default CI.

### Changed

- `pytest.ini` marker docs for `backend_inprocess` and `timeout`.

## [1.1.0] - 2026-06-28

### Added

- **Dual execution framework (F0–F3):** pluggable execution backends with `AGENTIC_EXECUTION_BACKEND` (`inprocess` default, `subprocess`, `kubernetes` stub).
- `orchestration/backends/` — `CrewAIExecutionBackend`, factory, step contracts (`StepSpec`, `StepResult`).
- `workflow_materializer`, `step_coordinator`, `run_store`, and `--execute-step` worker entrypoint for distributed step execution.
- Subprocess backend (`AGENTIC_SUBPROCESS_WORKERS=1`) spawns per-step workers via `python main.py --execute-step`.
- Unit tests for step context, workflow materializer, run store, and execution backend factory.
- Opt-in **Live LLM** GitHub Actions workflow (`.github/workflows/live-llm.yml`) and `tests/test_live_llm_smoke.py`.

### Changed

- `main.py` delegates kickoff to `CrewAIExecutionBackend` via factory; lifecycle hooks moved to `orchestration/backends/crewai.py`.
- `.env.example` documents `AGENTIC_EXECUTION_BACKEND` and `AGENTIC_SUBPROCESS_WORKERS`.

## [1.0.0] - 2026-06-27

### Added

- Unit test suite (`agentic-orchestration-tool/tests/`) and pytest configuration.
- GitHub Actions CI (`.github/workflows/ci.yml`) and GitLab CI (`.gitlab-ci.yml`).
- Release process: `VERSION`, `CHANGELOG.md`, `RELEASING.md`, tag-triggered GitHub Release workflow.
- Wiki roadmaps: dual execution framework and Kubernetes execution upgrade.

### Changed

- Web dependency: `marked` 18.0.0 -> 18.0.2 (#2).

### Fixed

- Test runner scripts (`run-tests.ps1` / `run-tests.sh`) use correct tool root and unit-only deps.
