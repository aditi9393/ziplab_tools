import os
import re
from datetime import datetime
from pymongo import MongoClient, UpdateOne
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

    def get_qc_done_links_and_tabs(self):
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
                idx_link = header.index("file_link")
                idx_file = header.index("file_name")
            except ValueError as e:
                print(f"Missing column: {e}")
                return []

            links = []
            for row in data_rows:
                if len(row) <= max(idx_qc, idx_link, idx_file):
                    continue
                if str(row[idx_qc]).strip().lower() in ("true", "yes", "1"):
                    links.append({
                        "file_link": row[idx_link],
                        "tab_name": row[idx_file].strip()
                    })
            return links

        except Exception as e:
            print(f"Error reading sheet: {e}")
            return []

    @staticmethod
    def extract_sheet_id_from_url(url):
        match = re.search(r"/d/([a-zA-Z0-9-_]+)", url)
        return match.group(1) if match else None


class ReviewUpdater:
    def __init__(self, sheets_service, mongo_uri, db_name, collection_name):
        self.sheets_service = sheets_service
        self.client = MongoClient(mongo_uri)
        self.collection = self.client[db_name][collection_name]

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
            return

        header = [h.strip().lower() for h in rows[0]]
        try:

            idx_key = header.index("mapped_key")
            idx_uid = header.index("memberidentity")     
            idx_valid = header.index("is_valid")
            idx_reason = header.index("reason")

        except ValueError as e:
            print(f"Missing required column in sheet {sheet_id} ({tab_name}): {e}")
            return

        # Step 1: Set is_valid and reason
        ops = []
        for row in rows[1:]:
            if len(row) <= max(idx_key, idx_uid, idx_valid, idx_reason):
                continue
            search_id = row[idx_key].strip()
            uid = row[idx_uid].strip()
            is_valid = row[idx_valid].strip().lower()
            reason = row[idx_reason].strip()
            is_valid_bool = is_valid in ("true", "yes", "1")

            ops.append(UpdateOne(
                {"search_id": search_id, "uid": uid, "review_status": {"$ne": "success"}},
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
                {"search_id": search_id, "uid": uid, "review_status": {"$ne": "success"}},
                {"$set": {
                    "review_status": "success",
                    "updated_at": datetime.utcnow()
                }}
            ))

        if final_ops:
            result2 = self.collection.bulk_write(final_ops)
            print(f"Step 2: Issued {len(final_ops)} updates")
            print(f"Matched: {result2.matched_count}, Modified: {result2.modified_count}")


if __name__ == "__main__":
    SPREADSHEET_ID = "1TnTeQyukdaApm4WBBJHahEwZ-EVZzKMWCcDuwAuKDlc"
    MONGO_URI = "mongodb://localhost:27017"
    DB_NAME = "orgchartdb"
    COLLECTION_NAME = "lnkd_profiles"

    reader = MasterSheetReader(spreadsheet_id=SPREADSHEET_ID)
    updater = ReviewUpdater(reader.sheets_service, MONGO_URI, DB_NAME, COLLECTION_NAME)

    entries = reader.get_qc_done_links_and_tabs()

    for entry in entries:
        sheet_id = reader.extract_sheet_id_from_url(entry["file_link"])
        tab_name = entry["tab_name"]
        if sheet_id:
            print(f"\n📄 Processing: {entry['file_link']} (Tab: {tab_name})")
            updater.update_from_review_sheet(sheet_id, tab_name)
