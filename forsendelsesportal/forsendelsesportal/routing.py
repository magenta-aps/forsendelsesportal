from django.urls import re_path

from forsendelsesportal import consumers

websocket_urlpatterns = [
    re_path(
        r"documentbatch/(?P<pk>\w+)/ws$",
        consumers.ChatConsumer.as_asgi(room_type="batch"),  # type: ignore[arg-type]
    ),
]
