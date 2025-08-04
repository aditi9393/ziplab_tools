from pymongo import MongoClient
from pymongo.collection import Collection
from datetime import datetime


class MongoWriter:
    def __init__(self, uri="mongodb://localhost:27017/", db_name="orgchartdb", collection_name="lnkd_profiles"):
        self.client = MongoClient(uri)
        self.db = self.client[db_name]
        self.collection: Collection = self.db[collection_name]

        # Ensure compound unique index on (search_id, uid)
        self.collection.create_index(
            [("search_id", 1), ("uid", 1)],
            unique=True,
            name="unique_searchid_uid"
        )

    def write(self, record: dict):
        if not record.get("search_id") or not record.get("uid"):
            return  # skip invalid

        query = {
            "search_id": record["search_id"],
            "uid": record["uid"]
        }

        new_job_updated_at = record.get("job_updated_at")

        # Convert to datetime if it's a string
        if isinstance(new_job_updated_at, str):
            try:
                new_job_updated_at = datetime.strptime(new_job_updated_at, "%Y-%m-%dT%H:%M:%S.%fZ")
                record["job_updated_at"] = new_job_updated_at
            except Exception:
                return  # skip invalid timestamp

        # Fetch existing record's job_updated_at
        existing = self.collection.find_one(query, {"job_updated_at": 1})

        if existing:
            existing_job_updated_at = existing.get("job_updated_at")
            if existing_job_updated_at and isinstance(existing_job_updated_at, datetime):
                if new_job_updated_at < existing_job_updated_at:
                    return  # skip older update

        # Insert or update
        self.collection.update_one(
            query,
            {
                "$set": record,
                "$setOnInsert": {"created_at": datetime.utcnow()},
                "$currentDate": {"updated_at": True}
            },
            upsert=True
        )

    def close(self):
        self.client.close()

