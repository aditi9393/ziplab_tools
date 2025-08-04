from pymongo.collection import Collection
from datetime import datetime

class ReviewChecker:
    @staticmethod
    def check_and_update(profile_map: dict, request: dict, request_coll: Collection) -> bool:
        """
        Checks if all profiles in the profile_map have review_status == 'success'.
        If any are pending, sets request['status'] and request['message'],
        and updates the request document in the DB using 'domain' as key.
        Only updates if there's no request object, no values, or if status/reason has changed.

        Args:
            profile_map (dict): Map of profiles
            request (dict): The request document (must include domain)
            request_coll (Collection): The MongoDB request collection

        Returns:
            bool: True if all profiles are reviewed, False otherwise.
        """
        total = len(profile_map)
        reviewed = sum(1 for p in profile_map.values() if p.get("review_status") == "success")
        domain = request.get("domain")
        
        # Get existing request values
        existing_request = request.get("request", {})
        existing_status = existing_request.get("status")
        existing_reason = existing_request.get("reason")
        
        # Determine what the new status and message should be
        if total == 0:
            # No profiles found
            new_status = "pending"
            new_message = "no matching profiles found"
            should_return = False
        elif reviewed < total:
            # Some profiles found but not all reviewed
            new_status = "pending"
            new_message = f"review pending {total - reviewed}/{total} left"
            should_return = False
        else:
            # All profiles reviewed successfully
            new_status = "complete"
            new_message = f"all {total} profiles reviewed successfully"
            should_return = True
        
        # Update local request object
        request["status"] = new_status
        request["message"] = new_message
        
        # Check if we need to update the database
        needs_update = (
            not existing_request or  # No request object exists
            existing_status is None or existing_status == "" or  # No status value
            existing_reason is None or existing_reason == "" or  # No reason value
            existing_status != new_status or  # Status has changed
            existing_reason != new_message    # Reason has changed
        )
        
        if needs_update and domain:
            request_coll.update_one(
                {"domain": domain},
                {"$set": {
                    "request": {
                        "status": new_status,
                        "reason": new_message
                    },
                    "updated_at": datetime.utcnow()
                }}
            )
            if total == 0:
                print(f"⏸️ Request [{domain}] no profiles found: {new_message}")
            elif reviewed < total:
                print(f"⏸️ Request [{domain}] review incomplete: {new_message}")
            else:
                print(f"✅ Request [{domain}] review complete: {new_message}")
        elif not needs_update and domain:
            print(f"⏭️ Request [{domain}] status unchanged, no update needed")
        elif not domain:
            print(f"⚠️ Request missing domain, cannot update in DB.")
        
        return should_return


if __name__ == "__main__":
    from mongo import DatabaseManager
    from mapper import ProfileFetcher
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
    
    all_data = db_manager.fetch_all_requests_with_profiles(target_batch=args.target_batch)
    
    # Instead of printing all_data, print a summary
    print(f"📊 Summary: {len(all_data)} total requests fetched")
    
    # Show a few examples with data
    requests_with_profiles = 0
    requests_without_profiles = 0
    
    for request_id, data in all_data.items():
        request = data["request"]
        profile_map = data["profile_map"]
        
        if profile_map:
            requests_with_profiles += 1
            if requests_with_profiles <= 3:  # Show first 3 examples
                print(f"✅ Request {request.get('domain')} has {len(profile_map)} profiles")
        else:
            requests_without_profiles += 1
            if requests_without_profiles <= 3:  # Show first 3 examples
                print(f"❌ Request {request.get('domain')} has no profiles")

        if not ReviewChecker.check_and_update(profile_map, request, collections['requests']):
            continue

        print(f"🟢 Review complete for {request.get('domain')} — proceeding")
    
    print(f"📈 Final Summary: {requests_with_profiles} requests with profiles, {requests_without_profiles} without profiles")
    
    db_manager.close()