from typing import Dict, Any

class ProfileFetcher:
    def __init__(self, requests_coll, profiles_coll, leadership_coll):
        """
        Initialize with MongoDB collections passed from main
        """
        self.requests_coll = requests_coll
        self.profiles_coll = profiles_coll
        self.leadership_coll = leadership_coll

    def build_profile_map(self, lnkd_uuid: str, profiles: list) -> Dict[str, Any]:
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

    def fetch_profiles_by_uuid(self, lnkd_uuid: str) -> Dict[str, Any]:
        """
        Fetch profiles where search_id == lnkd_uuid and return a map keyed by lnkd_uuid + uid
        """
        query = {"search_id": lnkd_uuid}
        profiles = list(self.profiles_coll.find(query))
        return self.build_profile_map(lnkd_uuid, profiles)


if __name__ == "__main__":
    from mongo import DatabaseManager
    from argparse import ArgumentParser
    
    parser = ArgumentParser()
    parser.add_argument("--mongo_uri", type=str, default="mongodb://localhost:27017")
    parser.add_argument("--db_name", type=str, default="orgchartdb")
    parser.add_argument("--target_batch", type=str, default=None, help="Filter by specific target batch (e.g., target_12)")
    args = parser.parse_args()
    
    db_manager = DatabaseManager(args.mongo_uri, args.db_name)
    collections = db_manager.get_collections()
    
    fetcher = ProfileFetcher(
        collections['requests'],
        collections['profiles'], 
        collections['leadership']
    )
    
    # Example: Get all requests data using the db_manager
    all_data = fetcher.fetch_profiles_by_uuid(args.target_batch)

    # Example: print a sample
    for request_id, data in all_data.items():
        if len(data['profile_map']) == 1:
            print(f"{request_id}: {len(data['profile_map'])} profiles")
            break 
        
    db_manager.close() 
        