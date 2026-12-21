#!/usr/bin/env bash
# SiteGate GPU serving controller. Run on the two-GPU machine from ~/hw/code/ai/serve.
set -Eeuo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=${HW_ROOT:-"$HOME/hw"}
RESULTS="$ROOT/results/serving"
TRAIN="$ROOT/results/train"
LOGS="$RESULTS/server"
KEYFILE=${AI_KEY_FILE:-"$ROOT/ai_key.env"}
CONFIG=${TRAIN_CONFIG:-"$TRAIN/train-config.json"}
NGINX_BIN=${NGINX_BIN:-nginx}
mkdir -p "$RESULTS" "$LOGS"

say(){ printf '[cluster] %s\n' "$*"; }
die(){ printf '[cluster] ERROR: %s\n' "$*" >&2; exit 1; }
port(){ local gpu=$1 n=$2; if ((gpu==0)); then echo $((8100+n)); else echo $((8200+n)); fi; }
pidfile(){ echo "$LOGS/server_$1.pid"; }
http_code(){ curl -sS -m 2 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1/health" 2>/dev/null || true; }
load_key(){
  if [[ ! -s "$KEYFILE" ]]; then
    mkdir -p "$(dirname "$KEYFILE")"
    ( umask 077; python3 -c 'import secrets; print("API_KEY=" + secrets.token_urlsafe(32))' > "$KEYFILE" )
    say "created a private API key file at $KEYFILE"
  fi
  chmod 600 "$KEYFILE"
  set -a; # shellcheck disable=SC1090
  source "$KEYFILE"; set +a; [[ -n "${API_KEY:-}" ]] || die 'API_KEY is empty'
  umask 077
  printf 'if ($http_authorization != "Bearer %s") { return 401; }\n' "$API_KEY" > "$ROOT/ai_key.nginx.conf"
  chmod 600 "$ROOT/ai_key.nginx.conf"
}
ports_for(){ case "$1" in c1|c2) echo 8101;; c3) echo '8101 8102 8103 8104 8201 8202 8203 8204';; *) die 'mode must be c1, c2, or c3';; esac; }
stop_port(){ local p=$1 f pid; f=$(pidfile "$p"); pid=$(cat "$f" 2>/dev/null || true)
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    local cmd; cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)
    if [[ "$cmd" == *"--port $p"* && "$cmd" == *"uvicorn server:app"* ]]; then kill "$pid" 2>/dev/null || true; fi
  fi
  rm -f "$f"
}
stop_all_servers(){ for p in 8101 8102 8103 8104 8201 8202 8203 8204; do stop_port "$p"; done; }
start_stats(){ local f="$LOGS/stats.pid" pid cmd
  pid=$(cat "$f" 2>/dev/null || true)
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)
    [[ "$cmd" == *"ai/serve/stats.py"* || "$cmd" == *"stats.py"* ]] && return 0
  fi
  ( cd "$HERE"; export NGINX_ACCESS_LOG="$RESULTS/nginx_access.log"
    nohup python stats.py > "$LOGS/stats.log" 2>&1 < /dev/null & echo $! > "$f" )
  for _ in {1..30}; do curl -fsS http://127.0.0.1:8090/stats >/dev/null 2>&1 && return 0; sleep 0.1; done
  tail -30 "$LOGS/stats.log" >&2 || true; die 'stats service did not open 127.0.0.1:8090'
}
stop_stats(){ local f="$LOGS/stats.pid" pid; pid=$(cat "$f" 2>/dev/null || true)
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    local cmd; cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)
    [[ "$cmd" == *"stats.py"* ]] && kill "$pid" 2>/dev/null || true
  fi
  rm -f "$f"
}

start_server(){ local gpu=$1 p=$2 mode=$3 weight=$4 fake=$5 maxbatch=32
  stop_port "$p"
  [[ "$mode" == single ]] && maxbatch=1
  local args=("$HERE/server.py")
  # Import path must resolve server.py while logs and pid remain under results/serving.
  ( cd "$HERE"; export CUDA_VISIBLE_DEVICES="$gpu" MODE="$mode" MAX_BATCH="$maxbatch" MAX_WAIT_MS=5 \
      SERVER_ID="gpu$gpu-$p" MODEL_PATH="$weight" TRAIN_CONFIG="$CONFIG" API_KEY="$API_KEY" YOLO_VERBOSE=False
    [[ "$fake" == 1 ]] && export FAKE_MODE=1 || unset FAKE_MODE
    nohup python -m uvicorn server:app --host 127.0.0.1 --port "$p" --workers 1 --no-access-log \
      > "$LOGS/server_$p.log" 2>&1 < /dev/null & echo $! > "$(pidfile "$p")" )
}

