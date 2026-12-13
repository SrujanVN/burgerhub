"""Download the selected dish photos into the site's static assets folder."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import re
import unicodedata
from urllib.request import Request, urlopen

APP_DIR = Path(__file__).resolve().parent
REPO_DIR = APP_DIR.parents[1]
MANIFEST = APP_DIR / "item_image_sources.json"
DESTINATION = REPO_DIR / "frontend" / "public" / "images" / "menu-items"


def slug(value: str) -> str:
    value = value.replace("â€”", " ").replace("â€“", " ").replace("â€™", " ")
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "dish"


def download(task):
    category, name, record = task
    request = Request(record["image_url"], headers={"User-Agent": "Mozilla/5.0 BurgerHubMenuPhoto/1.0"})
    with urlopen(request, timeout=25) as response:
        content_type = response.headers.get_content_type()
        extension = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(content_type)
        if not extension:
            raise ValueError(f"Unexpected image content type: {content_type}")
        payload = response.read()
    if len(payload) < 2_000:
        raise ValueError("Image response is unexpectedly small")
    path = DESTINATION / f"{slug(category)}--{slug(name)}{extension}"
    path.write_bytes(payload)
    return category, name, f"/images/menu-items/{path.name}"


def main():
    records = json.loads(MANIFEST.read_text(encoding="utf-8"))
    tasks = [(category, name, row) for category, items in records.items() for name, row in items.items()
             if row["image_url"].startswith("http")]
    DESTINATION.mkdir(parents=True, exist_ok=True)
    failures = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(download, task) for task in tasks]
        for future in as_completed(futures):
            try:
                category, name, local_url = future.result()
                records[category][name]["image_url"] = local_url
            except Exception as error:
                failures.append(str(error))
    MANIFEST.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Downloaded {len(tasks) - len(failures)}/{len(tasks)} item photos.")
    for error in failures:
        print(f"FAILED: {error}")


if __name__ == "__main__":
    main()
