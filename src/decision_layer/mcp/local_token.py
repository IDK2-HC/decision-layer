"""Read the private local Agent credential created by the demo launcher."""

from pathlib import Path
from os import fstat
import stat


def read_local_token(path: str) -> str:
    with Path(path).open() as stream:
        mode = fstat(stream.fileno()).st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise ValueError("The local MCP token file must be a regular file accessible only to its owner.")
        token = stream.read(513).strip()
    if not 32 <= len(token) <= 512 or not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
        raise ValueError("Invalid local MCP token.")
    return token
