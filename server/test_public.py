"""Test relay selection and startup without opening public listeners."""
import os
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from . import public


class PublicRelayTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(TemporaryDirectory()))
        self.stack.enter_context(patch.object(public, "DATA", self.root))
        self.stack.enter_context(patch.object(public, "LOGS", self.root))
        self.stack.enter_context(patch.dict(os.environ))

    def test_relay_selection(self):
        with self.assertRaises(ValueError):
            public.relay_configs()
        primary = self.root / "frp.server"
        secondary = self.root / "frp-secondary.server"
        primary.write_text("primary.example\n")
        self.assertEqual(public.relay_configs(), [public.DEPLOY / "frpc.toml"])
        secondary.write_text("secondary.example")
        self.assertEqual(len(public.relay_configs()), 2)
        self.assertEqual(os.environ["FRP_SERVER"], "primary.example")
        self.assertEqual(os.environ["FRP_SECONDARY_SERVER"], "secondary.example")
        primary.unlink()
        self.assertEqual(public.relay_configs(), [public.DEPLOY / "frpc-secondary.toml"])

    async def test_second_relay_can_start_service(self):
        def launch(stack, command, log):
            started = log.name == "frpc-secondary.log"
            log.write_bytes(b"start proxy success" if started else b"retrying")
            return Mock(poll=Mock(return_value=None))

        configs = [Path("frpc.toml"), Path("frpc-secondary.toml")]
        with patch.object(public, "launch", launch):
            tunnels = await public.start_tunnels(self.stack, "frpc", configs)
        self.assertEqual(len(tunnels), 2)

    async def test_exited_relay_does_not_count_as_ready(self):
        (self.root / "frpc.log").write_bytes(b"start proxy success")
        with patch.object(public, "launch", return_value=Mock(poll=Mock(return_value=1))):
            with self.assertRaisesRegex(RuntimeError, "exited"):
                await public.start_tunnels(self.stack, "frpc", [Path("frpc.toml")])
