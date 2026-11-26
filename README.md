# Task Manager API

A REST API built with Django and Django REST Framework (DRF) that turns plain-English task descriptions into structured tasks, supports subtasks and automated task breakdown, enforces strict validation with a single consistent error shape, provides idempotent creation, and supports filtering, search, ordering, and pagination.

## Features

- **Task CRUD**: Create, list, retrieve, update (`PUT`/`PATCH`), and delete tasks.
- **Natural-Language Task Creation**: `POST /api/tasks/from-text/` parses plain-English text (e.g., `"Remind me to pay rent on the 1st of every month"`) behind a swappable `parse_task_text` function.
- **Subtasks & Task Breakdown**: Create/list subtasks (`GET`/`POST /api/tasks/{id}/subtasks/`), break down a task into subtasks (`POST /api/tasks/{id}/breakdown/`), and cascade-delete subtasks when a parent is deleted.
- **Consistent Error Contract**: All `400`, `404`, `422`, `502`, and `503` responses share the same `{ "error": { "code", "message", "details" } }` JSON shape.
- **Idempotency**: Optional `Idempotency-Key` header on `POST /api/tasks/`, `POST /api/tasks/from-text/`, and `POST /api/tasks/{id}/breakdown/` prevents duplicate creation on retries.
- **Filtering, Search, Ordering & Pagination**: Filter by `completed` and `priority`, search `title` and `description`, order by fields like `-created_at`, paginate with page size `10`, and query by priority at `GET /api/tasks/priority/{level}/`.

---

## Setup Instructions

### 1. Create and activate a virtual environment
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
source .venv/bin/activate
```

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Start PostgreSQL in Docker
```bash
docker run --name task-postgres -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=postgres -p 5432:5432 -d postgres:16
```

Configure database connection environment variables if your Postgres credentials differ from the defaults (`postgres`/`postgres` on `localhost:5432`):
```bash
export DB_NAME=postgres
export DB_USER=postgres
export DB_PASSWORD=postgres
export DB_HOST=localhost
export DB_PORT=5432
```
*(For quick local testing without Postgres, you can set `USE_SQLITE=1`.)*

### 4. Run migrations and start the server
```bash
python manage.py migrate
python manage.py runserver
```

### 5. Optional LLM API Key Configuration
The natural-language parser is rule-based by default. If you enable the optional LLM mode (`USE_AI_LLM=true`), set `LLM_API_KEY` in your environment (never commit `.env` or API keys):
```bash
export USE_AI_LLM=true
export LLM_API_KEY="your-api-key-here"
```
If `USE_AI_LLM=true` and `LLM_API_KEY` is missing, `POST /api/tasks/from-text/` returns `503 Service Unavailable` in the standard error shape instead of crashing.

---

## Swappable Natural-Language Parser Signature

In `tasks/ai.py`:
```python
def parse_task_text(text: str, today: datetime.date | None = None) -> dict:
    """
    Returns a dictionary with:
      - title: str
      - description: str
      - due_date: str | None (YYYY-MM-DD)
      - recurrence: str (optional, e.g. "daily", "weekly", "monthly", "yearly")
    """
