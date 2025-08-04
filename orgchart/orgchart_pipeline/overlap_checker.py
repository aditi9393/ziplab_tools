import json
import os
import re
from pymongo.collection import Collection
from fuzzywuzzy import fuzz

def clean_name(name):
    """Remove gender pronoun groups like (she/her), (he/him), (they/them)"""
    return re.sub(r'\s*\((she/her|he/him|they/them)\)', '', name, flags=re.IGNORECASE).strip()

class LeadershipMatcher:
    @staticmethod
    def match_and_update(domain: str, profile_map: dict, lnkd_coll: Collection, request_coll: Collection, leadership_coll: Collection, global_id: str = None):
        """
        Matches LinkedIn profiles to leadership data based on name similarity.
        Updates lnkd_profiles with is_valid and reason. Updates request if leadership info is missing.
        Returns a map of global_id to remaining leadership profiles.
        """

        # Fetch leadership record
        leadership_doc = leadership_coll.find_one({"company_domain": domain})
        if not leadership_doc or not leadership_doc.get("gemini_api_response_parsed"):
            print(f"No leadership info for domain: {domain}")
            return {}

        leadership_profiles = leadership_doc["gemini_api_response_parsed"]
        matched_any = False
        matched_leaders = set()  # Track which leadership profiles matched

        # First pass: Find matches and update existing profiles
        for profile_key, lnkd_profile in profile_map.items():
            lnkd_name = ((lnkd_profile.get("miniprofile") or {}).get("name") or "").strip()
            if not lnkd_name:
                continue

            # Skip if present != True in any experience
            experiences = lnkd_profile.get("experience", [])
            has_present_job = any(
                exp.get("duration", {}).get("present") is True
                for exp in experiences
            )
            if not has_present_job:
                print(f"Skipping {lnkd_name} - no current job (present != True)")
                continue

            for leader in leadership_profiles:
                leader_name = leader.get("name", "").strip()
                if not leader_name:
                    continue

                similarity = fuzz.token_set_ratio(clean_name(lnkd_name).lower(), clean_name(leader_name).lower())
                if similarity >= 90:
                    lnkd_coll.update_one(
                        {"uid": lnkd_profile["uid"], "search_id": lnkd_profile["search_id"]},
                        {"$set": {
                            "is_manualcheck" : False,
                            "is_valid": True,
                            "reason": "verified from website - CXO",
                            "review_status": "success"
                        }}
                    )
                    matched_any = True
                    matched_leaders.add(leader_name.lower())  # Track matched leader
                    print(f"Matched: {lnkd_name} -> {leader_name}")
                    break  # match found for this profile

        # Second pass: Mark unmatched profiles as invalid
        for profile_key, lnkd_profile in profile_map.items():
            if "is_valid" not in lnkd_profile:
                lnkd_profile["is_valid"] = False
                lnkd_profile["reason"] = "no leadership match"
                lnkd_coll.update_one(
                    {"uid": lnkd_profile["uid"], "search_id": lnkd_profile["search_id"]},
                    {"$set": {
                        "is_valid": False,
                        "reason": "no leadership match"
                    }}
                )

        # If overlap found and global_id provided, collect remaining leadership profiles
        leadership_map = {}
        
        if matched_any and global_id:
            remaining_profiles = []
            forbidden_domains = ['wiki', 'craft.co', 'theorg.co']
            
            for leader in leadership_profiles:
                leader_name = leader.get("name", "").strip()
                leader_url = leader.get("source_1_url", "").strip()
                
                # Try alternative URL fields if first one is empty
                if not leader_url or 'vertexai' in leader_url.lower():
                    leader_url = leader.get("source_1_url_resolved", "").strip()
                if not leader_url:
                    leader_url = leader.get("source_2_url", "").strip()
                if not leader_url or 'vertexai' in leader_url.lower():
                    leader_url = leader.get("source_2_url_resolved", "").strip()
            
                
                leader_designation = leader.get("designation", "").strip()
                if not leader_designation:
                    leader_designation = leader.get("job_title", "").strip()
                
                leader_description = leader.get("description", "").strip()
                if not leader_description:
                    leader_description = leader.get("findings_and_challenges", "").strip()
                
                # Skip if this leader was already matched
                if leader_name.lower() in matched_leaders:
                    continue
                
                # Skip if name is empty
                if not leader_name:
                    continue
                
                # Skip if URL is empty, about:blank, or contains forbidden domains
                if not leader_url or leader_url.lower() == 'about:blank' or any(fd in leader_url for fd in forbidden_domains):
                    continue
                
                # Create new leadership profile record
                new_uid = f"{'_'.join(leader_name.split())}_{global_id}"
                new_profile = {
                    "url": leader_url,
                    "uid": new_uid,
                    "miniprofile": {"name": leader_name},
                    "validity": {"is_valid": True, "reason": "verified from website - CXO"},
                    "updated_at": None,
                    "scraping_date": None,
                    "zl_verified": False,
                    "global_company_id": global_id,
                    "website_url": leader_url,
                    "website_desi": leader_designation,
                    "website_desc": leader_description,
                    "company_domain": domain
                }
                remaining_profiles.append(new_profile)
                print(f"Added remaining leadership profile: {leader_name}")
            
            # Add to leadership map if there are remaining profiles
            if remaining_profiles:
                leadership_map[global_id] = remaining_profiles
                print(f"Created leadership map for {global_id} with {len(remaining_profiles)} remaining profiles")

        return leadership_map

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
    matched_requests = 0
    
    for request_id, data in all_data.items():
        request = data["request"]
        profile_map = data["profile_map"]
        
        if profile_map:
            requests_with_profiles += 1
            if requests_with_profiles <= 3:  # Show first 3 examples
                print(f"Request {request.get('domain')} has {len(profile_map)} profiles")
        else:
            requests_without_profiles += 1
            if requests_without_profiles <= 3:  # Show first 3 examples
                print(f"Request {request.get('domain')} has no profiles")

        # Perform overlap checking and matching
        leadership_map = LeadershipMatcher.match_and_update(
            request.get('domain'), 
            profile_map, 
            collections['profiles'],
            collections['requests'],
            collections['leadership'],
            request.get('global_id') # Pass global_id from request
        )

        if leadership_map:
            matched_requests += 1
            print(f"Leadership matching complete for {request.get('domain')}")
            print(f"📋 Leadership map output: {leadership_map}")
        else:
            print(f"Leadership matching incomplete for {request.get('domain')}")
    
    print(f"Final Summary: {requests_with_profiles} requests with profiles, {requests_without_profiles} without profiles")
    print(f"Leadership matching: {matched_requests} requests processed successfully")
    
    db_manager.close()
