# command to run the script
#
# python leadership\leadership_waterfall_script.py --input_csv /Users/dell/Desktop/ziplabs/leadership/csvs/output.csv --meta_file leadership/meta_file.json --mongo_url mongodb://erfolks:27020/ --mongo_db orgchartdb --threads 5 --selenium_pool 4 --model 2.0 

import re
import json
import time
import csv
import os
import sys
import argparse
from datetime import datetime, timezone
from resolve_urls import URLResolver 
from gemini_models import GeminiAPIClient 

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))
from library.logger import logger

#changes made by me on the lines 21 ,761-763 , 848, 388,703
# slack notifier
from pathlib import Path
from dotenv import load_dotenv
import os

dotenv_path = Path(__file__).resolve().parents[2] / 'config' / '.env'
load_dotenv(dotenv_path=dotenv_path)

SLACK_WEBHOOK = os.getenv("SLACK_WEBHOOK")

if not SLACK_WEBHOOK:
    raise ValueError("SLACK_WEBHOOK not found in .env or environment")

from config.notifier_slack import SlackNotifier
slack_notifier = SlackNotifier(SLACK_WEBHOOK)


try:
    from pymongo import MongoClient
    MONGO_AVAILABLE = True
except ImportError:
    print("PyMongo not installed. Skipping Mongo-related operations.")
    MONGO_AVAILABLE = False

# Concurrency and Threading imports
import concurrent.futures
import threading

RESPONSE_EXPIRATION_DAYS = 90  # freshness period; API fetch will happen for records older than x days
API_CALL_DELAY_SECONDS = 2    # configurable delay between API calls (in seconds)
COOLDOWN_DAYS = 50           # retry cool down period

# --- Functions clean_raw_json_text, get_valid_leadership_json, get_fallback_text ---
# --- extract_leadership_json, parse_timestamp, get_mongo_response, ---
# --- get_mongo_parsed_response, extract_and_parse_json, ---
# --- mongo_leadership_profiles_have_all_fields, validate_gemini_api_response_parsed ---
# (These functions remain unchanged from your original script)
def clean_raw_json_text(raw_text: str) -> str:
    """
    Removes triple-backticks wrappers from the raw text and returns cleaned text.
    """
    lines = raw_text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().endswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()

def get_valid_leadership_json(candidate, company_name):
    """
    Iterates over candidate['content']['parts'] and returns the first parsed JSON
    that contains a non-empty 'leadership_profiles' array.
    If no such part is found, returns None.
    """
    parts = candidate.get("content", {}).get("parts", [])
    for index, part in enumerate(parts):
        text = part.get("text", "").strip()
        # print(f"[DEBUG] Processing candidate part {index} for company {company_name}. Raw text: {text[:100]}...") # Limit log length
        if not text:
            # print(f"[DEBUG] Candidate part {index} for company {company_name} has empty text. Skipping.")
            continue
        cleaned_text = clean_raw_json_text(text)
        # print(f"[DEBUG] Cleaned text for candidate part {index} for company {company_name}: {cleaned_text[:100]}...")
        try:
            parsed_json = json.loads(cleaned_text)
            # print(f"[DEBUG] Parsed JSON for candidate part {index} for company {company_name}: {str(parsed_json)[:100]}...")
            if "leadership_profiles" in parsed_json and parsed_json["leadership_profiles"]:
                # print(f"[DEBUG] Candidate part {index} has non-empty leadership_profiles for company {company_name}.")
                return parsed_json
            # else:
                # print(f"[DEBUG] Candidate part {index} does not contain non-empty leadership_profiles for company {company_name}.")
        except Exception as e:
            # print(f"Error parsing JSON in candidate part {index} for company {company_name}: {e}")
            continue
    # print(f"[DEBUG] No valid leadership_profiles found in any candidate part for company {company_name}.")
    return None

def get_fallback_text(candidate, company_name):
    """
    Iterates over candidate['content']['parts'] and returns the text from the first part 
    that does NOT contain the substring 'leadership_profiles'. If none is found, returns an empty string.
    """
    parts = candidate.get("content", {}).get("parts", [])
    for index, part in enumerate(parts):
        text = part.get("text", "").strip()
        # print(f"[DEBUG] Processing candidate part {index} for fallback extraction for company {company_name}. Raw text: {text[:100]}...")
        if not text:
            # print(f"[DEBUG] Candidate part {index} is empty. Skipping.")
            continue
        if "leadership_profiles" not in text:
            # print(f"[DEBUG] Candidate part {index} does NOT contain 'leadership_profiles'. Using this as fallback text.")
            return text
        # else:
            # print(f"[DEBUG] Candidate part {index} contains 'leadership_profiles'. Not using for fallback.")
    # print(f"[DEBUG] No suitable fallback text found for company {company_name}.")
    return ""

def extract_leadership_json(candidate, company_name):
    """
    Extracts and parses the leadership_profiles JSON from all parts of a candidate.
    Returns a dict with leadership_profiles, or an empty list plus _fallback_text if none found.
    """
    full_text = "".join(
        part.get("text", "")
        for part in candidate.get("content", {}).get("parts", [])
    )
    
    blocks = re.findall(r"```json\s*(\{[\s\S]*?)\s*```", full_text)
    combined = {"leadership_profiles": []}
    for index, block in enumerate(blocks):
        try:
            data = json.loads(block)
            profiles = data.get("leadership_profiles", [])
            if profiles: # Ensure profiles is a list and not None
                if isinstance(profiles, list):
                    combined["leadership_profiles"].extend(profiles)
                else:
                    print(f"[DEBUG] 'leadership_profiles' in block {index} for {company_name} is not a list: {type(profiles)}")

        except Exception as e:
            print(f"[DEBUG] Error decoding JSON block {index} for {company_name}: {e}")
            continue
    
    if combined["leadership_profiles"]:
        return combined

    for index, block in enumerate(blocks): # Check for "Findings & Challenges" if no profiles found
        try:
            data = json.loads(block)
            if "Findings & Challenges" in data and data["Findings & Challenges"]:
                return {"leadership_profiles": [], "Findings & Challenges": data["Findings & Challenges"]}
        except Exception: 
            continue

    fallback = get_fallback_text(candidate, company_name)
    return {"leadership_profiles": [], "_fallback_text": fallback}

