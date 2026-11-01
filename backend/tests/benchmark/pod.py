#!/usr/bin/env python3
"""Rent a RunPod GPU for the benchmarks, run a queue on it unattended, bring the results home.

    python tests/benchmark/pod.py up                          # rent, upload code, install (about 20 min), leave it ready
    python tests/benchmark/pod.py setup                       # redo upload + install on the recorded pod
    python tests/benchmark/pod.py run live-check sweeps/round1-retrieval.json sweeps/round1-loop.json
    python tests/benchmark/pod.py follow                      # copy progress home every 15 min; stop before credit runs out
    python tests/benchmark/pod.py --account main up --restore # continue on another account from the saved progress
    python tests/benchmark/pod.py status                      # state, $/hr and spend so far, tail of the queue log
    python tests/benchmark/pod.py logs                        # follow the queue log (Ctrl-C only stops following)
    python tests/benchmark/pod.py pull                        # results + cache -> pod-state/ (restarts a stopped pod to do it)
    python tests/benchmark/pod.py down                        # pull, then delete the pod and its volume
    python tests/benchmark/pod.py --cloud aws --name a up     # an EC2 GPU instance instead (AWS CLI credentials)

Credentials come from <repo>/.env (RUNPOD_API_KEY, RUNPOD_SSH_PRIVATE_KEY, RUNPOD_SSH_PUBLIC_KEY), the second
RunPod account also used by content-machine. The pod's own watchdog ends the container when the queue has been
idle for ORB_IDLE_HOURS or after ORB_MAX_HOURS, so a forgotten pod stops billing for GPU time; its volume keeps
the results until `down`. How it rents, reaches and tears down a pod follows content-machine's remote.py.
"""

from __future__ import annotations

import os

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BENCH = Path(__file__).resolve().parent
BACKEND = BENCH.parent.parent
REPO = BACKEND.parent
STATE = REPO / "pod.json"
REST = "https://rest.runpod.io/v1"
REMOTE = "/workspace/orb"
# RunPod's Cloudflare front blocks urllib's default User-Agent (content-machine found this the hard way).
USER_AGENT = "orb-testing/1.0 (+https://github.com/josetseph/Orb)"
# 16 GB and up is enough: models load one at a time and the largest we test (Gemma 4 12B Q4) is 7.7 GB.
# Cheapest first: the two checks ran no faster on a 4090 than on an A40, so the card is not the bottleneck.
GPU_TYPES = [
    "NVIDIA RTX A4500", "NVIDIA RTX A5000", "NVIDIA RTX 4000 Ada Generation", "NVIDIA L4", "NVIDIA A40",
    "NVIDIA RTX A6000", "NVIDIA GeForce RTX 3090", "NVIDIA GeForce RTX 4090",
]
STATE_DIR = REPO / "pod-state"  # everything a pod produced, kept at home so a run can resume on any account
HOME_STATE = STATE_DIR  # what --restore seeds a new pod with (results + model-call cache), whatever its --name
NAME = ""  # --name: several pods at once, each with its own record (pod-NAME.json) and home (pod-state-NAME/)
RESERVE_USD = 1.5  # left on the account when a pod stops itself: enough to restart it and copy its volume home
IMAGE = "runpod/pytorch:1.1.0-cu1290-torch291-ubuntu2404"
FORWARDED_ENV = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ORB_EVAL_TIMEOUT")  # `run` hands these to the queue when set here


class PodError(RuntimeError):
    pass


ACCOUNT = "alt"  # set from --account / the recorded pod: "alt" reads RUNPOD_*, "main" reads MAIN_RUNPOD_*
PROVIDER = "runpod"  # set from --cloud / the recorded pod: "runpod" or "aws" (EC2 through the AWS CLI)
AWS_REGION = "us-east-1"  # where the account's GPU quota is
AWS_KEY = Path.home() / ".ssh" / "orb-bench-aws.pem"
AWS_FALLBACK_TYPES = ("g6e.2xlarge",)  # the same 48 GB L40S with more CPU, when the first type has no capacity
AWS_RESERVE_USD = 10.0  # credit kept back: AWS reports the remaining credit with a lag of hours  # private key of the EC2 key pair "orb-bench"
AWS_PRICE = {"g6e.xlarge": 1.861, "g6e.2xlarge": 2.242, "g5.xlarge": 1.006, "g6.xlarge": 0.805}  # on-demand $/h, us-east-1


