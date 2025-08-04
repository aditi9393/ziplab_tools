import os
import sys
from pymongo import MongoClient
from datetime import datetime

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from library.logger import logger

class MongoManager():
    def __init__(self, mongo_uri="mongodb://localhost:27017"):
        self.client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
        self.db = self.client["orgchartdb"]
        self.cache_collection = self.db["rapidapi_cache"]
        self.request_collection = self.db["request"]
        self._validate_connection()

    def _validate_connection(self):
        try:
            self.client.server_info()
            logger.info("✅ Connected to MongoDB.")
        except Exception as e:
            raise ConnectionError(f"MongoDB connection failed: {e}")

    def get_cached_domain(self, domain):
        return self.cache_collection.find_one({"domain": domain})

    def upsert_cache(self, domain, response):
        cache_doc = {
            "request": {
                "id": domain,
                "url": f"https://linkedin-data-api.p.rapidapi.com/get-company-by-domain?domain={domain}",
                "method": "GET"
            },
            "response": response,
            "created_at": datetime.utcnow(), 
        }
        self.cache_collection.update_one({"domain": domain}, {"$set": cache_doc}, upsert=True)

    def upsert_request(self, data):
        now = datetime.utcnow()
        record = {
            "tag": data.get("tag"),
            "domain": data.get("domain"),
            "global_id": data.get("global_id"),
            "client": data.get("client"),
            "company_name": data.get("company_name"),
            "lnkd_url": data.get("lnkd_url", ""),
            "lnkd_uuid": data.get("lnkd_uuid", ""),
            "source_profiles": data.get("source_profiles", False),
            "updated_at": now
        }
        update_doc = {"$set": record, "$setOnInsert": {"created_at": now, }}
        print(data["client"])
        self.request_collection.update_one({"domain": data["domain"], "client": data["client"]}, update_doc, upsert=True)

    def get_record_by_domain_and_client(self, domain, client_name):
        return self.request_collection.find_one({"domain": domain, "client": client_name})

    def get_all_clients(self):
        return self.request_collection.distinct("client")



