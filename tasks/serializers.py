from rest_framework import serializers

from .models import Task


class TaskSerializer(serializers.ModelSerializer):
    """Serializer for Task with strict validation rules."""

    title = serializers.CharField(
        max_length=255,
        allow_blank=True,
        error_messages={
            "required": "must not be empty",
            "null": "must not be empty",
            "blank": "must not be empty",
        },
    )
    description = serializers.CharField(
        allow_blank=True,
        error_messages={
            "required": "must not be empty",
            "null": "must not be empty",
            "blank": "must not be empty",
        },
    )
    completed = serializers.BooleanField(
        required=False,
        default=False,
        error_messages={
            "invalid": "must be a boolean",
            "null": "must be a boolean",
        },
    )
    due_date = serializers.DateField(
        required=False,
        allow_null=True,
        input_formats=["%Y-%m-%d"],
        error_messages={
            "invalid": "must be a valid YYYY-MM-DD date",
        },
    )
    priority = serializers.ChoiceField(
        choices=[c[0] for c in Task.PRIORITY_CHOICES],
        required=False,
        default=Task.PRIORITY_MEDIUM,
        error_messages={
            "invalid_choice": "must be one of low, medium, high",
        },
    )

    class Meta:
        model = Task
        fields = [
            "id",
            "title",
            "description",
            "completed",
            "due_date",
            "priority",
            "parent",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "parent", "created_at", "updated_at"]

    def validate_title(self, value):
        if not isinstance(value, str) or not value.strip():
            raise serializers.ValidationError("must not be empty")
        return value.strip()

    def validate_description(self, value):
        if not isinstance(value, str) or not value.strip():
            raise serializers.ValidationError("must not be empty")
        return value.strip()

    def validate_completed(self, value):
        # Reject non-boolean JSON values (e.g. strings like "yes" or ints like 1)
        if (
            isinstance(self.initial_data, dict)
            and "completed" in self.initial_data
            and not isinstance(self.initial_data["completed"], bool)
        ):
            raise serializers.ValidationError("must be a boolean")
        return value
