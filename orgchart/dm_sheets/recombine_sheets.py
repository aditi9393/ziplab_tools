# command to run script, change values for runs

# dev run 
# python dm_sheets\recombine_sheets.py --input_folder /Users/dell/Desktop/6sense_DATA/target_18_April/cxo_csv --output_folder /Users/dell/Desktop/6sense_DATA/target_18_April/BATCH  --version 1 --parent_folder Target_Temp --sub_folder Batch_12th_May

# prod run
# python dm_sheets\recombine_sheets.py --input_folder /Users/dell/Desktop/6sense_DATA/target_18_April/cxo_csv --output_folder /Users/dell/Desktop/6sense_DATA/target_18_April/BATCH  --version 1 --parent_folder Target_1 --sub_folder Batch_12th_May --is_prod true

import os
import csv
import glob
import argparse
from drive_uploader import DriveUploader
from slack_notifier import SlackNotifier


MAX_MANUALCHECK = 500
# BATCH_PREFIX = "TARGET_5_01stMay"  # Output file names like "03April_batch1.csv" for local storage, change if required
# DUPLICATE_CSV = "/Users/dell/Desktop/6sense_DATA/target_18_April/duplicate.csv"  # Filename for dumping duplicates


def count_manualcheck_in_csv(filepath):
    """Count rows in the CSV where is_valid is empty (i.e. manualcheck)."""
    count = 0
    with open(filepath, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row.get("is_valid", "").strip():
                count += 1
    print(f"File {os.path.basename(filepath)} has {count} manualcheck rows.")
    return count


def get_all_csv_files(input_folder):
    """Return a list of CSV file paths in the input folder."""
    pattern = os.path.join(input_folder, "*.csv")
    return glob.glob(pattern)


def process_csv_file(filepath, duplicates_list):
    """
    Process a CSV file by:
      - Dedupe on 'memberIdentity'
      - If is_valid is empty (i.e. manualcheck), ensure is_valid and reason remain empty.
      - Add a new field 'SourceFile' with the file's name.
    Returns a tuple (rows, header).
    """
    rows = []
    seen_ids = set()
    source_filename = os.path.basename(filepath)

    with open(filepath, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames.copy() if reader.fieldnames else []
        if "SourceFile" not in header:
            header.append("SourceFile")

        for row in reader:
            member_id = row.get("memberIdentity", "").strip()
            if member_id:
                if member_id in seen_ids:
                    # record duplicate and skip
                    duplicates_list.append((source_filename, member_id))
                    continue
                seen_ids.add(member_id)

            # manualcheck handling
            if not row.get("is_valid", "").strip():
                row["is_valid"] = ""
                row["reason"] = ""

            row["SourceFile"] = source_filename
            rows.append(row)

    return rows, header


def write_batch_csv(output_filepath, rows, header):
    """Write the combined rows to output_filepath using the provided header."""
    with open(output_filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def create_batches(filepaths, max_manual=MAX_MANUALCHECK):
    batches = []
    current_batch = []
    current_total = 0

    for filepath in filepaths:
        count = count_manualcheck_in_csv(filepath)

        if count > max_manual:
            if current_batch:
                batches.append(current_batch)
                current_batch = []
                current_total = 0
            batches.append([filepath])
        else:
            if current_total + count > max_manual:
                if count > 100:
                    if current_batch:
                        batches.append(current_batch)
                        current_batch = []
                        current_total = 0
                    batches.append([filepath])
                else:
                    batches.append(current_batch)
                    current_batch = [filepath]
                    current_total = count
            else:
                current_batch.append(filepath)
                current_total += count

    if current_batch:
        batches.append(current_batch)
    return batches


def main():

    parser = argparse.ArgumentParser(description="Process CSV batches and upload to Google Drive")
    parser.add_argument("--input_folder", required=True)
    parser.add_argument("--output_folder", required=True)
    parser.add_argument("--version", required=True, type=int, help="Version number for tag_name, e.g., 1 -> target_1.1")
    parser.add_argument("--parent_folder", default="Target_Temp")
    parser.add_argument("--sub_folder", default="Batch_22nd_Apr")
    parser.add_argument("--is_prod", default="false")
    args = parser.parse_args()

    input_folder = args.input_folder
    output_folder = args.output_folder
    os.makedirs(output_folder, exist_ok=True)

    # Compute tag_name using --version argument
    tag_name = f"{args.parent_folder}.{args.version}"
    drive_folder_path = ["DM_SHEETS", args.parent_folder, args.sub_folder]

    if args.is_prod.lower() == "true":
        master_sheet_id = '1Y0nCDAGPIiRFAyxd3Y4W5pdszJLWGrj--nONScGODAA' #prod
        slack_webhook = 'https://hooks.slack.com/services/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' #prod
    else:
        master_sheet_id = '1TnTeQyukdaApm4WBBJHahEwZ-EVZzKMWCcDuwAuKDlc' #test
        slack_webhook = "https://hooks.slack.com/services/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" #test

    
    # dirve uploader 
    uploader = DriveUploader(spreadsheet_id=master_sheet_id)

    #Slack integration
    notifier = SlackNotifier(slack_webhook)

    duplicates = []
    csv_files = get_all_csv_files(input_folder)
    print(f"Found {len(csv_files)} CSV file(s) in the input folder.")

    batches = create_batches(csv_files)
    print(f"Created {len(batches)} batch(es) based on max {MAX_MANUALCHECK} manual checks.")

    for i, batch in enumerate(batches, start=1):
        combined_rows = []
        header = None
        for file in batch:
            rows, file_header = process_csv_file(file, duplicates)
            combined_rows.extend(rows)
            if header is None:
                header = file_header

        # Filename like: target_1.1_batch_1.csv
        renamed_file = f"{tag_name}_batch_{i}.csv"
        full_path = os.path.join(output_folder, renamed_file)
        write_batch_csv(full_path, combined_rows, header)
        print(f"Wrote batch file: {renamed_file} with {len(combined_rows)} rows.")

    # Dump duplicates
    DUPLICATE_CSV = "duplicate.csv"
    dup_file = f"ingestion/tmp/{DUPLICATE_CSV}"
    with open(dup_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["SourceFile", "memberIdentity"])
        for src, mid in duplicates:
            writer.writerow([src, mid])
    print(f"Written {len(duplicates)} duplicate entries to {DUPLICATE_CSV}")

    # Upload to Drive
    print("Uploading to Google Drive...")
    links = uploader.upload_folder_csvs_by_path(
        drive_folder_path, output_folder, tag_name=tag_name
    )

    # Notify on Slack
    if links:
        message = f"*Batch Upload Report for `{tag_name}`*\n"
        for filename, link in links.items():
            message += f"• `{filename}` → <{link}>\n"
        notifier.send_message(message)
        notifier.send_message(f"✅ Uploaded {len(links)} batches to Google Drive and updated tracking sheet.")
        notifier.send_message(f"Updated Sheet link: https://docs.google.com/spreadsheets/d/1Y0nCDAGPIiRFAyxd3Y4W5pdszJLWGrj--nONScGODAA/edit?gid=962811446#gid=962811446") #uncomment if needed
        print("All links sent to Slack.")
    else:
        print("No files were uploaded to Drive.")


if __name__ == "__main__":
    main()