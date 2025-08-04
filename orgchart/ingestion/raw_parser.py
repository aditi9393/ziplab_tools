import json
import os
from datetime import datetime
from typing import List, Dict, Any

from text_utils import TextNormalizer
from parser_utils import ParserUtils
from mongo import MongoWriter


class LinkedinParser:
    def __init__(self):
        pass

    def parse_experience(self, experience_list):
        result = []
        for job in experience_list or []:
            start_date = self.safe_date(job.get("start_year"), job.get("start_month"))
            end_date = self.safe_date(job.get("end_year"), job.get("end_month")) if not job.get("is_present", "").lower() == "true" else None
            present = job.get("is_present", "").lower() == "true"

            result.append({
                "title": job.get("jobTitle", ""),
                "company": {
                    "name": job.get("companyName", ""),
                    "lnkd_url1": job.get("companyUrl", None)
                },
                "location": job.get("jobLocation", None),
                "description": job.get("jobDescription", None),
                "date1": job.get("jobDateRange", None),
                "date2": job.get("jobDuration", None),
                "duration": {
                    "start": start_date,
                    "end": end_date,
                    "present": present if present else False
                }
            })
        return result

    def parse_education(self, education_list):
        result = []
        for edu in education_list or []:
            result.append({
                "school": {
                    "name": edu.get("schoolName", ""),
                    "lnkd_url1": edu.get("schoolUrl", None)
                },
                "summary": edu.get("eduDescription", None),
                "degree": [edu["eduDegree"]] if edu.get("eduDegree") else None,
                "major": [edu["field_of_study"]] if edu.get("field_of_study") else None,
                "date1": edu.get("eduDateRange", None),
                "duration": {
                    "start": f"{edu.get('start_year')}-01-01T00:00:00.000Z" if edu.get("start_year") else None,
                    "end": f"{edu.get('end_year')}-01-01T00:00:00.000Z" if edu.get("end_year") else None
                }
            })
        return result

    def parse_certifications(self, cert_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        result = []
        for cert in cert_list or []:
            if not cert or not cert.get("certificateName"):
                continue

            issued_raw = cert.get("issued", "").strip()
            issued_date = self._text_to_date(issued_raw) if issued_raw else None

            result.append({
                "name": cert.get("certificateName"),
                "issuer": cert.get("authority") or None,
                "date1": issued_raw,
                "duration": {
                    "start": issued_date.isoformat() + "Z" if issued_date else None
                }
            })

        return result

    def _text_to_date(self, text: str) -> datetime:
        """Helper to convert text to datetime object."""
        for fmt in ("%b %Y", "%B %Y", "%m/%Y", "%Y"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None 
    
    def parse_languages(self, lang_list):
        result = []
        for lang in lang_list or []:
            result.append({
                "language": lang if isinstance(lang, str) else lang.get("language", "")
            })
        return result

    def parse_raw_data(self, record):
        scraping_date = record.get("scrapingDate")
        url = record.get("profileLink", "")
        uid = ParserUtils.get_uid(url)
        profile_id = record.get("linkedinId", "")
        name = record.get("fullName", "")
        first_name = record.get("firstName", "")
        last_name = record.get("lastName", "")
        headline = record.get("headline", "")
        linkedin_url = record.get("profileLink", "")
        summary = record.get("profile_about", "")
        connections = record.get("connections", "")
        followers = record.get("followers", "")
        full_location = record.get("fullLocation", "")
        city = record.get("city", "")
        state = record.get("state", "")
        country = record.get("country", "")
        input_column_c = record.get("inputColumn_C")
        input_column_d = record.get("inputColumn_D")
        search_id, comp_name = ParserUtils.find_mapped_values(input_column_c, input_column_d)
        is_verified = record.get("is_verified", "")
        member_identity = record.get("memberIdentity", "")

        country_code = ParserUtils.get_country_code(country)
        state_code = ParserUtils.get_state_code(state, country_code)

        location = {
            "address": full_location,
            "country": country.lower() if country else "",
            "country_code": country_code,
            "region": state.lower() if state else "",
            "state_code": state_code,
            "city": city.lower() if city else ""
        }

        miniprofile = {
            "name": name,
            "first_name": first_name,
            "last_name": last_name,
            "headline": headline,
            "connections": connections,
            "followers": followers,
            "summary": summary,
            "linkedinUrl": linkedin_url,
            "location": location
        }

        return {
            "url": url,
            "uid": uid,
            "member_identity": member_identity,
            "profile_id": profile_id,
            "search_id": search_id,
            "comp_name": comp_name,
            "is_verified": is_verified,
            "miniprofile": miniprofile,
            "experience": self.parse_experience(record.get("experience")),
            "education": self.parse_education(record.get("education", [])),
            "language": self.parse_languages(record.get("languages", [])),
            "certification": self.parse_certifications(record.get("certifications", [])),
            "skills": record.get("skills", []),
            "job_updated_at": ParserUtils.convert_scraping_date(scraping_date)
        }

    def safe_date(self, year, month):
        if not year:
            return None
        try:
            m = int(month) if month else 1
            y = int(year)
            return datetime(y, m, 1).strftime("%Y-%m-%dT00:00:00.000Z")
        except:
            return None


def process_record(input_file_path, output_file_path, error_file_path, mongo_writer, parser, meta_tracker=None):
    record_num = 0

    os.makedirs(os.path.dirname(input_file_path), exist_ok=True)
    os.makedirs(os.path.dirname(output_file_path), exist_ok=True)
    os.makedirs(os.path.dirname(error_file_path), exist_ok=True)

    # Ensure the files exist (touch equivalent)
    for path in [input_file_path, output_file_path, error_file_path]:
        if not os.path.exists(path):
            with open(path, 'w', encoding='utf-8') as f:
                pass  # Just create the empty file

    # Now safely open all files
    with open(input_file_path, 'r', encoding="utf-8") as infile, \
        open(output_file_path, 'a', encoding="utf-8") as outfile, \
        open(error_file_path, 'a', encoding="utf-8") as errorfile:

        for line in infile:
            records = json.loads(line)
            for record in records:
                try:
                    parsed_record = parser.parse_raw_data(record)
                    print("Parsing record, checking validity")

                    if parsed_record.get("search_id") and not TextNormalizer.has_non_latin_content(parsed_record):
                        print(f"Is a valid record, dumping to json and upserting to mongo")
                        outfile.write(json.dumps(parsed_record, ensure_ascii=False) + "\n")
                        mongo_writer.write(parsed_record) 
          
                    else:
                        errorfile.write(json.dumps(parsed_record, ensure_ascii=False) + "\n")
                        print("Invlid record")
                    

                except json.JSONDecodeError:
                        errorfile.write(json.dumps(parsed_record, ensure_ascii=False) + "\n")
                        pass
                
                
                if meta_tracker:
                    relative_path = os.path.relpath(input_file_path, meta_tracker.base_dir).replace("\\", "/")
                    meta_tracker.update_progress(relative_path, record_num)
                
                record_num += 1


def main():
    
    mongo_writer = MongoWriter(uri="mongodb://localhost:27017/", collection_name="lnkd_profiles")
    parser = LinkedinParser()

    input_file_path = "ingestion_lnkdn/sample_json/input_sample.json"
    output_file_path = "ingestion_lnkdn/output/output1.jsonl"
    error_file_path = "ingestion_lnkdn/output/error.jsonl"

    process_record(input_file_path, output_file_path, error_file_path,mongo_writer, parser)

if __name__ == "__main__":
    main()
                    