"""Create a local .env with a random operator password: python -m control_room.setup"""

import secrets
from pathlib import Path

if __name__ == "__main__":
    path = Path(".env")
    if path.exists():
        print(".env already exists, so nothing was changed")
    else:
        path.write_text(f"CONTROL_ROOM_OPERATOR_PASSWORD={secrets.token_urlsafe(12)}\n", encoding="utf-8")
        print("Created .env. Your dashboard password is inside it.")
