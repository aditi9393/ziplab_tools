import csv
import re
import os
import json
from pymongo import MongoClient, UpdateOne
from collections import defaultdict
from datetime import datetime


# ----------------------------------- helper functions ---------------------------------------- #
def sanitize_text(text):
    # Remove or replace characters not allowed in filenames
    return re.sub(r'[<>:"/\\|?*\n\r\t]', '_', text)

def parse_date_part(date_str, part):
    """Helper to extract year/month from ISO format."""
    if not date_str:
        return 0
    try:
        dt = datetime.fromisoformat(date_str.rstrip("Z"))
        return dt.year if part == "year" else dt.month
    except Exception:
        return 0

# --------------------------------- flagging functions ---------------------------------------- #

def update_is_present_with_overlap(record, company_name_lower, company_id_str):
    experiences = record.get("experience", [])

    part_time_keywords = [
        'professor', 'lecturer', 'chairman', 'chair', 'investor', 'angel', 'teacher',
        'board', 'advisor', 'founder', 'instructor', 'faculty', 'member', 'host',
        'mentor', 'consultant', 'volunteer', 'non executive',
        'coach', 'coaching', 'owner', 'part time', 'part-time', 'sleeping', 'guest',
        'advisory', 'lp', 'gp', 'limited partner', 'influencer', 'actor', 'youtube',
        'you tube', 'you-tube', 'expert'
    ]
    parttime_keywords_lower = set(k.lower() for k in part_time_keywords)

    def contains_part_time_keyword(title):
        if not title:
            return False
        title_lower = title.lower()
        return any(re.search(r'\b' + re.escape(k) + r'\b', title_lower) for k in parttime_keywords_lower)
            
    # Step 1: Collect valid present dates
    valid_dates = []
    for exp in experiences:
        if not exp.get("duration", {}).get("present", False):
            continue
        if contains_part_time_keyword(exp.get("title", "")):
            continue
        year = parse_date_part(exp.get("duration", {}).get("start"), "year")
        month = parse_date_part(exp.get("duration", {}).get("start"), "month")
        valid_dates.append(year * 100 + month)

    max_date = max(valid_dates) if valid_dates else -1

    # Step 2: Set is_present based on max_date
    for exp in experiences:
        year = parse_date_part(exp.get("duration", {}).get("start"), "year")
        month = parse_date_part(exp.get("duration", {}).get("start"), "month")
        date_val = year * 100 + month
        if contains_part_time_keyword(exp.get("title", "")):
            exp["present"] = "false"
        else:
            exp["present"] = "true" if date_val == max_date and max_date != -1 else "false"

    classification, reason = classify_profile(record, company_name_lower, company_id_str)
    return classification, reason


def company_matches_exp(exp, target_name_lower, target_id_str):
    """
    Returns True if the experience matches the target company
    by EITHER:
      1) target_name_lower is in exp['companyName'].lower()
      OR
      2) target_id_str is found in exp['companyUrl']
    """
    cmp_name_lower = exp.get("company", {}).get("name", "").strip().lower()
    cmp_url_lower  = exp.get("company", {}).get("lnkd_url1", "").strip().lower()

    # match by name
    name_match = False
    if target_name_lower:
        name_match = (target_name_lower in cmp_name_lower)

    # match by ID (we simply check if target_id_str is in the URL)
    # e.g. if target_id_str="1482", the URL might be "https://www.linkedin.com/company/1482/"
    id_match = False
    if target_id_str:
        id_match = ("/" + target_id_str + "/" in cmp_url_lower)
        

    return name_match or id_match


