# python command 
# python drive_uploader.py --parent_folder Target_6 --version 4

import os
import glob
import csv
import re
from datetime import datetime
from pydrive.auth import GoogleAuth
from pydrive.drive import GoogleDrive
from googleapiclient.discovery import build

class DriveUploader:
    def __init__(self, spreadsheet_id=None):
         
        script_dir = os.path.dirname(os.path.abspath(__file__))
        config_dir = os.path.join(script_dir, '..', '..', 'config')
        self.g_creds_dir = os.path.join(config_dir, 'g_drive_creds')

        if not os.path.exists(self.g_creds_dir):
            raise FileNotFoundError(f"g_drive_creds folder not found at expected location: {self.g_creds_dir}")

        self.client_secrets_path = os.path.join(self.g_creds_dir, "client_secrets.json")
        self.credentials_path = os.path.join(self.g_creds_dir, "credentials.json")
        
        self.gauth = None
        self.authenticate()

        self.spreadsheet_id = spreadsheet_id
        self.sheets_service = self._get_sheets_service() if spreadsheet_id else None


    def authenticate(self):
        gauth = GoogleAuth()
        if not os.path.exists(self.client_secrets_path):
            raise FileNotFoundError(
                f"Client secrets file not found. Attempted path: {self.client_secrets_path}. "
                f"Ensure 'g_drive_creds/client_secrets.json' is correctly located relative to your project or script."
            )
        
        gauth.DEFAULT_SETTINGS['client_config_file'] = self.client_secrets_path
        gauth.settings['oauth_scope'] = [
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/spreadsheets"
        ]
        gauth.LoadClientConfigFile(self.client_secrets_path)

        if os.path.exists(self.credentials_path):
            gauth.LoadCredentialsFile(self.credentials_path)
            if gauth.access_token_expired:
                print("Access token expired, refreshing...")
                try:
                    gauth.Refresh()
                except Exception as e:
                    print(f"Failed to refresh token: {e}. Need to re-authorize.")
                    gauth.LocalWebserverAuth()
            else:
                print("Reusing saved credentials.")
        else:
            print(f"Credentials file not found at {self.credentials_path}.")
            print("Authorizing for the first time or new credentials needed — opening browser.")
            gauth.LocalWebserverAuth()

        try:
            os.makedirs(os.path.dirname(self.credentials_path), exist_ok=True) # Ensure directory exists
            gauth.SaveCredentialsFile(self.credentials_path)
            print(f"Credentials saved to {self.credentials_path}")
        except Exception as e:
            print(f"Error saving credentials to {self.credentials_path}: {e}")
            print("Ensure the target directory for credentials exists and is writable.")

        self.drive = GoogleDrive(gauth)
        self.gauth = gauth


    def _get_sheets_service(self):
        if not self.spreadsheet_id:
            return None
        if self.gauth and self.gauth.credentials:
            print("Using credentials from authenticated GoogleAuth object for Sheets API.")
            return build('sheets', 'v4', credentials=self.gauth.credentials)
        else:
            error_msg = ("GoogleAuth object or its credentials not found. "
                         "Cannot initialize Google Sheets service. "
                         "Ensure authentication was successful.")
            print(error_msg)
            raise ValueError(error_msg)


    def _process_csv_file_for_manual_check_count(self, local_file_path):
        """
        Calculates manual_check_count from a CSV file by checking for empty 'is_valid' field.
        """
        manual_check_count = 0
        original_filename = os.path.basename(local_file_path)
        try:
            with open(local_file_path, mode='r', encoding='utf-8-sig') as infile:
                reader = csv.DictReader(infile)
                
                is_valid_col_name = "is_valid" # Assuming this is the exact column name
                if reader.fieldnames and is_valid_col_name not in reader.fieldnames:
                    # Attempt a case-insensitive match if exact not found
                    found_alt = False
                    for field in reader.fieldnames:
                        if field.lower() == "is_valid":
                            is_valid_col_name = field
                            found_alt = True
                            break
                    if not found_alt:
                        print(f"Warning: Column 'is_valid' (or case variation) not found in {original_filename}. Manual check count will be 0.")
                        return 0
                elif not reader.fieldnames: # Handle empty CSV or no header
                     print(f"Warning: No header found in {original_filename}. Manual check count will be 0.")
                     return 0


                for row in reader:
                    if not row.get(is_valid_col_name, "").strip(): 
                        manual_check_count += 1
        except FileNotFoundError:
            print(f"Error: CSV file not found at {local_file_path} during processing.")
            return 0
        except Exception as e:
            print(f"Error processing CSV file {original_filename} for manual_check_count: {e}")
            return 0 
        # This print was in drive_uploader, can be noisy if called per file, optional
        # print(f"File {original_filename} has {manual_check_count} manual check rows (based on empty 'is_valid').")
        return manual_check_count
    

    @staticmethod
    def extract_sheet_id_from_url(url):
        match = re.search(r"/d/([a-zA-Z0-9-_]+)", url)
        return match.group(1) if match else None
    

    def append_tracking_data(self, tag_name, drive_file_name, file_link, manual_check_count):
        """ Appends data to the master Google Sheet with the 7-column format. """
        if not self.sheets_service:
            raise ValueError("Google Sheets service not initialized (spreadsheet_id might be missing or auth failed).")
        
        is_qc_check_done = False
        is_validated = False
        is_processed = False
        generated_date =  generated_date = datetime.now().strftime("%d-%m-%Y")
        processed_date = ""

        values = [[
            tag_name,
            drive_file_name,
            file_link,
            manual_check_count,
            is_qc_check_done,
            is_validated,
            is_processed,
            generated_date,
            processed_date,
        ]]
        
        try:
            self.sheets_service.spreadsheets().values().append(
                spreadsheetId=self.spreadsheet_id,
                range=f"Raw Files!A:I", # 7 columns
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": values}
            ).execute()
            print(f"Successfully appended to 'Raw Files' in spreadsheet '{self.spreadsheet_id}': {drive_file_name}")
        except Exception as e:
            print(f"Error appending data to Google Sheet '{self.spreadsheet_id}', Tab 'Raw Files': {e}")


    def get_or_create_folder(self, folder_name, parent_id=None):
        query = f"title='{folder_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
        if parent_id:
            query += f" and '{parent_id}' in parents"
        file_list = self.drive.ListFile({
            'q': query, 'supportsAllDrives': True, 'includeItemsFromAllDrives': True, 'corpora': 'allDrives'
        }).GetList()
        if file_list: return file_list[0]['id']
        folder_metadata = {'title': folder_name, 'mimeType': 'application/vnd.google-apps.folder'}
        if parent_id: folder_metadata['parents'] = [{'id': parent_id}]
        folder = self.drive.CreateFile(folder_metadata)
        folder.Upload()
        return folder['id']
    

    def protect_columns(self, sheet_id):
        """Protect columns A-H and I onwards in the first sheet of the given spreadsheet."""
        if not self.sheets_service:
            print(f"Cannot protect sheet {sheet_id}: Sheets service not initialized.")
            return

        try:
            sheet_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=sheet_id).execute()
            sheet = sheet_metadata['sheets'][0]
            sheet_id_num = sheet['properties']['sheetId']

            requests = []

            # Lock columns B&C
            requests.append({
                "addProtectedRange": {
                    "protectedRange": {
                        "range": {
                            "sheetId": sheet_id_num,
                            "startColumnIndex": 1,
                            "endColumnIndex": 3
                        },
                        "description": "Lock columns B&C",
                        "warningOnly": False,
                        "editors": {
                                "users": [],
                                "domainUsersCanEdit": False
                            }
                    }
                }
            })

            self.sheets_service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": requests}
            ).execute()

            print(f"Column protection applied to: {sheet_id}")

        except Exception as e:
            print(f"Failed to protect columns in sheet {sheet_id}: {e}")


    def format_all_cells_as_text(self, sheet_id):
        """Set all cells in the first sheet to plain text format."""
        if not self.sheets_service:
            print(f"Cannot format sheet {sheet_id}: Sheets service not initialized.")
            return

        try:
            sheet_metadata = self.sheets_service.spreadsheets().get(spreadsheetId=sheet_id).execute()
            sheet = sheet_metadata['sheets'][0]
            sheet_id_num = sheet['properties']['sheetId']
            row_count = sheet['properties'].get('gridProperties', {}).get('rowCount', 1000)
            col_count = sheet['properties'].get('gridProperties', {}).get('columnCount', 26)

            requests = [{
                "repeatCell": {
                    "range": {
                        "sheetId": sheet_id_num,
                        "startRowIndex": 0,
                        "endRowIndex": row_count,
                        "startColumnIndex": 0,
                        "endColumnIndex": col_count
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "numberFormat": {
                                "type": "TEXT"
                            }
                        }
                    },
                    "fields": "userEnteredFormat.numberFormat"
                }
            }]

            self.sheets_service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": requests}
            ).execute()

            print(f"Plain text formatting applied to: {sheet_id}")

        except Exception as e:
            print(f"Failed to format sheet {sheet_id} as plain text: {e}")
    

    def upload_file(self, parent_folder_id, local_file_path, drive_file_name):
        """ Uploads a local file to Google Drive with a specific name. CSVs are converted. """
        file_metadata = {
            'title': drive_file_name, 
            'parents': [{'id': parent_folder_id}]
        }
        file_drive = self.drive.CreateFile(file_metadata)
        file_drive.SetContentFile(local_file_path)
        file_drive.Upload(param={'convert': True}) 
        try:
            file_drive.InsertPermission({'type': 'anyone', 'value': 'anyone', 'role': 'writer'})
        except Exception as e:
            print(f"Warning: Could not set 'anyone' with 'writer' permission for {drive_file_name}. Error: {e}")
        return file_drive['alternateLink']


    def upload_folder_csvs_by_path(self, drive_folder_path_list, local_files_folder_path, 
                                   tag_name):
        """
        Uploads pre-named batch CSVs from local_files_folder_path to Google Drive,
        and logs them to the master sheet.
        'local_files_folder_path' contains files already named e.g. 'tag_name_batch_X.csv'.
        'drive_folder_path_list' is the list of Drive folder names to create/use.        
        'tag_name' is passed for logging purposes.
        """
        drive_parent_folder_id = None
        for folder_name_part in drive_folder_path_list:
            drive_parent_folder_id = self.get_or_create_folder(folder_name_part, drive_parent_folder_id)

        if not os.path.isdir(local_files_folder_path):
            print(f"Error: Local folder '{local_files_folder_path}' not found.")
            return {}

        # Files in local_files_folder_path are assumed to be correctly named by the calling script
        local_csv_files_to_upload = sorted(glob.glob(os.path.join(local_files_folder_path, "*.csv")))

        if not local_csv_files_to_upload:
            print(f"No CSV files found in {local_files_folder_path} to upload.")
            return {}

        uploaded_links_for_slack = {}
        print(f"Found {len(local_csv_files_to_upload)} CSV files to upload from '{local_files_folder_path}'.")

        for local_csv_path in local_csv_files_to_upload:
            # The filename on Drive will be the same as the local filename (already formatted)
            actual_drive_file_name = os.path.basename(local_csv_path) 

            # Get manual_check_count from this final batch file
            manual_check_count = self._process_csv_file_for_manual_check_count(local_csv_path)

            print(f"Uploading '{actual_drive_file_name}' to Google Drive...")
            file_link = self.upload_file(drive_parent_folder_id, local_csv_path, actual_drive_file_name)
            sheet_id = self.extract_sheet_id_from_url(file_link)
            if sheet_id:
                self.protect_columns(sheet_id)
                self.format_all_cells_as_text(sheet_id)
            print(f"Uploaded '{actual_drive_file_name}': {file_link}")
            uploaded_links_for_slack[actual_drive_file_name] = file_link

            if self.sheets_service and self.spreadsheet_id:
                self.append_tracking_data(tag_name, actual_drive_file_name, file_link, 
                                          manual_check_count)
        
        return uploaded_links_for_slack
    
