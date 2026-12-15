import os
import subprocess
import tempfile
import time
import requests

GITHUB_API = "https://api.github.com"


def gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def is_stop_requested(token: str, repo: str) -> bool:
    if not token or not repo:
        return False
    url = f"{GITHUB_API}/repos/{repo}/actions/variables/RECORD_STOP"
    try:
        res = requests.get(url, headers=gh_headers(token), timeout=20)
        if res.status_code == 404:
            return False
        res.raise_for_status()
        return str(res.json().get("value", "false")).strip().lower() == "true"
    except Exception as e:
        print(f"[WARN] Stop check error: {e}")
        return False


def record_chunk(stream_url: str, out_file: str, duration: int = 15) -> bool:
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-i",
        stream_url,
        "-t",
        str(duration),
        "-c",
        "copy",
        out_file,
    ]
    proc = subprocess.run(cmd, timeout=duration + 30)
    return proc.returncode == 0 and os.path.exists(out_file) and os.path.getsize(out_file) > 0


def merge_chunks(chunks: list[str], output_mp4: str) -> bool:
    if not chunks:
        return False
    list_file = output_mp4 + ".txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for c in chunks:
            safe_path = c.replace("'", "'\\''")
            f.write(f"file '{safe_path}'\n")

    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        list_file,
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        output_mp4,
    ]
    proc = subprocess.run(cmd)
    if os.path.exists(list_file):
        os.remove(list_file)
    return proc.returncode == 0 and os.path.exists(output_mp4) and os.path.getsize(output_mp4) > 0


def main() -> None:
    stream_url = os.environ.get("STREAM_URL", "").strip()
    title = os.environ.get("TITLE", "recording").strip()
    drm_key = os.environ.get("DRM_KEY", "").strip()
    gh_token = os.environ.get("GH_TOKEN", "").strip()
    gh_repo = os.environ.get("GH_REPO", "").strip()

    print(f"Title: {title}")
    print(f"DRM Key provided: {'Yes' if drm_key else 'No'}")

    chunks = []
    idx = 0

    with tempfile.TemporaryDirectory() as tmpdir:
        while True:
            if is_stop_requested(gh_token, gh_repo):
                print("Stop signal received. Stopping recording...")
                break

            chunk_file = os.path.join(tmpdir, f"chunk_{idx:05d}.ts")
            if record_chunk(stream_url, chunk_file, duration=15):
                chunks.append(chunk_file)
                print(f"Chunk {idx} recorded. Total chunks: {len(chunks)}")
            else:
                print(f"Chunk {idx} failed.")
                if os.path.exists(chunk_file):
                    os.remove(chunk_file)
                time.sleep(2)
            idx += 1

        final_mp4 = os.path.join(tmpdir, "output.mp4")
        if merge_chunks(chunks, final_mp4):
            size_mb = os.path.getsize(final_mp4) / (1024 * 1024)
            print(f"Merged successfully! File size: {size_mb:.2f} MB")
        else:
            print("No chunks merged or merge failed.")


if __name__ == "__main__":
    main()
