#!/bin/bash
# Two-worker throughput-mode launcher for cc_recover_classifier_errors.py.
#
# Why this wrapper exists:
#   * `railway run -s hopeful-expression` injects the SERVICE's env, which
#     includes ANTHROPIC_API_KEY. If `claude -p` saw that key it would bill the
#     Anthropic API instead of the Max subscription (Rule 1). We unset it (and
#     the other API-routing vars) HERE so it never reaches the worker process at
#     all — belt-and-suspenders alongside the script's own _subprocess_env scrub.
#   * Clear-backlog mode (2026-06-22): RECOVERY_PREFILTER=on — the Haiku pre-screen
#     drops prediction-free videos (~74%) cheaply so Sonnet only classifies the
#     rest. Maximizes drain rate + conserves Max quota and avoids the multi-stock
#     Sonnet 1800s-timeout waste (goal: clear the whole backlog in ~36h).
#
# Args:  $1 = checkpoint rel path (e.g. backend/scripts/_artifacts/_recovery_checkpoint.json)
#        $2 = disjoint shard "i/n" (e.g. 0/2)
# RECOVERY_DATABASE_URL is inherited from the launching watchdog (fresh Railway
# public-proxy URL) and intentionally left untouched.
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL \
      CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX AWS_BEARER_TOKEN_BEDROCK
cd /home/nimroddd/quantanalytics || exit 1
# Free-tier Apify trickle (2026-12-09): home IP is YouTube-blocked, so transcripts
# come from the Apify actor, max 50 videos/UTC day, best third of channels only,
# real-meter stop $4.30. (Was: local free YouTube mode 2026-12-08): fetch transcripts DIRECT from this PC
# (Webshare proxy unpaid -> 402), also re-take videos that died on the proxy
# since 2026-10-13, newest first. Single worker: $2 is "" (no shard).
exec env RECOVERY_PREFILTER=on RECOVERY_SHARD="${2:-}" \
     RECOVERY_TRANSCRIPT_SOURCE=apify RECOVERY_DAILY_VIDEO_CAP=50 RECOVERY_BEST_CHANNELS=1 \
     RECOVERY_APIFY_MONTHLY_STOP_USD=4.30 \
     RECOVERY_INCLUDE_PROXY_ERRORS=1 RECOVERY_QUEUE_ORDER=newest \
     python3 backend/scripts/cc_recover_classifier_errors.py --checkpoint-path "$1"
