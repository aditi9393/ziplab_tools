import os
import glob
import json
import re
import csv

def update_is_present_with_overlap(record, company_name):

    experiences = record["experience"]

    current_entries = [exp for exp in experiences if exp["is_present"] == "true"]
    non_present_entries = [exp for exp in experiences if exp["is_present"] == "false"]


    
    if len(current_entries) > 1:
        # Sort the "is_present" roles by start year and month (desc)
        current_entries.sort(
            key=lambda exp: (
                int(exp.get("start_year", 0) or 0),  # Default to 0 if start_year is empty
                int(exp.get("start_month", 0) or 0)  # Default to 0 if start_month is empty
            ),
            reverse=True
        )
        for i, exp in enumerate(current_entries):
            if i == 0:
                exp["is_present"] = "true"
            else:
                exp["is_present"] = "false"

    for exp in current_entries:
        if exp["is_present"] == "true":
            current_start_year = int(exp.get("start_year", 0) or 0)  # Default to 0 if start_year is empty
            non_boston_roles = [
                role for role in non_present_entries if company_name not in role["companyName"]
            ]
            if non_boston_roles:
                # Sort non-Boston roles by start year and month (desc)
                non_boston_roles.sort(
                    key=lambda role: (
                        int(role.get("start_year", 0) or 0),  # Default to 0 if start_year is empty
                        int(role.get("start_month", 0) or 0)  # Default to 0 if start_month is empty
                    ),
                    reverse=True
                )
                last_non_boston_role = non_boston_roles[0]
                last_non_boston_start_year = int(last_non_boston_role.get("start_year", 0) or 0)  # Default to 0 if start_year is empty
                
                if current_start_year > last_non_boston_start_year:
                    last_non_boston_role["is_present"] = "false"
                    ####Checking####
                    classification, reason = classify_profile(record, company_name)
                    #print ("printing where manual")
                    #print (classification, reason)
    return "manualcheck", "Recheck2"