def parse_timestamp(ts) -> datetime:
    """
    Converts a timestamp to a timezone-aware datetime in UTC.
    """
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    try:
        # Try ISO format first (common for new entries)
        dt_obj = datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
        return dt_obj if dt_obj.tzinfo else dt_obj.replace(tzinfo=timezone.utc)
    except ValueError:
        # Fallback for other potential string formats or direct float/int timestamps
        try:
            # Attempt to parse common string formats if not ISO
            # This part might need adjustment based on actual legacy formats
            if isinstance(ts, str):
                 # Example: "YYYY-MM-DD HH:MM:SS.ffffff+HH:MM" or "YYYY-MM-DD HH:MM:SS"
                dt_obj = datetime.strptime(ts.split('.')[0], "%Y-%m-%d %H:%M:%S")
                return dt_obj.replace(tzinfo=timezone.utc) # Assume UTC if not specified
            elif isinstance(ts, (int, float)):
                return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception as e_parse:
            print(f"Error parsing timestamp '{ts}' (type {type(ts)}): {e_parse}")
            return None
    except Exception as e_main: # Catch other unexpected errors
        print(f"Unexpected error parsing timestamp {ts}: {e_main}")
        return None

def get_mongo_response(company_domain, company_name, collection):
    """
    Checks MongoDB for an existing gemini_api_response for the given company_domain.
    If a fresh record is found (based on RESPONSE_EXPIRATION_DAYS) and a valid leadership_profiles JSON can be parsed,
    returns the parsed JSON. Otherwise, returns None.
    """
    try:
        existing_doc = collection.find_one({"company_domain": company_domain})
        if not existing_doc or "gemini_api_response" not in existing_doc:
            # print(f"No existing Mongo record (or gemini_api_response field) for {company_domain}.")
            return None
        
        last_updated_ts = existing_doc.get("last_updated")
        if last_updated_ts is None:
            # print(f"Existing record for {company_domain} has no 'last_updated' timestamp.")
            return None 

        last_updated_dt = parse_timestamp(last_updated_ts)
        if last_updated_dt is None:
             # print(f"Could not parse 'last_updated' timestamp for {company_domain}.")
             return None

        age_in_days = (datetime.now(timezone.utc) - last_updated_dt).days
        # print(f"Existing record for {company_domain} found. Last updated {age_in_days} days ago.")

        if age_in_days > RESPONSE_EXPIRATION_DAYS:
            # print(f"Record for {company_domain} is older than {RESPONSE_EXPIRATION_DAYS} days. Will not use stored response.")
            return None
            
        stored_response = existing_doc["gemini_api_response"]
        # print(f"Reading raw text from stored gemini_api_response for {company_name}.")
        
        if not isinstance(stored_response, dict) or "candidates" not in stored_response or not stored_response["candidates"]:
            # print(f"Stored gemini_api_response for {company_name} is not in the expected format or has no candidates.")
            return None

        candidate = stored_response["candidates"][0] 
        parsed_data = extract_leadership_json(candidate, company_name) 

        if not parsed_data or not parsed_data.get("leadership_profiles"): # Check for empty list of profiles too
            # print(f"Parsed leadership_profiles array is empty/missing in Mongo record for {company_name}. Will not use stored response.")
            return None
            
        # print(f"Using stored Mongo response (from gemini_api_response) for {company_name}.")
        return parsed_data 
    except Exception as e:
        print(f"Error processing Mongo record for domain {company_domain}: {e}")
        return None

def get_mongo_parsed_response(company_domain, collection):
    """
    Checks MongoDB for an existing fresh 'gemini_api_response_parsed' for the given company_domain.
    Returns the parsed data if fresh and valid, otherwise None.
    """
    try:
        existing_doc = collection.find_one({"company_domain": company_domain})
        if not existing_doc or "gemini_api_response_parsed" not in existing_doc:
            return None, None

        last_updated_ts = existing_doc.get("last_updated")
        if last_updated_ts is None:
            return None, None
        
        last_updated_dt = parse_timestamp(last_updated_ts)
        if last_updated_dt is None:
             return None, None

        age_in_days = (datetime.now(timezone.utc) - last_updated_dt).days

        if age_in_days > RESPONSE_EXPIRATION_DAYS:
            # print(f"Parsed record for {company_domain} is older than {RESPONSE_EXPIRATION_DAYS} days. Will not use.")
            return None, None
            
        stored_parsed_data = existing_doc["gemini_api_response_parsed"]
        
        if not isinstance(stored_parsed_data, list) or not stored_parsed_data:
            # print(f"Stored 'gemini_api_response_parsed' for {company_domain} is empty or not a list.")
            return None, None
        
        # If the stored data is just an #NA record, and it's "recent enough", we might trust it.
        # However, if the reason for #NA was API failure or JSON not found, we might want to retry.
        # The validate_gemini_api_response_parsed function (called later if this returns data) handles this.
        # For now, if it's fresh and exists, return it. The caller will validate further.

        # print(f"Using fresh 'gemini_api_response_parsed' from Mongo for {company_domain}.")
        return last_updated_dt, stored_parsed_data # Return the list of parsed profiles
    except Exception as e:
        logger.error(f"Error retrieving/processing stored parsed Mongo record for domain {company_domain}: {e}")
        return None, None

