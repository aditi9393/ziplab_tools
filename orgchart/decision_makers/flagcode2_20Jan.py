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
                        int(role.get("start_year", 0) or 0),
                        int(role.get("start_month", 0) or 0)
                    ),
                    reverse=True
                )
                last_non_boston_role = non_boston_roles[0]
                last_non_boston_start_year = int(last_non_boston_role.get("start_year", 0) or 0)
                if current_start_year > last_non_boston_start_year:
                    last_non_boston_role["is_present"] = "false"
                    classification, reason = classify_profile(record, company_name)
    return "manualcheck", "Recheck2"


def classify_profile(record, company_name):
    """
    Classify a single record based on the rules described.
    Returns (label, reason).
    """
    company_to_check = company_name.lower()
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
        'chief product officer', 'president', 'directeur', 'direktor', 'direttore', 
        'diretor', 'partner', 'jefe', 'plant manager'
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
        'professor', 'lecturer', 'chairman', 'chair', 'investor', 'angel', 'teacher',
        'board', 'advisor', 'founder', 'instructor', 'faculty', 'member', 'host',
        'mentor', 'consultant', 'volunteer', 'president'
    ]
    parttime_keywords_lower = set(d.lower() for d in part_time_keywords)

    present_exps = [exp for exp in experiences if exp.get("is_present", "").lower() == "true"]
    is_present_count = len(present_exps)

    # Retired scenario
    headline_lower = record.get("headline", "").lower()
    if re.search("retired", headline_lower):
        return "invalid", "Retired"

    # Checking where multiple present scenario
    if is_present_count <= 5 and is_present_count > 1:
        all_same_company = True
        any_decision_maker = False
        check_lower = company_name.lower()
        for exp in present_exps:
            exp_company = exp.get("companyName", "").strip().lower()
            if check_lower not in exp_company:
                job_title_lower = exp.get("jobTitle", "").lower()
                if any(tkw in job_title_lower for tkw in parttime_keywords_lower):
                    all_same_company = True
                else:
                    all_same_company = False
                break

        if all_same_company:
            for exp in present_exps:
                job_title_lower = exp.get("jobTitle", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    any_decision_maker = True
                    break
            if any_decision_maker:
                return "valid", "All present experiences match company and is decision-maker"

    if connections < 30 and followers < 30 and is_verified_bool:
        for exp in experiences:
            cmp_name = exp.get("companyName", "").strip().lower()
            if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true":
                job_title_lower = exp.get("jobTitle", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    return "valid", "Low connection but verified and meets all valid criteria"
        return "invalid", "Too low connections"

    if total_experiences <= 1:
        if is_verified_bool:
            for exp in experiences:
                cmp_name = exp.get("companyName", "").strip().lower()
                if (company_check_lower in cmp_name 
                    and exp.get("is_present", "").lower() == "true" 
                    and int(exp.get("start_year", "").replace(",","").strip()) > 2019):
                    job_title_lower = exp.get("jobTitle", "").lower()
                    if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                        return "valid", "Low experience count but verified and meets all valid criteria"
        else:
            return "invalid", "1 or fewer total experiences"

    # current job at company_to_check has invalid job title => invalid
    for exp in experiences:
        cmp_name = exp.get("companyName", "").strip().lower()
        if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true":
            job_title_lower = exp.get("jobTitle", "").lower()
            for pattern in invalid_jobtitle_regexes:
                if re.search(pattern, job_title_lower):
                    return "invalid", "Not a decision maker at current company"

    # valid if total_experiences >= 3, has a current job at mapped_comp w/ decision-maker,
    #    and connections > 30 or followers > 30, is_present_count == 1
    if (connections > 30 or followers > 30) and is_present_count == 1:
        for exp in experiences:
            cmp_name = exp.get("companyName", "").strip().lower()
            if company_check_lower in cmp_name and exp.get("is_present", "").lower() == "true":
                job_title_lower = exp.get("jobTitle", "").lower()
                if any(dmkw in job_title_lower for dmkw in dm_keywords_lower):
                    return "valid", "Meets all valid criteria"

    if (re.search(r"\bintern\b", headline_lower) or "student" in headline_lower):
        return "invalid", "Working as intern/student"

    if (company_check_lower in headline_lower):
        if any(dmkw in headline_lower for dmkw in dm_keywords_lower):
            return "valid", "Headline shows decision-maker role at company"

    return "manualcheck", "Does not meet other conditions"


def process_file(input_path):
    """
    Process one file, e.g. "profiles_Apple_Inc.jl"
    - Derive company name from filename (remove 'profiles_' prefix, '.jl' suffix, replace '_' with spaces).
    - For each line: classify using classify_profile + possibly update_is_present_with_overlap.
    - Write updated records to <company_name>_output.jl
    - Write a detailed CSV <company_name>_outputcsv.csv
    - Return (company_name, valid_count, invalid_count, manualcheck_count)
    """

    filename = os.path.basename(input_path)  # e.g. "profiles_Apple_Inc.jl"
    raw_company = filename[len("profiles_"):-len(".jl")]  
    company_name = raw_company.replace("_", " ")

    output_jl  = f"{company_name}_output.jl"
    output_csv = f"{company_name}_outputcsv.csv"

    valid_count = 0
    invalid_count = 0
    manualcheck_count = 0

    csv_data = []

    with open(input_path, "r", encoding="utf-8") as infile, \
         open(output_jl, "w", encoding="utf-8") as out_jl:

        for line in infile:
            line = line.strip()
            if not line:
                continue

            record_data = json.loads(line)

            classification, reason = classify_profile(record_data, company_name)
            if classification == "manualcheck":
                classification, reason = update_is_present_with_overlap(record_data, company_name)

            record_data["is_valid"] = classification
            record_data["reason"]   = reason

            if classification == "valid":
                valid_count += 1
            elif classification == "invalid":
                invalid_count += 1
            else:
                manualcheck_count += 1

            out_jl.write(json.dumps(record_data, ensure_ascii=False) + "\n")

            experiences = record_data.get("experience", [])
            pos0 = experiences[0] if len(experiences) > 0 else {}
            pos1 = experiences[1] if len(experiences) > 1 else {}

            present_exps = [exp for exp in experiences
                            if exp.get("is_present", "").lower() == "true"]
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
                "is_valid":               classification,
                "reason":                 reason
            }
            csv_data.append(csv_row)

    print(f"--- Results for {company_name} ---")
    print(f"VALID: {valid_count}")
    print(f"INVALID: {invalid_count}")
    print(f"MANUALCHECK: {manualcheck_count}")
    print("=================================")

    # Write the detailed CSV with all records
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

    # Return counts so we can build a single batch summary
    return (company_name, valid_count, invalid_count, manualcheck_count)


def main():
    folder_path = "/Users/apple/ws/org_chart_gen/tmp/V2/processed_raw"  # change as needed
    pattern = os.path.join(folder_path, "profiles_*.jl")

    files = glob.glob(pattern)
    if not files:
        print(f"No files found matching '{pattern}'. Check your folder path and filenames.")
        return

    # We'll gather summary for each file here
    summary_data = []

    for file_path in files:
        company_name, vcount, icount, mcount = process_file(file_path)
        # keep track of it
        summary_data.append({
            "filename":     company_name,
            "valid":        vcount,
            "invalid":      icount,
            "manualcheck":  mcount
        })

    # After processing all files, write ONE batch_summary.csv
    summary_csv = "batch_summary.csv"
    with open(summary_csv, "w", newline="", encoding="utf-8") as sum_file:
        fieldnames_sum = ["filename", "valid", "invalid", "manualcheck"]
        writer_sum = csv.DictWriter(sum_file, fieldnames=fieldnames_sum)
        writer_sum.writeheader()
        for row in summary_data:
            writer_sum.writerow(row)

    print("All files processed. See 'batch_summary.csv' for the combined summary.")


if __name__ == "__main__":
    main()
