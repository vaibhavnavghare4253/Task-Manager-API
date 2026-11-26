from rest_framework.response import Response


def error_response(code, message, details=None, status=400):
    """Build a consistent error Response matching the API error contract."""
    return Response(
        {
            "error": {
                "code": str(code),
                "message": str(message),
                "details": details if details is not None else [],
            }
        },
        status=status,
    )


def format_serializer_errors(errors):
    """Convert DRF serializer.errors into a flat list of {field, issue} dicts."""
    details = []
    if isinstance(errors, dict):
        for field, messages in errors.items():
            if isinstance(messages, list):
                for msg in messages:
                    details.append({"field": str(field), "issue": str(msg)})
            elif isinstance(messages, dict):
                for sub_detail in format_serializer_errors(messages):
                    sub_field = sub_detail["field"]
                    details.append(
                        {
                            "field": f"{field}.{sub_field}" if sub_field else str(field),
                            "issue": sub_detail["issue"],
                        }
                    )
            else:
                details.append({"field": str(field), "issue": str(messages)})
    elif isinstance(errors, list):
        for msg in errors:
            details.append({"field": "non_field_errors", "issue": str(msg)})
    else:
        details.append({"field": "non_field_errors", "issue": str(errors)})
    return details