def extract_and_parse_json(api_response_dict, company_name):
    """
    Extracts and parses the leadership_profiles JSON from the API response dictionary.
    Tries direct parsing of parts, then falls back to merging JSON blocks.
    Returns a dictionary like {"leadership_profiles": [...]}, or None.
    """
    try:
        # Ensure api_response_dict is a dict and has the expected structure
        if not isinstance(api_response_dict, dict) or \
           'candidates' not in api_response_dict or \
           not isinstance(api_response_dict['candidates'], list) or \
           not api_response_dict['candidates']:
            print(f"Invalid API response structure for {company_name}.")
            return None
        candidate = api_response_dict['candidates'][0]
    except Exception as e:
        print(f"Error extracting candidate for company {company_name}: {e}")
        return None

    # Try direct parsing from parts first
    valid_json_from_part = get_valid_leadership_json(candidate, company_name)
    if valid_json_from_part is not None and valid_json_from_part.get("leadership_profiles"):
        return valid_json_from_part
    
    # Fallback: merge all JSON fences and parse
    # print(f"[DEBUG] get_valid_leadership_json did not find a direct hit for {company_name}, trying extract_leadership_json (full merge).")
    return extract_leadership_json(candidate, company_name)

def mongo_leadership_profiles_have_all_fields(parsed_mongo_json_data):
    """
    Checks if the *parsed* leadership profiles from a Mongo record contain essential fields.
    Args:
        parsed_mongo_json_data (dict): The result of extract_leadership_json, 
                                       e.g., {"leadership_profiles": [...]}.
    """
    def profile_missing_fields(profile_dict):
        # Check for presence and non-emptiness of critical fields
        # Name and Source 1 URL are absolutely essential for a valid profile.
        if not profile_dict.get("Name") or not str(profile_dict["Name"]).strip(): return True
        if not profile_dict.get("Source 1 url") or not str(profile_dict["Source 1 url"]).strip(): return True
        # The original check also included these:
        return (
            "Reason" not in profile_dict or
            "Findings & Challenges" not in profile_dict or  
            "Upcoming appointment" not in profile_dict
        )

    if not isinstance(parsed_mongo_json_data, dict) or "leadership_profiles" not in parsed_mongo_json_data:
        # print("[DEBUG] mongo_leadership_profiles_have_all_fields: Data not in expected dict format or missing 'leadership_profiles' key.")
        return False 

    profiles = parsed_mongo_json_data.get("leadership_profiles", [])
    if not isinstance(profiles, list):
        # print("[DEBUG] mongo_leadership_profiles_have_all_fields: 'leadership_profiles' is not a list.")
        return False
        
    if not profiles: 
        return True # An empty list of profiles is considered "valid" in terms of structure.

    for prof in profiles:
        if not isinstance(prof, dict): # Each profile should be a dictionary
            # print(f"[DEBUG] Profile in Mongo data is not a dict: {type(prof)}")
            return False
        if profile_missing_fields(prof):
            # print(f"[DEBUG] Profile in Mongo data is missing required fields: {str(prof)[:100]}...")
            return False
    return True

def validate_gemini_api_response_parsed_list(parsed_profiles_list, last_updated, COOLDOWN_DAYS): 
    """
    Validates a list of already parsed profiles (e.g., from 'gemini_api_response_parsed').

    Args:
        parsed_profiles_list (list): A list of profile dictionaries.
        last_updated (datetime, optional): Last updated timestamp from MongoDB.
    Returns:
        bool: True if the list is valid and fresh enough to skip processing, False otherwise.
    """
    required_fields = ['name', 'job_title', 'source_1_name']

    if not parsed_profiles_list or not isinstance(parsed_profiles_list, list):
        return False
    
    if len(parsed_profiles_list) == 1:
        person_profile = parsed_profiles_list[0]
        if isinstance(person_profile, dict) and person_profile.get('name') == '#NA':
            reason = person_profile.get('reason', '').lower()
            if any(keyword in reason for keyword in ['api call failure', 'critical processing error']):
                return False

    # Cooldown: If updated recently, skip processing regardless of #NA or not   
    if last_updated:
    # Normalize to aware UTC datetime if naive
        if last_updated.tzinfo is None or last_updated.tzinfo.utcoffset(last_updated) is None:
            last_updated = last_updated.replace(tzinfo=timezone.utc)

        age_in_days = (datetime.now(timezone.utc) - last_updated).days
        if age_in_days < COOLDOWN_DAYS:
            logger.info("data is still fresh")
            return True  # Skip processing — data is still fresh enough

    # If the list contains only one item and it's a #NA, check if retry is needed
    if len(parsed_profiles_list) == 1:
        person_profile = parsed_profiles_list[0]
        if isinstance(person_profile, dict) and person_profile.get('name') == '#NA':
            reason = person_profile.get('reason', '').lower()
            if any(keyword in reason for keyword in ['json not found', 'json array is empty', 'error']):
                return False  # Retry due to transient error

    # Validate each actual profile
    for person_profile in parsed_profiles_list:
        if not isinstance(person_profile, dict):
            return False
        if person_profile.get('name') != '#NA':
            for field in required_fields:
                if not person_profile.get(field):
                    return False

    return True

