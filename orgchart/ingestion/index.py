

import sys
import os
import subprocess
import argparse

from raw_parser import MongoWriter, LinkedinParser, process_record
from meta_tracker import MetaTracker  
from mongo import MongoWriter
from validator import flag_missing_is_valid, mark_review_pending, mark_uploaded_profiles_reviewed


# ===============================================  CONFIG  =============================================================== #

# CLI arguments

parser = argparse.ArgumentParser(description="input arguments for ingestion script")

parser.add_argument("--unzipped_file_path", default="ingestion/tmp/unzipped")
parser.add_argument("--raw_csv_dir", default="ingestion/tmp/raw_csv")
parser.add_argument("--batch_output_dir", default="ingestion/tmp/batch_csv")

parser.add_argument("--output_file_path", default="ingestion/tmp/output.jsonl")
parser.add_argument("--error_file_path", default="ingestion/tmp/error.jsonl")
parser.add_argument("--meta_file_path", default="ingestion/tmp/meta_file.jsonl")

parser.add_argument("--MONGO_URI", default="mongodb://172.19.80.1:27017")

parser.add_argument("--parent_folder", default="Target_Temp")
parser.add_argument("--sub_folder", default="Batch_30th_June")
parser.add_argument("--version", type=int, default=1)
parser.add_argument("--is_prod", default="false")

args = parser.parse_args()


recombine_script = "dm_sheets/recombine_sheets.py"


# Init
mongo_writer = MongoWriter(uri=args.MONGO_URI)
parser = LinkedinParser()
meta_tracker = MetaTracker(args.meta_file_path, base_dir=args.unzipped_file_path)


# ============================================== INGESTION =============================================================== #


print("Starting Ingestion")
# === Walk unzipped directory
for root, _, files in os.walk(args.unzipped_file_path):
    for file in files:
        if file.endswith(".json"):
            file_path = os.path.join(root, file)
            print(f"Processing: {file_path}")
            process_record(file_path, args.output_file_path, args.error_file_path, mongo_writer, parser, meta_tracker)

print("Ingestion Ended")

# =========================================== Flagging ================================================================ #

# > Run flagging and flag is_valid 

# > query for is_manual_check: true and review_status: not exists => handled by flag_missing_is_valid

# > for queried records, get unique mapped keys, create csv files for each unique mapped key records create csv files => handled by mark_review_pending

# > call recombine sheets to create batches and upload to csv, , then upload to slack, 

# > as soon as file is sent to slack, update the mapped_key records as review_status_pending

# --- FLAGGING & CSV GENERATION ---
print("Running validation + CSV generation...")
flag_missing_is_valid(mongo_writer.collection)
mark_review_pending(mongo_writer.collection)

# --- RECOMBINE SHEETS AND PUSH TO SLACK ---
print("Running recombine_sheets to upload batches to Google Drive and Slack...")
if args.is_prod.lower() == "true":
    subprocess.run([
        "python", recombine_script,
        "--input_folder", args.raw_csv_dir,
        "--output_folder", args.batch_output_dir,
        "--version", str(args.version),
        "--parent_folder", args.parent_folder,
        "--sub_folder", args.sub_folder,
        "--is_prod", "true"
        
    ], check=True)
else:
    subprocess.run([
        "python", recombine_script,
        "--input_folder", args.raw_csv_dir,
        "--output_folder", args.batch_output_dir,
        "--version", str(args.version),
        "--parent_folder", args.parent_folder,
        "--sub_folder", args.sub_folder,
        
    ], check=True)

# --- UPDATE review_status = "pending" ---
print("Updating MongoDB with review_status = 'pending' for uploaded profiles...")
mark_uploaded_profiles_reviewed(mongo_writer.collection, args.batch_output_dir)

print("✅ All stages complete.")