#!/usr/bin/env python
"""Completion handler. Called by daemon when a spawn-nonce-verified task completes.

Tracks per-batch completion: when ALL currently-registered ours tasks are done,
runs build + headless render + sends WhatsApp to Andy with the screenshot.

Usage: python render-and-score.py <task_id>
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Add src/ to path so manus_watcher imports work when invoked via subprocess
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from manus_watcher import event_log  # noqa: E402
from manus_watcher import state as state_mod  # noqa: E402

STATE_FILE = Path.home() / ".manus-watcher" / "state.json"
LOG_DIR = Path.home() / ".manus-watcher" / "logs"
BATCH_STATE_FILE = Path.home() / ".manus-watcher" / "book-batch-state.json"

REPO_DIR = Path(r"C:\Users\jlear\Documents\project-new-world")
UE_PROJECT_DIR = Path(r"C:\Users\jlear\Documents\Unreal Projects\ANW")
UE_PROJECT = UE_PROJECT_DIR / "ANW.uproject"
UE_EDITOR = Path(r"C:\Program Files\Epic Games\UE_5.7\Engine\Binaries\Win64\UnrealEditor.exe")
UE_BUILD_BAT = Path(r"C:\Program Files\Epic Games\UE_5.7\Engine\Build\BatchFiles\Build.bat")
BRANCH = "feat/book-journal-render-v2"

# The 4 tracks registered for this batch (update this when spawning new batches)
BATCH_TASKS = {
    "KG3bHoUvu6u4Gq6rJcwNqB": "pageflip",
    "TNWnyhmD296cC3799HK5Y9": "materials",
    "G6nzFhG4HTG7mQMURcRTqp": "visibility",
    "VRLZqoSrqX9PaZpChdUbRx": "geometry",
}
WHATSAPP_TARGET = "+19173737277"  # Andy


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_batch_state() -> dict:
    if not BATCH_STATE_FILE.exists():
        return {"completed": {}, "sent": False}
    try:
        return json.loads(BATCH_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"completed": {}, "sent": False}


def save_batch_state(bs: dict) -> None:
    BATCH_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = BATCH_STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(bs, indent=2), encoding="utf-8")
    tmp.replace(BATCH_STATE_FILE)


def emit(tid: str, event: str, details: str = "", level: str = "info") -> None:
    event_log.emit(LOG_DIR, task_id=tid, level=level, event=event, details=details)


def send_whatsapp(text: str, media_path: Path | None = None) -> bool:
    openclaw = shutil.which("openclaw") or shutil.which("openclaw.cmd") or shutil.which("openclaw.exe")
    if not openclaw:
        emit("", "handler_failed", "openclaw CLI not found", level="error")
        return False
    args = [openclaw, "message", "send", "--channel", "whatsapp", "--target", WHATSAPP_TARGET, "-m", text]
    if media_path and media_path.exists():
        args.extend(["--media", str(media_path)])
    try:
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008 if sys.platform == "win32" else 0,
            close_fds=True,
        )
        return True
    except Exception as exc:
        emit("", "handler_failed", f"whatsapp send failed: {exc}", level="error")
        return False


def git_pull() -> bool:
    try:
        r = subprocess.run(
            ["git", "pull", "origin", BRANCH],
            cwd=str(REPO_DIR),
            capture_output=True,
            text=True,
            timeout=120,
        )
        return r.returncode == 0
    except Exception as exc:
        emit("", "handler_failed", f"git pull failed: {exc}", level="error")
        return False


def sync_source() -> int:
    """Mirror repo source into the UE project. Returns number of files copied."""
    count = 0
    repo_src = REPO_DIR / "ue5" / "NewWorld" / "Source"
    ue_src = UE_PROJECT_DIR / "Source"
    for module in ("NewWorldCore", "NewWorldUI"):
        src_dir = repo_src / module
        dst_dir = ue_src / module
        if not src_dir.exists():
            continue
        for ext in ("*.cpp", "*.h", "*.cs"):
            for f in src_dir.rglob(ext):
                rel = f.relative_to(src_dir)
                target = dst_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(f, target)
                    count += 1
                except Exception:
                    pass
    # Assets
    repo_content = REPO_DIR / "ue5" / "NewWorld" / "Content" / "Book"
    ue_content = UE_PROJECT_DIR / "Content" / "Book"
    if repo_content.exists():
        for f in repo_content.rglob("*.uasset"):
            rel = f.relative_to(repo_content)
            target = ue_content / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(f, target)
                count += 1
            except Exception:
                pass
    return count


def build_editor(timeout_s: int = 300) -> tuple[bool, str]:
    try:
        r = subprocess.run(
            [str(UE_BUILD_BAT), "MyProjectEditor", "Win64", "Development", str(UE_PROJECT), "-WaitMutex"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        success = r.returncode == 0 and "Result: Succeeded" in (r.stdout or "")
        tail = (r.stdout or "")[-500:]
        return success, tail
    except subprocess.TimeoutExpired:
        return False, "build timed out"
    except Exception as exc:
        return False, f"build exception: {exc}"


def run_headless_render(timeout_s: int = 120) -> Path | None:
    shots_dir = UE_PROJECT_DIR / "Saved" / "Screenshots"
    if shots_dir.exists():
        shutil.rmtree(shots_dir, ignore_errors=True)
    # Kill any stale editor
    try:
        subprocess.run(["taskkill", "/F", "/IM", "UnrealEditor.exe"], capture_output=True, timeout=10)
    except Exception:
        pass
    time.sleep(2)
    args = [
        str(UE_EDITOR),
        str(UE_PROJECT),
        "/Game/Maps/test",
        "-game",
        "-ResX=1920",
        "-ResY=1080",
        "-windowed",
        '-ExecCmds=Shot; quit',
        "-unattended",
        "-RenderOffScreen",
        "-NoSplash",
        "-NoSound",
        "-NoP4",
        "-DPCVars=book.AutoOpenOnBeginPlay=1,book.TestingMode=1",
    ]
    try:
        subprocess.run(args, capture_output=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["taskkill", "/F", "/IM", "UnrealEditor.exe"], capture_output=True, timeout=10)
        except Exception:
            pass
    # Look for the shot
    if shots_dir.exists():
        for f in shots_dir.rglob("*.png"):
            return f
    return None


def downscale_for_whatsapp(png_path: Path) -> Path:
    """Convert PNG to JPEG <1MB for WhatsApp."""
    try:
        import subprocess as sp
        out = png_path.with_suffix(".jpg")
        ps = f"""
