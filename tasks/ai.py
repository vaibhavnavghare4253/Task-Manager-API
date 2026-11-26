import calendar
import datetime
import re


def _next_day_of_month(today, day):
    """Return the next date (today or later) matching the given day of month."""
    year, month = today.year, today.month
    last_day = calendar.monthrange(year, month)[1]
    clamped_day = min(day, last_day)
    candidate = datetime.date(year, month, clamped_day)
    if candidate < today:
        month += 1
        if month > 12:
            month = 1
            year += 1
        last_day = calendar.monthrange(year, month)[1]
        clamped_day = min(day, last_day)
        candidate = datetime.date(year, month, clamped_day)
    return candidate


def parse_task_text(text, today=None):
    """Parse plain-English task text into a structured task dictionary.

    Signature is intentionally simple so it can be swapped for an LLM call later:
        parse_task_text(text: str, today: datetime.date | None = None) -> dict
    Returns a dict with keys: title, description, due_date, and optional recurrence.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Task text must be a non-empty string")

    if today is None:
        today = datetime.date.today()

    cleaned = text.strip()
    lower = cleaned.lower()

    due_date = None
    recurrence = None

    # Detect recurrence
    if "every day" in lower or "daily" in lower:
        recurrence = "daily"
    elif "every week" in lower or "weekly" in lower:
        recurrence = "weekly"
    elif "every month" in lower or "monthly" in lower:
        recurrence = "monthly"
    elif "every year" in lower or "yearly" in lower or "annually" in lower:
        recurrence = "yearly"

    # Detect relative / ordinal dates
    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
    ordinal_match = re.search(r"\b(?:on\s+the\s+)?(\d{1,2})(?:st|nd|rd|th)\b", lower)

    if iso_match:
        due_date = datetime.date.fromisoformat(iso_match.group(1)).isoformat()
    elif "tomorrow" in lower:
        due_date = (today + datetime.timedelta(days=1)).isoformat()
    elif "today" in lower:
        due_date = today.isoformat()
    elif "next week" in lower:
        due_date = (today + datetime.timedelta(days=7)).isoformat()
    elif ordinal_match:
        day_num = int(ordinal_match.group(1))
        if 1 <= day_num <= 31:
            due_date = _next_day_of_month(today, day_num).isoformat()
    elif recurrence == "daily":
        due_date = today.isoformat()
    elif recurrence == "weekly":
        due_date = (today + datetime.timedelta(days=7)).isoformat()
    elif recurrence == "monthly":
        due_date = _next_day_of_month(today, 1).isoformat()

    # Build a concise title by stripping common prefixes and trailing schedule phrases
    title = cleaned
    title = re.sub(
        r"^(?:remind me to|remember to|todo:|task:|please)\s+",
        "",
        title,
        flags=re.IGNORECASE,
    )
    title = re.sub(
        r"\s+(?:on\s+the\s+\d{1,2}(?:st|nd|rd|th)\s+of\s+every\s+month|"
        r"of\s+every\s+month|every\s+(?:day|week|month|year)|"
        r"on\s+\d{4}-\d{2}-\d{2}|tomorrow|today|next\s+week)\b.*$",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip(" ,.-")

    if not title:
        title = cleaned[:255]
    else:
        title = title[0].upper() + title[1:]

    result = {
        "title": title[:255],
        "description": cleaned,
        "due_date": due_date,
    }
    if recurrence:
        result["recurrence"] = recurrence

    return result


def break_down_task(task):
    """Break a parent Task into a list of subtask dictionaries (rule-based)."""
    source = (task.title or "").strip()
    parts = [
        p.strip(" .")
        for p in re.split(r"\s+and\s+|,|;|\s+then\s+", source, flags=re.IGNORECASE)
        if p.strip(" .")
    ]

    if len(parts) > 1:
        subtasks = []
        for part in parts:
            formatted = part[0].upper() + part[1:] if len(part) > 1 else part.upper()
            subtasks.append(
                {
                    "title": formatted[:255],
                    "description": f"Subtask for '{task.title}': {formatted}",
                    "priority": task.priority,
                    "due_date": task.due_date.isoformat() if task.due_date else None,
                }
            )
        return subtasks

    return [
        {
            "title": f"Plan: {source}"[:255],
            "description": f"Outline steps and requirements for: {source}",
            "priority": task.priority,
            "due_date": task.due_date.isoformat() if task.due_date else None,
        },
        {
            "title": f"Execute: {source}"[:255],
            "description": f"Complete the main work for: {source}",
            "priority": task.priority,
            "due_date": task.due_date.isoformat() if task.due_date else None,
        },
        {
            "title": f"Verify: {source}"[:255],
            "description": f"Review and confirm completion of: {source}",
            "priority": task.priority,
            "due_date": task.due_date.isoformat() if task.due_date else None,
        },
    ]
