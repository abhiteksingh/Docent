from datetime import date, datetime, timedelta
from typing import List, Optional

GRADES = ("Again", "Hard", "Good", "Easy")

def parse_date(value: str) -> Optional[str]:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None

def set_due(card: dict, exam_date: Optional[str]) -> None:
    if "reviewed" not in card:
        return
    reviewed = date.fromisoformat(card["reviewed"])
    due = reviewed + timedelta(days=card["gap"])
    if exam_date:
        last_day = date.fromisoformat(exam_date) - timedelta(days=1)
        if reviewed < last_day < due:
            due = last_day
    card["due"] = due.isoformat()

def rate_card(cards: List[dict], card_id, grade: str, today: str, exam_date: Optional[str]) -> None:
    card = next(card for card in cards if card["id"] == card_id)
    if card.get("due", "") > today:
        return
    gap = card.get("gap", 0)
    card["gap"] = {"Again": 0, "Hard": max(1, gap), "Good": max(2, gap * 2), "Easy": max(3, gap * 3)}[grade]
    card["grade"] = grade
    card["reviewed"] = today
    set_due(card, exam_date)
    cards.remove(card)
    cards.append(card)
