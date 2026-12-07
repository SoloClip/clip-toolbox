#!/usr/bin/env bash
# 建置工作若因 GitHub 託管機器容量不足而「排不到機器」被取消，自動 Re-run failed jobs。
# 只認 GitHub 的明確訊息（annotation 含 "not acquired by Runner"）；
# 只要有任何工作是其他原因失敗（建置錯誤、測試失敗、手動取消、讀不到原因），就不重跑。
#
# 環境變數：GH_TOKEN、REPO（owner/name）、RUN_ID
# 可調整：MAX_RETRIES（預設 3）、RETRY_DELAY_UNIT（第 n 次重跑前等待 n × 秒數，預設 300）、
#         POLL_INTERVAL（等待重跑完成時的查詢間隔秒數，預設 60）
set -euo pipefail

: "${REPO:?需要 REPO（owner/name）}"
: "${RUN_ID:?需要 RUN_ID}"
MAX_RETRIES="${MAX_RETRIES:-3}"
RETRY_DELAY_UNIT="${RETRY_DELAY_UNIT:-300}"
POLL_INTERVAL="${POLL_INTERVAL:-60}"
UNASSIGNED_PATTERN="not acquired by runner"

run_field() {
  gh api "repos/$REPO/actions/runs/$RUN_ID" --jq "$1"
}

# 將指定 attempt 中失敗／取消／逾時的工作分成兩類：
# UNASSIGNED：GitHub 明確表示排不到機器；GENUINE：其他所有原因。
classify() {
  local attempt=$1 jobs id name messages
  UNASSIGNED=""
  GENUINE=""
  jobs=$(gh api "repos/$REPO/actions/runs/$RUN_ID/attempts/$attempt/jobs" --paginate \
    --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "cancelled" or .conclusion == "timed_out")
          | [(.check_run_url | split("/") | last), .name] | @tsv')
  while IFS=$'\t' read -r id name; do
    [ -n "$id" ] || continue
    # 讀不到 annotation 時視為真正失敗，寧可不重跑。
    if messages=$(gh api "repos/$REPO/check-runs/$id/annotations" --paginate --jq '.[].message') \
        && grep -qiF "$UNASSIGNED_PATTERN" <<<"$messages"; then
      UNASSIGNED+="  - $name"$'\n'
    else
      GENUINE+="  - $name"$'\n'
    fi
  done <<<"$jobs"
}

attempt=$(run_field .run_attempt)
for ((retry = 1; retry <= MAX_RETRIES; retry++)); do
  classify "$attempt"
  if [ -z "$UNASSIGNED" ]; then
    echo "第 $attempt 次執行沒有排不到機器的工作，不需要重跑。"
    exit 0
  fi
  if [ -n "$GENUINE" ]; then
    echo "::warning::第 $attempt 次執行有工作因其他原因失敗或被取消，不自動重跑，請先查看原因："
    printf '%s' "$GENUINE"
    exit 0
  fi

  delay=$((retry * RETRY_DELAY_UNIT))
  printf '第 %d 次執行有工作排不到機器：\n%s等待 %d 秒後進行第 %d 次重跑…\n' \
    "$attempt" "$UNASSIGNED" "$delay" "$retry"
  sleep "$delay"
  gh run rerun "$RUN_ID" --failed --repo "$REPO"

  # 等新的 attempt 跑完；查詢暫時失敗時繼續等，最長由 workflow 的 timeout-minutes 限制。
  next=$((attempt + 1))
  until [ "$(run_field '"\(.run_attempt) \(.status)"' || true)" = "$next completed" ]; do
    sleep "$POLL_INTERVAL"
  done
  attempt=$next
  if [ "$(run_field .conclusion)" = success ]; then
    echo "第 $attempt 次執行成功。"
    exit 0
  fi
done

classify "$attempt"
if [ -n "$GENUINE" ]; then
  echo "::warning::第 $attempt 次執行有工作因其他原因失敗或被取消，不再重跑，請先查看原因："
  printf '%s' "$GENUINE"
  exit 0
fi
if [ -n "$UNASSIGNED" ]; then
  echo "::error::重試 $MAX_RETRIES 次仍排不到機器，請稍後到該次執行頁面手動 Re-run failed jobs："
  printf '%s' "$UNASSIGNED"
  exit 1
fi
echo "第 $attempt 次執行沒有排不到機器的工作。"