def env() -> dict[str, str]:
    values = {}
    for line in (REPO / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    prefix = "MAIN_" if ACCOUNT == "main" else ""
    names = ("RUNPOD_API_KEY", "RUNPOD_SSH_PRIVATE_KEY", "RUNPOD_SSH_PUBLIC_KEY")
    missing = [prefix + k for k in names if not values.get(prefix + k)]
    if missing:
        raise PodError(f"missing in {REPO / '.env'} for the {ACCOUNT} account: {', '.join(missing)}")
    return {k: values[prefix + k] for k in names}


def _http(method: str, url: str, body: bytes | None, headers: dict) -> tuple[int, str]:
    """(status, body). Falls back to curl when Python cannot resolve the host: on 2026-10-05 this Mac's Python
    lost DNS for RunPod's API for hours while curl still reached it, and the followers could not stop the pods."""
    req = urllib.request.Request(url, method=method, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()
    except urllib.error.URLError:
        cmd = ["curl", "-s", "-m", "60", "-X", method, "-w", "\n%{http_code}", url]
        for k, v in headers.items():
            cmd += ["-H", f"{k}: {v}"]
        if body is not None:
            cmd += ["--data-binary", body.decode()]
        out = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if out.returncode != 0:
            raise
        text, _, code = out.stdout.rpartition("\n")
        return int(code), text


def balance() -> tuple[float, float]:
    """(credit left in USD, what the account is spending per hour right now)."""
    if PROVIDER == "aws":
        # Credits from the account plan (updated with a lag of hours), spend = the orb instances running now.
        plan = aws("freetier", "get-account-plan-state")
        credit = float((plan.get("accountPlanRemainingCredits") or {}).get("amount") or 0)
        running = aws("ec2", "describe-instances", "--filters", "Name=tag:Name,Values=orb-*",
                      "Name=instance-state-name,Values=running,pending")["Reservations"]
        spend = sum(AWS_PRICE.get(i["InstanceType"], 2.0) for r in running for i in r["Instances"])
        return credit, spend
    status, raw = _http("POST", f"https://api.runpod.io/graphql?api_key={env()['RUNPOD_API_KEY']}",
                        json.dumps({"query": "query { myself { clientBalance currentSpendPerHr } }"}).encode(),
                        {"Content-Type": "application/json", "User-Agent": USER_AGENT})
    if status != 200:
        raise PodError(f"RunPod balance query failed ({status}): {raw[:200]}")
    me = json.loads(raw)["data"]["myself"]
    return float(me["clientBalance"]), float(me["currentSpendPerHr"] or 0)


def aws(*args: str) -> object:
    """One AWS CLI call in the pod's region, JSON back."""
    out = subprocess.run(["aws", *args, "--region", AWS_REGION, "--output", "json"], capture_output=True, text=True,
                         env={**os.environ, "AWS_PAGER": ""}, check=False)
    if out.returncode != 0:
        raise PodError(f"aws {' '.join(args[:2])} failed: {out.stderr.strip()[:300]}")
    return json.loads(out.stdout) if out.stdout.strip() else None


def aws_pod(method: str, path: str) -> object:
    """RunPod's pod calls (GET / start / stop / DELETE /pods/<id>) answered for an EC2 instance."""
    parts = path.strip("/").split("/")
    instance = parts[1]
    if method == "GET":
        found = aws("ec2", "describe-instances", "--instance-ids", instance)["Reservations"][0]["Instances"][0]
        state = found["State"]["Name"]
        status = {"running": "RUNNING", "pending": "STARTING", "stopping": "EXITED", "stopped": "EXITED"}.get(state, "TERMINATED")
        return {"desiredStatus": status, "publicIp": found.get("PublicIpAddress"), "portMappings": {"22": 22},
                "machine": {"gpuTypeId": found["InstanceType"]}}
    action = parts[2] if len(parts) > 2 else ""
    verb = {"start": "start-instances", "stop": "stop-instances"}.get(action) if method == "POST" else "terminate-instances"
    if verb == "terminate-instances":  # a persistent spot request would otherwise launch a replacement
        found = aws("ec2", "describe-instances", "--instance-ids", instance)["Reservations"][0]["Instances"][0]
        if found.get("SpotInstanceRequestId"):
            aws("ec2", "cancel-spot-instance-requests", "--spot-instance-request-ids", found["SpotInstanceRequestId"])
    aws("ec2", verb, "--instance-ids", instance)
    return None


def api(method: str, path: str, body: dict | None = None) -> object:
    if PROVIDER == "aws":
        return aws_pod(method, path)
    status, raw = _http(method, f"{REST}{path}", json.dumps(body).encode() if body is not None else None,
                        {"Authorization": f"Bearer {env()['RUNPOD_API_KEY']}", "Content-Type": "application/json",
                         "User-Agent": USER_AGENT})
    if status >= 400:
        raise PodError(f"RunPod {method} {path} failed ({status}): {raw[:400]}")
    return json.loads(raw) if raw.strip() else None


def saved() -> dict:
    global ACCOUNT  # noqa: PLW0603 — the recorded pod decides which account's keys reach it
    if not STATE.is_file():
        raise PodError("no pod recorded; run: pod.py up")
    state = json.loads(STATE.read_text())
    ACCOUNT = state.get("account", "alt")
    global PROVIDER, AWS_REGION  # noqa: PLW0603
    PROVIDER = state.get("provider", "runpod")
    AWS_REGION = state.get("region", AWS_REGION)
    return state


def pod_info(pod_id: str) -> dict:
    return api("GET", f"/pods/{pod_id}")


def ssh_endpoint(pod: dict) -> tuple[str, int] | None:
    ports = pod.get("portMappings") or {}
    public = ports.get("22") if isinstance(ports, dict) else None
    return (pod["publicIp"], int(public)) if pod.get("publicIp") and public else None


def wait_ssh(pod_id: str, timeout: float = 900) -> tuple[str, int]:
    deadline, last = time.time() + timeout, ""
    while time.time() < deadline:
        pod = pod_info(pod_id)
        status = str(pod.get("desiredStatus"))
        if status != last:
            print(f"  pod {pod_id}: {status}", flush=True)
            last = status
        endpoint = ssh_endpoint(pod)
        if status == "RUNNING" and endpoint and ssh_ok(endpoint):
            return endpoint
        time.sleep(10)
    raise PodError(f"pod {pod_id} not reachable over SSH within {timeout / 60:.0f} min; it is still rented (pod.py down)")


def ssh_args(endpoint: tuple[str, int]) -> list[str]:
    host, port = endpoint
    key = AWS_KEY if PROVIDER == "aws" else Path(env()["RUNPOD_SSH_PRIVATE_KEY"]).expanduser()
    return ["-i", str(key), "-p", str(port),
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR",
            "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30", f"root@{host}"]


def ssh(endpoint: tuple[str, int], command: str, *, check: bool = True, capture: bool = False) -> str:
    proc = subprocess.run(["ssh", *ssh_args(endpoint), command], text=True,
                          capture_output=capture, check=False)
    if check and proc.returncode != 0:
        raise PodError(f"remote command failed ({proc.returncode}): {command}\n{proc.stderr if capture else ''}")
    return proc.stdout if capture else ""


def ssh_ok(endpoint: tuple[str, int]) -> bool:
    return subprocess.run(["ssh", *ssh_args(endpoint), "true"], capture_output=True, check=False).returncode == 0


def push_code(endpoint: tuple[str, int], extra: list[str] = ()) -> None:
    """The repo's tracked files (as they are in the working tree), streamed as a tar. Data on the pod is kept.

    The list of uploaded files is left on the pod as ``.uploaded``, so ``pull`` brings back only what the pod made.
    """
    files = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
    # Files named explicitly (a new spec) go up even when git does not track them yet.
    files += b"".join(str(Path(f).resolve().relative_to(REPO)).encode() + bytes([0]) for f in extra)
    tar = subprocess.Popen(["tar", "--no-xattrs", "--no-mac-metadata", "-czf", "-", "--null", "-T", "-"], cwd=REPO,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={"COPYFILE_DISABLE": "1"})
    untar = subprocess.Popen(["ssh", *ssh_args(endpoint), f"mkdir -p {REMOTE} && tar --no-same-owner --warning=no-unknown-keyword -xzf - -C {REMOTE}"], stdin=tar.stdout)
    tar.stdin.write(files)
    tar.stdin.close()
    tar.stdout.close()
    if untar.wait() != 0 or tar.wait() != 0:
        raise PodError("uploading the code failed")
    listing = subprocess.run(["ssh", *ssh_args(endpoint), f"cat > {REMOTE}/.uploaded"],
                             input=files.replace(bytes([0]), bytes([10])), check=False).returncode
    if listing != 0:
        raise PodError("recording the uploaded file list failed")
    print("  code uploaded", flush=True)


def provision(endpoint: tuple[str, int], state: dict) -> None:
    llama = subprocess.run([str(BACKEND / ".venv/bin/python"), "-c", "import llama_cpp; print(llama_cpp.__version__)"],
                           capture_output=True, text=True, check=True).stdout.strip()
    ssh(endpoint, f"cd {REMOTE}/backend && export LLAMA_CPP_VERSION={llama} ORB_MAX_HOURS={state['max_hours']} "
                  f"ORB_IDLE_HOURS={state['idle_hours']} && ( nohup setsid tests/benchmark/pod/provision.sh "
                  f"> /dev/null 2>&1 < /dev/null & )")
    print(f"  installing on the pod (llama-cpp-python {llama} built for CUDA); log: {REMOTE}/pod-provision.log", flush=True)
    shown = 0
    while True:
        time.sleep(20)
        log = ssh(endpoint, f"cat {REMOTE}/pod-provision.log 2>/dev/null; echo; echo STATE=$(cat {REMOTE}/pod-state)",
                  check=False, capture=True)
        lines = [line for line in log.splitlines() if line.startswith("[provision")]
        for line in lines[shown:]:
            print("  " + line, flush=True)
        shown = len(lines)
        state_line = log.strip().splitlines()[-1] if log.strip() else ""
        if state_line == "STATE=ready":
            return
        if state_line.startswith("STATE=failed"):
            raise PodError(f"provisioning {state_line[6:]}; the pod is still rented (pod.py down to stop billing)")


# Root SSH with the launch key (the setup expects root, as on RunPod), /workspace on the root disk, and a marker that
# tells the watchdog to shut the machine down (stopping it) instead of ending a container.
AWS_USER_DATA = """#!/bin/bash
mkdir -p /root/.ssh /workspace
cp /home/ubuntu/.ssh/authorized_keys /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys
sed -i 's/^#\\?PermitRootLogin.*/PermitRootLogin prohibit-password/' /etc/ssh/sshd_config
systemctl restart ssh || systemctl restart sshd
touch /etc/orb-ec2
rm -f /workspace/orb/Results/queue.* /workspace/orb/pod-watchdog.log  # an image of a used pod: not its queue
# A volume restored from an image fetches each block from S3 on first read: an unread GGUF loaded so slowly that
# llama-server missed its 15-minute start (r6-granite). Read them all once, now, in the background, side by side:
# one after another, E4B still came after the 15 minutes (r7-hotpot).
for f in /workspace/orb/models/gguf/*.gguf; do nohup cat "$f" > /dev/null 2>&1 & done
"""


def aws_up(args) -> dict:
    """Launch an EC2 GPU instance (on-demand) with the NVIDIA-driver Deep Learning Base AMI; returns the pod state."""
    if not AWS_KEY.is_file():
        material = aws("ec2", "create-key-pair", "--key-name", "orb-bench", "--key-type", "ed25519")["KeyMaterial"]
        AWS_KEY.write_text(material)
        AWS_KEY.chmod(0o600)
    groups = aws("ec2", "describe-security-groups", "--filters", "Name=group-name,Values=orb-bench-ssh")["SecurityGroups"]
    if groups:
        group = groups[0]["GroupId"]
    else:
        group = aws("ec2", "create-security-group", "--group-name", "orb-bench-ssh",
                    "--description", "SSH to Orb benchmark instances (key only)")["GroupId"]
        # Key-only SSH from anywhere: the laptop's address changes, and a follower that loses SSH loses the results.
        aws("ec2", "authorize-security-group-ingress", "--group-id", group, "--protocol", "tcp", "--port", "22",
            "--cidr", "0.0.0.0/0")
    # Stop when the credits are spent: this instance's hours cap is what the credit left over the reserve buys
    # once the other recorded AWS instances' remaining hours are counted (the reported credit lags by hours).
    rate = AWS_PRICE.get(args.instance_type, 2.0)
    credit, _ = balance()
    committed = 0.0
    for other in REPO.glob("pod*.json"):
        o = json.loads(other.read_text())
        if o.get("provider") == "aws":
            committed += o["rate"] * max(0.0, o["max_hours"] - (time.time() - o["created"]) / 3600)
    hours = round(min(args.max_hours, (credit - AWS_RESERVE_USD - committed) / rate), 2)
    if hours < 1:
        raise PodError(f"credit ${credit:.2f}, ${committed:.2f} committed: not launching with under an hour left")
    image = args.ami or aws("ssm", "get-parameter", "--name",
                "/aws/service/deeplearning/ami/x86_64/base-oss-nvidia-driver-gpu-ubuntu-24.04/latest/ami-id")["Parameter"]["Value"]
    root = aws("ec2", "describe-images", "--image-ids", image)["Images"][0]["RootDeviceName"]
    # GPU capacity runs out zone by zone: try each zone of the default VPC, then the next instance type.
    subnets = aws("ec2", "describe-subnets", "--filters", "Name=default-for-az,Values=true")["Subnets"]
    launched, tried = None, []
    for kind in dict.fromkeys([args.instance_type, *AWS_FALLBACK_TYPES]):
        for subnet in sorted(subnets, key=lambda s: s["AvailabilityZone"]):
            try:
                launched = aws(
                    "ec2", "run-instances", "--image-id", image, "--instance-type", kind, "--count", "1",
                    "--subnet-id", subnet["SubnetId"], "--key-name", "orb-bench", "--security-group-ids", group,
                    "--user-data", AWS_USER_DATA, "--instance-initiated-shutdown-behavior", "stop",
                    "--block-device-mappings", f"DeviceName={root},Ebs={{VolumeSize={args.volume_gb},VolumeType=gp3,DeleteOnTermination=true}}",
                    "--tag-specifications", f"ResourceType=instance,Tags=[{{Key=Name,Value=orb-{NAME or 'benchmark'}}}]",
                    *(["--instance-market-options", "MarketType=spot,SpotOptions={SpotInstanceType=persistent,"
                       "InstanceInterruptionBehavior=stop}"] if args.spot else []))
                break
            except PodError as exc:
                if not any(k in str(exc) for k in ("InsufficientInstanceCapacity", "Unsupported", "capacity-not-available", "VcpuLimitExceeded",
                                                   "MaxSpotInstanceCountExceeded")):
                    raise
                tried.append(f"{kind}@{subnet['AvailabilityZone']}")
        if launched:
            if kind != args.instance_type:
                rate = AWS_PRICE.get(kind, 2.0)
                hours = round(min(hours, (credit - AWS_RESERVE_USD - committed) / rate), 2)
            args.instance_type = kind
            break
    if not launched:
        raise PodError(f"no GPU capacity in {AWS_REGION} right now (tried {', '.join(tried)}); try again later")
    instance = launched["Instances"][0]["InstanceId"]
    print(f"  launched {instance} ({args.instance_type}, about ${rate:.2f}/hr on-demand, {AWS_REGION}); credit ${credit:.2f}, "
          f"${committed:.2f} already committed to other instances: it stops itself after {hours} h at the latest.", flush=True)
    return {"id": instance, "provider": "aws", "region": AWS_REGION, "account": ACCOUNT, "created": time.time(),
            "rate": rate, "credit_at_start": credit, "max_hours": hours, "idle_hours": args.idle_hours}


def cmd_up(args) -> None:
    if STATE.is_file():
        raise PodError(f"a pod is already recorded in {STATE}; use it, or pod.py down first")
    if PROVIDER == "aws":
        state = aws_up(args)
        STATE.write_text(json.dumps(state, indent=2))
        try:
            endpoint = wait_ssh(state["id"])
            push_code(endpoint)
            if args.restore:
                restore(endpoint)
            provision(endpoint, state)
        except BaseException:
            print("\n  setup did not finish. The instance is still running and billing: pod.py status / pod.py down", file=sys.stderr)
            raise
        print("  ready. Start work with: pod.py run live-check sweeps/<spec>.json ...")
        return
    cfg = env()
    body = {
        "name": f"orb-{NAME or 'benchmark'}", "imageName": args.image, "gpuTypeIds": args.gpu or GPU_TYPES,
        "gpuTypePriority": "availability", "cloudType": "SECURE", "gpuCount": 1,
        "containerDiskInGb": 40, "volumeInGb": args.volume_gb, "volumeMountPath": "/workspace",
        "ports": ["22/tcp"], "supportPublicIp": True,
        "env": {"PUBLIC_KEY": Path(cfg["RUNPOD_SSH_PUBLIC_KEY"]).expanduser().read_text().strip()},
    }
    credit, _ = balance()
    if credit <= RESERVE_USD + 0.5:
        raise PodError(f"the {ACCOUNT} account has ${credit:.2f}; not renting below the ${RESERVE_USD:.2f} reserve")
    pod = api("POST", "/pods", body)
    rate = float(pod.get("costPerHr") or 0) or 1.0
    # The pod stops itself before the account runs dry, keeping the reserve to restart it and copy its volume home.
    budget_hours = max(0.25, (credit - RESERVE_USD) / rate)
    state = {"id": pod["id"], "account": ACCOUNT, "created": time.time(), "rate": rate, "credit_at_start": credit,
             "max_hours": round(min(args.max_hours, budget_hours), 2), "idle_hours": args.idle_hours}
    STATE.write_text(json.dumps(state, indent=2))
    print(f"  rented pod {pod['id']} on the {ACCOUNT} account ({pod.get('machine', {}).get('gpuTypeId') or pod.get('gpuTypeId') or 'gpu'}"
          f", ${rate:.2f}/hr). Credit ${credit:.2f}: it stops itself after {state['max_hours']} h at the latest.", flush=True)
    try:
        endpoint = wait_ssh(pod["id"])
        push_code(endpoint)
        if args.restore:
            restore(endpoint)
        provision(endpoint, state)
    except BaseException:
        print("\n  setup did not finish. The pod is still rented and billing: pod.py status / pod.py down", file=sys.stderr)
        raise
    print("  ready. Start work with: pod.py run live-check sweeps/<spec>.json ...")


def restore(endpoint: tuple[str, int]) -> None:
    """Put what earlier pods produced (results, model-call cache) onto this one, so finished runs are skipped."""
    if not HOME_STATE.is_dir():
        raise PodError(f"nothing to restore: {HOME_STATE} does not exist (pod.py pull saves there)")
    tar = subprocess.Popen(["tar", "--no-xattrs", "--no-mac-metadata", "-czf", "-", "-C", str(HOME_STATE), "."],
                           stdout=subprocess.PIPE, env={"COPYFILE_DISABLE": "1"})
    untar = subprocess.run(["ssh", *ssh_args(endpoint), f"tar --no-same-owner -xzf - -C {REMOTE}"], stdin=tar.stdout, check=False)
    if untar.returncode != 0 or tar.wait() not in (0, 1):  # 1: a file grew while read (a follower saving beside us)
        raise PodError("restoring the saved state onto the pod failed")
    # Not the old pod's queue state: a restored queue.done would read as "finished" and the watchdog would stop this pod.
    ssh(endpoint, f"rm -f {REMOTE}/Results/queue.*")
    print(f"  restored {HOME_STATE} onto the pod", flush=True)


def cmd_setup(_args) -> None:
    """Upload and install again on the recorded pod: after a failed or interrupted `up`, or new dependencies."""
    state = saved()
    endpoint = wait_ssh(state["id"])
    push_code(endpoint)
    provision(endpoint, state)
    print("  ready. Start work with: pod.py run live-check sweeps/<spec>.json ...")


def running_endpoint() -> tuple[str, int]:
    pod = pod_info(saved()["id"])
    endpoint = ssh_endpoint(pod)
    if pod.get("desiredStatus") != "RUNNING" or not endpoint:
        raise PodError(f"pod is {pod.get('desiredStatus')}; `pod.py pull` restarts a stopped pod to collect results")
    return endpoint


def cmd_run(args) -> None:
    endpoint = running_endpoint()
    busy = ssh(endpoint, f"[ -f {REMOTE}/Results/queue.pid ] && kill -0 $(cat {REMOTE}/Results/queue.pid) 2>/dev/null && echo busy",
               check=False, capture=True).strip()
    if busy:
        raise PodError("a queue is already running on the pod (pod.py logs)")
    for item in args.items:
        if item != "live-check" and not (BACKEND / item).is_file():
            raise PodError(f"no such spec: {BACKEND / item}")
    push_code(endpoint, [str(BACKEND / i) for i in args.items if i != "live-check"])
    # A cloud model's key and run settings go in a root-only file the queue sources, never on a command line.
    forwarded = "".join(f"export {k}={json.dumps(os.environ[k])}\n" for k in FORWARDED_ENV if os.environ.get(k))
    subprocess.run(["ssh", *ssh_args(endpoint), f"umask 077 && cat > {REMOTE}/.run-env"], input=forwarded.encode(), check=True)
    items = " ".join(f"'{i}'" for i in args.items)
    ssh(endpoint, f"cd {REMOTE}/backend && mkdir -p {REMOTE}/Results && ( nohup setsid tests/benchmark/pod/queue.sh {items} "
                  f">> {REMOTE}/Results/queue.log 2>&1 < /dev/null & )")
    print(f"  queue started: {' -> '.join(args.items)}\n  follow it with: pod.py logs")


def cmd_status(_args) -> None:
    state = saved()
    pod = pod_info(state["id"])
    rate = float(pod.get("costPerHr") or 0)
    hours = (time.time() - state["created"]) / 3600
    print(f"pod {state['id']}  {pod.get('desiredStatus')}  {pod.get('machine', {}).get('gpuTypeId') or ''}  "
          f"${rate:.2f}/hr  {hours:.1f} h since rented (about ${rate * hours:.2f} if it ran throughout)")
    endpoint = ssh_endpoint(pod)
    if pod.get("desiredStatus") == "RUNNING" and endpoint:
        print(ssh(endpoint, f"echo \"setup: $(cat {REMOTE}/pod-state 2>/dev/null)\"; "
                            f"[ -f {REMOTE}/Results/queue.done ] && echo \"queue finished $(cat {REMOTE}/Results/queue.done)\"; "
                            f"tail -n 15 {REMOTE}/Results/queue.log 2>/dev/null | tr '\\r' '\\n' | tail -n 15; "
                            f"nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader 2>/dev/null",
                  check=False, capture=True))


def cmd_logs(_args) -> None:
    try:
        subprocess.run(["ssh", *ssh_args(running_endpoint()), f"tail -n 40 -f {REMOTE}/Results/queue.log"], check=False)
    except KeyboardInterrupt:
        pass


def copy_home(endpoint: tuple[str, int]) -> None:
    """Results the pod produced and its model-call cache -> pod-state/. Safe to repeat; it only adds and updates."""
    STATE_DIR.mkdir(exist_ok=True)
    produced = (f"cd {REMOTE} && {{ find Results -type f | grep -vxF -f .uploaded; find llm-cache -type f 2>/dev/null; "
                f"ls pod-provision.log pod-watchdog.log 2>/dev/null; }} | tar -czf - -T -")
    tar = subprocess.Popen(["ssh", *ssh_args(endpoint), produced], stdout=subprocess.PIPE)
    subprocess.run(["tar", "-xzf", "-", "-C", str(STATE_DIR)], stdin=tar.stdout, check=True)
    if tar.wait() not in (0, 1):  # GNU tar exits 1 when a log grew while it was read; the archive is still complete
        raise PodError("copying results from the pod failed")


def cmd_pull(_args) -> None:
    state = saved()
    pod = pod_info(state["id"])
    restarted = False
    if pod.get("desiredStatus") != "RUNNING":
        print(f"  pod is {pod.get('desiredStatus')}; starting it to reach its volume", flush=True)
        api("POST", f"/pods/{state['id']}/start")
        restarted = True
    copy_home(wait_ssh(state["id"]))
    print(f"  results and cache copied to {STATE_DIR}")
    if restarted:
        api("POST", f"/pods/{state['id']}/stop")
        print("  pod stopped again")


def stop_gracefully(state: dict, reason: str) -> None:
    """Interrupt the queue (finished runs are already on disk), copy everything home, stop the pod (volume kept)."""
    try:
        endpoint = running_endpoint()
        ssh(endpoint, "pkill -INT -f tests/benchmark/ ; sleep 45; pkill -f 'run.py|data/bin/' ; sync", check=False)
        copy_home(endpoint)
    finally:
        api("POST", f"/pods/{state['id']}/stop")
    (STATE_DIR / "STOPPED.txt").write_text(f"{time.strftime('%F %T')} {reason}\n")
    print(f"STOPPED: {reason}. Progress saved in {STATE_DIR}; the pod is stopped with its volume kept.", flush=True)


def cmd_follow(args) -> None:
    """Keep progress at home while a queue runs, and stop before the account runs dry. Prints one line per event."""
    state = saved()
    while True:
        try:
            if follow_once(state, args):
                return
        except (urllib.error.URLError, OSError, PodError, subprocess.CalledProcessError) as exc:
            # A laptop losing its network must not end the follower: the pod runs on, and so must the saving.
            print(f"{time.strftime('%H:%M')} could not reach RunPod or the pod ({str(exc)[:80]}); retrying", flush=True)
            time.sleep(120)
            continue
        time.sleep(args.every * 60)


def follow_once(state: dict, args) -> bool:
    """One round of cmd_follow. True when there is nothing left to follow."""
    pod = pod_info(state["id"])
    status = pod.get("desiredStatus")
    try:
        credit, spend = balance()
    except (urllib.error.URLError, KeyError, ValueError):
        credit, spend = float("inf"), 0.0
    if status != "RUNNING":
        # The watchdog stopped it (budget, time cap, idle) or RunPod did (no credit). Collect what is there.
        try:
            cmd_pull(args)
        except PodError as exc:
            print(f"STOPPED: pod is {status} and could not be restarted to copy its volume: {exc}", flush=True)
            return True
        (STATE_DIR / "STOPPED.txt").write_text(f"{time.strftime('%F %T')} pod was {status}\n")
        print(f"STOPPED: pod is {status} (watchdog or RunPod). Progress saved in {STATE_DIR}.", flush=True)
        return True
    endpoint = running_endpoint()
    copy_home(endpoint)
    done = ssh(endpoint, f"cat {REMOTE}/Results/queue.done 2>/dev/null", check=False, capture=True).strip()
    if done:
        # The queue may have finished after the copy above: copy again, so its last results are home, then stop the
        # pod (a finished pod is not left idling: two did for ~11 h on 2026-10-05). The volume is kept.
        copy_home(endpoint)
        api("POST", f"/pods/{state['id']}/stop")
        print(f"DONE: queue finished {done}. Results in {STATE_DIR}; the pod is stopped with its volume kept.", flush=True)
        return True
    hours_left = (credit - RESERVE_USD) / spend if spend else float("inf")
    print(f"{time.strftime('%H:%M')} saved; credit ${credit:.2f}, spending ${spend:.2f}/hr, about {hours_left:.1f} h before the reserve", flush=True)
    if credit - RESERVE_USD < spend * (args.every / 60 + 0.25):
        stop_gracefully(state, f"credit ${credit:.2f} is about to reach the ${RESERVE_USD:.2f} reserve on the {ACCOUNT} account")
        return True
    return False


def cmd_down(args) -> None:
    state = saved()
    if not args.no_pull:
        cmd_pull(args)
    for attempt in range(3):
        try:
            api("DELETE", f"/pods/{state['id']}")
            STATE.unlink()
            print(f"  pod {state['id']} deleted")
            return
        except PodError as exc:
            if attempt == 2:
                raise PodError(f"{exc}\n  the pod is still billing; retry pod.py down or delete it in the RunPod console") from exc
            time.sleep(5 * (attempt + 1))


def main() -> None:
    global ACCOUNT, STATE, STATE_DIR, NAME, PROVIDER, HOME_STATE  # noqa: PLW0603
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up")
    up.add_argument("--gpu", action="append", help="GPU type id, in order of preference (repeatable)")
    up.add_argument("--image", default=IMAGE)
    up.add_argument("--volume-gb", type=int, default=80, help="persistent /workspace: models, indexes, cache, results")
    up.add_argument("--max-hours", type=float, default=48, help="the pod stops itself after this long, whatever it is doing")
    up.add_argument("--idle-hours", type=float, default=3, help="...or after this long with no queue running")
    up.add_argument("--spot", action="store_true", help="AWS only: a persistent spot instance that stops (keeping its disk) when "
                    "AWS reclaims it; spend is still budgeted at the on-demand price")
    up.add_argument("--ami", help="AWS only: boot from this image (an image of a set-up pod skips the ~35 min build)")
    up.add_argument("--instance-type", default="g6e.xlarge", help="AWS only: EC2 instance type (g6e.xlarge = one 48 GB L40S)")
    up.add_argument("--restore", nargs="?", const=True, metavar="DIR",
                    help=f"put {STATE_DIR.name}/ (or DIR, e.g. pod-state-musique-b) - results + model-call cache - onto the new pod")
    run = sub.add_parser("run")
    run.add_argument("items", nargs="+", help='"live-check" or sweep spec paths relative to backend/')
    for name in ("setup", "status", "logs", "pull"):
        sub.add_parser(name)
    follow = sub.add_parser("follow")
    follow.add_argument("--every", type=float, default=15, help="minutes between copies home and balance checks")
    down = sub.add_parser("down")
    down.add_argument("--no-pull", action="store_true")
    ap.add_argument("--account", choices=["alt", "main"], default="alt", help="which RunPod account's keys to use for `up`")
    ap.add_argument("--name", default="", help="run several pods at once: each name has its own record and home folder")
    ap.add_argument("--cloud", choices=["runpod", "aws"], default="runpod", help="where `up` rents (later commands follow the record)")
    args = ap.parse_args()
    ACCOUNT = args.account
    PROVIDER = args.cloud
    if isinstance(getattr(args, "restore", None), str):
        HOME_STATE = REPO / args.restore
    if args.name:
        NAME = args.name
        STATE, STATE_DIR = REPO / f"pod-{NAME}.json", REPO / f"pod-state-{NAME}"
    try:
        {"up": cmd_up, "setup": cmd_setup, "follow": cmd_follow, "run": cmd_run, "status": cmd_status, "logs": cmd_logs, "pull": cmd_pull, "down": cmd_down}[args.cmd](args)
    except PodError as exc:
        sys.exit(f"pod: {exc}")


if __name__ == "__main__":
    main()
