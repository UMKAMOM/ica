import datetime
import hashlib
import requests

# === НАСТРОЙКИ ===
GROUP_ID = 422  # Группа ИСТ-261
DAYS_AHEAD = 30
OUTPUT_FILE = "omgtu.ics"
SCHEDULE_URL = "https://" + f"rasp.omgtu.ru/api/schedule/group/{GROUP_ID}"

# Исключаем первую подгруппу (ИСТ-261/1) и чужие языки
EXCLUDE_KEYWORDS = [
    "ист-261/1",  # Уберет все пары 1-й подгруппы (включая иностранный Терентьевой)
    "немец",      # На случай если предмет будет называться прямо "Немецкий язык"
    "француз",    # На случай французского языка
]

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
    # Собираем все поля, где может быть указана подгруппа или язык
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

    for word in EXCLUDE_KEYWORDS:
        if word.lower() in check_text:
            return True
    return False

def generate_ics(lessons: list, filename: str):
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OmGTU Schedule Parser//RU",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Пары ОмГТУ (ИСТ-261/2)",
        "X-WR-TIMEZONE:Asia/Omsk",
    ]

    added_count = 0
    skipped_count = 0

    for lesson in lessons:
        if should_skip_lesson(lesson):
            skipped_count += 1
            continue

        date_str = lesson.get("date", "").replace(".", "")
        begin_time = lesson.get("beginLesson", "").replace(":", "") + "00"
        end_time = lesson.get("endLesson", "").replace(":", "") + "00"
        
        if not (date_str and begin_time and end_time):
            continue

        dtstart = f"{date_str}T{begin_time}"
        dtend = f"{date_str}T{end_time}"

        discipline = lesson.get("discipline", "Занятие").strip()
        kind = lesson.get("kindOfWork", "").strip()
        auditorium = lesson.get("auditorium", "").strip()
        building = lesson.get("building", "").strip()
        lecturer = lesson.get("lecturer", "").strip()
        subgroup = str(lesson.get("subGroup") or "").strip()

        summary = f"[{kind}] {discipline}" if kind else discipline
        if subgroup:
            summary += f" ({subgroup})"
            
        location = f"{auditorium} ({building})".strip(" ()")
        
        desc_parts = [
            f"Преподаватель: {lecturer}",
            f"Тип: {kind}",
            f"Аудитория: {location}",
        ]
        if subgroup:
            desc_parts.append(f"Подгруппа: {subgroup}")
        description = "\n".join(desc_parts)

        raw_uid = f"{dtstart}-{discipline}-{auditorium}-{subgroup}"
        uid = hashlib.md5(raw_uid.encode("utf-8")).hexdigest() + "@omgtu.local"

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now_utc}",
            f"DTSTART;TZID=Asia/Omsk:{dtstart}",
            f"DTEND;TZID=Asia/Omsk:{dtend}",
            f"SUMMARY:{escape_ics(summary)}",
            f"LOCATION:{escape_ics(location)}",
            f"DESCRIPTION:{escape_ics(description)}",
            "END:VEVENT",
        ])
        added_count += 1

    lines.append("END:VCALENDAR")

    with open(filename, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")
    
    print(f"Успех! Сохранено пар: {added_count}. Пропущено по фильтру: {skipped_count}.")

if __name__ == "__main__":
    today = datetime.date.today()
    start = today - datetime.timedelta(days=today.weekday())
    finish = today + datetime.timedelta(days=DAYS_AHEAD)

    print(f"Загружаем расписание для ID {GROUP_ID} с {start} по {finish}...")
    lessons = fetch_schedule(start, finish)
    generate_ics(lessons, OUTPUT_FILE)
