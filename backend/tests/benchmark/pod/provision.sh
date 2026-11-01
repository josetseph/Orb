#!/usr/bin/env bash
# Runs on the rented pod. Idempotent: re-running after new code only installs what is missing.
# Everything lives on /workspace, the pod's persistent volume, so a stopped pod keeps its results.
set -uo pipefail
ROOT=/workspace/orb
LOG=$ROOT/pod-provision.log
exec >>"$LOG" 2>&1
log() { echo "[provision $(date '+%F %T')] $*"; }
fail() { log "FAILED: $*"; echo "failed: $*" > $ROOT/pod-state; exit 1; }
echo provisioning > $ROOT/pod-state
cd $ROOT/backend || fail "no code at $ROOT/backend"

log "gpu: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo none)"
command -v nvcc >/dev/null || export PATH=/usr/local/cuda/bin:$PATH
command -v nvcc >/dev/null || fail "no nvcc in this image: llama-cpp-python cannot be built for CUDA"
export DEBIAN_FRONTEND=noninteractive
command -v cmake >/dev/null && command -v rsync >/dev/null || { apt-get update -qq && apt-get install -y -qq cmake rsync build-essential >/dev/null; }
python3 -c "import ensurepip" 2>/dev/null || apt-get install -y -qq python3-venv python3-dev >/dev/null || fail "python3-venv" || fail "apt-get"

[ -x .venv/bin/python ] || python3 -m venv .venv || fail "venv"
.venv/bin/pip install -q -U pip wheel || fail "pip upgrade"
if ! .venv/bin/python -c "import llama_cpp, sys; sys.exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)" 2>/dev/null; then
  log "building llama-cpp-python ${LLAMA_CPP_VERSION} for CUDA (about 10-20 minutes)"
  CMAKE_ARGS="-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=native" CMAKE_BUILD_PARALLEL_LEVEL=$(nproc) \
    .venv/bin/pip install -q --no-cache-dir "llama-cpp-python==${LLAMA_CPP_VERSION}" || fail "llama-cpp-python CUDA build"
fi
.venv/bin/python -c "import llama_cpp, sys; sys.exit(0 if llama_cpp.llama_supports_gpu_offload() else 1)" || fail "llama-cpp-python has no GPU offload"
# llama-server: the same engine with parallel slots, for experiments run with --serve (tests/benchmark/model_server.py).
LLAMA_SERVER_TAG=${LLAMA_SERVER_TAG:-v0.5.0}
if [ ! -x $ROOT/llama.cpp/build/bin/llama-server ]; then
  log "building llama-server ${LLAMA_SERVER_TAG} for CUDA"
  command -v git >/dev/null || apt-get install -y -qq git >/dev/null || fail "git"
  rm -rf $ROOT/llama.cpp
  git clone -q --depth 1 --branch "$LLAMA_SERVER_TAG" https://github.com/ggml-org/llama.cpp $ROOT/llama.cpp || fail "llama.cpp clone"
  cmake -S $ROOT/llama.cpp -B $ROOT/llama.cpp/build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=native -DLLAMA_CURL=OFF \
    -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF >/dev/null || fail "llama.cpp configure"
  cmake --build $ROOT/llama.cpp/build --target llama-server -j "$(nproc)" >/dev/null || fail "llama-server build"
fi
.venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt httpx tqdm || fail "requirements"
.venv/bin/python tests/benchmark/fetch_notes.py || fail "fetch_notes"
# Claude Code, for runs with ANTHROPIC_VIA_CLAUDE_CODE (signed in by the forwarded CLAUDE_CODE_OAUTH_TOKEN).
command -v claude >/dev/null || { curl -fsSL https://claude.ai/install.sh | bash >/dev/null && ln -sf "$HOME/.local/bin/claude" /usr/local/bin/claude; } || fail "claude code"

# The watchdog holds no API key: it ends the container, which stops the GPU charge and keeps /workspace.
if ! pgrep -f orb-watchdog >/dev/null; then
  cat > /usr/local/bin/orb-watchdog <<'WATCHDOG'
#!/usr/bin/env bash
ROOT=/workspace/orb
HARD=$(awk "BEGIN{print int(${ORB_MAX_HOURS:-48} * 3600)}"); IDLE=$(awk "BEGIN{print int(${ORB_IDLE_HOURS:-3} * 3600)}")  # hours may be fractional
START=$(date +%s); BUSY=$START
while true; do
  sleep 60; NOW=$(date +%s)
  [ -f $ROOT/Results/queue.pid ] && kill -0 "$(cat $ROOT/Results/queue.pid)" 2>/dev/null && BUSY=$NOW
  if [ $((NOW - START)) -gt $HARD ]; then echo "[watchdog $(date '+%F %T')] ${ORB_MAX_HOURS:-48} h cap reached, stopping"; break; fi
  # Stop 15 min after the queue finishes: the home follower copies results first, but must not be the only stop
  # (a 2.5 h network outage at home left r6-phi4 idle and billing). The volume stays; `pod.py pull` restarts it.
  if [ -f $ROOT/Results/queue.done ] && [ $((NOW - $(stat -c %Y $ROOT/Results/queue.done))) -gt 900 ]; then echo "[watchdog $(date '+%F %T')] queue finished 15 min ago, stopping"; break; fi
  if [ $((NOW - BUSY)) -gt $IDLE ]; then echo "[watchdog $(date '+%F %T')] idle ${ORB_IDLE_HOURS:-3} h, stopping"; break; fi
done
pkill -INT -f "tests/benchmark/" ; sleep 30; pkill -f "run.py|data/bin/|llama-server" ; sync
if [ -f /etc/orb-ec2 ]; then shutdown -h now; else kill -TERM 1; fi  # EC2: stop the instance; RunPod: end the container
WATCHDOG
  chmod +x /usr/local/bin/orb-watchdog
  nohup setsid /usr/local/bin/orb-watchdog >> $ROOT/pod-watchdog.log 2>&1 < /dev/null &
fi
log "ready"
echo ready > $ROOT/pod-state
