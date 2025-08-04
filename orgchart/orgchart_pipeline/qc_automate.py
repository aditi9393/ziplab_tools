import os
import re
from datetime import datetime
from pymongo import UpdateOne
from googleapiclient.discovery import build
from pydrive.auth import GoogleAuth


class MasterSheetReader:
    def __init__(self, spreadsheet_id, sheet_range="Raw Files!A:I"):
        self.spreadsheet_id = spreadsheet_id
        self.sheet_range = sheet_range

        script_dir = os.path.dirname(os.path.abspath(__file__))
        config_dir = os.path.join(script_dir, '..', '..', 'config')
        self.g_creds_dir = os.path.join(config_dir, 'g_drive_creds')

        self.client_secrets_path = os.path.join(self.g_creds_dir, "client_secrets.json")
        self.credentials_path = os.path.join(self.g_creds_dir, "credentials.json")

        self.gauth = self.authenticate()
        self.sheets_service = self._get_sheets_service()

    def authenticate(self):
        gauth = GoogleAuth()

        if not os.path.exists(self.client_secrets_path):
            raise FileNotFoundError(f"Missing client_secrets.json at {self.client_secrets_path}")

        gauth.DEFAULT_SETTINGS['client_config_file'] = self.client_secrets_path
        gauth.settings['oauth_scope'] = [
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/spreadsheets"
        ]
        gauth.LoadClientConfigFile(self.client_secrets_path)

        if os.path.exists(self.credentials_path):
            gauth.LoadCredentialsFile(self.credentials_path)
            if gauth.access_token_expired:
                print("Access token expired. Refreshing...")
                gauth.Refresh()
            else:
                print("Using existing credentials.")
        else:
            print("Authorizing via browser...")
            gauth.LocalWebserverAuth()

        os.makedirs(os.path.dirname(self.credentials_path), exist_ok=True)
        gauth.SaveCredentialsFile(self.credentials_path)
        return gauth

    def _get_sheets_service(self):
        if self.gauth and self.gauth.credentials:
            return build('sheets', 'v4', credentials=self.gauth.credentials)
        else:
            raise RuntimeError("Missing valid credentials for Sheets API.")

    def get_qc_done_links_and_tabs(self, target_batch=None):
        try:
            result = self.sheets_service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=self.sheet_range
            ).execute()

            rows = result.get("values", [])
            if not rows or len(rows) < 2:
                print("No data in sheet.")
                return []

            header = [h.strip().lower() for h in rows[0]]
            data_rows = rows[1:]

            try:
                idx_qc = header.index("is_qc_check_done")
                idx_validated = header.index("is_validated")
                idx_link = header.index("file_link")
                idx_file = header.index("file_name")
                idx_tag = header.index("tag_name")
                idx_processed = header.index("is_processed")
            except ValueError as e:
                print(f"Missing column: {e}")
                return []

            links = []
            for i, row in enumerate(data_rows):
                if len(row) <= max(idx_qc, idx_link, idx_file, idx_tag, idx_processed):
                    continue
                
                # Check if QC is done and validated
                is_qc_done = str(row[idx_qc]).strip().lower() in ("true", "yes", "1")
                is_validated = str(row[idx_validated]).strip().lower() in ("true", "yes", "1")
                
                # Skip if already processed
                is_processed = str(row[idx_processed]).strip().lower() in ("true", "yes", "1")
                if is_processed:
                    continue
                
                # Filter by target batch if specified
                if target_batch:
                    tag_name = row[idx_tag].strip()
                    # Check if tag_name starts with the target batch (e.g., "Target_12" matches "Target_12.3")
                    if not tag_name.startswith(target_batch):
                        continue
                    print(f"🎯 Found matching batch: {tag_name} for target {target_batch}")
                
                if is_qc_done and is_validated:
                    links.append({
                        "file_link": row[idx_link],
                        "tab_name": row[idx_file].strip(),
                        "row_index": i + 2,  # +2 because data starts from row 2 (0-indexed + 1 for header)
                        "tag_name": row[idx_tag].strip()
                    })
            
            if target_batch:
                print(f"📊 Found {len(links)} QC-ready files for target batch '{target_batch}'")
            else:
                print(f"📊 Found {len(links)} QC-ready files")
                
            return links

        except Exception as e:
            print(f"Error reading sheet: {e}")
            return []

    def update_processed_status(self, row_index, file_name):
        """
        Update the master sheet to mark a row as processed
        """
        try:
            # Get current date in DD-MM-YYYY format
            current_date = datetime.now().strftime("%d-%m-%Y")
            
            # First, get the current sheet structure to find the right columns
            result = self.sheets_service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=self.sheet_range
            ).execute()
            
            rows = result.get("values", [])
            if not rows:
                print("No data in sheet.")
                return False
                
            header = [h.strip().lower() for h in rows[0]]
            
            # Find the columns for is_processed and processed_date
            try:
                idx_processed = header.index("is_processed")
                idx_processed_date = header.index("processed_date")
            except ValueError:
                print("Missing is_processed or processed_date columns in master sheet")
                return False
            
            # Convert column indices to letter format
            def num_to_col_letter(n):
                result = ""
                while n > 0:
                    n -= 1
                    result = chr(n % 26 + ord('A')) + result
                    n //= 26
                return result
            
            processed_col = num_to_col_letter(idx_processed + 1)
            date_col = num_to_col_letter(idx_processed_date + 1)
            
            # Update the specific cells
            updates = [
                {
                    'range': f'Raw Files!{processed_col}{row_index}',
                    'values': [['TRUE']]
                },
                {
                    'range': f'Raw Files!{date_col}{row_index}',
                    'values': [[current_date]]
                }
            ]
            
            # Batch update
            body = {
                'valueInputOption': 'USER_ENTERED',
                'data': updates
            }
            
            self.sheets_service.spreadsheets().values().batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body=body
            ).execute()
            
            print(f"✅ Updated master sheet for '{file_name}' - is_processed: TRUE, processed_date: {current_date}")
            return True
            
        except Exception as e:
            print(f"Error updating processed status for '{file_name}': {e}")
            return False

    @staticmethod
    def extract_sheet_id_from_url(url):
        match = re.search(r"/d/([a-zA-Z0-9-_]+)", url)
        return match.group(1) if match else None