def classify_profile(record, company_name):

    #print (company_name)
    """
    Classify a single record based on the rules described.
    Returns (label, reason).

    We determine 'company_to_check' from record['mapped_comp'] if present.
    If 'mapped_comp' is missing, default to "" (no match).
    """

    company_to_check = company_name.lower()
    #print ("company to check")
    #print (company_to_check)
    connections_str = record.get("connections", "0").replace(",", "").strip()
    followers_str   = record.get("followers", "0").replace(",", "").strip()
    is_verified_bool = bool(record.get("is_verified", False))

    # Safely parse connections/followers
    try:
        connections = int(connections_str)
    except ValueError:
        connections = 0
    try:
        followers = int(followers_str)
    except ValueError:
        followers = 0

    experiences = record.get("experience", [])
    total_experiences = len(experiences)
    company_check_lower = company_name.lower()
    # Decision-maker keywords
    decision_maker_keywords = [
        'ceo', 'cfo', 'coo', 'cto', 'president', 'vp', 'vice president',
        'managing director', 'general manager', 'director', 'head', 'leader', 'owner',
        'founder', 'principal', 'chairperson', 'decision maker', 'board',
        'chief executive officer', 'chief financial officer', 'chief operations officer',
        'chief technology officer', 'chief marketing officer', 'chief information officer',
        'chief procurement officer', 'chief human resources officer', 'chro',
        'chief product officer', 'president', 'directeur', 'direktor', 'direttore', 'diretor', 'partner', 'jefe', 'plant manager'
    ]
    dm_keywords_lower = set(k.lower() for k in decision_maker_keywords)

    # Invalid job title patterns
    invalid_jobtitle_regexes = [
        r"\bintern\b",  # avoid matching "international"
        r"student",
        r"retired",
        r"\bpersonal assistant\b",
        r"\bexecutive assistant\b",
        r"\bassistant to\b"
    ]

    part_time_keywords = [
        'professor', 'lecturer', 'chairman', 'chair', 'investor', 'angel', 'teacher', 'board', 'advisor', 'founder', 'instructor', 'faculty', 'member', 'host', 'mentor', 'consultant', 'volunteer', 'president'
    ]
    parttime_keywords_lower = set(d.lower() for d in part_time_keywords)

    present_exps = [
        exp for exp in experiences
        if exp.get("is_present", "").lower() == "true"
    ]
    is_present_count = len(present_exps)

    #print (is_present_count)

    #Retired scenario
    headline_lower = record.get("headline", "").lower()
    if re.search("retired", headline_lower):
        return "invalid", "Retired"    
    

    # Checking where multiple to present scenario
    
    if is_present_count <= 5 and is_present_count > 1:
        # check if *all* present exps match company_to_check
        all_same_company = True
        any_decision_maker = False

        check_lower = company_name.lower()
        #print (check_lower)
        for exp in present_exps:
            exp_company = exp.get("companyName", "").strip().lower()
            #print (exp_company)
            if check_lower not in exp_company:
                job_title_lower = exp.get("jobTitle", "").lower()
                #print (job_title_lower)
                if any(tkw in job_title_lower for tkw in parttime_keywords_lower):
                    #cprint ("matched??")
                    all_same_company = True 
                else:
                    all_same_company = False
                break
        
        # if all are the same company, check if at least 1 is decision-maker
        #print (all_same_company)
        #print (all_same_company)
        if all_same_company:
            for exp in present_exps:
                job_title_lower = exp.get("jobTitle", "").lower()
                #print (job_title_lower)
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    any_decision_maker = True
                    break
            if any_decision_maker:
                # This triggers the new rule => short-circuit to "valid"
                return "valid", "All present experiences match company and is decision-maker"

    #if is_present_count > 3:
    #    return "manualcheck", "More than 2 concurrent present jobs"

    if connections < 30 and followers < 30 and is_verified_bool:
        for exp in experiences:
            cmp_name = exp.get("companyName", "").strip().lower()
            if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true":
                job_title_lower = exp.get("jobTitle", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    return "valid", "Low connection but verified and meets all valid criteria"
        return "invalid", "Too low connections"
    # 3a) If connections < 30 AND followers < 30 => invalid
    #if connections < 30 and followers < 30:
    #    return "invalid", "Insufficient connections/followers (<30)"

    # 2) If total_experiences <= 2 => "invalid" unless is_verified => "manualcheck"
    if total_experiences <= 1:
        if is_verified_bool:
            for exp in experiences:
                cmp_name = exp.get("companyName", "").strip().lower()
                if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true" and int(exp.get("start_year", "").replace(",","").strip()) > 2019:
                    job_title_lower = exp.get("jobTitle", "").lower()
                    if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                        return "valid", "Low experience count but verified and meets all valid criteria"
        else:
            return "invalid", "1 or fewer total experiences"



    # 3b) If current job at company_to_check has invalid job title => invalid (or override)
    company_check_lower = company_name.lower()
    #print (company_check_lower)
    for exp in experiences:
        # Trim & lowercase both sides for reliable matching
        cmp_name = exp.get("companyName", "").strip().lower()
        #print (cmp_name, "and ", 
        if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true":
            job_title_lower = exp.get("jobTitle", "").lower()
            for pattern in invalid_jobtitle_regexes:
                #print (pattern)
                if re.search(pattern, job_title_lower):
                    return "invalid", "Not a decision maker at current company"

    # 4) "valid" if total_experiences >= 3, has a current job at mapped_comp w/ decision-maker keyword,
    #    and connections > 30, followers > 30
    if (connections > 30 or followers > 30) and is_present_count == 1:
        for exp in experiences:
            cmp_name = exp.get("companyName", "").strip().lower()
            if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true":
                job_title_lower = exp.get("jobTitle", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    return "valid", "Meets all valid criteria"


    headline_lower = record.get("headline", "").lower()
    if (re.search(r"\bintern\b", headline_lower)
        or "student" in headline_lower):
        return "invalid", "Working as intern/student"

    #print ("code running")

    headline_lower = record.get("headline", "").lower()
    #print (headline_lower)
    #print(company_to_check)
    if (company_to_check in headline_lower):
        #print ("company in headlline found")
        if any(dmkw in headline_lower for dmkw in dm_keywords_lower):
            #print ("valid")
            #print (headline_lower)
            #print (company_to_check)
            return "valid", "Headline shows decision-maker role at company"



    # 5) Otherwise => "manualcheck"
    return "manualcheck", "Does not meet other conditions"


def process_file(input_path):
    """
    Process one file, e.g. "profiles_Apple_Inc.json"
    - Derive company_name from the filename (remove 'profiles_' prefix, '.json' suffix, replace '_' with spaces).
    - For each line (JSON object), classify using classify_profile.
    - Write updated records to <company_name>_output.jl.
    - Write CSV with columns requested, named <company_name>_outputcsv.csv.
    - Print how many are valid/invalid/manualcheck.
    """

    # 1) Extract company name from filename
    filename = os.path.basename(input_path)  # e.g. "profiles_Apple_Inc.json"
    # Remove "profiles_" prefix and ".json" suffix
    # Make sure the file name actually matches that structure
    raw_company = filename[len("profiles_"):-len(".jl")]  # e.g. "Apple_Inc"
    # Replace underscores with spaces
    company_name = raw_company.replace("_", " ")

    # Output paths
    output_jl  = f"{company_name}_output.jl"
    output_csv = f"{company_name}_outputcsv.csv"

    valid_count = 0
    invalid_count = 0
    manualcheck_count = 0

    # We'll collect the CSV rows here
    csv_data = []

    with open(input_path, "r", encoding="utf-8") as infile, \
         open(output_jl, "w", encoding="utf-8") as out_jl:

        for line in infile:
            line = line.strip()
            if not line:
                continue  # skip empty lines

            # Parse JSON from each line
            record_data = json.loads(line)

            # Classify
            classification, reason = classify_profile(record_data, company_name)
            if classification == "manualcheck":
                classification, reason = update_is_present_with_overlap(record_data,company_name)
            record_data["is_valid"] = classification
            record_data["reason"] = reason

            # Update counters
            if classification == "valid":
                valid_count += 1
            elif classification == "invalid":
                invalid_count += 1
            else:
                manualcheck_count += 1

            # Write updated record to .jl
            out_jl.write(json.dumps(record_data, ensure_ascii=False) + "\n")

            # Prepare data for CSV
            experiences = record_data.get("experience", [])
            pos0 = experiences[0] if len(experiences) > 0 else {}
            pos1 = experiences[1] if len(experiences) > 1 else {}

            present_exps = [
                exp for exp in experiences
                if exp.get("is_present", "").lower() == "true"
            ]
            is_present_count = len(present_exps)

            linkedin_url = "https://linkedin.com/in/" + record_data.get("memberIdentity", "")

            csv_row = {
                "username":               record_data.get("fullName", ""),
                "memberIdentity":         record_data.get("memberIdentity", ""),
                "profileLink":            linkedin_url,
                "connections":            record_data.get("connections", ""),
                "followers":              record_data.get("followers", ""),
                "firstname":              record_data.get("firstName", ""),
                "lastname":               record_data.get("lastName", ""),
                "country":                record_data.get("country", ""),
                "city":                   record_data.get("city", ""),
                "headline":               record_data.get("headline", ""),
                
                "position0_companyname":  pos0.get("companyName", ""),
                "position0_title":        pos0.get("jobTitle", ""),
                "position0_start_year":   pos0.get("start_year", ""),
                "position0_start_month":  pos0.get("start_month", ""),
                "position0_end_year":     pos0.get("end_year", ""),
                "position0_end_month":    pos0.get("end_month", ""),
                
                "position1_companyname":  pos1.get("companyName", ""),
                "position1_title":        pos1.get("jobTitle", ""),
                "position1_start_year":   pos1.get("start_year", ""),
                "position1_start_month":  pos1.get("start_month", ""),
                "position1_end_year":     pos1.get("end_year", ""),
                "position1_end_month":    pos1.get("end_month", ""),
                "is_present_count":       is_present_count,
                "is_verified":            record_data.get("is_verified", ""),
                "is_valid":                record_data.get("is_valid", ""),
                "reason":                 record_data.get("reason", "")
            }
            csv_data.append(csv_row)

    # Print summary
    print(f"--- Results for {company_name} ---")
    print(f"VALID: {valid_count}")
    print(f"INVALID: {invalid_count}")
    print(f"MANUALCHECK: {manualcheck_count}")
    print("=================================")

    # Write CSV
    fieldnames = [
        "username",
        "memberIdentity",
        "profileLink",
        "connections",
        "followers",
        "firstname",
        "lastname",
        "country",
        "city",
        "headline",
        "position0_companyname",
        "position0_title",
        "position0_start_year",
        "position0_start_month",
        "position0_end_year",
        "position0_end_month",
        "position1_companyname",
        "position1_title",
        "position1_start_year",
        "position1_start_month",
        "position1_end_year",
        "position1_end_month",
        "is_present_count",
        "is_verified",
        "is_valid",
        "reason"
    ]

    with open(output_csv, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        for row in csv_data:
            writer.writerow(row)


def main():
    """
    Main entry point:
    1) Provide a folder path containing files matching 'profiles_<companyname>.json'
    2) For each matching file, we process it with 'process_file'
       and produce <companyname>_output.jl and <companyname>_outputcsv.csv
    """

    folder_path = "/Users/apple/ws/org_chart_gen/tmp/V2/processed_raw"  # Change to your folder
    pattern = os.path.join(folder_path, "profiles_*.jl")

    files = glob.glob(pattern)
    if not files:
        print(f"No files found matching '{pattern}'. Check your folder path and filenames.")
        return

    for file_path in files:
        process_file(file_path)


if __name__ == "__main__":
    main()