```
All output from `parse_task_text` is validated through `TaskSerializer` before saving. If parsing fails or produces invalid fields, the API returns `502 Bad Gateway` and saves nothing.

---

## API Endpoints & Examples

### 1. List Tasks (`GET /api/tasks/`)
Supports `?completed=true`, `?priority=high`, `?search=rent`, `?ordering=-created_at`, and `?page=2` (page size `10`).

**Response (`200 OK`):**
```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": 1,
      "title": "Pay rent",
      "description": "Transfer monthly rent",
      "completed": false,
      "due_date": "2026-12-01",
      "priority": "high",
      "parent": null,
      "created_at": "2026-11-26T16:45:00Z",
      "updated_at": "2026-11-26T16:45:00Z"
    }
  ]
}
```

### 2. Create Task (`POST /api/tasks/`)
Supports optional `Idempotency-Key` header.

**Request:**
```json
{
  "title": "Pay rent",
  "description": "Transfer monthly rent",
  "priority": "high",
  "due_date": "2026-12-01"
}
```

**Response (`201 Created`):**
```json
{
  "id": 1,
  "title": "Pay rent",
  "description": "Transfer monthly rent",
  "completed": false,
  "due_date": "2026-12-01",
  "priority": "high",
  "parent": null,
  "created_at": "2026-11-26T16:45:00Z",
  "updated_at": "2026-11-26T16:45:00Z"
}
```

### 3. Retrieve Task (`GET /api/tasks/{id}/`)
**Response (`200 OK`):** Returns the task object. Returns `404 Not Found` in the standard error shape if the ID does not exist.

### 4. Update Task (`PUT` / `PATCH /api/tasks/{id}/`)
**Request (`PATCH`):**
```json
{
  "completed": true
}
```
**Response (`200 OK`):** Returns the updated task object.

### 5. Delete Task (`DELETE /api/tasks/{id}/`)
Deletes the task and cascades to all of its subtasks.
**Response:** `204 No Content`.

### 6. Create Task from Natural Language (`POST /api/tasks/from-text/`)
Supports optional `Idempotency-Key` header.

**Request:**
```json
{
  "text": "Remind me to pay rent on the 1st of every month"
}
```

**Response (`201 Created`):**
```json
{
  "id": 2,
  "title": "Pay rent",
  "description": "Remind me to pay rent on the 1st of every month",
  "completed": false,
  "due_date": "2026-12-01",
  "priority": "medium",
  "parent": null,
  "created_at": "2026-11-26T16:46:00Z",
  "updated_at": "2026-11-26T16:46:00Z",
  "recurrence": "monthly"
}
```

### 7. List & Create Subtasks (`GET` / `POST /api/tasks/{id}/subtasks/`)
**Request (`POST`):**
```json
{
  "title": "Check bank balance",
  "description": "Verify funds before transfer"
}
```
**Response (`201 Created`):** Returns the created subtask with `"parent": <id>`.
*(Attempting to add a subtask to an existing subtask returns `400 Bad Request`.)*

### 8. Break Down Task (`POST /api/tasks/{id}/breakdown/`)
Supports optional `Idempotency-Key` header.

**Request:** `{}`

**Response (`201 Created`):**
```json
[
  {
    "id": 3,
    "title": "Plan: Pay rent",
    "description": "Outline steps and requirements for: Pay rent",
    "completed": false,
    "due_date": "2026-12-01",
    "priority": "high",
    "parent": 1,
    "created_at": "2026-11-26T16:47:00Z",
    "updated_at": "2026-11-26T16:47:00Z"
  }
]
```

### 9. Filter by Priority Endpoint (`GET /api/tasks/priority/{level}/`)
Valid levels: `low`, `medium`, `high`. Invalid levels return `400 Bad Request`.

### 10. Validation Error Example (`400 Bad Request`)
**Request (`POST /api/tasks/`):**
```json
{
  "title": "",
  "description": "Test",
  "due_date": "2026-02-30"
}
```
**Response (`400 Bad Request`):**
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Validation failed",
    "details": [
      { "field": "title", "issue": "must not be empty" },
      { "field": "due_date", "issue": "must be a valid YYYY-MM-DD date" }
    ]
  }
}
```

---

## Testing & AI Checklist Critique

The API is tested via Django's `APITestCase` (`python manage.py test`) and the hardened Postman/Echo API collection in `postman_collection.json`.

**What an initial AI-generated test checklist typically misses (and what was added):**
1. **Strict boolean validation**: DRF's default `BooleanField` coerces `"true"` or `1` to `True`; added explicit type checking so non-boolean JSON values are rejected.
2. **Impossible calendar dates**: Added explicit test cases for `2026-02-30` to verify rejection.
3. **Idempotency failure & conflict cases**: Added tests for reusing an `Idempotency-Key` with a different body (`422`), ensuring failed (`400`) requests are not cached so clients can fix and retry, and verifying `from-text` does not re-invoke the parser on retry.
4. **Bad parser output (`502`) & atomic breakdown**: Added mocked tests simulating empty `title` from `parse_task_text` and partial invalid items from `break_down_task`, confirming `502` is returned and zero rows are saved.
5. **Subtask nesting guard (`400`)**: Added tests for creating a subtask of a subtask and breaking down a subtask.
