from django.http import HttpRequest
from django.template.response import TemplateResponse
from django_stubs_ext import StrOrPromise


def show_error(
    request: HttpRequest,
    error_message: StrOrPromise,
    error_title: StrOrPromise | None = None,
):
    return TemplateResponse(
        request=request,
        template="common/error.html",
        context={"error_message": error_message, "error_title": error_title},
        status=500,
    )
