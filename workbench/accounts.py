"""Create/update an operator-owned account file without logging the password."""
import argparse
import getpass
import json
import os
from pathlib import Path
import tempfile

from workbench.auth import AccountFile, password_hash


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("username")
    parser.add_argument("--role", choices=["viewer","operator","admin"], default="viewer")
    args = parser.parse_args()
    password = getpass.getpass("Password (12+ characters): ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords differ")
    document = json.loads(args.file.read_text()) if args.file.exists() else {"version":1,"users":[]}
    document["users"] = [u for u in document["users"] if u["username"] != args.username]
    document["users"].append({"username":args.username,"role":args.role,
                              "password_hash":password_hash(password),"disabled":False})
    validated = AccountFile.model_validate(document)
    args.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=args.file.parent, prefix=".accounts-")
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(validated.model_dump_json(indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, args.file)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print("Account file updated. Restart the application to load changed accounts and revoke sessions.")


if __name__ == "__main__":
    main()
