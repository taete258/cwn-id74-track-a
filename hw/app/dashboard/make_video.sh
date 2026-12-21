#!/usr/bin/env bash
# Assemble 1 fps timelapse MP4 videos (train.mp4 / eval.mp4) from captured JPEG frames.
# Enforces 1280x720, H.264, yuv420p, and <= 10 MB ceiling (stepping CRF 28 -> 32 -> 960px if needed).
set -Eeuo pipefail

MAX_BYTES=10000000
FFMPEG_BIN=${FFMPEG_BIN:-ffmpeg}

die() { printf '[make_video] ERROR: %s\n' "$*" >&2; exit 1; }
say() { printf '[make_video] %s\n' "$*"; }

command -v "$FFMPEG_BIN" >/dev/null 2>&1 || die "ffmpeg not found in PATH"

encode_phase() {
  local phase=$1
  local frames_dir=$2
  local out_mp4=$3

  [[ "$phase" == "train" || "$phase" == "eval" ]] || die "phase must be train or eval, got: $phase"
  [[ -d "$frames_dir" ]] || die "frames directory not found: $frames_dir"

  local first_frame
  first_frame=$(find "$frames_dir" -maxdepth 1 -type f -name "${phase}_[0-9][0-9][0-9][0-9].jpg" | sort | head -n 1 || true)
  [[ -n "$first_frame" ]] || die "no ${phase}_XXXX.jpg frames found in $frames_dir"

  local count
  count=$(find "$frames_dir" -maxdepth 1 -type f -name "${phase}_[0-9][0-9][0-9][0-9].jpg" | wc -l)
  say "encoding $phase ($count frames) from $frames_dir -> $out_mp4"

  mkdir -p "$(dirname "$out_mp4")"
  local tmp_mp4="${out_mp4}.tmp.$$.mp4"

  local attempts=("1280:28" "1280:32" "960:32")
  local spec width crf size
  for spec in "${attempts[@]}"; do
    width=${spec%%:*}
    crf=${spec##*:}
    "$FFMPEG_BIN" -y -framerate 1 \
      -i "$frames_dir/${phase}_%04d.jpg" \
      -vf "scale=${width}:-2" \
      -c:v libx264 -crf "$crf" -preset slow -pix_fmt yuv420p -movflags +faststart \
      "$tmp_mp4"
    size=$(wc -c < "$tmp_mp4")
    if (( size <= MAX_BYTES )); then
      mv -f "$tmp_mp4" "$out_mp4"
      say "ready: $out_mp4 (${size} bytes, width=${width}, crf=${crf})"
      return 0
    fi
    say "size ${size} > ${MAX_BYTES} at width=${width} crf=${crf}, retrying..."
  done

  rm -f "$tmp_mp4"
  die "$out_mp4 exceeded 10 MB limit even at 960px crf=32"
}

cmd=${1:-all}
case "$cmd" in
  train|eval)
    frames_dir=${2:-"$HOME/evidence/evidence/live/timelapse/frames"}
    out_mp4=${3:-"$(dirname "$frames_dir")/${cmd}.mp4"}
    encode_phase "$cmd" "$frames_dir" "$out_mp4"
    ;;
  all)
    timelapse_dir=${2:-"$HOME/evidence/evidence/live/timelapse"}
    frames_dir="$timelapse_dir/frames"
    ran=0
    if compgen -G "$frames_dir/train_*.jpg" >/dev/null; then
      encode_phase train "$frames_dir" "$timelapse_dir/train.mp4"
      ran=1
    fi
    if compgen -G "$frames_dir/eval_*.jpg" >/dev/null; then
      encode_phase eval "$frames_dir" "$timelapse_dir/eval.mp4"
      ran=1
    fi
    (( ran == 1 )) || die "no train_*.jpg or eval_*.jpg frames found in $frames_dir"
    ;;
  *)
    echo "Usage: $0 {train|eval [frames_dir] [out.mp4] | all [timelapse_dir]}" >&2
    exit 2
    ;;
esac