def classify_profile(record, company_name_lower, company_id_str):
    """
    Classify a single record based on your typical rules:
      - If no current role at target => "invalid"
      - If multiple present roles but some are 'coach' or 'consultant' => ignore those part-time roles
      - If there's exactly one present role or multiple all-same-company => check DM keywords, connections, etc.
      - Return "valid", "invalid", or "manualcheck".

    We rely on 'company_matches_exp(exp, company_name_lower, company_id_str)'
    to see if a role matches the target by name or numeric ID.
    """

    # 1) Basic fields
    experiences = record.get("experience", [])
    present_exps = [exp for exp in experiences if exp.get("duration", {}).get("present") == True]
    # debugging print
    # print(present_exps)
    headline_lower = record.get("miniprofile", {}).get("headline", "").lower()

    connections_str = record.get("miniprofile", {}).get("connections", "0").replace(",", "").strip()
    followers_str   = record.get("miniprofile", {}).get("followers", "0").replace(",", "").strip()
    try:
        connections = int(connections_str)
    except ValueError:
        connections = 0
    try:
        followers = int(followers_str)
    except ValueError:
        followers = 0

    is_verified_bool = bool(record.get("is_verified", False))
    total_experiences = len(experiences)
    is_present_count = len(present_exps)

    # 2) Decision maker keywords
    decision_maker_keywords = [
        'president', 'vp', 'vice president',
        'managing director', 'general manager', 'director', 'head', 'leader', 'owner',
        'founder', 'principal', 'chairperson', 'decision maker', 'board', 'directeur', 'direktor', 'direttore',
        'diretor', 'partner', 'jefe', 'plant manager', 'liderazgo', 'site lead'
    ]
    dm_keywords_lower = set(k.lower() for k in decision_maker_keywords)

    # 3) Invalid job title patterns
    invalid_jobtitle_regexes = [
        r"\bintern\b",  # Avoid matching "international"
        r"student",
        r"retired",
        r"\bpersonal assistant\b",
        r"\bexecutive assistant\b",
        r"\bassistant to\b",
        r"^(?!.*\bdirector\b)(?!.*\bgeneral\s+manager\b)(?=.*\bmanager\b).*$"
    ]

    # 4) Part-time keywords (now includes "coach"/"coaching")
    part_time_keywords = [
        'professor', 'lecturer', 'chairman', 'chair', 'investor', 'angel', 'teacher',
        'board', 'advisor', 'founder', 'instructor', 'faculty', 'member', 'host',
        'mentor', 'consultant', 'volunteer', 'non executive',
        'coach',         # NEW
        'coaching', 'owner', 'part time', 'part-time', 'sleeping', 'guest', 'advisory', 'LP','GP', 'Limited Partner', 'influencer', 'actor', 'youtube', 'you tube', 'you-tube', 'expert'       # NEW
    ]
    parttime_keywords_lower = set(d.lower() for d in part_time_keywords)

    # ==============================================
    # 1) If NO present role matches the target => invalid
    # ==============================================
    
    has_present_target = False
    for exp in present_exps:
        match = company_matches_exp(exp, company_name_lower, company_id_str)
        # Debugging print
        # print(f"Checking company match for exp: {exp.get('company', {}).get('name', '')} | {exp.get('company', {}).get('lnkd_url1', '')} -> Match: {match}")
        if match:
            has_present_target = True
            break
        
    if not has_present_target:
        return "invalid", "Moved to a new Company"

    if connections < 40 and followers < 40 and is_verified_bool:
        # Only valid if a present target role with DM keywords
        for exp in present_exps:
            if company_matches_exp(exp, company_name_lower, company_id_str):
                job_title_lower = exp.get("title", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    return "valid", "Low connection but verified"
        return "invalid", "Too low connections"


    # ==============================================
    # 2) Headline says "retired" => invalid
    # ==============================================
    if "retired" in headline_lower:
        return "invalid", "Retired"
    
    # ==============================================
    # 2.1) Handle Human Resources Partner
    # ==============================================

    # NEW: Handle specific HR Business Partner scenarios
    for exp in present_exps:
        if company_matches_exp(exp, company_name_lower, company_id_str):
            job_title_lower = exp.get("title", "").lower()
            # If the title contains a full "HR Business Partner" or "Human Resources Partner"
            if "partner" in job_title_lower and any(x in job_title_lower for x in ["human resource", "hr", "human resources"]):
                # If no overriding keywords (like vp, director, or head) are present, mark as invalid
                if not any(keyword in job_title_lower for keyword in ["vp", "director", "head", "vice president", "svp", "gm", "general manager"]):
                    return "invalid", "Not a decision maker"
            # Else if a generic "partner" is present (and not as part of an HR phrase), mark as valid
            elif "partner" in job_title_lower:
                # print(f"{record.get('memberIdentity')}")
                # sys.exit()
                return "valid", "Meets criteria"    

        # --- New check: Evaluate all target experiences ---
    valid_target_found = False
    for exp in present_exps:
        if company_matches_exp(exp, company_name_lower, company_id_str):
            job_title_lower = exp.get("title", "").lower()
            # Skip invalidation if "general manager" is present (handled by regex already)
            # Check that the job title contains a decision-maker keyword 
            # and does not match any invalid pattern.
            if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                if not any(re.search(pattern, job_title_lower) for pattern in invalid_jobtitle_regexes):
                    valid_target_found = True
                    break
    if valid_target_found:
        return "valid", "Valid target role exists"

    # ==============================================
    # 3) Multiple Present Scenario (1 < count <= 5)
    #    But ignore roles that are "coach" or "consultant," etc.
    # ==============================================

    # New logic for handling multiple present roles:


    # ==============================================
    # 4) Low connections & followers but verified => possible valid
    # ==============================================
    if connections < 40 and followers < 40:
        if not is_verified_bool:
            return "invalid", "Too low connections"
        else:
            # For verified profiles, still require a decision-maker keyword
            for exp in present_exps:
                if company_matches_exp(exp, company_name_lower, company_id_str):
                    job_title_lower = exp.get("title", "").lower()
                    if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                        return "valid", "Low connection but verified"
            return "invalid", "Too low connections"

    # ==============================================
    # 5) If total_experiences <= 1 => check verified + present DM
    # ==============================================
    if total_experiences <= 1:
        if is_verified_bool:
            for exp in present_exps:
                if company_matches_exp(exp, company_name_lower, company_id_str):
                    sy = sy = parse_date_part(exp.get("duration", {}).get("start", ""), "year")
                    if sy > 2000:
                        job_title_lower = exp.get("title", "").lower()
                        if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                            return "valid", "Low experience but verified"
        return "invalid", "1 or fewer total experiences"


    # ==============================================
    # 7) Large connections & 1 present => check DM
    # ==============================================
    if (connections > 40 or followers > 40) and is_present_count == 1:
        for exp in present_exps:
            if company_matches_exp(exp, company_name_lower, company_id_str):
                job_title_lower = exp.get("title", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    return "valid", "Meets criteria"

    # ==============================================
    # 8) Headline says "intern" or "student" => invalid
    # ==============================================
    if re.search(r"\bintern\b", headline_lower) or "student" in headline_lower:
        return "invalid", "Intern or Student"

    # ==============================================
    # FALLBACK => manualcheck
    # ==============================================
    return "manualcheck", "Needs human review"


def mongo_to_csv( mapped_key, mapped_comp, records):
    output_dir = "ingestion/tmp/raw_csv"
    os.makedirs(output_dir, exist_ok=True) 

    clean_mapped_comp = sanitize_text(mapped_comp)

    output_csv = f"{output_dir}/{mapped_key}_{clean_mapped_comp}_output.csv"

    fieldnames = [
        "username", "memberIdentity", "profileLink", "connections", "followers",
        "is_manualcheck", "is_valid", "reason", "firstname", "lastname", "country", "city", "headline",
        "position0_companyname", "position0_title", "position0_start_year", "position0_start_month",
        "position0_end_year", "position0_end_month",
        "position1_companyname", "position1_title", "position1_start_year", "position1_start_month",
        "position1_end_year", "position1_end_month",
        "is_present_count", "is_verified", "website_desc", "mapped_key", "mapped_comp"
    ]

    with open(output_csv, "w", newline="", encoding="utf-8") as out_csv:
        writer = csv.DictWriter(out_csv, fieldnames=fieldnames)
        writer.writeheader()

        for record in records:

            experiences = record.get("experience", [])
            pos0 = experiences[0] if len(experiences) > 0 else {}
            pos1 = experiences[1] if len(experiences) > 1 else {}

            is_present_count = sum(
                1 for exp in experiences if str(exp.get("present", "")).lower() == "true"
            )

            row = {
                "username":               record.get("miniprofile", {}).get("name", ""),
                "member_identity":         record.get("uid", ""),
                "profile_link":            record.get("url", ""),
                "connections":            record.get("miniprofile", {}).get("connections", ""),
                "followers":              record.get("miniprofile", {}).get("followers", ""),
                "is_manualcheck":         record.get("is_manualcheck", False),
                "is_valid":               record.get("is_valid", ""),
                "reason":                 record.get("reason", ""),
                "firstname":              record.get("miniprofile", {}).get("first_name", ""),
                "lastname":               record.get("miniprofile", {}).get("last_name", ""),
                "country":                record.get("miniprofile", {}).get("location", {}).get("country", ""),
                "city":                   record.get("miniprofile", {}).get("location", {}).get("city", ""),
                "headline":               record.get("miniprofile", {}).get("headline", ""),

                "position0_companyname":  pos0.get("company", {}).get("name", ""),
                "position0_title":        pos0.get("title", ""),
                "position0_start_year":   parse_date_part(pos0.get("duration", {}).get("start"), "year") if pos0.get("duration", {}).get("start", "") else "",
                "position0_start_month":  parse_date_part(pos0.get("duration", {}).get("start"), "month") if pos0.get("duration", {}).get("start", "") else "",
                "position0_end_year":     parse_date_part(pos0.get("duration", {}).get("end"), "year") if pos0.get("duration", {}).get("end", "") else "",
                "position0_end_month":    parse_date_part(pos0.get("duration", {}).get("end"), "month") if pos0.get("duration", {}).get("end", "") else "",

                "position1_companyname":  pos1.get("company", {}).get("name", ""),
                "position1_title":        pos1.get("title", ""),
                "position1_start_year":   parse_date_part(pos1.get("duration", {}).get("start"), "year") if pos1.get("duration", {}).get("start", "") else "",
                "position1_start_month":  parse_date_part(pos1.get("duration", {}).get("start"), "month") if pos1.get("duration", {}).get("start", "") else "",
                "position1_end_year":     parse_date_part(pos1.get("duration", {}).get("end"), "year") if pos1.get("duration", {}).get("end", "") else "",
                "position1_end_month":    parse_date_part(pos1.get("duration", {}).get("end"), "month") if pos1.get("duration", {}).get("end", "") else "",

                "is_present_count":       is_present_count,
                "is_verified":            record.get("is_verified", ""),
                "website_desc":           record.get("website_desc", ""),
                "mapped_key":             mapped_key,
                "mapped_comp":            clean_mapped_comp
            }
            
            writer.writerow(row)


def mark_uploaded_profiles_reviewed(mongo_collection, batch_folder):
    """
    Iterate CSVs in batch_folder and set review_status = 'pending' in MongoDB,
    grouped and updated in batches by mapped_key.
    """
    updates_by_key = defaultdict(list)

    # Step 1: Collect updates from all CSVs
    for file in os.listdir(batch_folder):
        if not file.endswith(".csv"):
            continue

        full_path = os.path.join(batch_folder, file)
        with open(full_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                search_id = row.get("mapped_key")
                uid = row.get("memberIdentity")
                if search_id and uid:
                    updates_by_key[search_id].append(
                        UpdateOne(
                            {"search_id": search_id, "uid": uid},
                            {"$set": {"review_status": "pending"}}
                        )
                    )

    # Step 2: Run batched updates
    for mapped_key, updates in updates_by_key.items():
        if updates:
            result = mongo_collection.bulk_write(updates, ordered=False)
            print(f"✔️  Updated {result.modified_count} documents for mapped_key={mapped_key}")

    print("✅ All uploaded profiles marked with review_status = 'pending'.")


def flag_missing_is_valid(mongo_collection):
    query = {"is_valid": {"$exists": False}}
    records = mongo_collection.find(query)

    for rec in records:
        mapped_key = rec.get("search_id")
        company_id_str = mapped_key
        uid = rec.get("uid")
        company_name_lower = rec.get("comp_name").lower() if rec.get("comp_name") else ""
        # mapped_comp = company_name_lower

        print(f"→ Classifying: {rec.get('uid')}, comp={company_name_lower}, id={company_id_str}")
        classification, reason = classify_profile(rec, company_name_lower, company_id_str)
        # Check if the record has more than one present role
        present_exps = [exp for exp in rec.get("experience", []) if exp.get("duration", {}).get("present", "") == True]
        if len(present_exps) > 1:
            classification, reason = update_is_present_with_overlap(rec, company_name_lower, company_id_str)

        # Build update payload
        update_fields = {}
        if classification == "valid":
            update_fields["is_manualcheck"] = ""
            update_fields["is_valid"] = True
            update_fields["reason"] = reason
        elif classification == "invalid":
            update_fields["is_manualcheck"] = ""
            update_fields["is_valid"] = False
            update_fields["reason"] = reason
        else:
            update_fields["is_manualcheck"] = True
            update_fields["is_valid"] = ""
            update_fields["reason"] = ""

        if mapped_key and uid:
            mongo_collection.update_one(
                {"search_id": mapped_key, "uid": uid},
                {"$set": update_fields}
            )


def mark_review_pending(mongo_collection):
    print("marking review_pending status")

    base_query = {
        "is_manualcheck": True,
        "review_status": {"$exists": False}
    }

    # Step 1: Get all records matching base criteria
    all_records = list(mongo_collection.find(base_query))

    if not all_records:
        print("No manual-check profiles pending review.")
        return

    print(f"Found {len(all_records)} profiles needing review.")

    # Step 2: Group records by (mapped_key, mapped_comp)
    grouped = defaultdict(list)
    for rec in all_records:
        mapped_key = rec.get("search_id", "unknown_key")
        mapped_comp = rec.get("comp_name", "unknown_comp").lower()
        grouped[(mapped_key, mapped_comp)].append(rec)

    print(f"Preparing CSVs for {len(grouped)} unique mapped_keys.")

    # Step 3: Write one CSV per mapped_key
    for (mapped_key, mapped_comp), records in grouped.items():
        print(f" → Writing CSV for: {mapped_key} ({len(records)} records)")
        mongo_to_csv(mapped_key, mapped_comp, records)


# uri="mongodb://localhost:27017/", collection_name="lnkd_profiles"
def run():
    client = MongoClient("mongodb://localhost:27017/")
    db = client["linkedin_db"]
    collection = db["lnkd_profiles1"]

    print("Running flagging code")
    flag_missing_is_valid(collection)
    print("Finished flagging code")
    # export_manualcheck_csv(collection, "manualcheck_output.csv")
    print("marking review_pending status")
    mark_review_pending(collection)
    print("Done")





if __name__ == "__main__":
    run()