if __name__ == "__main__":
    import argparse
    import shutil

    parser = argparse.ArgumentParser(description="Upload CSVs to Google Drive and log to Google Sheet.")
    parser.add_argument("--parent_folder", required=True)
    parser.add_argument("--version", required=True, type=int, help="Version number for the tag_name (e.g., 1 for target_1.1)")
    # parser.add_argument("--batch_dir", required=True, help="Path to folder containing batch CSVs")
    

    args = parser.parse_args()

    tag_name = f"{args.parent_folder}.{args.version}"
    batch_dir = "/Users/dell/Desktop/6sense_DATA/target_18_April/BATCH"
    drive_path = ["DM_SHEETS", f"{args.parent_folder}", "Batch_18_June"]
    spreadsheet_id = '1TnTeQyukdaApm4WBBJHahEwZ-EVZzKMWCcDuwAuKDlc'

    # Rename files in the batch folder
    renamed_files = []
    csv_files = sorted(glob.glob(os.path.join(batch_dir, "*.csv")))
    if not csv_files:
        print(f"No CSV files found in {batch_dir}.")
        exit(1)

    print(f"Renaming {len(csv_files)} files in '{batch_dir}' with tag_name '{tag_name}'...")
    for i, original_path in enumerate(csv_files, start=1):
        new_filename = f"{tag_name}_batch_{i}.csv"
        new_path = os.path.join(batch_dir, new_filename)
        shutil.move(original_path, new_path)
        renamed_files.append(new_path)
    print("Renaming complete.")

    uploader = DriveUploader(spreadsheet_id=spreadsheet_id)
    links = uploader.upload_folder_csvs_by_path(drive_path, batch_dir, tag_name)

    print("\nUploaded Files and Links:")
    for filename, link in links.items():
        print(f"{filename}: {link}")