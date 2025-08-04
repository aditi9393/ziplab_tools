import os
import json
import zipfile
import re
from datetime import datetime

class ProfileExporter:
    def __init__(self, output_root="exports"):
        self.output_root = output_root

    @staticmethod
    def sanitize_filename(name):
        """
        Sanitize a string to be safe for use in filenames by removing or replacing
        problematic characters like /, \, :, *, ?, ", <, >, |
        """
        if not name:
            return "unnamed"
        
        # Replace problematic characters with underscores
        sanitized = re.sub(r'[/\\:*?"<>|]', '', name)
        
        # Replace multiple consecutive underscores with single underscore
        sanitized = re.sub(r'_+', '_', sanitized)
        
        # Remove leading and trailing underscores
        sanitized = sanitized.strip('_')
        
        # If empty after sanitization, return default
        if not sanitized:
            return "unnamed"
            
        return sanitized

    @staticmethod
    def is_valid_global_id(global_id):
        """
        Check if global_id is a valid alphanumeric string.
        Returns True if valid, False otherwise.
        """
        if not global_id:
            return False
        
        # Convert to string if it's not already
        try:
            global_id_str = str(global_id).strip()
        except:
            return False
        
        # Check if it's alphanumeric and not empty
        return global_id_str.isalnum() and len(global_id_str) > 0

    @staticmethod
    def normalize_miniprofile(mini):
        return {
            "name": mini.get("name", ""),
            "first_name": mini.get("first_name", "").lower() if mini.get("first_name", "") else "",
            "last_name": mini.get("last_name", "").lower() if mini.get("last_name", "") else "",
            "headline": mini.get("headline", ""),
            "connections": int(mini.get("connections", "0")) if mini.get("connections", "0") else 0,
            "followers": int(mini.get("followers", "0")) if mini.get("followers", "0") else 0,
            "summary": mini.get("summary", ""),
            "linkedinUrl": mini.get("linkedinUrl", ""),
            "location": mini.get("location", {})
        }

    def export(self, request: dict, profiles: list, leadership_maps: dict = None):
        # Validate global_id first
        raw_global_id = request.get("global_id", "")
        if not self.is_valid_global_id(raw_global_id):
            print(f"⚠️ Skipping export — invalid global_id '{raw_global_id}' for domain: {request.get('domain')}")
            return
        
        global_id = str(raw_global_id).strip()
        raw_company_name = request.get("company_name", "").strip()
        company_name = self.sanitize_filename(raw_company_name.replace(" ", "").lower())

        if not company_name:
            print(f"⚠️ Skipping export — missing company_name for domain: {request.get('domain')}")
            return

        date_str = datetime.utcnow().strftime("%Y%m%d")
        output_dir = os.path.join(self.output_root, date_str)
        os.makedirs(output_dir, exist_ok=True)

        filename = f"{date_str}_people_{global_id}_{company_name}.jsonl"
        output_path = os.path.join(output_dir, filename)

        # Get leadership profiles for this global_id
        leadership_profiles = []
        if leadership_maps and global_id in leadership_maps:
            leadership_profiles = leadership_maps[global_id]
            print(f"📋 Found {len(leadership_profiles)} leadership profiles for {global_id}")

        with open(output_path, "w", encoding="utf-8") as f:
            # Write existing profiles
            for p in profiles:
                validity = {
                    "is_valid": p.get("is_valid", False),
                    "reason": p.get("reason", "")
                }
      
                record = {
                    "url": p.get("url"),
                    "uid": p.get("uid"),
                    "miniprofile": self.normalize_miniprofile(p.get("miniprofile", {})),
                    "experience": p.get("experience", []),
                    "education": p.get("education", []),
                    "language": p.get("language", []),
                    "certification": p.get("certification", []),
                    "skill": p.get("skills", []),
                    "validity": validity,
                    "updated_at": self.safe_datetime(p.get("updated_at")),
                    "scraping_date": self.safe_datetime(p.get("job_updated_at")),
                    "zl_verified": p.get("is_verified", False),
                    "global_company_id": global_id,
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

            # Write leadership profiles
            for lp in leadership_profiles:
                validity = {
                    "is_valid": lp.get("validity", {}).get("is_valid", False),
                    "reason": lp.get("validity", {}).get("reason", "")
                }

                
                
                record = {
                    "url": lp.get("url"),
                    "uid": lp.get("uid"),
                    "website_url": lp.get("website_url", lp.get("url")),
                    "website_desi": lp.get("website_desi", ""),
                    "website_desc": lp.get("website_desc", ""),
                    "validity": validity,
                    "global_company_id": global_id,
                    "zl_verified": lp.get("zl_verified", False),
                    "miniprofile": lp.get("miniprofile", {}),
                    "scraping_date": self.safe_datetime(datetime.utcnow().isoformat())
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        total_profiles = len(profiles) + len(leadership_profiles)
        print(f"✅ Exported {total_profiles} profiles ({len(profiles)} existing + {len(leadership_profiles)} leadership) to {output_path}")
        return output_path

    @staticmethod
    def safe_datetime(dt):
        return dt.isoformat() if isinstance(dt, datetime) else dt

    def zip_latest_folder(self) -> str:
        """
        Zips the latest dated export folder and returns the zip file path.
        """
        date_str = datetime.utcnow().strftime("%Y%m%d")
        folder_path = os.path.join(self.output_root, date_str)
        zip_path = os.path.join(self.output_root, f"{date_str}.zip")

        if not os.path.isdir(folder_path):
            print(f"❌ Export folder not found: {folder_path}")
            return ""

        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for root, _, files in os.walk(folder_path):
                for file in files:
                    full_path = os.path.join(root, file)
                    arcname = os.path.relpath(full_path, folder_path)
                    zipf.write(full_path, arcname=arcname)

        print(f"📦 Created ZIP: {zip_path}")
        return zip_path


# Optional standalone test runner
if __name__ == "__main__":
    from mongo import DatabaseManager
    from argparse import ArgumentParser

    parser = ArgumentParser()
    parser.add_argument("--mongo_uri", type=str, default="mongodb://localhost:27017")
    parser.add_argument("--db_name", type=str, default="orgchartdb")
    parser.add_argument("--target_batch", type=str, default=None, help="Filter by specific target batch (e.g., target_12)")
    args = parser.parse_args()

    db_manager = DatabaseManager(args.mongo_uri, args.db_name)
    exporter = ProfileExporter()

    # Get completed requests with profiles using the db_manager
    completed_requests_data = db_manager.get_completed_requests_with_profiles(target_batch=args.target_batch)
    print(f"📊 Found {len(completed_requests_data)} completed requests.")

    for data in completed_requests_data:
        request = data["request"]
        profiles = data["profiles"]
        exporter.export(request, profiles, {})

    # Zip the output folder after exporting
    zip_path = exporter.zip_latest_folder()

    if zip_path:
        print(f"📤 Ready to upload or archive: {zip_path}")
    else:
        print("⚠️ No output to zip.")

    db_manager.close()
    print("✅ Standalone export + zip completed.")



