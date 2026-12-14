"""Start-up check used by start-ckmapper.bat: can the backend reach MongoDB? Exit code 1 if not."""
import sys

from app.config import settings


def main() -> int:
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    try:
        MongoClient(settings.mongodb_url, serverSelectionTimeoutMS=15000).admin.command("ping")
    except PyMongoError as e:
        print(f"[ERROR] MongoDB is not reachable: {str(e).splitlines()[0][:200]}")
        print("        Check MONGODB_URL in backend\\.env (URL-encode special characters in the password, e.g. @ -> %40)")
        print("        and that your IP address is allowed under Atlas > Network Access.")
        return 1
    print(f"[OK] MongoDB reachable (database {settings.mongodb_db}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
