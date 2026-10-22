"""Handlers for the public API contract.

Only the health probe exists at this stage; accounts, nodes, spaces and files
follow in the next stages while the JSON contract stays byte-compatible with
the legacy backend/ service.
"""
from django.http import JsonResponse


def health(request):
    if request.method != "GET":
        return JsonResponse({"error": "不支持这个操作。", "code": "method"}, status=405)
    return JsonResponse({"ok": True})