Add-Type -AssemblyName System.Drawing
$img = [System.Drawing.Image]::FromFile('{png_path}')
$nw = 1280
$nh = [int]($img.Height * $nw / $img.Width)
$bmp = New-Object System.Drawing.Bitmap $nw,$nh
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.DrawImage($img, 0, 0, $nw, $nh)
$enc = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | ? {{ $_.MimeType -eq 'image/jpeg' }}
$p = New-Object System.Drawing.Imaging.EncoderParameters 1
$p.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality), 85L
$bmp.Save('{out}', $enc, $p)
$img.Dispose(); $bmp.Dispose(); $g.Dispose()
"""
        sp.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30)
        if out.exists():
            return out
    except Exception:
        pass
    return png_path


def run_integration(tid: str) -> None:
    """Full pipeline: git pull, sync, build, render, notify."""
    emit(tid, "handler_started", "batch integration pipeline")
    emit(tid, "phase_change", "cloning")
    if not git_pull():
        emit(tid, "handler_failed", "git pull failed", level="error")
        send_whatsapp(f"[claw] Book-batch integration FAILED during git pull for {tid}")
        return

    emit(tid, "phase_change", "syncing_ue5")
    n_copied = sync_source()
    emit(tid, "phase_change", f"synced {n_copied} files")

    emit(tid, "phase_change", "building_msvc")
    ok, tail = build_editor(timeout_s=420)
    if not ok:
        emit(tid, "handler_failed", f"build failed: {tail[:200]}", level="error")
        send_whatsapp(f"[claw] Book-batch build FAILED.\n\nBranch: {BRANCH}\n\nBuild tail:\n{tail[-400:]}")
        return

    emit(tid, "phase_change", "rendering")
    shot = run_headless_render(timeout_s=180)
    if not shot:
        emit(tid, "handler_failed", "no screenshot produced", level="error")
        send_whatsapp(f"[claw] Book-batch build OK but headless render produced no screenshot.\nBranch: {BRANCH}")
        return

    emit(tid, "phase_change", "alerting")
    shot_small = downscale_for_whatsapp(shot)
    msg = (
        f"[claw] All 4 book tracks complete and integrated.\n"
        f"Branch: {BRANCH}\n"
        f"Shot: {shot_small.name}\n"
        f"Tracks: pageflip, materials, visibility, geometry."
    )
    send_whatsapp(msg, media_path=shot_small)
    emit(tid, "handler_completed", f"sent screenshot {shot_small.name} to {WHATSAPP_TARGET}")
    emit(tid, "phase_change", "done")


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: render-and-score.py <task_id>")
        return 2
    tid = sys.argv[1]

    if tid not in BATCH_TASKS:
        emit(tid, "handler_completed", f"task not in current batch, ignoring")
        return 0

    bs = load_batch_state()
    bs.setdefault("completed", {})[tid] = {
        "track": BATCH_TASKS[tid],
        "completed_at": now_iso(),
    }
    save_batch_state(bs)

    emit(tid, "handler_started", f"batch member ({BATCH_TASKS[tid]}) completed; {len(bs['completed'])}/{len(BATCH_TASKS)} done")

    if len(bs["completed"]) < len(BATCH_TASKS):
        # Still waiting for siblings
        emit(tid, "handler_completed", "awaiting remaining batch members")
        return 0

    if bs.get("sent"):
        emit(tid, "handler_completed", "batch already integrated and sent; skipping")
        return 0

    bs["sent"] = True
    save_batch_state(bs)

    # All tasks in batch are done. Run full integration.
    run_integration(tid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
