#!/usr/bin/env python3
"""
Парсит карточки всех проектов с psk-info.ru/api/projects/<slug>/ и собирает
маркетинговые данные: описание, УТП, видео, фото, ссылки на статический контент.
Результат: api/marketing.json. Только стандартная библиотека.
Запуск: python3 fetch_marketing.py
"""
import html
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "api" / "marketing.json"
BASE = "https://psk-info.ru/api"
STREAMS_URL = "https://marketing.psk-info.ru/restream/streams.json"


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "psk-official-data/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def unique(items):
    seen, out = set(), []
    for i in items:
        if i and i not in seen:
            seen.add(i)
            out.append(i)
    return out


def fetch_streams():
    """Возвращает камеры Restreamer, сгруппированные по slug объекта."""
    data = get_json(STREAMS_URL)
    streams = {}
    for obj in data.get("objects", []):
        slug = obj.get("id")
        if not slug:
            continue
        streams[slug] = {
            "object_name": obj.get("name"),
            "camera_count": obj.get("camera_count", 0),
            "online_camera_count": obj.get("online_camera_count", 0),
            "cameras": [
                {
                    "id": camera.get("id"),
                    "name": camera.get("name") or camera.get("id"),
                    "online": camera.get("online"),
                    "process_state": camera.get("process_state"),
                    "hls_accessible": camera.get("hls_accessible"),
                    "player_url": camera.get("player_url"),
                    "hls_url": camera.get("hls_url"),
                    "snapshot_url": camera.get("snapshot_url"),
                    "width": camera.get("width"),
                    "height": camera.get("height"),
                }
                for camera in obj.get("cameras", [])
            ],
        }
    return data, streams


def list_projects():
    url, items = f"{BASE}/projects/", []
    while url:
        data = get_json(url)
        if isinstance(data, dict):
            items.extend(data.get("results", []))
            url = data.get("next")
        else:
            items.extend(data)
            url = None
    return items


def parse_project(slug, d):
    video_links = [d.get("project_video_link"), d.get("about_project_video_link"), d.get("project_video")]
    video_preview = d.get("project_video_preview") or d.get("about_project_video_preview")
    advantages = [
        {
            "name": info.get("name"),
            "text": strip_html(info.get("text")),
            "images": [g.get("image") for g in info.get("gallery_images", []) if g.get("image")],
        }
        for adv in d.get("project_advantages", [])
        for info in adv.get("advantages_info", [])
    ]
    gallery = [s.get("image") for s in d.get("slider_images", []) if s.get("image")]
    adv_images = [img for a in advantages for img in a["images"]]
    return {
        "id": d.get("id"),
        "slug": slug,
        "name": d.get("name"),
        "title": d.get("title"),
        "category": d.get("category_name"),
        "project_class": d.get("project_class"),
        "address": d.get("address"),
        "city": d.get("city"),
        "completion": {
            "year": d.get("completion_year"),
            "quarter": d.get("completion_quarter"),
            "year_max": d.get("completion_year_max"),
            "quarter_max": d.get("completion_quarter_max"),
        },
        "status": {
            "label": d.get("text_tag"),
            "released": d.get("released"),
            "sellable": d.get("sellable"),
            "is_coming": d.get("is_coming"),
            "completion_percent": d.get("completion_percent"),
        },
        "min_price": d.get("min_price"),
        "landing_url": d.get("landing_url"),
        "virtual_tour_url": d.get("virtual_tour_link") or None,
        "genplan_url": d.get("genplan_link") or None,
        "metro": [
            {"name": m.get("metro_name"), "walk_min": m.get("walk_time"), "car_min": m.get("car_time")}
            for m in d.get("projectmetro_set", [])
        ],
        "description_short": strip_html(d.get("about_project_text_short")),
        "description": strip_html(d.get("about_project_text")),
        "usps": [
            {"title": u.get("title"), "text": strip_html(u.get("text"))}
            for u in d.get("projectutpslide_set", [])
        ],
        "advantages": advantages,
        "infrastructure": [
            {"title": i.get("title"), "time": i.get("path")}
            for i in d.get("infrastructure_advantages", [])
        ],
        "media": {
            "videos": unique(video_links),
            "video_previews": unique([video_preview]),
            "photos": unique(gallery + adv_images),
            "photo_report_preview": d.get("photo_reports_preview") or None,
            "logo": d.get("project_logo") or None,
            "facade_or_plan_images": unique([d.get("map_image"), d.get("genplan"), d.get("commercial_menu_image")]),
        },
        "tags": d.get("tags", []),
    }


def main():
    projects, errors = {}, []
    streams_data, streams = {}, {}
    try:
        streams_data, streams = fetch_streams()
        print(f"Камеры Restreamer: {streams_data.get('totals', {}).get('camera_count', 0)}")
    except Exception as e:
        errors.append(f"streams.json: {e}")
        print("Предупреждение: streams.json недоступен, маркетинговые данные собраны без камер")
    for item in list_projects():
        slug = item.get("slug")
        if not slug:
            continue
        try:
            detail = get_json(f"{BASE}/projects/{slug}/")
            projects[slug] = parse_project(slug, detail)
            # все ссылки на лендинги: из API и из карточки проекта (projects/<slug>.json)
            card_path = ROOT / "projects" / f"{slug}.json"
            card = json.loads(card_path.read_text(encoding="utf-8")) if card_path.exists() else {}
            projects[slug]["landing_urls"] = unique(
                [projects[slug].get("landing_url")]
                + ([card.get("landing_url")] if card.get("landing_url") else [])
                + (card.get("landing_urls") or [])
            )
            if slug in streams:
                projects[slug]["streams"] = streams[slug]
        except Exception as e:
            errors.append(f"{slug}: {e}")

    OUT.parent.mkdir(exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://psk-info.ru/api/projects/<slug>/",
        "streams_source": STREAMS_URL,
        "streams_generated_at": streams_data.get("generated_at"),
        "streams_totals": streams_data.get("totals", {}),
        "count": len(projects),
        "projects": projects,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Проектов с маркетинговыми данными: {len(projects)} → {OUT}")
    with_video = [s for s, p in projects.items() if p["media"]["videos"]]
    print(f"С видео: {len(with_video)}")
    for s, p in projects.items():
        print(f"  {s}: описание {len(p['description'])} зн., фото {len(p['media']['photos'])}, видео {len(p['media']['videos'])}")
    for e in errors:
        print("Ошибка:", e)


if __name__ == "__main__":
    main()
