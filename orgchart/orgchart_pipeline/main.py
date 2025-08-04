# python main.py --mongo_uri mongodb://localhost:27017 --db_name orgchartdb --is_prod False
# python main.py --mongo_uri mongodb://localhost:27017 --db_name orgchartdb 
# python main.py --mongo_uri mongodb://localhost:27017 --db_name orgchartdb --target_batch 12
# python main.py --mongo_uri mongodb://erfolks:27020/ --db_name orgchartdb --is_prod True


from mongo import DatabaseManager
from mapper import ProfileFetcher
from review_checker import ReviewChecker
from overlap_checker import LeadershipMatcher
from qc_automate import MasterSheetReader, ReviewUpdater
from output_parser import ProfileExporter
from slack_uploader import SlackZipUploader
from dotenv import load_dotenv
from argparse import ArgumentParser

import os

load_dotenv('../../config/.env')
SLACK_TOKEN = os.getenv('SLACK_TOKEN')

if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--mongo_uri", type=str, default="mongodb://localhost:27017")
    parser.add_argument("--db_name", type=str, default="orgchartdb")
    parser.add_argument("--is_prod", type=bool, default=False)
    parser.add_argument("--target_batch", type=int, default=None, help="Filter by specific target batch (e.g., 12)")
    args = parser.parse_args()
    # Initialize database and collections

    db_manager = DatabaseManager(args.mongo_uri, args.db_name)
    collections = db_manager.get_collections()

    test_SPREADSHEET_ID = "1TnTeQyukdaApm4WBBJHahEwZ-EVZzKMWCcDuwAuKDlc"    # test
    prod_SPREADSHEET_ID = "1Y0nCDAGPIiRFAyxd3Y4W5pdszJLWGrj--nONScGODAA"    # prod
    
    test_SLACK_CHANNEL = "C08PMES6JFJ" # test
    prod_SLACK_CHANNEL = "C0964AT7QP5" # prod

    SPREADSHEET_ID = prod_SPREADSHEET_ID if args.is_prod else test_SPREADSHEET_ID
    SLACK_CHANNEL = prod_SLACK_CHANNEL if args.is_prod else test_SLACK_CHANNEL

    target_batch = f"Target_{args.target_batch}" if args.target_batch else None

    # Step 1: QC Automation (Run first to get latest profile updates)
    print("🔄 Running QC sync from Google Sheets...")
    reader = MasterSheetReader(spreadsheet_id=SPREADSHEET_ID)
    updater = ReviewUpdater(reader.sheets_service, collections['profiles'])

    for entry in reader.get_qc_done_links_and_tabs(target_batch=target_batch):
        sheet_id = reader.extract_sheet_id_from_url(entry["file_link"])
        tab_name = entry["tab_name"]
        tag_name = entry.get("tag_name", "")
        row_index = entry["row_index"]
        if sheet_id:
            print(f"\n📄 QC Sync: {entry['file_link']} (Tab: {tab_name}, Tag: {tag_name})")
            success = updater.update_from_review_sheet(sheet_id, tab_name)

            # If MongoDB update was successful, update the master sheet
            if success:
                reader.update_processed_status(row_index, tab_name)
            else:
                print(f"❌ Skipping master sheet update for '{tab_name}' - no MongoDB records were updated")

    print("\n✅ QC update step complete. Profile database updated with latest changes.\n")

    # Step 2: Fetch profiles
    fetcher = ProfileFetcher(
        collections['requests'],
        collections['profiles'], 
        collections['leadership']
    )

    # Get all requests first
    print("🔄 Fetching all requests...")
    query_filter = {
        "lnkd_uuid": {"$exists": True, "$ne": None},
        "$or": [
            {"request.is_dm_delivered": {"$exists": False}},
            {"request.is_dm_delivered": False}
        ]
    }
    
    if target_batch:
        query_filter["tag"] = target_batch.lower()
        print(f"🎯 Filtering by target batch: {target_batch.lower()}")
    
    requests = list(collections['requests'].find(query_filter))
    print(f"📊 Found {len(requests)} requests with lnkd_uuid")
    
    # Process each request individually using ProfileFetcher
    all_data = {}
    processed = 0
    
    for request in requests:
        request_id = str(request["_id"])
        lnkd_uuid = request.get("lnkd_uuid")
        
        if lnkd_uuid:
            # Get profiles for this specific lnkd_uuid
            profiles = list(collections['profiles'].find({
                "$or": [
                    {"search_id": str(lnkd_uuid)},
                    {"search_id": lnkd_uuid}
                ]
            }))
            
            # Build profile map
            profile_map = {}
            for profile in profiles:
                uid = profile.get("uid")
                if uid:
                    key = f"{lnkd_uuid}_{uid}"
                    profile_map[key] = profile
            
            all_data[request_id] = {
                "request": request,
                "profile_map": profile_map
            }
        
        processed += 1
        if processed % 1000 == 0:
            print(f"⏳ Processed {processed}/{len(requests)} requests...")
    
    print(f"✅ Completed: {len(all_data)} requests processed.")

    batch_info = f" for batch '{args.target_batch}'" if args.target_batch else ""
    print(f"\n📊 Summary: {len(all_data)} total requests fetched{batch_info}\n")

    reviewed_requests = []
    requests_with_profiles = 0
    requests_without_profiles = 0

    # Step 3: Review Check
    for request_id, data in all_data.items():
        request = data["request"]
        profile_map = data["profile_map"]
        domain = request.get("domain")

        if profile_map:
            requests_with_profiles += 1
            if requests_with_profiles <= 3:
                print(f"✅ Request {domain} has {len(profile_map)} profiles")
        else:
            requests_without_profiles += 1
            if requests_without_profiles <= 3:
                print(f"❌ Request {domain} has no profiles")

        if ReviewChecker.check_and_update(profile_map, request, collections['requests']):
            reviewed_requests.append((request_id, data))
            print(f"🟢 Review complete for {domain} — proceeding\n")

    print(f"\n📈 Final Summary after Review:")
    print(f"✔️ {requests_with_profiles} with profiles")
    print(f"❌ {requests_without_profiles} without profiles")
    print(f"🟢 {len(reviewed_requests)} passed review check\n")

    # Step 4: Leadership Matching
    matched_requests = 0
    all_leadership_maps = {}
    
    for request_id, data in reviewed_requests:
        request = data["request"]
        profile_map = data["profile_map"]
        domain = request.get("domain")
        global_id = request.get("global_id")

        leadership_map = LeadershipMatcher.match_and_update(
            domain,
            profile_map,
            collections['profiles'],
            collections['requests'],
            collections['leadership'],
            global_id
        )
        
        if leadership_map:
            matched_requests += 1
            # Merge leadership maps
            all_leadership_maps.update(leadership_map)
            print(f"✅ Leadership matched for {domain}")
        else:
            print(f"⚠️ No leadership match for {domain}")

    print(f"\n🎯 Leadership matching: {matched_requests}/{len(reviewed_requests)} reviewed requests")
    print(f"📊 Collected leadership profiles for {len(all_leadership_maps)} global_ids\n")

    # Step 5: Export JSONL files
    print("\n📦 Exporting completed requests...")
    exporter = ProfileExporter()
    completed_requests_data = db_manager.get_completed_requests_with_profiles(target_batch=target_batch.lower() if target_batch else None)

    for data in completed_requests_data:
        request = data["request"]
        profiles = data["profiles"]
        exporter.export(request, profiles, all_leadership_maps)

    print(f"\n✅ Exported {len(completed_requests_data)} completed requests")

    # Step 6: Zip and send to Slack
    zip_path = exporter.zip_latest_folder()
    if zip_path:
        print(f"📤 Uploading to Slack: {zip_path}")
        slack_uploader = SlackZipUploader(slack_token=SLACK_TOKEN, channel=SLACK_CHANNEL)
        slack_uploader.send_zip(zip_path)

        # Step 7: Update each request record
        for data in completed_requests_data:
            domain = data["request"].get("domain")
            
    else:
        print("⚠️ No ZIP file created; skipping Slack upload.")

    # Close DB connection
    db_manager.close()
    print("\n🎉 Pipeline completed successfully!")
