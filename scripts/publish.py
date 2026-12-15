
import time
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import escape
from pathlib import Path


API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "Recovery-Telegram-Publisher"
}



def api_get(url, token):
    headers = dict(API_HEADERS)

    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(url, headers=headers)

    for attempt in range(1, 5):
        try:
            print(
                f"Fetching GitHub Release (attempt {attempt}/4)...",
                flush=True
            )

            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))

        except (urllib.error.URLError, TimeoutError, ConnectionResetError) as error:
            if attempt == 4:
                raise RuntimeError(
                    f"GitHub API request failed after 4 attempts: {error}"
                ) from error

            delay = attempt * 5
            print(
                f"GitHub API connection error: {error}. "
                f"Retrying in {delay} seconds...",
                flush=True
            )
            time.sleep(delay)


def telegram_send(token, chat_id, thread_id, message):
    print("Sending message to Telegram...", flush=True)
    url = f"https://api.telegram.org/bot{token}/sendMessage"

    data = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true"
    }

    if thread_id:
        data["message_thread_id"] = thread_id

    encoded = urllib.parse.urlencode(data).encode("utf-8")
    request = urllib.request.Request(url, data=encoded)

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))

    except Exception as error:
        raise RuntimeError(
            f"Telegram sendMessage request failed: {error}"
        ) from error

    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error: {result}")


def parse_body(body):
    result = {}

    for line in body.splitlines():
        if ":" not in line:
            continue

        key, value = line.split(":", 1)
        result[key.strip().lower()] = value.strip()

    return result


def get_version(assets, release_name):
    for asset in assets:
        match = re.search(
            r"\bR\d+(?:\.\d+)+",
            asset["name"],
            re.IGNORECASE
        )

        if match:
            return match.group(0)

    match = re.search(
        r"\bR\d+(?:\.\d+)+",
        release_name,
        re.IGNORECASE
    )

    return match.group(0) if match else release_name


def format_date(value):
    if not value:
        return "Unknown"

    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return date.astimezone(timezone.utc).strftime("%d.%m.%Y")


def main():
    repository = os.environ.get("SOURCE_REPOSITORY", "").strip()
    release_tag = os.environ.get("RELEASE_TAG", "").strip()
    project_id = os.environ.get("PROJECT", "").strip().lower()

    token = os.environ.get("SOURCE_REPO_TOKEN", "")
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")

    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    thread_id = os.environ.get("TELEGRAM_THREAD_ID", "")

    if not all([repository, release_tag, project_id, bot_token, chat_id]):
        raise RuntimeError("One or more required environment variables are missing")

    config_path = Path(__file__).resolve().parents[1] / "config" / "projects.json"

    with config_path.open(encoding="utf-8") as file:
        projects = json.load(file)

    if project_id not in projects:
        raise RuntimeError(f"Unknown project: {project_id}")

    project = projects[project_id]

    api_url = (
        f"https://api.github.com/repos/{repository}"
        f"/releases/tags/{urllib.parse.quote(release_tag, safe='')}"
    )

    release = api_get(api_url, token)

    print(
        f"GitHub Release found: {release.get('name') or release_tag}",
        flush=True
    )

    if release.get("draft"):
        raise RuntimeError("Draft releases cannot be published")

    body = parse_body(release.get("body") or "")

    device = body.get("device", "Unknown")
    manifest = body.get("manifest", "Unknown")

    custom_maintainer = os.environ.get("MAINTAINER", "").strip()
    release_maintainer = body.get("maintainer", "").strip()

    maintainer = (
        custom_maintainer
        or release_maintainer
        or "unknown"
    )

    maintainer = maintainer.lstrip("@")

    assets = release.get("assets", [])

    img_assets = [
        asset for asset in assets
        if asset["name"].lower().endswith(".img")
    ]

    zip_assets = [
        asset for asset in assets
        if asset["name"].lower().endswith(".zip")
    ]

    if not img_assets and not zip_assets:
        raise RuntimeError("No IMG or ZIP assets found in this Release")

    version = get_version(assets, release.get("name") or release_tag)
    build_date = format_date(release.get("published_at"))

    release_url = release.get("html_url")

    if not release_url:
        raise RuntimeError("GitHub Release URL is missing")

    lines = [
        f"{project['emoji']} <b>{escape(project['name'])}</b>",
        "",
        f"📱 <b>Устройство:</b> {escape(device)}",
        f"🌿 <b>Ветка:</b> {escape(manifest)}",
        f"📅 <b>Дата сборки:</b> {escape(build_date)}",
        f'👨‍💻 <b>Мейнтейнер:</b> <a href="https://t.me/unreal3579">@{escape(maintainer)}</a>',
        ""
    ]

    for asset in img_assets:
        filename = escape(asset["name"])
        url = escape(asset["browser_download_url"], quote=True)

        lines.append(
            f'📥 <a href="{url}">{filename}</a>'
        )

    for asset in zip_assets:
        filename = escape(asset["name"])
        url = escape(asset["browser_download_url"], quote=True)

        lines.append(
            f'📦 <a href="{url}">{filename}</a>'
        )

    lines.extend([
        "",
        f'🔗 <a href="{escape(release_url, quote=True)}">View GitHub Release</a>'
    ])

    message = "\n".join(lines)

    telegram_send(bot_token, chat_id, thread_id, message)

    print(f"Successfully published {repository}@{release_tag}")
    print(f"Device: {device}")
    print(f"Version: {version}")
    print(f"IMG assets: {len(img_assets)}")
    print(f"ZIP assets: {len(zip_assets)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)

