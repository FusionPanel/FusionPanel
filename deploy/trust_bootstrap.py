"""TrustTunnel 1.3.1 needs a nonempty client registry even in deny-all mode."""

import secrets
from pathlib import Path

# Private runtime directory, regenerated for every start, never a panel account.
Path("/run/fp-trusttunnel/credentials.toml").write_text(
    f'[[client]]\nusername="{secrets.token_hex(32)}"\npassword="{secrets.token_hex(48)}"\n'
)
