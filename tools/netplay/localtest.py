#!/usr/bin/env python3
"""Runs two copies of the game against each other on this machine, both driven by the test bot, and compares
their per-frame state hashes. Any mismatch means the two simulations diverged (a desync).

Usage: python3 tools/netplay/localtest.py [--frames 1800] [--seed-a 1] [--seed-b 2] [--delay N]
Profiles: ~/Library/Application Support/SpaghettiKart-NetA and -NetB (Linux: ~/.local/share/...), each holding
mk64.o2r and a spaghettify.cfg.json (keep the volume at 0 for unattended runs).
"""
import argparse
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def binary():
    if platform.system() == "Darwin":
        return os.path.join(ROOT, "build-cmake", "SpaghettiKart.app", "Contents", "MacOS", "SpaghettiKart")
    return os.path.join(ROOT, "build-cmake", "Spaghettify")


def profile(name):
    if platform.system() == "Darwin":
        return os.path.expanduser("~/Library/Application Support/SpaghettiKart-" + name)
    return os.path.expanduser("~/.local/share/SpaghettiKart-" + name)


def read_hashes(path):
    frames = {}
    end = None
    if not os.path.exists(path):
        return frames, end
    with open(path) as f:
        for line in f:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "END":
                end = line.strip()
                continue
            frames[int(parts[0])] = (parts[1], line.strip())
    return frames, end


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=1800)
    ap.add_argument("--require-race", action="store_true", help="Require at least one second of active gameplay")
    ap.add_argument("--host-exe", help="Host executable (use separate disposable profiles on Windows)")
    ap.add_argument("--join-exe", help="Joiner executable, e.g. a matching build for a different CPU")
    ap.add_argument("--runs", default=os.path.join(ROOT, "runs"), help="Directory for logs and snapshots")
    ap.add_argument("--seed-a", type=int, default=1)
    ap.add_argument("--seed-b", type=int, default=2)
    ap.add_argument("--delay", type=int, default=0)
    ap.add_argument("--timeout", type=int, default=0, help="seconds; default frames/20 + 60")
    ap.add_argument("--tag", default="local")
    ap.add_argument("--snap", default="", help="comma-separated frames to save pictures of")
    ap.add_argument("--extra", default="", help="extra arguments for both games, space separated")
    ap.add_argument("--sim", default="", help="simulated internet on both ends: LOSS_PCT,LATENCY_MS,JITTER_MS")
    ap.add_argument("--join-mode", default="direct", choices=["direct", "room"],
                    help="direct: joiner types 127.0.0.1; room: joiner types the host's room code (via ntfy.sh)")
    args = ap.parse_args()

    if args.frames < 1:
        ap.error("frames must be positive")
    if platform.system() == "Windows" and not (args.host_exe and args.join_exe):
        ap.error("Windows requires --host-exe and --join-exe in separate test directories")
    host_exe = Path(args.host_exe or binary()).resolve(strict=True)
    join_exe = Path(args.join_exe or binary()).resolve(strict=True)
    if platform.system() == "Windows" and host_exe.parent == join_exe.parent:
        ap.error("use separate Windows directories for saves, config and logs")
    runs = os.path.abspath(args.runs)
    os.makedirs(runs, exist_ok=True)
    ha = os.path.join(runs, args.tag + "-A.hash")
    hb = os.path.join(runs, args.tag + "-B.hash")
    for p in (ha, hb):
        if os.path.exists(p):
            os.remove(p)

    common = ["--bot", "--quit-after", str(args.frames)]
    if args.delay:
        common += ["--delay", str(args.delay)]
    if args.extra:
        common += args.extra.split()
    if args.sim:
        loss, lat, jit = args.sim.split(",")
        common += ["--sim-loss", loss, "--sim-latency", lat, "--sim-jitter", jit]
    snap_a = ["--snap", args.snap, "--snap-prefix", os.path.join(runs, args.tag + "-A")] if args.snap else []
    snap_b = ["--snap", args.snap, "--snap-prefix", os.path.join(runs, args.tag + "-B")] if args.snap else []
    env_a = dict(os.environ, SHIP_HOME=str(host_exe.parent) if args.host_exe else profile("NetA"))
    env_b = dict(os.environ, SHIP_HOME=str(join_exe.parent) if args.join_exe else profile("NetB"))
    log_a = open(os.path.join(runs, args.tag + "-A.log"), "w")
    log_b = open(os.path.join(runs, args.tag + "-B.log"), "w")
    host_mode = "--host" if args.join_mode == "room" else "--host-lan"
    host = subprocess.Popen([host_exe, host_mode, "--name", "Alice", "--bot-seed", str(args.seed_a), "--hash-log", ha]
                            + common + snap_a, cwd=host_exe.parent, env=env_a, stdout=log_a, stderr=subprocess.STDOUT)
    target = "127.0.0.1"
    if args.join_mode == "room":
        target = None
        deadline = time.time() + 30
        while time.time() < deadline and target is None:
            time.sleep(0.5)
            log_a.flush()
            with open(os.path.join(runs, args.tag + "-A.log")) as f:
                for line in f:
                    if "Room code " in line:
                        target = line.split("Room code ")[1].split()[0]
                        break
        if target is None:
            print("host never showed a room code")
            host.kill()
            return 3
        print("room code", target)
    else:
        time.sleep(2.0)
    join = subprocess.Popen([join_exe, "--join", target, "--name", "Bob", "--bot-seed", str(args.seed_b),
                             "--hash-log", hb] + common + snap_b, cwd=join_exe.parent, env=env_b, stdout=log_b,
                            stderr=subprocess.STDOUT)
    timeout = args.timeout or (args.frames // 20 + 60)
    start = time.time()
    while time.time() - start < timeout:
        if host.poll() is not None and join.poll() is not None:
            break
        time.sleep(1)
    for p in (host, join):
        if p.poll() is None:
            p.kill()
        p.wait()
    log_a.close()
    log_b.close()
    elapsed = time.time() - start

    a, end_a = read_hashes(ha)
    b, end_b = read_hashes(hb)
    common_frames = sorted(set(a) & set(b))
    first_bad = None
    for f in common_frames:
        if a[f][0] != b[f][0]:
            first_bad = f
            break
    print(f"elapsed {elapsed:.0f}s, host frames {len(a)}, joiner frames {len(b)}, compared {len(common_frames)}")
    print(f"host exit {host.returncode} {end_a}; joiner exit {join.returncode} {end_b}")
    # RACING / RACE_IN_PROGRESS from include/defines.h, not menus or the countdown.
    racing = sum(all(" gs=4 " in peer[f][1] and " race=3 " in peer[f][1] for peer in (a, b))
                 for f in common_frames)
    print(f"active race frames on both peers: {racing}")
    if first_bad is None:
        if (host.returncode or join.returncode or common_frames != list(range(args.frames + 1))
                or not all(end and end.startswith("END desync=0 ") for end in (end_a, end_b))):
            print("INCOMPLETE OR FAILED: both peers must finish and match every requested frame")
            return 2
        if args.require_race and racing < 30:
            print("INCOMPLETE: fewer than 30 active race frames")
            return 2
        print(f"IN SYNC through frame {common_frames[-1]}  (last: {a[common_frames[-1]][1]})")
        return 0
    print(f"DESYNC at frame {first_bad}")
    for f in range(max(0, first_bad - 3), first_bad + 2):
        if f in a and f in b:
            print(f"  A {a[f][1]}\n  B {b[f][1]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
