#!/bin/bash

set -euo pipefail

# --- CONFIGURATION ---
S3_BUCKET="s3://vendor2-data/decision_makers"
PYTHON_SCRIPT="ingestion/index.py"

# --- FUNCTION: Single ZIP file pipeline ---
run_single_file_pipeline() {
  local S3_KEY="8K_08th_April.zip"
  local LOCAL_ZIP="ingestion/tmp/zipped/$S3_KEY"
  local UNZIP_DIR="ingestion/tmp/unzipped/$S3_KEY"

  echo "📦 Downloading $S3_KEY from $S3_BUCKET..."
  aws s3 cp "$S3_BUCKET/$S3_KEY" "$LOCAL_ZIP"

  echo "📂 Creating unzip directory..."
  mkdir -p "$UNZIP_DIR"

  echo "📦 Unzipping $LOCAL_ZIP to $UNZIP_DIR..."
  unzip -j "$LOCAL_ZIP" -d "$UNZIP_DIR"

  echo "🚀 Running Python script..."
  python3 "$PYTHON_SCRIPT"

  echo "✅ Single file pipeline completed."
}

# --- FUNCTION: Recent files pipeline ---
run_recent_files_pipeline() {
  local LOCAL_ZIP_DIR="ingestion/tmp/zipped"
  local UNZIP_DIR="ingestion/tmp/unzipped"

  mkdir -p "$LOCAL_ZIP_DIR" "$UNZIP_DIR"

  echo "📦 Fetching list of recently modified files from $S3_BUCKET..."
  aws s3 ls "$S3_BUCKET/" --recursive | while read -r date time size key; do
    file_ts=$(date -d "$date $time" +%s)
    now_ts=$(date +%s)

    if (( now_ts - file_ts < 172800 )); then
      echo "→ Found recent file: $key"
      trimmed_key="${key#decision_makers/}"
      local_file="$LOCAL_ZIP_DIR/$(basename "$key")"
      aws s3 cp "$S3_BUCKET/$trimmed_key" "$local_file"

      if [[ "$local_file" == *.zip ]]; then
        echo "📦 Unzipping: $local_file"
        unzip -o -q "$local_file" -d "$UNZIP_DIR"
      elif [[ "$local_file" == *.json ]]; then
        echo "📄 Found JSON: $local_file"
        cp "$local_file" "$UNZIP_DIR/"
      fi
    fi
  done

  find "$UNZIP_DIR" -type f -name "*.zip" | while read -r zipfile; do
    echo "📦 Recursively unzipping $zipfile"
    unzip -o -q "$zipfile" -d "${zipfile}_unzipped"
    rm "$zipfile"
  done

  echo "📂 Flattening all .json files into $UNZIP_DIR..."
  find "$UNZIP_DIR" -type f -name "*.json" -exec cp {} "$UNZIP_DIR/" \;

  echo "🧹 Removing nested folders..."
  find "$UNZIP_DIR" -mindepth 1 -type d -exec rm -rf {} +

  echo "🚀 Running Python ingestion script..."
  python3 "$PYTHON_SCRIPT"

  # echo "🧹 Cleaning up temporary files..."
  rm -rf "ingestion/tmp"

  echo "✅ Recent files pipeline completed."
}

# --- MAIN FUNCTION ---
main() {
  case "$1" in
    single)
      run_single_file_pipeline
      ;;
    recent)
      run_recent_files_pipeline
      ;;
    *)
      echo "Usage: $0 {single|recent}"
      exit 1
      ;;
  esac
}

# --- Execute main ---
main "$@"
