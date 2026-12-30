# Vulture whitelist — names that are USED dynamically (so static analysis can't
# see the reference) and must NOT be reported as dead code.
#
# Structural noise (route handlers, validators, REGISTRY classes, Pydantic/ORM
# field modules) is handled by [tool.vulture] in pyproject.toml. This file is
# for the individual names that are left: each entry is a deliberate "this is
# alive" assertion with its reason, reviewed like code. Vulture only needs to
# see the name used, so an entry is a bare attribute access.
#
# Usage: `make deadcode` (vulture reads this via [tool.vulture].paths).
# ruff: noqa
# mypy: ignore-errors

_ = object()

# Pydantic reads `model_config` off the class; nothing references it by name.
_.model_config

# Attribute writes on third-party objects (psycopg2 connection, openpyxl cells
# and sheets): the library reads them, our code only sets them.
_.autocommit
_.check_hostname  # ssl.SSLContext (libs/source_drivers.postgres_tls)
_.fill
_.font
_.freeze_panes

# ORM columns and record fields the rule answer path read until wave 2 (25/11/2026) deleted it:
# still written, and read by the api, the receipt and the tests (certified metric versions, the
# monitor's due dates, a masked figure's note, how the narrator's check went).
_.certified_by
_.expected_as_of
_.next_due_at
_.stale_note
_.numbers_total
_.untraceable_draft
_.regenerated
_.sentences_dropped
_.output_sha256
_.runtime

# Read outside vulture's paths: model/eval/calibrate.py and the eval scorers (model/eval/scorers)
# call these library functions; vulture only scans backend/.
_.brier
_.ece
_.aurc
_.choose_thresholds
_.cross_fit
_.method_weight
_.to_dict
_.causal_sentences

# Read from a module's schemas.py, which [tool.vulture] excludes (pydantic validators).
_.LEGAL_CHECKLIST
_.normalise_domain
_.check_url
_.MAX_BACKTEST_PERIODS
_.valid_timezone

# Hooks a framework or library calls by name: SQLAlchemy's DeclarativeBase.metadata, PEP 562's
# module __getattr__ (forecast_fit's lazy `fit`), requests.Session settings, urllib's
# HTTPRedirectHandler, httpcore's AsyncNetworkBackend, the pinned pool swapped into httpx's
# transport, BaseHTTPRequestHandler (python_sandbox), HTMLParser (extractors), expat's DTD guard
# (libs/tabular/markup) and docling's pipeline options.
_.metadata
_.__getattr__
_.trust_env
_.max_redirects
_.redirect_request
_.connect_unix_socket
_._pool
_.server_version
_.do_GET
_.do_POST
_.log_message
_.handle_starttag
_.handle_endtag
_.handle_data
_.replace_broken_text_layer
_.do_cell_matching
_.StartDoctypeDeclHandler
_.EntityDeclHandler

# Pydantic request and response fields declared outside schemas.py (admin_models, dsr, policies,
# tasks, directory, admin_clients, pagination, problems, cases_yaml): read by name when FastAPI
# validates the request or serialises the answer.
_.next_page_token
_.trace_id
_.poll_after_ms
_.result_artifact_id
_.reference_sql
_.fallback_model
_.rollout_pct
_.activated_at
_.activated_by
_.latency_p95_ms
_.latest_eval
_.model_config_id
_.needs_person_rate
_.auto_rate
_.error_rate
_.avg_duration_s
_.model_calls
_.budget_used_ratio
_.skipped_days
_.location_ref
_.proposed_action
_.handler_id
_.closed_at
_.review_at
_.override_count
_.matched_count
_.auto_handled_count
_.blocked_count
_.before_sql
_.after_sql
_.visible_columns
_.row_conditions
_.policy_ids
_.calls_24h
_.errors_24h
_.org_wide
_.principal_name
_.role_code
_.role_name

# Dataclass fields of the eval reports, read by name in their --json output (make agent-eval,
# make sqlgen-ablation; model/eval/calibrate.py reads winner_correct).
_.expected_metric
_.winner_correct

# Response fields (declared in a schemas.py) that a route sets on the view after building it;
# FastAPI serialises them.
_.has_secret
_.last_run_cost
_.freshness_seconds
_.pending_review
_.flagged_open
_.last_fetch_error
_.proposed_version
_.locators
_.active_runs
_.waiting_runs
_.current_config
_.active_deployment
_.runs_7d
_.active_deployment_id
_.hitl_count
_.column_count
_.parent_body
_.page_versions
_.latest_eval_run
_.primary_dataset
_.tolerance_reason
_.data_as_of
_.degraded
_.pending_version
_.next_event
_.subscriber_count
_.pre_bulletin
_.post_bulletin
_.ledger_entry_links
_.grant_summary
_.data_space_roles
_.not_runnable_reason
_.pending_version_id
_.has_testing_version
_.step_count
_.run_count_30d
_.participant_counts

# ORM columns written by the api and the workers: the database keeps them, and most are read
# back by name by the api's views (schemas.py).
_.legal_reviewed_at
_.legal_reviewed_by
_.terms_observed_sha256
_.terms_sha256
_.terms_checked_at
_.terms_note
_.decided_by
_.rollback_reason
_.paused_reason
_.paused_at
_.db_version
_.last_read_at
_.action_reason
_.suppressed_until
_.suspended_reason
_.last_verified_at
_.old_value
_.fixed_at
_.fixed_by
_.dismiss_reason
_.withdrawn_at
_.completed_at
_.discard_reason
_.owner_confirmed_at
_.secret_rotated_at
_.confirmed_by
_.verified_at
_.acted_at
_.action_taken
_.retire_after
_.last_question_at
_.accepted_skill_id
_.granted_by
_.pages_changed
_.last_run_at
_.drift_score
_.figure_results
_.differs_count
_.replay_text
_.replay_model
_.current_step
_.refreshed_at
_.source_activity
_.pii_evidence
_.tables_total
_.tables_scanned
_.tables_skipped
_.session_ids
_.last_test

# Reached only from tests, on purpose. open_locked opens DuckDB in process with the SETTINGS that
# libs/code_sandbox/local.py applies in the child, so test_sandbox_duckdb.py proves the lock holds;
# CalibrationMap.from_dict reads back the map `make calibrate --write` writes (its round trip).
open_locked
_.from_dict
# The MCP plan adapter (worker_agent/tools/plan.py, tools/mcp.py) is not wired into the agent yet
# (AE-20); whether it stays is an open product decision of 13/12/2026, so it is kept, not deleted.
execute_calls
catalog_from_tools
prompt_section
validate_tool_calls

# An API client's revocation time: the column is written on revoke and read by the client's view
# and the audit, never by name in Python.
_.revoked_at

# An eval run's correct refusals: written when the run closes (eval_jobs/scoring.py), read by the
# api's run view, never by name in this worker.
_.correct_refusals

# Response fields the api sets on a built answer for the screens to read.
_.can_manage
_.filed_periods
_.used_by_metric_ids

# api: a policy's answer says whether another Data Space set it; model_copy fills it by name.
_.inherited
