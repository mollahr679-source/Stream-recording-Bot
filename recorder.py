import os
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


def main() -> None:
    stream_url = os.environ.get("STREAM_URL", "").strip()
    title = os.environ.get("TITLE", "recording").strip()
    drm_key = os.environ.get("DRM_KEY", "").strip()
    gh_token = os.environ.get("GH_TOKEN", "").strip()
    gh_repo = os.environ.get("GH_REPO", "").strip()

    print(f"Title: {title}")
    print(f"Stream URL: {stream_url}")
    print(f"DRM Key provided: {'Yes' if drm_key else 'No'}")

    while True:
        if is_stop_requested(gh_token, gh_repo):
            print("Stop signal received. Exiting loop...")
            break
        print("Recording loop alive...")
        time.sleep(10)


if __name__ == "__main__":
    main()
