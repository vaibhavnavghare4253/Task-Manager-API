import copy
import datetime

from django.conf import settings
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .ai import break_down_task, parse_task_text
from .errors import error_response, format_serializer_errors
from .models import Task
from .serializers import TaskSerializer

# In-memory idempotency store: {key: {"body": ..., "response": {"data": ..., "status": ...}}}
IDEMPOTENCY_STORE = {}

VALID_PRIORITIES = {Task.PRIORITY_LOW, Task.PRIORITY_MEDIUM, Task.PRIORITY_HIGH}


class TaskViewSet(viewsets.ModelViewSet):
    """ViewSet for Task CRUD, NL parsing, subtasks, breakdown, and filtering."""

    queryset = Task.objects.all()
    serializer_class = TaskSerializer
    filterset_fields = ["completed", "priority"]
    search_fields = ["title", "description"]
    ordering_fields = [
        "created_at",
        "updated_at",
        "due_date",
        "priority",
        "title",
        "completed",
    ]
    ordering = ["-created_at"]

    def _get_task_or_404(self, pk):
        try:
            return Task.objects.get(pk=pk), None
        except (Task.DoesNotExist, ValueError, TypeError):
            return None, error_response(
                "NOT_FOUND",
                "Task not found",
                [{"field": "id", "issue": "Task with this ID does not exist"}],
                status=status.HTTP_404_NOT_FOUND,
            )

    def _check_idempotency(self, request):
        key = request.headers.get("Idempotency-Key")
        if not key:
            return None, None
        body = {"path": request.path, "data": copy.deepcopy(request.data)}
        if key in IDEMPOTENCY_STORE:
            stored = IDEMPOTENCY_STORE[key]
            if stored["body"] == body:
                return key, Response(
                    copy.deepcopy(stored["response"]["data"]),
                    status=stored["response"]["status"],
                )
            return key, error_response(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency key already used with a different request body",
                [
                    {
                        "field": "Idempotency-Key",
                        "issue": "cannot reuse key with different request payload",
                    }
                ],
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        return key, None

    def _store_idempotency(self, key, request, data, status_code):
        if key and 200 <= status_code < 300:
            IDEMPOTENCY_STORE[key] = {
                "body": {"path": request.path, "data": copy.deepcopy(request.data)},
                "response": {
                    "data": copy.deepcopy(data),
                    "status": status_code,
                },
            }

    def retrieve(self, request, *args, **kwargs):
        task, err = self._get_task_or_404(kwargs.get("pk"))
        if err:
            return err
        serializer = self.get_serializer(task)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def create(self, request, *args, **kwargs):
        idem_key, cached_or_err = self._check_idempotency(request)
        if cached_or_err is not None:
            return cached_or_err

        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            return error_response(
                "VALIDATION_ERROR",
                "Validation failed",
                format_serializer_errors(serializer.errors),
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer.save()
        self._store_idempotency(
            idem_key, request, serializer.data, status.HTTP_201_CREATED
        )
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        task, err = self._get_task_or_404(kwargs.get("pk"))
        if err:
            return err

        serializer = self.get_serializer(task, data=request.data, partial=partial)
        if not serializer.is_valid():
            return error_response(
                "VALIDATION_ERROR",
                "Validation failed",
                format_serializer_errors(serializer.errors),
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def partial_update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        task, err = self._get_task_or_404(kwargs.get("pk"))
        if err:
            return err
        task.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["post"], url_path="from-text")
    def from_text(self, request):
        idem_key, cached_or_err = self._check_idempotency(request)
        if cached_or_err is not None:
            return cached_or_err

        if getattr(settings, "USE_AI_LLM", False) and not getattr(
            settings, "LLM_API_KEY", None
        ):
            return error_response(
                "SERVICE_UNAVAILABLE",
                "LLM API key is not configured",
                [{"field": "LLM_API_KEY", "issue": "missing environment variable"}],
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        text = request.data.get("text") if isinstance(request.data, dict) else None
        if not isinstance(text, str) or not text.strip():
            return error_response(
                "VALIDATION_ERROR",
                "Validation failed",
                [{"field": "text", "issue": "must not be empty"}],
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            parsed = parse_task_text(text, today=datetime.date.today())
        except Exception as exc:
            return error_response(
                "AI_PARSE_ERROR",
                "Failed to parse task text",
                [{"field": "text", "issue": str(exc)}],
                status=status.HTTP_502_BAD_GATEWAY,
            )

        if not isinstance(parsed, dict):
            return error_response(
                "AI_INVALID_OUTPUT",
                "Parser produced invalid output format",
                [{"field": "non_field_errors", "issue": "expected a dictionary"}],
                status=status.HTTP_502_BAD_GATEWAY,
            )

        serializer = self.get_serializer(data=parsed)
        if not serializer.is_valid():
            return error_response(
                "AI_INVALID_OUTPUT",
                "Parser produced invalid task data",
                format_serializer_errors(serializer.errors),
                status=status.HTTP_502_BAD_GATEWAY,
            )

        serializer.save()
        response_data = dict(serializer.data)
        if parsed.get("recurrence"):
            response_data["recurrence"] = parsed["recurrence"]

        self._store_idempotency(
            idem_key, request, response_data, status.HTTP_201_CREATED
        )
        return Response(response_data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get", "post"], url_path="subtasks")
    def subtasks(self, request, pk=None):
        task, err = self._get_task_or_404(pk)
        if err:
            return err

        if request.method == "GET":
            children = task.subtasks.all().order_by("created_at")
            serializer = self.get_serializer(children, many=True)
            return Response(serializer.data, status=status.HTTP_200_OK)

        if task.parent_id is not None:
            return error_response(
                "VALIDATION_ERROR",
                "Subtasks cannot have subtasks",
                [{"field": "parent", "issue": "a subtask cannot be given subtasks"}],
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            return error_response(
                "VALIDATION_ERROR",
                "Validation failed",
                format_serializer_errors(serializer.errors),
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer.save(parent=task)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="breakdown")
    def breakdown(self, request, pk=None):
        idem_key, cached_or_err = self._check_idempotency(request)
        if cached_or_err is not None:
            return cached_or_err

        task, err = self._get_task_or_404(pk)
        if err:
            return err

        if task.parent_id is not None:
            return error_response(
                "VALIDATION_ERROR",
                "Subtasks cannot be broken down",
                [{"field": "parent", "issue": "a subtask cannot be broken down"}],
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            items = break_down_task(task)
        except Exception as exc:
            return error_response(
                "AI_PARSE_ERROR",
                "Failed to break down task",
                [{"field": "non_field_errors", "issue": str(exc)}],
                status=status.HTTP_502_BAD_GATEWAY,
            )

        if not isinstance(items, list) or not items:
            return error_response(
                "AI_INVALID_OUTPUT",
                "Breakdown produced invalid output",
                [{"field": "non_field_errors", "issue": "expected a non-empty list"}],
                status=status.HTTP_502_BAD_GATEWAY,
            )

        serializers_to_save = []
        for item in items:
            s = self.get_serializer(data=item)
            if not s.is_valid():
                return error_response(
                    "AI_INVALID_OUTPUT",
                    "Breakdown produced invalid subtask data",
                    format_serializer_errors(s.errors),
                    status=status.HTTP_502_BAD_GATEWAY,
                )
            serializers_to_save.append(s)

        with transaction.atomic():
            created = []
            for s in serializers_to_save:
                s.save(parent=task)
                created.append(s.data)

        self._store_idempotency(idem_key, request, created, status.HTTP_201_CREATED)
        return Response(created, status=status.HTTP_201_CREATED)

    @action(
        detail=False,
        methods=["get"],
        url_path=r"priority/(?P<level>[^/.]+)",
    )
    def priority(self, request, level=None):
        if level not in VALID_PRIORITIES:
            return error_response(
                "VALIDATION_ERROR",
                "Invalid priority level",
                [
                    {
                        "field": "priority",
                        "issue": "must be one of low, medium, high",
                    }
                ],
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.filter_queryset(self.get_queryset().filter(priority=level))
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
