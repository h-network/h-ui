"""Tests for single-decision Telegram routing and fail-closed private-chat access gate."""
from __future__ import annotations

import unittest

from h_ui.surfaces.telegram.access import AccessGate, route_update


class TelegramAccessTests(unittest.TestCase):
    def test_fail_closed_and_group_chats_denied_even_if_negative_id_present(self):
        empty = AccessGate(frozenset())
        self.assertIsNone(
            empty.authorize(
                {"update_id": 1, "message": {"chat": {"id": 11, "type": "private"}, "from": {"id": 11}, "text": "hi"}}
            )
        )

        # Negative group ID in config must still be denied in PoC.
        gate = AccessGate(frozenset({11, -100999}))
        self.assertEqual(gate.allowed_private_ids, frozenset({11}))
        self.assertIsNone(
            gate.authorize(
                {
                    "update_id": 2,
                    "message": {"chat": {"id": -100999, "type": "supergroup"}, "from": {"id": 11}, "text": "hi"},
                }
            )
        )
        self.assertIsNone(
            gate.authorize(
                {"update_id": 3, "message": {"chat": {"id": 11, "type": "group"}, "from": {"id": 11}, "text": "hi"}}
            )
        )

    def test_bot_sender_wrong_sender_and_unauthorized_chat_denied(self):
        gate = AccessGate(frozenset({11}))
        # Unauthorized private chat
        self.assertIsNone(
            gate.authorize(
                {"update_id": 4, "message": {"chat": {"id": 22, "type": "private"}, "from": {"id": 22}, "text": "hi"}}
            )
        )
        # Sender != chat in private chat
        self.assertIsNone(
            gate.authorize(
                {"update_id": 5, "message": {"chat": {"id": 11, "type": "private"}, "from": {"id": 22}, "text": "hi"}}
            )
        )
        # Bot sender rejected
        self.assertIsNone(
            gate.authorize(
                {
                    "update_id": 6,
                    "message": {
                        "chat": {"id": 11, "type": "private"},
                        "from": {"id": 11, "is_bot": True},
                        "text": "hi",
                    },
                }
            )
        )

    def test_multi_type_malformed_update_refused_and_valid_types_admitted(self):
        gate = AccessGate(frozenset({11}))
        # Malformed update carrying BOTH message (unauth) and callback_query (auth) must be refused.
        malformed = {
            "update_id": 7,
            "message": {"chat": {"id": 999, "type": "private"}, "from": {"id": 999}, "text": "sneaky"},
            "callback_query": {
                "id": "q1",
                "from": {"id": 11},
                "data": "x",
                "message": {"chat": {"id": 11, "type": "private"}, "message_id": 5},
            },
        }
        self.assertIsNone(route_update(malformed))
        self.assertIsNone(gate.authorize(malformed))

        # Valid private message, edited_message, and callback_query are admitted cleanly.
        msg = gate.authorize(
            {"update_id": 8, "message": {"chat": {"id": 11, "type": "private"}, "from": {"id": 11}, "text": "hello"}}
        )
        self.assertIsNotNone(msg)
        self.assertEqual((msg.update_id, msg.kind, msg.chat_id), (8, "message", 11))

        edited = gate.authorize(
            {
                "update_id": 9,
                "edited_message": {"chat": {"id": 11, "type": "private"}, "from": {"id": 11}, "text": "typo"},
            }
        )
        self.assertIsNotNone(edited)
        self.assertEqual(edited.kind, "edited_message")

        cb = gate.authorize(
            {
                "update_id": 10,
                "callback_query": {
                    "id": "q2",
                    "from": {"id": 11},
                    "data": "stop:abc",
                    "message": {"chat": {"id": 11, "type": "private"}, "message_id": 9},
                },
            }
        )
        self.assertIsNotNone(cb)
        self.assertEqual((cb.kind, cb.chat_id, cb.sender_id), ("callback_query", 11, 11))


if __name__ == "__main__":
    unittest.main()
