import datetime
import hashlib
import json
import requests

with open("config.json", "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

GROUP_ID = CONFIG["group_id"]
DAYS_AHEAD = CONFIG["days_ahead"]
EXCLUDE_KEYWORDS = CONFIG["exclude_keywords"]
DEFAULT_ROAD_TO = CONFIG["default_road_to_uni_minutes"]
ROAD_TO_BY_TIME = CONFIG.get("road_to_uni_by_time", {})
ROAD_HOME_MIN = CONFIG["road_home_minutes"]

SCHEDULE_URL = "https://" + f"rasp.omgtu.ru/api/schedule/group/{GROUP_ID}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://" + "rasp.omgtu.ru/ruz/main",
}

def fetch_schedule(start_date: datetime.date, finish_date: datetime.date) -> list:
    params = {
        "start": start_date.strftime("%Y.%m.%d"),
        "finish": finish_date.strftime("%Y.%m.%d"),
        "lng": 1
    }
    resp = requests.get(SCHEDULE_URL, params=params, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    return resp.json()

def escape_ics(text: str) -> str:
    if not text:
        return ""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )

def should_skip_lesson(lesson: dict) -> bool:
    subgroups_list = " ".join([
        str(sg.get("subgroup", "")) for sg in (lesson.get("listSubGroups") or [])
    ])
    check_text = " ".join([
        str(lesson.get("discipline", "")),
        str(lesson.get("subGroup", "")),
        subgroups_list,
        str(lesson.get("lecturer", "")),
        str(lesson.get("note", "")),
    ]).lower()

    return any(word.lower() in check_text for word in EXCLUDE_KEYWORDS)

def make_event(dtstart: datetime.datetime, dtend: datetime.datetime, summary: str, location: str = "", description: str = "") -> list:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    start_str = dtstart.strftime("%Y%m%dT%H%M%S")
    end_str = dtend.strftime("%Y%m%dT%H%M%S")
    
    raw_uid = f"{start_str}-{summary}-{location}"
    uid = hashlib.md5(raw_uid.encode("utf-8")).hexdigest() + "@omgtu.local"

    return [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now_utc}",
        f"DTSTART;TZID=Asia/Omsk:{start_str}",
        f"DTEND;TZID=Asia/Omsk:{end_str}",
        f"SUMMARY:{escape_ics(summary)}",
        f"LOCATION:{escape_ics(location)}",
        f"DESCRIPTION:{escape_ics(description)}",
        "END:VEVENT",
    ]

def save_ics(events_lines: list, cal_name: str, filename: str):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OmGTU Schedule Parser//RU",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{cal_name}",
        "X-WR-TIMEZONE:Asia/Omsk",
    ] + events_lines + ["END:VCALENDAR"]

    with open(filename, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")

def process_and_save(lessons: list):
    lection_events = []
    lab_events = []
    road_events = []
    days_bounds = {}

    for lesson in lessons:
        if should_skip_lesson(lesson):
            continue

        date_raw = lesson.get("date", "")
        begin_raw = lesson.get("beginLesson", "")
        end_raw = lesson.get("endLesson", "")
        if not (date_raw and begin_raw and end_raw):
            continue

        dtstart = datetime.datetime.strptime(f"{date_raw} {begin_raw}", "%Y.%m.%d %H:%M")
        dtend = datetime.datetime.strptime(f"{date_raw} {end_raw}", "%Y.%m.%d %H:%M")

        day_key = dtstart.date()
        if day_key not in days_bounds:
            days_bounds[day_key] = [dtstart, dtend]
        else:
            if dtstart < days_bounds[day_key][0]:
                days_bounds[day_key][0] = dtstart
            if dtend > days_bounds[day_key][1]:
                days_bounds[day_key][1] = dtend

        discipline = lesson.get("discipline", "Занятие").strip()
        kind = lesson.get("kindOfWork", "").strip()
        auditorium = lesson.get("auditorium", "").strip()
        building = lesson.get("building", "").strip()
        lecturer = lesson.get("lecturer", "").strip()
        subgroup = str(lesson.get("subGroup") or "").strip()

        # Формируем наглядный заголовок: "🏛 8-220 • [Лекция] Математика"
        place_tag = f"🏛 {auditorium} • " if auditorium else ""
        kind_tag = f"[{kind}] " if kind else ""
        summary = f"{place_tag}{kind_tag}{discipline}"

        location = f"{auditorium} ({building})".strip(" ()")
        desc_parts = [f"Преподаватель: {lecturer}", f"Тип: {kind}", f"Аудитория: {location}"]
        if subgroup:
            desc_parts.append(f"Подгруппа: {subgroup}")
        description = "\n".join(desc_parts)

        ev = make_event(dtstart, dtend, summary, location, description)
        
        if "лекц" in kind.lower():
            lection_events.extend(ev)
        else:
            lab_events.extend(ev)

    # Генерируем блоки дороги с учетом точного времени начала первой пары
    for day, (first_start, last_end) in sorted(days_bounds.items()):
        first_time_str = first_start.strftime("%H:%M")
        road_to_minutes = ROAD_TO_BY_TIME.get(first_time_str, DEFAULT_ROAD_TO)

        if road_to_minutes > 0:
            r_start = first_start - datetime.timedelta(minutes=road_to_minutes)
            road_events.extend(make_event(r_start, first_start, CONFIG["road_to_uni_title"]))
        if ROAD_HOME_MIN > 0:
            r_end = last_end + datetime.timedelta(minutes=ROAD_HOME_MIN)
            road_events.extend(make_event(last_end, r_end, CONFIG["road_home_title"]))

    save_ics(lection_events, "ОмГТУ — Лекции", "lections.ics")
    save_ics(lab_events, "ОмГТУ — Лабы и практики", "labs.ics")
    save_ics(road_events, "ОмГТУ — Дорога", "road.ics")
    print("Готово! Файлы lections.ics, labs.ics и road.ics обновлены.")

if __name__ == "__main__":
    today = datetime.date.today()
    start = today - datetime.timedelta(days=today.weekday())
    finish = today + datetime.timedelta(days=DAYS_AHEAD)

    lessons = fetch_schedule(start, finish)
    process_and_save(lessons)