# Worker function for processing a single company
def process_single_company(row_data, company_index, total_companies, 
                           mongo_collection, # Renamed for clarity
                           url_resolver, # Added URLResolver instance
                           gemini_api_client, # Renamed for clarity
                           cli_args, 
                           shared_stats, stats_lock, shared_api_call_time, api_time_lock,slack_notifier): #changes made by me (slack_notifier)
    # global_id = row_data["6s_global_id"]
    company_domain = row_data["domain"]
    company_name = row_data["company_name"]

    #temp changes to see if in error it works (needs to remove later)
    #if company_domain.strip().lower() == "testfail.com":
        #logger.info("Triggering test error for Slack alert")
        #raise RuntimeError("Simulated error for Slack test")


    local_stats_update = {
        "companies_with_profile": 0, "companies_with_multiple_profile": 0,
        "companies_without_profile": 0, "total_profiles": 0,
        "profiles_two_sources": 0, "profiles_one_source": 0,
        "api_requests_made": 0, "total_tokens_used": 0,
    }

    parsed_data_template = { # Template for CSV/Mongo output structure
        "name": "", "job_title": "", "source_1_name": "", "source_1_url": "",
        "source_1_url_resolved": "", "source_2_name": "", "source_2_url": "",
        "source_2_url_resolved": "", "reason": "", "findings_and_challenges": "",
        "upcoming_appointment": ""
    }
    final_parsed_candidates_for_mongo = [] 
    
    current_thread_name = threading.current_thread().name

    try:
        with stats_lock: # Increment processed count early
            shared_stats["companies_processed"] += 1
            current_processed_count = shared_stats["companies_processed"]
        
        logger.info(f"\n[{current_thread_name}] Processing company ({current_processed_count}/{total_companies}): {company_name} (Domain: {company_domain})")

        derived_json_data_from_api_or_cache = None 
        api_response_raw_dict_for_mongo_storage = None 

        # 1. Check for fully parsed, fresh data in 'gemini_api_response_parsed'
        mongo_existing_parsed_list = None
        if mongo_collection is not None:    
            mongo_doc = mongo_collection.find_one({"company_domain": company_domain})
            if mongo_doc:
                last_updated = mongo_doc.get("last_updated")
                mongo_existing_parsed_list = mongo_doc.get("gemini_api_response_parsed")
                gemini_api_response_exists = "gemini_api_response" in mongo_doc
            else:
                last_updated = None
                mongo_existing_parsed_list = None
                gemini_api_response_exists = False

        if mongo_existing_parsed_list and gemini_api_response_exists and validate_gemini_api_response_parsed_list(mongo_existing_parsed_list, last_updated, cli_args.cooldown):
            logger.debug(f"[{current_thread_name}] Using fresh, pre-parsed data from 'gemini_api_response_parsed' for {company_name}.")
            final_parsed_candidates_for_mongo.extend(mongo_existing_parsed_list)
            
            actual_profiles = [p for p in mongo_existing_parsed_list if isinstance(p, dict) and p.get("name") and p.get("name") != "#NA"]
            if actual_profiles:
                local_stats_update["companies_with_profile"] += 1
                if len(actual_profiles) > 1:
                    local_stats_update["companies_with_multiple_profile"] += 1
                local_stats_update["total_profiles"] += len(actual_profiles)
                for profile in actual_profiles:
                    if profile.get("source_2_name") and profile.get("source_2_url"):
                        local_stats_update["profiles_two_sources"] += 1
                    else:
                        local_stats_update["profiles_one_source"] += 1
            else: 
                local_stats_update["companies_without_profile"] += 1
        else:
            # 2. Check for fresh, raw 'gemini_api_response' that needs parsing
            parsed_data_from_raw_mongo = None
            if mongo_collection is not None:
                parsed_data_from_raw_mongo = get_mongo_response(company_domain, company_name, mongo_collection) 

            if parsed_data_from_raw_mongo:
                if mongo_leadership_profiles_have_all_fields(parsed_data_from_raw_mongo):
                    logger.debug(f"[{current_thread_name}] Using fresh, parsed data from stored 'gemini_api_response' for {company_name}.")
                    derived_json_data_from_api_or_cache = parsed_data_from_raw_mongo
                # else:
                    # print(f"[{current_thread_name}] Stored 'gemini_api_response' for {company_name} is missing fields or invalid. Will call API.")
            
            # 3. If no usable Mongo data, call API
            if not derived_json_data_from_api_or_cache:
                prompt = (
                    f"**Objective:** Identify current **leadership** (CEO/equiv, C-suite) for '{company_name}' ({company_domain}).\n\n" 
                    f"**1. Target Leadership Roles & Exclusions:**\n"
                    f"    * **Include ONLY if listed title contains:**\n"
                    f"        * a) Company-wide CEO/equivalent (President, Chairman, Vice Chairman, Founder, etc.).\n"
                    f"        * b) Any specified C-suite title (CFO, COO, CTO, CIO, CHRO, CSO, CLO/GC, or their Deputies), whether corporate or divisional/regional (e.g., 'COO for Division').\n"
                    f"        * c) Division/Region/SBU Head (CEO for..., President of..., Head of...). \n"
                    f"        * d) Senior Rank (EVP/SEO/EO) + leading major function/division or holding title 1a-c.\n"
                    f"    * **Capture Full Title:** Use the complete job title from the validating source.\n"
                    f"    * **Exclude:** Non-leadership management (Dept Heads, Mgrs, Assistant, Asst, 'EA to'), support staff. ** Exclude ANY title containing 'Outside', 'Independent', 'Non-Executive'.\n\n"
                    f"**2. Source Requirements:**\n"
                    f"    * **Allowed Sources:**\n"
                    f"        * a) Official Company Website (`{company_domain}` & subdomains) - **Highest Priority, especially dedicated Officer/Leadership list pages.**\n"
                    f"        * b) Major Business News/PR (Bloomberg, Reuters, etc.) - **Secondary (for context/incoming roles).**\n"
                    f"        * c) Reliable Financial & Government websites (Forbes, usa.gov, etc.) - **Tertiary (conditional fallback).**\n"
                    f"        * d) Data Providers (e.g., LinkedIn, Crunchbase, Craft) - **Fallback (ONLY IF no 2a-c sources found).**\n"
                    f"    * **Website Exception:** Website (a) exempt from 1-year recency.\n"
                    f"    * **Recency for Other Sources:** News/PR (b) and Data Providers (c) **MUST be < 1 year old** to be considered valid.\n"
                    f"    * **Validity:** Source must clearly show name.\n"
                    f"    * **Disallowed/Excluded:** Wikipedia, blogs, forums, social media, 6sense, zoominfo\n\n"
                    f"**3. Validation & Sourcing Logic (Website First):**\n"
                    f"    * **Step 1: Prioritize Official Website (Source a) Analysis.** Check this source first for any potential Target Leadership Role (Rule 1a-d).\n"
                    f"    * **Step 2: Website Validation.** If a person listed on Website (a) has a title matching Rule 1(a-d) AND is not excluded by Rule 1 keywords, **INCLUDE them**. Website (a) is sufficient validation.\n"
                    f"        * Use **Reason 1** if only Website (a) used.\n"
                    f"        * Use **Reason 2** if recent (<1yr) News/PR (b) is also found corroborating (list as Source 2).\n"
                    f"        * **Note:** Do NOT exclude these profiles based on secondary sources suggesting future changes; note such changes in 'Findings'.\n"
                    f"    * **Step 3: Handling Profiles NOT on Website.** For potential roles *not confirmed* via Website (a):\n"
                    f"        * **Incoming CEO/Equiv (1a/1c):** Validate with **1 recent (<1yr) News/PR source (b)**. Use **Reason 5**, mark 'Upcoming: yes'.\n"
                    f"        * **Other Missing Roles (1b/1d):** Require **1 recent (<1yr) source** in priority order:\n"
                    f"            * First, check News/PR (b). If found, use **Reason 3**.\n"
                    f"            * If no (b), check Financial/Gov sites (c). If found, use **Reason 5** (explain in Findings).\n"
                    f"            * If no (b) or (c), check allowed Data Providers (d). If found, use **Reason 4**. (Data Providers cannot validate CEO/Equiv).\n"
                    f"    * **Final Check:** Ensure all included profiles meet Rule 1 criteria and exclusions, using only valid sources (respecting recency for b, c, d).\n\n"
                    f"**4. Output Requirements:**\n"
                    f"    * **Format:** **STRICTLY JSON ONLY.**\n"
                    f"    * **Structure (If Profiles Found):** Output a single JSON object: `{{\"leadership_profiles\": [{{\"Name\": \"...\", \"Job title\": \"...\", \"Source 1 name\": \"...\", \"Source 1 url\": \"...\", \"Source 2 name\": \"...\" or null, \"Source 2 url\": \"...\" or null, \"Reason\": \"...(Code 1-5)\", \"Findings & Challenges\": \"...(max 500 chars)\", \"Upcoming appointment\": \"yes\" or null}}]}}`\n"
                    f"    * **Structure (If NO Profiles Found):** Output this exact JSON structure: `{{\"leadership_profiles\": [], \"Findings & Challenges\": \"<Summary explaining why no profiles were found... max 500 chars>\"}}`.\n"
                    f"    * **Source 1 Priority:** Within profile objects, if Official Website (Source a) was used, list it as **Source 1**.\n"
                    f"    * **Reason Field:** Populate with **exactly one** of the complete classification strings listed below, including the number and text, based on the validation method:\n"
                    f"        * `'1: Website Confirmed'`\n"
                    f"        * `'2: Website & Corroborating News/PR'`\n"
                    f"        * `'3: News/PR Confirmed (Website Info Lacking)'`\n"
                    f"        * `'4: Data Provider Confirmed (Conditional - Non-CEO/Equiv Only)'`\n"
                    f"        * `'5: Other/Specific Scenario'`\n"
                    f"    * **Findings Field:** Summarize validation; note concurrent board titles; explain Reason 5; **if no profiles found, explain why here**. Max 500 chars.\n"
                    f"    * **Upcoming appointment Field:** 'yes' only for *incoming* CEO/equiv confirmed via news; else null.\n"
                )

                with api_time_lock: # Ensure thread-safe access to shared_api_call_time
                    current_time_sec = time.time()
                    if shared_api_call_time[0] is not None:
                        elapsed_sec = current_time_sec - shared_api_call_time[0]
                        if elapsed_sec < API_CALL_DELAY_SECONDS:
                            sleep_duration = API_CALL_DELAY_SECONDS - elapsed_sec
                            logger.debug(f"[{current_thread_name}] Waiting for {sleep_duration:.2f}s (Company: {company_name}) for API rate limit...")
                            time.sleep(sleep_duration)
                    shared_api_call_time[0] = time.time() # Record time of this API call

                local_stats_update["api_requests_made"] += 1
                response_text_str = None
                if cli_args.model == '2.5':
                    logger.debug(f"[{current_thread_name}] Calling Gemini 2.5 API for {company_name}...")
                    response_text_str = gemini_api_client.call_gemini_2_5(prompt, company_name)

                else:
                    logger.debug(f"[{current_thread_name}] Calling Gemini 2.0 API for {company_name}...")
                    response_text_str = gemini_api_client.call_gemini_2_0(prompt, company_name)
