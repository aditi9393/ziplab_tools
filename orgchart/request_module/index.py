# stage 1: 
# python request_module/index.py --input_file /Users/dell/Desktop/ziplabs/upsert_requests/input.csv --client "TestClient" --mongo_uri "mongodb://localhost:27017" --tag tag_name --source_profiles false

# stage 2:
# python request_module/index.py --input_file /Users/dell/Desktop/ziplabs/upsert_requests/input.csv --client "TestClient" --mongo_uri "mongodb://localhost:27017" --tag tag_name --source_profiles true

import sys
import os
import csv
import requests
import pandas as pd
import argparse
from datetime import datetime 
from typing import List, Dict, Optional, Any
from dotenv import load_dotenv
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from library.logger import logger
from request_module.mongo import MongoManager 

class RapidAPIClient:
    def __init__(self, headers):
        self.headers = headers

    def fetch_by_domain(self, domain):
        url = f"https://linkedin-data-api.p.rapidapi.com/get-company-by-domain?domain={domain}"
        try:
            response = requests.get(url, headers=self.headers)
            json_data = response.json()

            return json_data
        except Exception as e:
            return {"error": str(e)}
    
class RequestProcessor:
    def __init__(self, mongo_mgr: MongoManager, rapid_client: RapidAPIClient, client_name: str):
        self.mongo = mongo_mgr
        self.rapid = rapid_client
        self.client_name = client_name

    def validate_client_in_db(self):
        known_clients = self.mongo.get_all_clients()
        if self.client_name not in known_clients:
            raise ValueError(f"Client '{self.client_name}' not found in DB. Run with --source_profiles=false first.")

    def get_cached_data(self, domain):
        cache = self.mongo.get_cached_domain(domain)
        if cache.get("success"):
            logger.info(f"cache found for {domain}")
            linkedin_url = cache.get("response", {}).get("data", {}).get("linkedinUrl")
            logger.info(f"found linkedin url: {linkedin_url} for {domain}")
        else:
            logger.info(f"no cache found for {domain}")
            logger.info(f"trying to fetch response from rapidapi")
            resp = self.rapid.fetch_by_domain(domain)
            print(resp)
            if resp.get("success"):
                logger.info(f"response found for {domain}")
                logger.info(f"updating cache for {domain}")
                self.mongo.upsert_cache(domain, resp)
                linkedin_url = resp.get("data", {}).get("linkedinUrl", '')
                if linkedin_url:
                    logger.info(f"found linkedin url: {linkedin_url} for {domain}")
                else:
                    logger.info(f"no linkedin url found for {domain}")
            else:
                logger.info(f"no response found for {domain}")
                resp = self.rapid.fetch_by_domain(domain)
                self.mongo.upsert_cache(domain, resp)
                linkedin_url = ""
                logger.info(f"no linkedin url found for {domain}")

        return linkedin_url

    def process_stage_1(self, records, tag):
        logger.info("processing data\n")
        for rec in records:
            logger.info(f"processing {rec['domain']}")
            try:
                domain = rec["domain"]
                global_id = rec["global_id"]
                company_name = rec["company_name"]

                linkedin_url = self.get_cached_data(domain)

                existing_doc = self.mongo.request_collection.find_one({
                "domain": domain,
                "client": self.client_name
            })

                if existing_doc:
                    logger.info(f"Existing record found for {domain} and client {self.client_name}. Updating.")
                    self.mongo.request_collection.update_one(
                        {"domain": domain, "client": self.client_name},
                        {"$set": {
                            "global_id": global_id,
                            "company_name": company_name,
                            "lnkd_url": linkedin_url,
                            "updated_at": datetime.utcnow()
                        }}
                    )
                else:
                    logger.info(f"No record found for domain={domain} and client={self.client_name}. Inserting new.")
                    request_doc = {
                        "tag": tag,
                        "domain": domain,
                        "global_id": global_id,
                        "client": self.client_name,
                        "company_name": company_name,
                        "lnkd_url": linkedin_url,
                        "lnkd_uuid": "",
                        "updated_at": datetime.utcnow()
                    }
                    self.mongo.upsert_request(request_doc)

                logger.info(f"processed {domain} with lnkd_url: {linkedin_url}")
            except Exception as e:
                logger.error(f"Error processing record {rec.get('domain', 'UNKNOWN')} - Skipping. Reason: {e}")
                continue
        logger.info("done")

    def process_stage_2(self, records):
        self.validate_client_in_db()

        logger.info("processing data\n")
        slack_rows = []
        for rec in records:
            logger.info(f"processing {rec['domain']}")  
            domain = rec["domain"]
            company_name = rec["company_name"]
            global_id = rec["global_id"]

            record = self.mongo.get_record_by_domain_and_client(domain, self.client_name)
            if not record:
                logger.warning(f"No matching record found for {domain} and client {self.client_name}. Skipping.")
                continue

            lnkd_url = record.get("lnkd_url")

            if not lnkd_url:
                logger.info(f"no lnkd_url found for {domain}, fetching from rapidapi")
                lnkd_url = self.get_cached_data(domain)

            lnkd_uuid = None
            if lnkd_url:
                logger.info(f"lnkd_url found for {domain}, checking for lnkd_uuid in cache")
                cache = self.mongo.get_cached_domain(domain)
                lnkd_uuid = cache.get("response", {}).get("data", {}).get("id") if cache else None

                if not lnkd_uuid:
                    logger.info(f"no lnkd_uuid in cache, fetching from rapidapi for {domain}")
                    uuid_resp = self.rapid.fetch_by_domain(domain)
                    if uuid_resp.get("success"):
                        logger.info(f"updating cache and extracting uuid for {domain}")
                        self.mongo.upsert_cache(domain, uuid_resp)
                        lnkd_uuid = uuid_resp.get("data", {}).get("id", "")
                    else:
                        logger.info(f"no uuid found from rapidapi for {domain}")
                        uuid_resp = uuid_resp
                        self.mongo.upsert_cache(domain, uuid_resp)
                        lnkd_uuid = ""

            if lnkd_uuid:
                self.mongo.request_collection.update_one(
                    {"domain": domain, "client": self.client_name},
                    {"$set": {
                        "lnkd_uuid": lnkd_uuid,
                        "source_profiles": True,
                        "updated_at": datetime.utcnow()
                    }}
                )
                slack_rows.append({"uuid": lnkd_uuid, "company_name": company_name})
                logger.info(f"updated {domain} with lnkd_uuid: {lnkd_uuid}")

        logger.info("stage 2 processing done.")
        return slack_rows

