#!/usr/bin/env bash
# monthly_collect.sh — Pixel ビルド辞書の月次収集パイプライン
# （launchd から毎月10日 03:00 と 20日 03:00 の月2回起動。2026-07-30 に月1回→月2回へ変更:
#   月中リリースの取りこぼし防止。実績: A17正式版 6/16、Feature Drop 11/11、QPR2 2次更新 12/19）
#
#   1. 4ソースを data/raw/$(date +%F)/ にスナップショット
#   2. scripts/parse_builds.py で docs/dict/data/builds.json を再生成
#   3. tests/test_contract.py + scripts/decay_warning.py で検証
#
# 4. （2026-11-17 追加）検証を全部通過し、docs/dict/data に差分があるときだけ commit して push する。
#    本人指示「OS・システムアップデートがあれば随時変更し、台帳か git に記録する」による。
#    それ以前は「git 操作は一切含めない（commit/push は人間）」だったが、常駐の設置ごと
#    人間の残タスクのままで自動収集が一度も動かず（8/24・11/1 は手動実行）、検証ゲート通過を条件に自動化した。
# ログは data/logs/monthly-collect-YYYY-MM-DD.log に常に残す。失敗時は非0で終了。
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TODAY="$(date +%F)"
RAW="$REPO/data/raw/$TODAY"
LOGDIR="$REPO/data/logs"
LOG="$LOGDIR/monthly-collect-$TODAY.log"

mkdir -p "$RAW" "$LOGDIR"
exec >>"$LOG" 2>&1
echo "=== monthly_collect start $(date '+%Y-%m-%d %H:%M:%S') repo=$REPO ==="

UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) taka-pixel-reference-collector/1.0"
CURL=(curl -fsSL --retry 3 --retry-delay 5 --max-time 120 -A "$UA")
JAR="$(mktemp)"
# 失敗したら知らせる（2026-12-31 追加。12/10・12/20 は失敗に誰も気づかなかった）。
# 通知の道具は Mac 側にある。無い環境では何もしない。
on_exit() {
  local rc=$?
  rm -f "$JAR"
  if [ "$rc" -ne 0 ]; then
    echo "=== monthly_collect FAILED rc=$rc $(date '+%Y-%m-%d %H:%M:%S') ==="
    # 送り先は Mac の設定ファイルにだけある（このリポジトリには書かない）。
    if [ -r "$HOME/.config/taka-heartbeat/env" ]; then
      ( set +eu; . "$HOME/.config/taka-heartbeat/env"
        [ -n "$NTFY_TOPIC" ] && curl -fsS -m 15 --retry 2 -o /dev/null \
          -d "Pixelの諸元：ビルド番号の自動収集が失敗しました（終了コード $rc）。ログ: data/logs/$(basename "$LOG")" \
          "https://ntfy.sh/$NTFY_TOPIC" 2>/dev/null && echo "notify: sent" || echo "notify: failed" ) || true
    fi
  fi
}
trap on_exit EXIT

# --- 1. スナップショット取得 -------------------------------------------------
# ota / images はライセンス同意壁があるため devsite_wall_acks cookie を付与（Agent 2 判断ログ準拠）
"${CURL[@]}" -b "devsite_wall_acks=nexus-ota-tos" \
  "https://developers.google.com/android/ota" -o "$RAW/ota.html"
sleep 1
"${CURL[@]}" -b "devsite_wall_acks=nexus-image-tos" \
  "https://developers.google.com/android/images" -o "$RAW/images.html"
sleep 1
# bulletin は cookie jar なしだと silent sign-in のリダイレクトループになる（同上）
"${CURL[@]}" -c "$JAR" -b "$JAR" \
  "https://source.android.com/docs/security/bulletin/pixel" -o "$RAW/pixel-bulletin.html"
sleep 1
"${CURL[@]}" \
  "https://support.google.com/pixelphone/answer/4457705?hl=en" -o "$RAW/pixel-update-help.html"

# --- 取得内容の妥当性チェック（同意壁ページ等の縮退検知） ---------------------
check_min_bytes() { # file min_bytes
  local sz
  sz="$(wc -c <"$1" | tr -d ' ')"
  if [ "$sz" -lt "$2" ]; then
    echo "ERROR: $1 too small ($sz bytes < $2). consent wall / bot block の可能性"
    exit 1
  fi
  echo "ok: $1 ($sz bytes)"
}
check_min_bytes "$RAW/ota.html" 200000
check_min_bytes "$RAW/images.html" 200000
check_min_bytes "$RAW/pixel-bulletin.html" 100000
check_min_bytes "$RAW/pixel-update-help.html" 100000
if ! grep -qE '[A-Z]{2}[0-9A-Z]{2}\.[0-9]{6}\.[0-9]{3}' "$RAW/ota.html"; then
  echo "ERROR: ota.html にビルドIDパターンが見つからない（同意壁の素ページ疑い）"
  exit 1
fi

# --- 2. パース（builds.json 再生成） -----------------------------------------
# 新しいビルドの security patch は OTA の実物から読む（2026-12-31 追加。判断ログ D-2026-12-31）
python3 "$REPO/scripts/read_ota_patch.py" "$TODAY"
python3 "$REPO/scripts/parse_builds.py" "$TODAY"

# --- 3. 検証 -----------------------------------------------------------------
# 契約テストとサフィックス回帰テストの両方を必ず実行する（片方だけの実行は
# サフィックス辞書の回帰を素通しするため禁止。2026-07-30 Agent 5）。
# 凍結時 (2026-07-31) に SUFFIX_MONTH_MAP フォールバック結合テストを追加
# （注記欠落時の unknown+human_review 動作の回帰防止）。
python3 "$REPO/tests/test_contract.py"
python3 "$REPO/tests/test_suffix_map.py"
python3 "$REPO/tests/test_suffix_fallback.py"
python3 "$REPO/tests/test_new_builds.py"
python3 "$REPO/scripts/decay_warning.py"

# --- 4. 記録（検証ゲートを全部通過したときだけここに来る: set -e） ------------
cd "$REPO"
DATA=(docs/dict/data data/ota-security-patch.json)
if [ -z "$(git status --porcelain -- "${DATA[@]}")" ]; then
  echo "record: データに差分なし（記録するものがない）"
else
  NEW_BUILDS="$(git diff --unified=0 -- docs/dict/data/builds.json | grep -cE '^\+.*"build_id"' || true)"
  git add "${DATA[@]}"
  git commit -q -m "feat(dict): 自動収集 $TODAY（検証ゲート通過・新規ビルド行 ${NEW_BUILDS}）" -- "${DATA[@]}"
  git push -q origin HEAD
  echo "record: $(git log -1 --format='%h %s')"
fi

echo "=== monthly_collect done $(date '+%Y-%m-%d %H:%M:%S') ==="