#changes made by me
                if response_text_str is None:
                    slack_notifier.send_message(
                        f":rotating_light: *Leadership API Error*\n"
                        f"*Company:* {company_name}\n"
                        f"*Domain:* {company_domain}\n"
                        f"*Error:* No response (possible API key exhaustion)"
                    )
                    import os
                    os._exit(1)

                try:
                    api_resp = json.loads(response_text_str)
                    if "error" in api_resp:
                        err_msg = api_resp["error"].get("message", "Unknown API error")
                        slack_notifier.send_message(
                            f":rotating_light: *Leadership API Error*\n"
                            f"*Company:* {company_name}\n"
                            f"*Domain:* {company_domain}\n"
                            f"*Error:* {err_msg}"
                        )

                        import os
                        os._exit(1)
                except json.JSONDecodeError:
                    # not valid JSON → let downstream parsing handle/report it
                    pass


            # 4. Process derived_json_data_from_api_or_cache (from Mongo raw cache or new API call)
            if derived_json_data_from_api_or_cache:
                profile_rows_list = derived_json_data_from_api_or_cache.get("leadership_profiles", [])
                
                if not isinstance(profile_rows_list, list): # Should be a list
                    logger.warn(f"[{current_thread_name}] 'leadership_profiles' is not a list for {company_name}. Data: {str(derived_json_data_from_api_or_cache)[:100]}")
                    profile_rows_list = [] # Treat as empty

                if not profile_rows_list: # Empty list of profiles
                    logger.debug(f"[{current_thread_name}] No leadership profile entries in JSON for {company_name}.")
                    local_stats_update["companies_without_profile"] += 1
                    findings = derived_json_data_from_api_or_cache.get("Findings & Challenges", 
                                                                    derived_json_data_from_api_or_cache.get("_fallback_text",
                                                                                                        "JSON array empty, no specific findings text."))
                    _na_data = dict(parsed_data_template)
                    _na_data["name"] = "#NA"
                    _na_data["reason"] = "JSON array is empty"
                    _na_data["findings_and_challenges"] = str(findings)[:500]
                    final_parsed_candidates_for_mongo.append(_na_data)
                else:
                    logger.debug(f"[{current_thread_name}] Found {len(profile_rows_list)} profile entries for {company_name} to process.")
                    valid_profiles_count_for_stats = 0
                    for profile_item_dict in profile_rows_list:
                        if not isinstance(profile_item_dict, dict): 
                            logger.debug(f"[{current_thread_name}] Profile item is not a dict for {company_name}: {str(profile_item_dict)[:100]}")
                            continue # Skip non-dict items

                        # Basic check for essential data before resolving URLs
                        if not profile_item_dict.get("Name") or not profile_item_dict.get("Source 1 url"):
                            logger.debug(f"[{current_thread_name}] Skipping profile due to missing Name or Source 1 URL: {str(profile_item_dict)[:100]}")
                            continue
                        
                        valid_profiles_count_for_stats +=1
                        
                        s1_url = (profile_item_dict.get("Source 1 url") or "").strip()
                        s1_resolved = url_resolver.resolve(s1_url) if "vertexai" in s1_url else s1_url # Use the passed url_resolver
                        
                        s2_url = (profile_item_dict.get("Source 2 url") or "").strip()
                        s2_resolved = url_resolver.resolve(s2_url) if "vertexai" in s2_url else s2_url

                        single_parsed_profile = {
                            "name": (profile_item_dict.get("Name") or "").strip(),
                            "job_title": (profile_item_dict.get("Job title") or "").strip(),
                            "source_1_name": (profile_item_dict.get("Source 1 name") or "").strip(), 
                            "source_1_url": s1_url,
                            "source_1_url_resolved": s1_resolved if "vertexai" not in s1_resolved else "", # Store only if different
                            "source_2_name": (profile_item_dict.get("Source 2 name") or "").strip(), 
                            "source_2_url": s2_url,
                            "source_2_url_resolved": s2_resolved if "vertexai" not in s2_resolved else "",
                            "reason": (profile_item_dict.get("Reason") or "").strip(),
                            "findings_and_challenges": (profile_item_dict.get("Findings & Challenges") or "").strip(),
                            "upcoming_appointment": (profile_item_dict.get("Upcoming appointment") or "").strip() if profile_item_dict.get("Upcoming appointment") is not None else ""
                        }
                        final_parsed_candidates_for_mongo.append(single_parsed_profile)
                        local_stats_update["total_profiles"] += 1
                        if single_parsed_profile["source_2_name"] and single_parsed_profile["source_2_url"]:
                            local_stats_update["profiles_two_sources"] += 1
                        else:
                            local_stats_update["profiles_one_source"] += 1
                    
                    if valid_profiles_count_for_stats > 0:
                        local_stats_update["companies_with_profile"] += 1
                        if valid_profiles_count_for_stats > 1:
                            local_stats_update["companies_with_multiple_profile"] += 1
                    else: # All profiles in array were skipped or invalid
                        local_stats_update["companies_without_profile"] += 1
                        # Ensure an #NA record if no valid profiles were processed
                        if not any(cand.get("name") and cand["name"] != "#NA" for cand in final_parsed_candidates_for_mongo):
                            _na_data = dict(parsed_data_template)
                            _na_data["name"] = "#NA"
                            _na_data["reason"] = "All profiles in JSON were empty/invalid"
                            _na_data["findings_and_challenges"] = derived_json_data_from_api_or_cache.get("Findings & Challenges", "Profiles found but all deemed invalid.")[:500]
                            final_parsed_candidates_for_mongo = [_na_data] # Replace if only invalid ones were added

            # This 'elif' handles cases where API wasn't called (e.g. mongo_existing_parsed_list was None or invalid)
            # AND derived_json_data_from_api_or_cache is also None (e.g. raw mongo cache was also unusable)
            # AND no #NA record has been added yet to final_parsed_candidates_for_mongo
            elif not final_parsed_candidates_for_mongo: 
                # print(f"[{current_thread_name}] No data source (Mongo/API) provided processable content for {company_name}.")
                local_stats_update["companies_without_profile"] += 1
                _na_data = dict(parsed_data_template)
                _na_data["name"] = "#NA"
                _na_data["reason"] = "No data from API or cache, or parse failure"
                final_parsed_candidates_for_mongo.append(_na_data)

        # --- End of data fetching and parsing logic ---

        # 5. Update MongoDB with final_parsed_candidates_for_mongo
        if mongo_collection is not None:
            try:
                now_utc = datetime.now(timezone.utc)
                mongo_update_payload = {
                    "gemini_api_response_parsed": final_parsed_candidates_for_mongo, # This is the list of dicts
                    "last_updated": now_utc
                }
                # Only include raw API response in Mongo if a new one was fetched and successfully parsed into a dict
                if api_response_raw_dict_for_mongo_storage and isinstance(api_response_raw_dict_for_mongo_storage, dict):
                    mongo_update_payload["gemini_api_response"] = api_response_raw_dict_for_mongo_storage

                mongo_collection.update_one(
                    {"company_domain": company_domain},
                    {
                        "$set": mongo_update_payload,
                        "$setOnInsert": { # Fields to set only on document creation (insert)
                            "company_name": company_name,
                            "created": now_utc
                        }
                    },
                    upsert=True
                )
                logger.info(f"[{current_thread_name}] MongoDB updated/upserted for {company_domain}.")
            except Exception as e_mongo_write:
                logger.error(f"[{current_thread_name}] Error writing to MongoDB for {company_domain}: {e_mongo_write}")
        # else:
            # print(f"[{current_thread_name}] Skipping MongoDB storage for {company_domain} (collection not available).")

    except Exception as e_critical: # Catch-all for the entire company processing
        logger.error(f"[{current_thread_name}] !!! CRITICAL UNHANDLED Error processing {company_name} (domain: {company_domain}): {e_critical}")

        # slack notifier - changes made by me
        try:
            slack_notifier.send_message(
            f":rotating_light: *Leadership Error Detected*\n"
            f"*Company:* {company_name}\n"
            f"*Domain:* {company_domain}\n"
            f"*Thread:* {current_thread_name}\n"
            f"*Error:* {str(e_critical)}"
            )
        except Exception as slack_err:
            logger.error(f"[{current_thread_name}] Failed to send Slack alert: {slack_err}")


        #changes made by me
        #slack_notifier.send_message(
            #f":rotating_light: *Leadership Error Detected*\n"
            ##f"*Company:* {company_name}\n"
            #f"*Domain:* {company_domain}\n"
            #f"*Thread:* {current_thread_name}\n"
            #f"*Error:* {str(e_critical)}"
        #)

        # Ensure this company is marked as having no profile due to error
        local_stats_update["companies_without_profile"] = 1 
        local_stats_update["companies_with_profile"] = 0 # Reset positive counts
        local_stats_update["companies_with_multiple_profile"] = 0
        local_stats_update["total_profiles"] = 0
        
    finally:
        # Update shared statistics under lock
        with stats_lock:
            for key, value in local_stats_update.items():
                shared_stats[key] += value
    
    return company_domain, "Processed" # Return status or data if needed by main thread

