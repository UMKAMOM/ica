import datetime
import hashlib
import requests

# === НАСТРОЙКИ ===
GROUP_NAME = "ИСТ-261"  # <-- ВПИШИ СВОЮ ГРУППУ КАК НА САЙТЕ RASP.OMGTU.RU
DAYS_AHEAD = 30         # На сколько дней вперед выгружать пары
OUTPUT_FILE = "omgtu.ics"
BASE_URL = "https://omgtu.ru"

# Слова-исключения (в нижнем регистре). Если встретятся в предмете или подгруппе — пара не добавится
EXCLUDE_KEYWORDS = [
    "немец",      # Исключит "Немецкий язык", "(немецкий)" и т.д.
    "француз",    # На всякий случай, если в потоке есть и французский (можешь убрать)
]

def get_group_id(group_name: str) -> int:
    """Ищет внутренний ID группы по её названию."""
    url = f"{BASE_URL}/search"
    params = {"term": group_name, "type": "group"}
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    results = resp.json()
    
    for item in results:
        if item.get("label", "").strip().lower() == group_name.strip().lower():
            return item["id"]
    if results:
        return results[0]["id"]
    raise ValueError(f"Группа '{group_name}' не найдена на rasp.omgtu.ru")

def fetch_schedule(group_id: int, start_date: datetime.date, finish_date: datetime.date) -> list:
    """Забирает список пар в формате JSON."""
    url = f"{BASE_URL}/schedule/group/{group_id}"
    params = {
        "start": start_date.strftime("%Y.%m.%d"),
        "finish": finish_date.strftime("%Y.%m.%d"),
        "lng": 1
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()

def escape_ics(text: str) -> str:
    """Экранирует спецсимволы для стандарта .ics."""
    if not text:
        return ""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )

def should_skip_lesson(lesson: dict) -> bool:
    """Проверяет, нужно ли пропустить пару по стоп-словам."""
    # Собираем все текстовые поля пары в одну строку для проверки
    check_text = " ".join([
        str(lesson.get("discipline", "")),
        str(lesson.get("subGroup", "")),
        str(lesson.get("stream", "")),
        str(lesson.get("note", "")),
    ]).lower()

    for word in EXCLUDE_KEYWORDS:
        if word in check_text:
            return True
    return False

def generate_ics(lessons: list, filename: str):
    """Собирает стандартный .ics файл с привязкой к часовому поясу Омска (UTC+6)."""
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OmGTU Schedule Parser//RU",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Пары ОмГТУ",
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

        discipline = lesson.get("discipline", "Занятие")
        kind = lesson.get("kindOfWork", "")
        auditorium = lesson.get("auditorium", "")
        building = lesson.get("building", "")
        lecturer = lesson.get("lecturer", "")
        subgroup = lesson.get("subGroup", "")

        summary = f"[{kind}] {discipline}" if kind else discipline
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
    
    print(f"Сохранено пар: {added_count}. Пропущено по фильтру: {skipped_count}.")

if __name__ == "__main__":
    today = datetime.date.today()
    start = today - datetime.timedelta(days=today.weekday())
    finish = today + datetime.timedelta(days=DAYS_AHEAD)

    print(f"Ищем группу {GROUP_NAME}...")
    gid = get_group_id(GROUP_NAME)
    print(f"ID группы: {gid}. Загружаем расписание с {start} по {finish}...")
    lessons = fetch_schedule(gid, start, finish)
    generate_ics(lessons, OUTPUT_FILE)
