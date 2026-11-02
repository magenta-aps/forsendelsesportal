import json

from asgiref.sync import async_to_sync
from channels.exceptions import DenyConnection
from channels.generic.websocket import JsonWebsocketConsumer


class ChatConsumer(JsonWebsocketConsumer):

    def __init__(self, room_type: str, *args, **kwargs):
        self.room_type = room_type
        super().__init__(*args, **kwargs)

    def connect(self):
        # Ensure user is authenticated
        # cf https://www.w3tutorials.net/blog/require-login-in-a-django-channels-socket/
        self.user = self.scope["user"]
        # Reject connection if user is not authenticated
        if self.user is None or not self.user.is_authenticated:
            raise DenyConnection("User not authenticated")

        batch_pk = self.scope["url_route"]["kwargs"]["pk"]
        self.room_name = f"{self.room_type}_{batch_pk}"
        self.room_group_name = self.room_name
        async_to_sync(self.channel_layer.group_add)(
            self.room_group_name, self.channel_name
        )
        self.accept()

    # Receive message from room group
    def job_message(self, event):
        # Send message to WebSocket
        self.send(text_data=json.dumps(event))

    # Receive message from room group
    def model_message(self, event):
        # Send message to WebSocket
        self.send(text_data=json.dumps(event))
