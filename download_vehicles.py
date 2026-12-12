#!/usr/bin/env python3
"""Download the main vehicle images listed by GTA6Wiki and build a ZIP + CSV."""
import csv
import re
import time
import zipfile
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://gta6wiki.eu"
LIST_URL = BASE + "/vehicles/all/"
OUT = Path("output")
IMG_DIR = OUT / "images"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; GTA6VehicleArchive/1.0)"}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def absolute(url):
    return urljoin(BASE, url) if url else ""


def get_main_image(row, detail_url):
    # The listing's thumbnail is linked directly to the image file.
    for a in row.find_all("a", href=True):
        href = absolute(a["href"])
        if "/media/" in urlparse(href).path:
            return href

    # Fallback: inspect the vehicle detail page's Open Graph image.
    if detail_url:
        try:
            page = SESSION.get(detail_url, timeout=30)
            page.raise_for_status()
            soup = BeautifulSoup(page.text, "html.parser")
            meta = soup.find("meta", property="og:image")
            if meta and meta.get("content"):
                return absolute(meta["content"])
            image = soup.select_one("main img[src], article img[src]")
            if image:
                return absolute(image.get("src"))
        except requests.RequestException as exc:
            print(f"Detail-page fallback failed for {detail_url}: {exc}")
    return ""


def main():
    OUT.mkdir(exist_ok=True)
    IMG_DIR.mkdir(parents=True, exist_ok=True)

    response = SESSION.get(LIST_URL, timeout=45)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    table = soup.find("table")
    if table is None:
        raise RuntimeError("Could not find the vehicle table on the listing page.")

    records = []
    used_names = set()
    rows = table.select("tbody tr") or table.select("tr")

    for row in rows:
        cells = row.find_all("td", recursive=False)
        if len(cells) < 4:
            continue

        anchors = row.find_all("a", href=True)
        detail_anchor = next(
            (a for a in anchors if "/vehicles/" in a["href"] and "/all/" not in a["href"]),
            None,
        )
        detail_url = absolute(detail_anchor["href"]) if detail_anchor else ""

        # Vehicle name is the first non-image vehicle link, with a text fallback.
        name = clean(detail_anchor.get_text(" ", strip=True)) if detail_anchor else ""
        if not name:
            name = clean(cells[2].get_text(" ", strip=True)) if len(cells) > 2 else ""
        if not name or name.lower() in {"vehicle", "image"}:
            continue

        maker = clean(cells[2].get_text(" ", strip=True)) if len(cells) > 2 else ""
        vehicle_class = clean(cells[3].get_text(" ", strip=True)) if len(cells) > 3 else ""

        image_url = get_main_image(row, detail_url)
        filename = ""
        status = "missing"
        if image_url:
            suffix = Path(urlparse(image_url).path).suffix.lower() or ".jpg"
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "vehicle"
            filename = f"{slug}{suffix}"
            if filename in used_names:
                stem = Path(filename).stem
                filename = f"{stem}-{len(used_names)+1}{suffix}"
            used_names.add(filename)

            try:
                image_response = SESSION.get(image_url, timeout=45)
                image_response.raise_for_status()
                content_type = image_response.headers.get("Content-Type", "")
                if not content_type.startswith("image/"):
                    raise ValueError(f"Unexpected content type: {content_type}")
                (IMG_DIR / filename).write_bytes(image_response.content)
                status = "downloaded"
            except Exception as exc:
                print(f"Image download failed for {name}: {exc}")
                filename = ""
                status = "download_failed"

        records.append({
            "vehicle_name": name,
            "maker": maker,
            "class": vehicle_class,
            "image_url": image_url,
            "image_file": f"images/{filename}" if filename else "",
            "status": status,
        })
        time.sleep(0.08)

    if not records:
        raise RuntimeError("No vehicle rows were parsed; refusing to create an empty archive.")

    csv_path = OUT / "vehicles.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["vehicle_name", "maker", "class", "image_url", "image_file", "status"],
        )
        writer.writeheader()
        writer.writerows(records)

    zip_path = OUT / "gta6-vehicle-images.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(csv_path, arcname="vehicles.csv")
        for image in sorted(IMG_DIR.iterdir()):
            if image.is_file():
                archive.write(image, arcname=f"images/{image.name}")

    downloaded = sum(r["status"] == "downloaded" for r in records)
    print(f"Vehicles parsed: {len(records)}")
    print(f"Images downloaded: {downloaded}")
    print(f"Images missing/failed: {len(records) - downloaded}")
    print(f"Created: {zip_path}")


if __name__ == "__main__":
    main()