class SlackNotifier:
    def __init__(self, slack_token):
        self.client = WebClient(token=slack_token)

    def send_csv(self, file_path, file_name, client_name, tag, companies_count):
        try:
            person_tag_id = "<@U07UFNS2ASE>"
            message = f"ReqName: Fetch DM Profiles\nReqCount: {companies_count}\nClient: {client_name}\nTag: {tag}\nReqDate: {datetime.now().strftime('%Y/%m/%d')}\n\n{person_tag_id}"
            response = self.client.files_upload_v2(
                # channel="C08PMES6JFJ", # test
                channel = "C08U38A0LJH", #prod
                file=file_path,
                title=f"{file_name}",
                filename=os.path.basename(file_path),
                initial_comment=message
            )
            logger.info("✅ File uploaded to Slack:", response["file"]["permalink"])
        except SlackApiError as e:
            logger.error(f"❌ Slack API Error: {e.response['error']}")

class CsvHandler:

    @staticmethod
    def get_requests_from_csv(file_path: str) -> List[Dict]:
        df = pd.read_csv(file_path)
        required_columns = ['display_domain', 'global_company_id', 'company_name']

        for col in required_columns:
            if col not in df.columns:
                raise ValueError(f"Missing required column: {col}")

        return [
            {
                "domain": str(row["display_domain"]).strip(),
                "global_id": str(row["global_company_id"]).strip(),
                "company_name": str(row["company_name"]).strip(),
            }
            for _, row in df.iterrows()
        ]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input_file")
    parser.add_argument("--source_profiles", default="false")
    parser.add_argument("--client")
    parser.add_argument("--mongo_uri", default="mongodb://localhost:27017")
    parser.add_argument("--tag", required=False, help="string, tag value")
    args = parser.parse_args()

    dotenv_path = os.path.join(os.path.dirname(__file__), '..', 'config', '.env')
    load_dotenv(dotenv_path)
    rapid_api_key = os.getenv('RAPID_API_KEY')
    slack_token = os.getenv('SLACK_TOKEN')

    headers = {
        "x-rapidapi-host": "linkedin-data-api.p.rapidapi.com",
        "x-rapidapi-key": rapid_api_key
    }

    mongo_mgr = MongoManager(args.mongo_uri)
    rapid = RapidAPIClient(headers)
    processor = RequestProcessor(mongo_mgr, rapid, args.client)
    notifier = SlackNotifier(slack_token)
    csv_handler = CsvHandler()

    records = csv_handler.get_requests_from_csv(args.input_file)

    if args.source_profiles.lower() == "false":
        processor.process_stage_1(records, args.tag)
    else:
        slack_rows = processor.process_stage_2(records)
        if slack_rows:
            date_str = datetime.now().strftime("%Y%m%d")
            file_name = f"{date_str}_{args.client}_{args.tag}_{len(slack_rows)}.csv"
            path = os.path.join(os.getcwd(), file_name)

            with open(path, 'w', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=["uuid", "company_name"])
                writer.writeheader()
                writer.writerows(slack_rows)

            notifier.send_csv(path, file_name, args.client, args.tag, len(slack_rows))

            try:
                os.remove(path)
                logger.info(f"🗑️ Deleted local file: {file_name}")
            except Exception as e:
                logger.warning(f"⚠️ Could not delete file {file_name}: {e}")


if __name__ == "__main__":
    main()