wait_ready(){ local p=$1 timeout=${READY_TIMEOUT:-600} i
  for ((i=0;i<timeout;i++)); do
    [[ "$(http_code "$p")" == 200 ]] && return 0
    local pid; pid=$(cat "$(pidfile "$p")" 2>/dev/null || true)
    if [[ -n "$pid" ]] && ! kill -0 "$pid" 2>/dev/null; then tail -30 "$LOGS/server_$p.log" >&2; die "server $p exited"; fi
    sleep 1
  done
  tail -30 "$LOGS/server_$p.log" >&2 || true; die "timed out waiting for upstream $p"
}

# pid file, not pgrep: an unreaped nginx zombie would otherwise look alive
nginx_running(){ local pid; pid=$(cat /var/run/nginx-sitegate.pid 2>/dev/null || true); [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; }
validate_nginx(){ local conf=$1
  "$NGINX_BIN" -t -c "$conf" || die "NGINX configuration invalid: $conf"
}
activate_nginx(){ local mode=$1 conf="$HERE/nginx_${1}.conf"
  [[ "$mode" == c3 ]] && conf="$HERE/nginx.conf"
  # reload re-reads the file the master started with, so always run from one fixed path
  local active="$ROOT/nginx.active.conf"; cp "$conf" "$active"
  validate_nginx "$active"
  if nginx_running; then "$NGINX_BIN" -s reload -c "$active"; else "$NGINX_BIN" -c "$active"; fi
  printf '%s\n' "$mode" > "$RESULTS/cluster.mode"
}

cmd_up(){ local mode=${1:-} weights=best fake=0; [[ -n "$mode" ]] || die 'usage: cluster.sh up c1|c2|c3 [best|baseline] [--fake]'; shift
  if (($#)) && [[ "$1" == best || "$1" == baseline ]]; then weights=$1; shift; fi
  while (($#)); do case "$1" in --fake) fake=1;; *) die "unknown option: $1";; esac; shift; done
  [[ "$weights" == best || "$weights" == baseline ]] || die 'weights must be best or baseline'
  [[ -f "$CONFIG" ]] || die "missing single training config: $CONFIG"
  load_key
  local weight="$TRAIN/weights/$weights.pt" gpu p servermode
  if ((fake==0)); then [[ -f "$weight" ]] || die "weights not found: $weight"; fi
  stop_all_servers
  case "$mode" in
    c1) gpu=0; p=8101; servermode=single; start_server "$gpu" "$p" "$servermode" "$weight" "$fake";;
    c2) gpu=0; p=8101; servermode=micro; start_server "$gpu" "$p" "$servermode" "$weight" "$fake";;
    c3) for p in 8101 8102 8103 8104; do start_server 0 "$p" micro "$weight" "$fake"; done
        for p in 8201 8202 8203 8204; do start_server 1 "$p" micro "$weight" "$fake"; done;;
    *) die 'usage: cluster.sh up c1|c2|c3 [best|baseline] [--fake]';;
  esac
  for p in $(ports_for "$mode"); do wait_ready "$p"; done
  start_stats
  activate_nginx "$mode"
  say "READY mode=$mode weights=$weights fake=$fake upstreams=$(ports_for "$mode" | tr '\n' ' ')"
}

cmd_reload(){ local mode=${1:-}; [[ -f "$RESULTS/cluster.mode" ]] || die 'cluster is not started';
  [[ -n "$mode" ]] || die 'usage: cluster.sh reload c1|c2|c3'
  if [[ "$mode" == c1 || "$mode" == c2 ]]; then wait_ready 8101; else for p in $(ports_for c3); do wait_ready "$p"; done; fi
  activate_nginx "$mode"; say "NGINX reloaded in $mode; shared access log retained"
}

cmd_stop_gpu(){ local gpu=${1:-}; [[ "$gpu" == 0 || "$gpu" == 1 ]] || die 'usage: cluster.sh stop-gpu 0|1'
  local p; for n in 1 2 3 4; do p=$(port "$gpu" "$n"); stop_port "$p"; done
  say "stopped only GPU $gpu server group"
}

cmd_status(){ local p; for p in $(ports_for "$(cat "$RESULTS/cluster.mode" 2>/dev/null || echo c1)"); do
    printf '127.0.0.1:%s health=%s pid=%s\n' "$p" "$(http_code "$p")" "$(cat "$(pidfile "$p")" 2>/dev/null || echo -)"; done
  pgrep -a nginx || true
}
cmd_down(){ if nginx_running; then "$NGINX_BIN" -s quit -c "$ROOT/nginx.active.conf" 2>/dev/null || true; fi
  stop_all_servers; stop_stats; rm -f "$RESULTS/cluster.mode"; say 'stopped serving processes'; }

case "${1:-}" in
  up) shift; cmd_up "$@";;
  reload) shift; cmd_reload "$@";;
  status) cmd_status;;
  stop-gpu) shift; cmd_stop_gpu "${1:-}";;
  down) cmd_down;;
  *) echo 'Usage: cluster.sh {up c1|c2|c3 [best|baseline] [--fake]|reload c1|c2|c3|status|stop-gpu 0|1|down}' >&2; exit 2;;
esac
