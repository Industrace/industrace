import io
import json
import os
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))

import industrace_mcp as proxy  # noqa: E402


class StdioProxyTests(unittest.TestCase):
    def test_mcp_url_appends_path(self):
        with patch.dict(os.environ, {"INDUSTRACE_URL": "https://localhost/api"}):
            self.assertEqual(proxy.mcp_url(), "https://localhost/api/mcp")

    def test_stdio_write_is_newline_delimited_json(self):
        payload = {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
        buf = io.BytesIO()
        proxy.write_stdio_message(payload, out=buf)
        line = buf.getvalue()
        self.assertTrue(line.endswith(b"\n"))
        self.assertNotIn(b"Content-Length", line)
        self.assertNotIn(b"\n", line[:-1])
        self.assertEqual(json.loads(line.decode()), payload)


if __name__ == "__main__":
    unittest.main()
