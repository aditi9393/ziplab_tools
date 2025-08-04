import os
import json
import requests
from dotenv import load_dotenv

"""
create .env file to store api keys with these as variable names

GEMINI_API_KEY_SECONDARY = '' 
GEMINI_API_KEY_PRIMARY = ''
"""

class GeminiAPIClient:
    def __init__(self):
        dotenv_path = os.path.join(os.path.dirname(__file__),'..', '..', 'config', '.env')
        load_dotenv(dotenv_path)
        self.api_key = os.getenv('GEMINI_API_KEY_PRIMARY')
        # self.api_key_2_5 = os.getenv('GEMINI_API_KEY_PRIMARY')

        if not self.api_key:
            raise ValueError('Error: GEMINI_API_KEY_PRIMARY not found in environment!')
        # if not self.api_key:
        #     raise ValueError('Error: GEMINI_API_KEY_SECONDARY not found in environment!')

        self.headers = {'Content-Type': 'application/json'}

    def _make_request(self, url: str, payload: dict, company_name: str):
        try:
            response = requests.post(url, headers=self.headers, data=json.dumps(payload))
            if response.status_code != 200:
                print(f"API call failed for company {company_name}. Response: {response.text}")
                return None
            print("API response received. Parsing response...")
            return response.text
        except Exception as e:
            print(f"Error during API call for company {company_name}: {e}")
            return None

    def call_gemini_2_0(self, prompt: str, company_name: str):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={self.api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}]
        }
        return self._make_request(url, payload, company_name)

    def call_gemini_2_5(self, prompt: str, company_name: str):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro-preview-03-25:generateContent?key={self.api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "thinkingConfig": {
                    "thinkingBudget": 1500
                }
            },
            "tools": [{"google_search": {}}]
        }
        return self._make_request(url, payload, company_name)
