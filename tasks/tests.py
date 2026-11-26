import datetime
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APITestCase

from .models import Task
from .views import IDEMPOTENCY_STORE


class TaskManagerAPITests(APITestCase):
    def setUp(self):
        IDEMPOTENCY_STORE.clear()

    def _assert_error_shape(self, response, expected_status, expected_code=None):
        self.assertEqual(response.status_code, expected_status)
        body = response.json()
        self.assertIn("error", body)
        err = body["error"]
        self.assertIsInstance(err.get("code"), str)
        self.assertIsInstance(err.get("message"), str)
        self.assertIsInstance(err.get("details"), list)
        if expected_code:
            self.assertEqual(err["code"], expected_code)
        return err

    # --- CRUD ---
    def test_crud_lifecycle(self):
        create_res = self.client.post(
            "/api/tasks/",
            {
                "title": "Pay rent",
                "description": "Monthly apartment rent",
                "priority": "high",
                "due_date": "2026-12-01",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        task_id = create_res.json()["id"]

        list_res = self.client.get("/api/tasks/")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(list_res.json()["count"], 1)

        get_res = self.client.get(f"/api/tasks/{task_id}/")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["title"], "Pay rent")

        patch_res = self.client.patch(
            f"/api/tasks/{task_id}/", {"completed": True}, format="json"
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertTrue(patch_res.json()["completed"])

        put_res = self.client.put(
            f"/api/tasks/{task_id}/",
            {
                "title": "Pay rent updated",
                "description": "Updated description",
                "completed": False,
                "priority": "low",
            },
            format="json",
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["priority"], "low")

        del_res = self.client.delete(f"/api/tasks/{task_id}/")
        self.assertEqual(del_res.status_code, 204)
        self.assertEqual(Task.objects.count(), 0)

    # --- Validation & Error Contract ---
    def test_validation_errors_and_404_shape(self):
        # Empty title & description
        res = self.client.post(
            "/api/tasks/", {"title": "   ", "description": ""}, format="json"
        )
        err = self._assert_error_shape(res, 400, "VALIDATION_ERROR")
        fields = {d["field"] for d in err["details"]}
        self.assertIn("title", fields)
        self.assertIn("description", fields)

        # Non-boolean completed
        res = self.client.post(
            "/api/tasks/",
            {"title": "Test", "description": "Desc", "completed": "yes"},
            format="json",
        )
        self._assert_error_shape(res, 400, "VALIDATION_ERROR")

        res = self.client.post(
            "/api/tasks/",
            {"title": "Test", "description": "Desc", "completed": "true"},
            format="json",
        )
        self._assert_error_shape(res, 400, "VALIDATION_ERROR")

        # Impossible date
        res = self.client.post(
            "/api/tasks/",
            {"title": "Test", "description": "Desc", "due_date": "2026-02-30"},
            format="json",
        )
        self._assert_error_shape(res, 400, "VALIDATION_ERROR")

        # Invalid priority
        res = self.client.post(
            "/api/tasks/",
            {"title": "Test", "description": "Desc", "priority": "urgent"},
            format="json",
        )
        self._assert_error_shape(res, 400, "VALIDATION_ERROR")

        # 404 on unknown IDs
        for method in ("get", "put", "patch", "delete"):
            res = getattr(self.client, method)("/api/tasks/99999/", {}, format="json")
            self._assert_error_shape(res, 404, "NOT_FOUND")

    # --- Natural-Language Task Creation ---
    def test_from_text_rule_based_parser(self):
        res = self.client.post(
            "/api/tasks/from-text/",
            {"text": "Remind me to pay rent on the 1st of every month"},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertEqual(data["title"], "Pay rent")
        self.assertEqual(data["recurrence"], "monthly")
        self.assertIsNotNone(data["due_date"])
        self.assertEqual(Task.objects.count(), 1)

    def test_from_text_tomorrow(self):
        res = self.client.post(
            "/api/tasks/from-text/",
            {"text": "Submit assignment tomorrow"},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        expected = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        self.assertEqual(res.json()["due_date"], expected)

    def test_from_text_empty_input_returns_400(self):
        res = self.client.post("/api/tasks/from-text/", {"text": ""}, format="json")
        self._assert_error_shape(res, 400, "VALIDATION_ERROR")

    def test_from_text_bad_parser_output_returns_502_and_saves_nothing(self):
        with patch(
            "tasks.views.parse_task_text",
            return_value={"title": "", "description": "Invalid output"},
        ):
            res = self.client.post(
                "/api/tasks/from-text/", {"text": "Do something"}, format="json"
            )
        self._assert_error_shape(res, 502, "AI_INVALID_OUTPUT")
        self.assertEqual(Task.objects.count(), 0)

    def test_from_text_parser_exception_returns_502(self):
        with patch("tasks.views.parse_task_text", side_effect=RuntimeError("boom")):
            res = self.client.post(
                "/api/tasks/from-text/", {"text": "Do something"}, format="json"
            )
        self._assert_error_shape(res, 502, "AI_PARSE_ERROR")
        self.assertEqual(Task.objects.count(), 0)

    @override_settings(USE_AI_LLM=True, LLM_API_KEY=None)
    def test_from_text_missing_llm_key_returns_503(self):
        res = self.client.post(
            "/api/tasks/from-text/", {"text": "Pay rent"}, format="json"
        )
        self._assert_error_shape(res, 503, "SERVICE_UNAVAILABLE")

    # --- Subtasks & Breakdown ---
    def test_subtasks_and_cascade_delete(self):
        parent = Task.objects.create(title="Parent", description="Parent task")
        res = self.client.post(
            f"/api/tasks/{parent.id}/subtasks/",
            {"title": "Child 1", "description": "First child"},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        child_id = res.json()["id"]
        self.assertEqual(res.json()["parent"], parent.id)

        list_res = self.client.get(f"/api/tasks/{parent.id}/subtasks/")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(len(list_res.json()), 1)

        # Subtask of a subtask must fail with 400
        nested_res = self.client.post(
            f"/api/tasks/{child_id}/subtasks/",
            {"title": "Grandchild", "description": "Not allowed"},
            format="json",
        )
        self._assert_error_shape(nested_res, 400, "VALIDATION_ERROR")

        # Deleting parent cascades to subtasks
        del_res = self.client.delete(f"/api/tasks/{parent.id}/")
        self.assertEqual(del_res.status_code, 204)
        self.assertEqual(Task.objects.count(), 0)

    def test_breakdown_and_atomic_validation(self):
        parent = Task.objects.create(
            title="Buy groceries and clean kitchen",
            description="Weekend chores",
            priority="high",
        )
        res = self.client.post(f"/api/tasks/{parent.id}/breakdown/", {}, format="json")
        self.assertEqual(res.status_code, 201)
        items = res.json()
        self.assertEqual(len(items), 2)
        self.assertEqual(parent.subtasks.count(), 2)

        # Breakdown on a subtask must fail with 400
        child_id = items[0]["id"]
        nested_res = self.client.post(
            f"/api/tasks/{child_id}/breakdown/", {}, format="json"
        )
        self._assert_error_shape(nested_res, 400, "VALIDATION_ERROR")

        # If any breakdown item is invalid, save none
        parent2 = Task.objects.create(title="Solo", description="Single")
        with patch(
            "tasks.views.break_down_task",
            return_value=[
                {"title": "Valid step", "description": "OK"},
                {"title": "", "description": "Invalid"},
            ],
        ):
            bad_res = self.client.post(
                f"/api/tasks/{parent2.id}/breakdown/", {}, format="json"
            )
        self._assert_error_shape(bad_res, 502, "AI_INVALID_OUTPUT")
        self.assertEqual(parent2.subtasks.count(), 0)

    # --- Idempotency ---
    def test_idempotency_create_and_conflict_and_retry_after_error(self):
        headers = {"HTTP_IDEMPOTENCY_KEY": "key-1"}
        payload = {"title": "Idempotent task", "description": "Created once"}

        res1 = self.client.post("/api/tasks/", payload, format="json", **headers)
        self.assertEqual(res1.status_code, 201)
        res2 = self.client.post("/api/tasks/", payload, format="json", **headers)
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(res1.json()["id"], res2.json()["id"])
        self.assertEqual(Task.objects.count(), 1)

        # Different body with same key -> 422
        res3 = self.client.post(
            "/api/tasks/",
            {"title": "Different", "description": "Body"},
            format="json",
            **headers,
        )
        self._assert_error_shape(res3, 422, "IDEMPOTENCY_CONFLICT")

        # Failed request is not stored, so client can fix and retry with same key
        bad_headers = {"HTTP_IDEMPOTENCY_KEY": "key-fix"}
        bad_res = self.client.post(
            "/api/tasks/", {"title": "", "description": "Missing"}, format="json", **bad_headers
        )
        self.assertEqual(bad_res.status_code, 400)
        fixed_res = self.client.post(
            "/api/tasks/",
            {"title": "Fixed", "description": "Now valid"},
            format="json",
            **bad_headers,
        )
        self.assertEqual(fixed_res.status_code, 201)

    def test_idempotency_from_text_does_not_reinvoke_parser(self):
        headers = {"HTTP_IDEMPOTENCY_KEY": "nl-key-1"}
        with patch(
            "tasks.views.parse_task_text",
            return_value={"title": "Pay rent", "description": "Pay rent", "due_date": None},
        ) as mock_parser:
            res1 = self.client.post(
                "/api/tasks/from-text/", {"text": "Pay rent"}, format="json", **headers
            )
            res2 = self.client.post(
                "/api/tasks/from-text/", {"text": "Pay rent"}, format="json", **headers
            )
        self.assertEqual(res1.status_code, 201)
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(mock_parser.call_count, 1)
        self.assertEqual(Task.objects.count(), 1)

    def test_idempotency_breakdown(self):
        parent = Task.objects.create(title="One and Two", description="Test")
        headers = {"HTTP_IDEMPOTENCY_KEY": "bd-key-1"}
        res1 = self.client.post(
            f"/api/tasks/{parent.id}/breakdown/", {}, format="json", **headers
        )
        res2 = self.client.post(
            f"/api/tasks/{parent.id}/breakdown/", {}, format="json", **headers
        )
        self.assertEqual(res1.status_code, 201)
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(parent.subtasks.count(), 2)

    # --- Filtering, Search, Ordering, Pagination, Priority ---
    def test_filtering_search_ordering_pagination_combined(self):
        for i in range(12):
            Task.objects.create(
                title=f"Rent item {i}",
                description="Monthly rent",
                priority="high" if i < 11 else "low",
                completed=True if i < 11 else False,
            )
        Task.objects.create(
            title="Groceries",
            description="Buy milk",
            priority="high",
            completed=True,
        )

        # Combined query: completed=true, priority=high, search=rent, ordering=-created_at, page=2
        res = self.client.get(
            "/api/tasks/?completed=true&priority=high&search=rent&ordering=-created_at&page=2"
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["count"], 11)
        self.assertEqual(len(data["results"]), 1)

    def test_priority_action_endpoint(self):
        Task.objects.create(title="High 1", description="D", priority="high")
        Task.objects.create(title="Low 1", description="D", priority="low")

        res = self.client.get("/api/tasks/priority/high/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["count"], 1)
        self.assertEqual(res.json()["results"][0]["title"], "High 1")

        bad_res = self.client.get("/api/tasks/priority/critical/")
        self._assert_error_shape(bad_res, 400, "VALIDATION_ERROR")
