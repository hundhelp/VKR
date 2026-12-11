import uuid
from storage.database import Database

def get_or_create_device(db: Database) -> str:
    row = db.fetchone("SELECT device_id FROM devices LIMIT 1")
    if row:
        return row["device_id"]
    device_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO devices(device_id, name, created_at) VALUES (?, ?, datetime('now'))",
        (device_id, "Рабочее место")
    )
    return device_id
