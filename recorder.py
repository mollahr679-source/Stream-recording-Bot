import os
import subprocess
import tempfile
import time
import requests

GITHUB_API = "https://api.github.com"
GOFILE_UPLOAD_URL = "https://upload.gofile.io/uploadfile"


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


def reset_stop_variable(token: str, repo: str) -> None:
    if not token or not repo:
        return
    headers = gh_headers(token)
    url = f"{GITHUB_API}/repos/{repo}/actions/variables/RECORD_STOP"
    payload = {"name": "RECORD_STOP", "value": "false"}
    try:
        res = requests.patch(url, headers=headers, json=payload, timeout=20)
        if res.status_code == 404:
            requests.post(
                f"{GITHUB_API}/repos/{repo}/actions/variables",
                headers=headers,
                json=payload,
                timeout=20,
            )
    except Exception as e:
        print(f"[WARN] Failed to reset RECORD_STOP: {e}")


def send_telegram(token: str, chat_id: str, text: str, msg_id: int | None = None) -> int | None:
    if not token or not chat_id:
        return msg_id
    try:
        if msg_id is not None:
            url = f"https://api.telegram.org/bot{token}/editMessageText"
            res = requests.post(
                url,
                json={"chat_id": chat_id, "message_id": msg_id, "text": text},
                timeout=20,
            )
            if res.ok:
                return msg_id
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        res = requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=20)
        if res.ok:
            return res.json().get("result", {}).get("message_id")
    except Exception as e:
        print(f"[WARN] Telegram notify error: {e}")
    return msg_id


def format_duration(seconds: int) -> str:
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def record_chunk(stream_url: str, out_file: str, drm_key: str = "", duration: int = 15) -> bool:
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if drm_key:
        cmd.extend(["-decryption_key", drm_key])
    cmd.extend(["-i", stream_url, "-t", str(duration), "-c", "copy", out_file])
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


def upload_to_gofile(file_path: str) -> str | None:
    try:
        with open(file_path, "rb") as f:
            resp = requests.post(GOFILE_UPLOAD_URL, files={"file": f}, timeout=300)
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "ok":
            return data.get("data", {}).get("downloadPage")
        print(f"[WARN] Gofile response not ok: {data}")
        return None
    except Exception as e:
        print(f"[WARN] Gofile upload failed: {e}")
        return None


def main() -> None:
    stream_url = os.environ.get("STREAM_URL", "").strip()
    title = os.environ.get("TITLE", "recording").strip()
    drm_key = os.environ.get("DRM_KEY", "").strip()
    gh_token = os.environ.get("GH_TOKEN", "").strip()
    gh_repo = os.environ.get("GH_REPO", "").strip()
    tg_token = os.environ.get("TG_BOT_TOKEN", "").strip()
    tg_chat_id = os.environ.get("TG_CHAT_ID", "").strip()

    chunks: list[str] = []
    idx = 0
    total_bytes = 0
    recorded_sec = 0
    start_ts = time.time()
    status_msg_id: int | None = None

    status_msg_id = send_telegram(
        tg_token,
        tg_chat_id,
        f"Recording started: {title}\nTime: 00:00:00 | Size: 0.00 MB | Speed: 0.00 Mbps",
    )

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            while True:
                if is_stop_requested(gh_token, gh_repo):
                    print("Stop signal received. Stopping recording...")
                    break

                chunk_file = os.path.join(tmpdir, f"chunk_{idx:05d}.ts")
                chunk_dur = 15
                if record_chunk(stream_url, chunk_file, drm_key=drm_key, duration=chunk_dur):
                    c_size = os.path.getsize(chunk_file)
                    total_bytes += c_size
                    recorded_sec += chunk_dur
                    chunks.append(chunk_file)

                    elapsed = max(time.time() - start_ts, 1.0)
                    size_mb = total_bytes / (1024 * 1024)
                    mbps = (total_bytes * 8) / (elapsed * 1_000_000)
                    t_str = format_duration(recorded_sec)

                    print(f"Chunk {idx} | Time: {t_str} | Size: {size_mb:.2f} MB | {mbps:.2f} Mbps")
                    status_msg_id = send_telegram(
                        tg_token,
                        tg_chat_id,
                        f"Recording: {title}\nTime: {t_str} | Size: {size_mb:.2f} MB | Speed: {mbps:.2f} Mbps",
                        msg_id=status_msg_id,
                    )
                else:
                    print(f"Chunk {idx} failed.")
                    if os.path.exists(chunk_file):
                        os.remove(chunk_file)
                    time.sleep(2)
                idx += 1

            final_mp4 = os.path.join(tmpdir, f"{title.replace(' ', '_') or 'output'}.mp4")
            if merge_chunks(chunks, final_mp4):
                size_mb = os.path.getsize(final_mp4) / (1024 * 1024)
                print(f"Merged successfully! File size: {size_mb:.2f} MB")
                link = upload_to_gofile(final_mp4)
                if link:
                    print(f"Gofile Link: {link}")
                    send_telegram(
                        tg_token,
                        tg_chat_id,
                        f"Recording finished: {title}\nSize: {size_mb:.2f} MB\nGofile: {link}",
                    )
                else:
                    send_telegram(
                        tg_token,
                        tg_chat_id,
                        f"Merged ({size_mb:.2f} MB), but Gofile upload failed.",
                    )
            else:
                print("No chunks merged or merge failed.")
                send_telegram(tg_token, tg_chat_id, f"No video chunks recorded for: {title}")
    finally:
        reset_stop_variable(gh_token, gh_repo)


if __name__ == "__main__":
    main()