class ReviewUpdater:
    def __init__(self, sheets_service, profiles_collection):
        """
        Initialize with Google Sheets service and MongoDB collection passed from main
        """
        self.sheets_service = sheets_service
        self.collection = profiles_collection

    def get_sheet_values(self, sheet_id, range_str):
        try:
            result = self.sheets_service.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=range_str
            ).execute()
            return result.get("values", [])
        except Exception as e:
            print(f"Failed to read sheet {sheet_id} [{range_str}]: {e}")
            return []

    def update_from_review_sheet(self, sheet_id, tab_name):
        range_str = f"{tab_name}"  # reads full grid with headers
        rows = self.get_sheet_values(sheet_id, range_str)
        if not rows or len(rows) < 2:
            print(f"No data in sheet {sheet_id} / tab '{tab_name}'.")
            return False

        header = [h.strip().lower() for h in rows[0]]
        try:

            idx_key = header.index("mapped_key")
            # Check for either member_identity or memberIdentity
            if "member_identity" in header:
                idx_uid = header.index("member_identity")
            elif "memberidentity" in header:
                idx_uid = header.index("memberidentity")
            else:
                raise ValueError("member_identity or memberIdentity column not found")
            idx_valid = header.index("is_valid")
            idx_reason = header.index("reason")

        except ValueError as e:
            print(f"Missing required column in sheet {sheet_id} ({tab_name}): {e}")
            return False

        # Step 1: Set is_valid and reason
        ops = []
        for row in rows[1:]:
            if len(row) <= max(idx_key, idx_uid, idx_valid, idx_reason):
                continue
            search_id = row[idx_key].strip()
            uid = row[idx_uid].strip()
            is_valid = row[idx_valid].strip().lower()
            reason = row[idx_reason].strip()
            is_valid_bool = is_valid in ("true", "yes", "1", "valid")

            # checking if record has manualcheck = true and review_status != success
            ops.append(UpdateOne(
                {"search_id": search_id, "uid": uid, "is_manualcheck": True, "review_status": {"$ne": "success"}},
                {"$set": {
                    "is_valid": is_valid_bool,
                    "reason": reason
                }}
            ))

        if ops:
            result = self.collection.bulk_write(ops)
            print(f"Step 1: Issued {len(ops)} updates")
            print(f"Matched: {result.matched_count}, Modified: {result.modified_count}")


        # Step 2: Set review_status and updated_at
        final_ops = []
        for row in rows[1:]:
            if len(row) <= max(idx_key, idx_uid): continue
            search_id = row[idx_key].strip()
            uid = row[idx_uid].strip()
            final_ops.append(UpdateOne(
                {"search_id": search_id, "uid": uid, "is_manualcheck": True, "review_status": {"$ne": "success"}},
                {"$set": {
                    "review_status": "success",
                    "updated_at": datetime.utcnow()
                }}
            ))

        if final_ops:
            result2 = self.collection.bulk_write(final_ops)
            print(f"Step 2: Issued {len(final_ops)} updates")
            print(f"Matched: {result2.matched_count}, Modified: {result2.modified_count}")
            
            # Return True if any records were successfully updated
            return result2.modified_count > 0
        
        return False


if __name__ == "__main__":
    from mongo import DatabaseManager
    from argparse import ArgumentParser
    
    parser = ArgumentParser()
    parser.add_argument("--mongo_uri", type=str, default="mongodb://localhost:27017")
    parser.add_argument("--db_name", type=str, default="orgchartdb")
    parser.add_argument("--target_batch", type=str, default=None, help="Filter by specific target batch (e.g., target_12)")
    parser.add_argument("--spreadsheet_id", type=str, default="1TnTeQyukdaApm4WBBJHahEwZ-EVZzKMWCcDuwAuKDlc", help="Google Sheets spreadsheet ID")
    args = parser.parse_args()
    
    db_manager = DatabaseManager(args.mongo_uri, args.db_name)
    collections = db_manager.get_collections()

    reader = MasterSheetReader(spreadsheet_id=args.spreadsheet_id)
    updater = ReviewUpdater(reader.sheets_service, collections['profiles'])

    entries = reader.get_qc_done_links_and_tabs(target_batch=args.target_batch)

    for entry in entries:
        sheet_id = reader.extract_sheet_id_from_url(entry["file_link"])
        tab_name = entry["tab_name"]
        tag_name = entry.get("tag_name", "")
        row_index = entry["row_index"]
        
        if sheet_id:
            print(f"\n📄 Processing: {entry['file_link']} (Tab: {tab_name}, Tag: {tag_name})")
            
            # Update MongoDB records
            success = updater.update_from_review_sheet(sheet_id, tab_name)
            
            # If MongoDB update was successful, update the master sheet
            if success:
                reader.update_processed_status(row_index, tab_name)
            else:
                print(f"❌ Skipping master sheet update for '{tab_name}' - no MongoDB records were updated")
    
    db_manager.close()
