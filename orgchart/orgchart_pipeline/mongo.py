from pymongo import MongoClient
from typing import Dict, Any
from datetime import datetime

class DatabaseManager:
    def __init__(self, mongo_uri: str = "mongodb://localhost:27017", db_name: str = "orgchartdb"):
        self.client = MongoClient(mongo_uri)
        self.db = self.client[db_name]
        self.requests_coll = self.db["request"]
        self.profiles_coll = self.db["lnkd_profiles"]
        self.leadership_coll = self.db["website_dm_profiles"]

    def get_collections(self):
        """Return all collections as a dictionary"""
        return {
            'requests': self.requests_coll,
            'profiles': self.profiles_coll,
            'leadership': self.leadership_coll
        }

    def close(self):
        """Close the MongoDB connection"""
        self.client.close()

    def fetch_all_requests_with_profiles(self, target_batch: str = None):
        """
        Fetch all requests with their corresponding profiles.
        Returns a dict keyed by request_id -> { request, profile_map }
        
        Args:
            target_batch: Optional target batch to filter by (e.g., "target_12")
        """
        print("🔄 Fetching all requests...")
        
        # Step 1: Build the query filter
        query_filter = {
            "lnkd_uuid": {"$exists": True, "$ne": None},
            "$or": [
                {"request.is_dm_delivered": {"$exists": False}},
                {"request.is_dm_delivered": False}
            ]
        }

        # Add target batch filter if specified
        if target_batch:
            query_filter["tag"] = target_batch
            print(f"🎯 Filtering by target batch: {target_batch}")
        
        # Step 1: Get all requests with lnkd_uuid
        requests = list(self.requests_coll.find(query_filter))
        total_requests = len(requests)
        print(f"📊 Found {total_requests} requests with lnkd_uuid")
        
        # Debug: Show sample tag values from requests
        if target_batch and requests:
            sample_tags = [req.get("tag") for req in requests[:5]]
            print(f"🐛 Sample tag values from requests: {sample_tags}")
        
        if total_requests == 0:
            return {}
        
        # Step 2: Get all unique lnkd_uuids
        lnkd_uuids = list(set(req.get("lnkd_uuid") for req in requests if req.get("lnkd_uuid")))
        print(f"🔍 Fetching profiles for {len(lnkd_uuids)} unique lnkd_uuids...")
        
        # Debug: Check sample lnkd_uuid values and types
        if lnkd_uuids:
            sample_lnkd_uuids = lnkd_uuids[:3]
            print(f"🐛 Sample lnkd_uuid values: {sample_lnkd_uuids}")
            print(f"🐛 Sample lnkd_uuid types: {[type(uuid) for uuid in sample_lnkd_uuids]}")
        
        # Step 3: Batch fetch all profiles at once
        # Handle data type mismatch: lnkd_uuid (int) vs search_id (string)
        lnkd_uuids_as_strings = [str(uuid) for uuid in lnkd_uuids]
        lnkd_uuids_as_ints = [int(uuid) if isinstance(uuid, str) and uuid.isdigit() else uuid for uuid in lnkd_uuids]
        
        # Query for both string and integer versions
        all_profiles = list(self.profiles_coll.find({
            "$or": [
                {"search_id": {"$in": lnkd_uuids_as_strings}},
                {"search_id": {"$in": lnkd_uuids_as_ints}}
            ]
                 }))
        print(f"📦 Retrieved {len(all_profiles)} total profiles")
        
        # Debug: Show breakdown of matches
        if lnkd_uuids:
            string_matches = list(self.profiles_coll.find({"search_id": {"$in": lnkd_uuids_as_strings}}))
            int_matches = list(self.profiles_coll.find({"search_id": {"$in": lnkd_uuids_as_ints}}))
            print(f"🐛 String matches: {len(string_matches)}, Int matches: {len(int_matches)}")
        
        # Debug: If no profiles found, check what search_id values exist in profiles collection
        if len(all_profiles) == 0 and lnkd_uuids:
            print("🐛 No profiles found. Checking sample search_id values in profiles collection...")
            sample_profiles = list(self.profiles_coll.find({}, {"search_id": 1}).limit(5))
            if sample_profiles:
                print(f"🐛 Sample search_id values from profiles: {[p.get('search_id') for p in sample_profiles]}")
                print(f"🐛 Sample search_id types: {[type(p.get('search_id')) for p in sample_profiles]}")
            else:
                print("🐛 No documents found in profiles collection")
            
            # Check if there are any profiles at all
            total_profiles_count = self.profiles_coll.count_documents({})
            print(f"🐛 Total documents in profiles collection: {total_profiles_count}")
        
        # Debug: Try a direct query with one sample lnkd_uuid
        if len(all_profiles) == 0 and lnkd_uuids:
            test_uuid = lnkd_uuids[0]
            test_profiles = list(self.profiles_coll.find({"search_id": test_uuid}))
            print(f"🐛 Direct query for search_id={test_uuid}: {len(test_profiles)} results")
            
            # Try with string conversion
            test_profiles_str = list(self.profiles_coll.find({"search_id": str(test_uuid)}))
            print(f"🐛 Direct query for search_id='{str(test_uuid)}': {len(test_profiles_str)} results")
            
            # Try with int conversion if it's a string
            if isinstance(test_uuid, str) and test_uuid.isdigit():
                test_profiles_int = list(self.profiles_coll.find({"search_id": int(test_uuid)}))
                print(f"🐛 Direct query for search_id={int(test_uuid)}: {len(test_profiles_int)} results")
            
            # Check if any of the lnkd_uuid values exist in profiles collection
            print(f"🐛 Checking if any lnkd_uuid values exist in profiles...")
            existing_search_ids = set()
            for profiles_doc in self.profiles_coll.find({}, {"search_id": 1}).limit(1000):
                existing_search_ids.add(str(profiles_doc.get("search_id")))
            
            matched_uuids = []
            for uuid in lnkd_uuids[:10]:  # Check first 10
                if str(uuid) in existing_search_ids:
                    matched_uuids.append(uuid)
            
            print(f"🐛 Found {len(matched_uuids)} matching lnkd_uuid values in profiles: {matched_uuids[:5]}")
        
        # Step 4: Group profiles by search_id
        profiles_by_uuid = {}
        for profile in all_profiles:
            search_id = profile.get("search_id")
            if search_id:
                if search_id not in profiles_by_uuid:
                    profiles_by_uuid[search_id] = []
                profiles_by_uuid[search_id].append(profile)
        
        # Step 5: Build the final result
        all_profile_maps = {}
        processed = 0
        
        for request in requests:
            request_id = str(request["_id"])
            lnkd_uuid = request.get("lnkd_uuid")
            
            # Get profiles for this uuid
            profiles_for_uuid = profiles_by_uuid.get(lnkd_uuid, [])
            profile_map = self._build_profile_map(lnkd_uuid, profiles_for_uuid)
            
            all_profile_maps[request_id] = {
                "request": request,
                "profile_map": profile_map
            }
            
            processed += 1
            # Show progress every 1000 requests
            if processed % 1000 == 0:
                print(f"⏳ Processed {processed}/{total_requests} requests...")
        
        print(f"✅ Completed: {len(all_profile_maps)} requests processed.")
        return all_profile_maps

    def _build_profile_map(self, lnkd_uuid: str, profiles: list) -> Dict[str, Any]:
        """
        Build profile map from a list of profiles, keyed by lnkd_uuid + uid
        """
        profile_map = {}
        for profile in profiles:
            uid = profile.get("uid")
            if not uid:
                continue
            key = f"{lnkd_uuid}_{uid}"
            profile_map[key] = profile

        return profile_map

    def get_completed_requests_with_profiles(self, target_batch: str = None):
        """
        Get all completed requests with their profiles for export
        
        Args:
            target_batch: Optional target batch to filter by (e.g., "target_12")
        """
        # Build the query filter
        query_filter = {
            "request.status": "complete",
            "$or": [
                {"request.is_dm_delivered": {"$exists": False}},
                {"request.is_dm_delivered": False}
            ]
        }
        
        # Add target batch filter if specified
        if target_batch:
            query_filter["tag"] = target_batch
        
        completed_requests = list(self.requests_coll.find(query_filter))
        print(f"✅ Completed: {len(completed_requests)} requests found.")
        result = []
        
        for req in completed_requests:
            lnkd_uuid = req.get("lnkd_uuid")
            if not lnkd_uuid:
                continue

            # Handle data type mismatch: lnkd_uuid (int) vs search_id (string)
            profiles = list(self.profiles_coll.find({
                "$or": [
                    {"search_id": str(lnkd_uuid), "review_status": "success"},
                    {"search_id": lnkd_uuid, "review_status": "success"}
                ]
            }))
            
            if profiles:
                result.append({
                    "request": req,
                    "profiles": profiles
                })
            print(f"✅ Completed: {len(result)} requests processed.")
        

        return result 
    
    # def mark_dm_delivered(self, domain: str):
    #     update = {
    #         "$set": {
    #             "request.status": "success",
    #             "request.is_dm_delivered": True,
    #             "updated_at": datetime.utcnow()
    #         }
    #     }
    #     result = self.db["request"].update_one({"domain": domain}, update)
    #     if result.modified_count:
    #         print(f"📬 Marked DM delivered for {domain}")
    #     else:
    #         print(f"⚠️ Failed to update DM delivery for {domain}")