def load_processed_domains(meta_file_path):
    try:
        if os.path.exists(meta_file_path):
            with open(meta_file_path, 'r') as f:
                return set(json.load(f))
    except Exception as e:
        print(f"Failed to load meta file: {e}")
    return set()

def save_processed_domain(meta_file_path, domain):
    try:
        processed = load_processed_domains(meta_file_path)
        processed.add(domain)
        with open(meta_file_path, 'w') as f:
            json.dump(sorted(processed), f)
    except Exception as e:
        print(f"Failed to save to meta file: {e}")

def should_process_domain(domain, processed_domains):
    return domain not in processed_domains

def clear_meta_file(meta_file_path):
    try:
        with open(meta_file_path, 'w') as f:
            f.write('[]')  # Empty JSON array to match the expected format
        print(f"Meta file '{meta_file_path}' has been cleared.")
    except Exception as e:
        print(f"Failed to clear meta file: {e}")


def main():
    gemini_api_client_instance = GeminiAPIClient() 

    parser = argparse.ArgumentParser(description="Process company leadership information using Gemini API.")
    parser.add_argument("--model", choices=["2.0", "2.5"], default="2.0", help="Choose Gemini model version (default: 2.0)")
    parser.add_argument("--threads", type=int, default=5, help="Number of worker threads (default: 5)")
    parser.add_argument("--mongo_url", default="mongodb://localhost:27017/", help="Mongo DB connection url")
    parser.add_argument("--mongo_db", default="orgchartdb", help="Mongo collection name") 
    parser.add_argument("--input_csv", default="path/to/your/Target_5.2_4071_companies.csv", help="Path to the input CSV file")
    parser.add_argument("--meta_file", default="gemini_processing_meta.json", help="Path to the meta file to track processed domains")
    parser.add_argument("--selenium_pool", type=int, default=3, help="Number of Selenium drivers in the pool (default: 3)")
    parser.add_argument("--cooldown", type=int, default=90, help="cool down period for whether to validate and process record, set to 0 if testing")
    cli_args = parser.parse_args()

    # slack notifier - changes made by me
    SLACK_WEBHOOK = os.getenv("SLACK_WEBHOOK")
    slack_notifier = SlackNotifier(SLACK_WEBHOOK)

    mongo_db_collection = None
    if MONGO_AVAILABLE:
        try:
            mongo_client_connection = MongoClient(cli_args.mongo_url, serverSelectionTimeoutMS=5000)
            db = mongo_client_connection[cli_args.mongo_db]
            mongo_db_collection = db["website_dm_profiles"]
            mongo_client_connection.server_info()
            logger.info("Successfully connected to MongoDB.")
        except Exception as e:
            logger.error(f"Could not connect to MongoDB. Skipping Mongo operations. Error: {e}")
            mongo_db_collection = None

    shared_stats_dict = {
        "companies_processed": 0, "companies_with_profile": 0, "companies_with_multiple_profile": 0,
        "companies_without_profile": 0, "total_profiles": 0, "profiles_two_sources": 0,
        "profiles_one_source": 0, "total_tokens_used": 0, "api_requests_made": 0
    }
    stats_access_lock = threading.Lock()
    shared_api_call_timestamp = [None] 
    api_timestamp_lock = threading.Lock()

    logger.info(f"Starting processing of companies with {cli_args.threads} worker threads and Selenium pool size {cli_args.selenium_pool}...")

    all_company_rows_from_csv = []
    try:
        with open(cli_args.input_csv, 'r', newline='', encoding='utf-8-sig', errors='replace') as infile_csv:
            first_line_header = infile_csv.readline()
            logger.debug(f"Input CSV Headers: {first_line_header.strip()}")
            infile_csv.seek(0)
            
            csv_dict_reader = csv.DictReader(infile_csv, delimiter=',')
            if not csv_dict_reader.fieldnames:
                logger.error("CSV file has no headers or is empty.")
                return
            csv_dict_reader.fieldnames = [field.strip() for field in csv_dict_reader.fieldnames]
            
            required_csv_columns = ["domain", "company_name"]
            missing_csv_columns = [col for col in required_csv_columns if col not in csv_dict_reader.fieldnames]
            if missing_csv_columns:
                logger.error(f"Input CSV missing required columns: {', '.join(missing_csv_columns)}.")
                logger.debug(f"Available columns: {', '.join(csv_dict_reader.fieldnames)}")
                return
            
            all_company_rows_from_csv = list(csv_dict_reader)
            logger.info(f"Loaded {len(all_company_rows_from_csv)} companies from {cli_args.input_csv}.")

    except FileNotFoundError:
        logger.error(f"Input CSV file not found at {cli_args.input_csv}")
        return
    except Exception as e_csv_read:
        logger.error(f"Error reading input CSV file: {e_csv_read}")
        return

    if not all_company_rows_from_csv:
        logger.warn("No companies to process from the CSV file.")
        return
    
    meta_file_path = cli_args.meta_file
    already_processed = load_processed_domains(meta_file_path)

    overall_start_time = time.time()

    try: # changes made by me
        with URLResolver(selenium_pool_size=cli_args.selenium_pool, timeout=10) as url_resolver_instance:
            with concurrent.futures.ThreadPoolExecutor(max_workers=cli_args.threads) as thread_executor:
                task_futures = []
                for idx, company_row_item in enumerate(all_company_rows_from_csv):
                    domain = company_row_item["domain"].strip().lower()
                    if not should_process_domain(domain, already_processed):
                        continue
                    future = thread_executor.submit(
                        process_single_company, 
                        dict(company_row_item), 
                        idx + 1, 
                        len(all_company_rows_from_csv), 
                        mongo_db_collection, 
                        url_resolver_instance, 
                        gemini_api_client_instance, 
                        cli_args, 
                        shared_stats_dict, 
                        stats_access_lock, 
                        shared_api_call_timestamp, 
                        api_timestamp_lock,
                        slack_notifier,
                    )
                    task_futures.append(future)
                for future_item in concurrent.futures.as_completed(task_futures):
                    try:
                        company_name_processed, status_message = future_item.result()
                        if status_message == "Processed":
                            domain = company_name_processed.strip().lower()
                            save_processed_domain(meta_file_path, domain)
                    except Exception as exc_future:
                        slack_notifier.send_message(f":rotating_light: *Critical API Error*\n{str(exc_future)}") # changes made by me
                        logger.error(f"A company processing task generated an unhandled exception: {exc_future}")
                        os._exit(1) # changes made by me
    except Exception as main_exc: # changes made by me
        slack_notifier.send_message(f":rotating_light: *Critical Error in Main Thread*\n{str(main_exc)}") # changes made by me
        logger.error(f"Critical error in main: {main_exc}")
        os._exit(1) # changes made by me

    overall_end_time = time.time()
    total_processing_duration = overall_end_time - overall_start_time

    #changes made by me
    
    summary_lines = [
        f"- Total companies processed: {shared_stats_dict['companies_processed']}",
        f"- Companies with at least one profile: {shared_stats_dict['companies_with_profile']}",
        f"- Companies with multiple profiles: {shared_stats_dict['companies_with_multiple_profile']}",
        f"- Companies with no profile (or error): {shared_stats_dict['companies_without_profile']}",
        f"- Total leadership profiles found: {shared_stats_dict['total_profiles']}",
        f"- Profiles validated by at least two sources: {shared_stats_dict['profiles_two_sources']}",
        f"- Profiles validated by one source: {shared_stats_dict['profiles_one_source']}",
        f"- Total Gemini API tokens used: {shared_stats_dict['total_tokens_used']}",
        f"- Total Gemini API requests made: {shared_stats_dict['api_requests_made']}",
        f"- Total processing time: {total_processing_duration:.2f} seconds"
    ]

    if shared_stats_dict['companies_processed'] > 0:
        avg_time = total_processing_duration / shared_stats_dict['companies_processed']
        summary_lines.append(f"Average time per company: {avg_time:.2f} seconds")

    #changes made by me
    logger.info("\n--- Overall Processing Summary ---")
    for line in summary_lines:
        logger.info(line)

    #changes made by me
    summary_message = "📊Leadership Processing Summary\n" + "\n".join(summary_lines)
    slack_notifier.send_message(summary_message)

    #logger.info("\n--- Overall Processing Summary ---")
    #logger.info(f"Total companies processed: {shared_stats_dict['companies_processed']}")
    #logger.info(f"Companies with at least one profile: {shared_stats_dict['companies_with_profile']}")
    #logger.info(f"Companies with multiple profiles: {shared_stats_dict['companies_with_multiple_profile']}")
    #logger.info(f"Companies with no profile (or error): {shared_stats_dict['companies_without_profile']}")
    #logger.info(f"Total leadership profiles found: {shared_stats_dict['total_profiles']}")
    #logger.info(f"Profiles validated by at least two sources: {shared_stats_dict['profiles_two_sources']}")
    #logger.info(f"Profiles validated by one source: {shared_stats_dict['profiles_one_source']}")
    #logger.info(f"Total Gemini API tokens used: {shared_stats_dict['total_tokens_used']}")
    #logger.info(f"Total Gemini API requests made: {shared_stats_dict['api_requests_made']}")
    #logger.info(f"Total processing time: {total_processing_duration:.2f} seconds")
    #if shared_stats_dict['companies_processed'] > 0:
    #    logger.info(f"Average time per company: {total_processing_duration / shared_stats_dict['companies_processed']:.2f} seconds") 
    logger.info("URLResolver has been closed (Selenium drivers quit).")

    

if __name__ == "__main__":
    main()
    