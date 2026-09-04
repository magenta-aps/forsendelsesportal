from django.http.request import HttpRequest


def get_request_ip(request: HttpRequest):
    http_x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if http_x_forwarded_for:
        return http_x_forwarded_for.split(",")[0]
    else:
        return request.META.get("REMOTE_ADDR")
