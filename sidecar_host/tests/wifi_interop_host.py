"""Runs the W0b Python host spike for cross-language interop checks (not a unittest module).

Usage: python3 tests/wifi_interop_host.py <peer_id b64url> <secret b64url> [connections]
Prints {"port": ..., "pin": ...} once listening, then "outcome <result>" per connection.
Used by WifiTLSSpikeTests.testInteropWithPythonHost (Swift) and WifiPinningTest (Kotlin/JVM).
"""

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from otter_sidecar.network import contract as c  # noqa: E402
from test_wifi_tls_spike import SpikeHost, make_identity  # noqa: E402


def main() -> int:
    peer_id, secret = c.b64decode(sys.argv[1], 16), c.b64decode(sys.argv[2], 32)
    expected = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    with tempfile.TemporaryDirectory() as directory:
        cert, key, pin = make_identity(directory)
        host = SpikeHost(cert, key, pin)
        host.peers[peer_id] = secret
        print(json.dumps({"port": host.port, "pin": c.b64encode(pin)}), flush=True)
        seen, deadline = 0, time.monotonic() + 60
        while seen < expected and time.monotonic() < deadline:
            if len(host.outcomes) > seen:
                print("outcome", host.outcomes[seen], flush=True)
                seen += 1
            else:
                time.sleep(0.01)
        host.close()
    return 0 if seen == expected else 1


if __name__ == "__main__":
    sys.exit(main())
