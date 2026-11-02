import json

from channels.layers import get_channel_layer
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from forsendelsesportal.tests.base import (
    DocumentBatchTestMixin,
    ViewTestMixin,
    WebsocketTestMixin,
)


class TestChatConsumer(
    ViewTestMixin, DocumentBatchTestMixin, WebsocketTestMixin, TestCase
):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.path = f"/documentbatch/{cls.documentbatch1.pk}/ws"

    async def test_connect(self):
        communicator = await self.get_communicator(self.admin_user, self.path)
        connected, subprotocol = await communicator.connect()
        self.assertTrue(connected)
        await communicator.disconnect()

    async def test_broadcasts_no_user(self):
        communicator = await self.get_communicator(AnonymousUser(), self.path)
        connected, subprotocol = await communicator.connect()
        self.assertFalse(connected)

    async def test_job_message(self):
        communicator = await self.get_communicator(self.admin_user, self.path)
        await communicator.connect()
        try:
            data = {"type": "job.message", "foo": "bar"}
            channel_layer = get_channel_layer()
            await channel_layer.group_send(f"batch_{self.documentbatch1.pk}", data)
            response = await communicator.receive_from()
            self.assertEqual(json.loads(response), data)
        finally:
            await communicator.disconnect()

    async def test_model_message(self):
        communicator = await self.get_communicator(self.admin_user, self.path)
        await communicator.connect()
        try:
            data = {"type": "model.message", "foo": "bar"}
            channel_layer = get_channel_layer()
            await channel_layer.group_send(f"batch_{self.documentbatch1.pk}", data)
            response = await communicator.receive_from()
            self.assertEqual(json.loads(response), data)
        finally:
            await communicator.disconnect()
