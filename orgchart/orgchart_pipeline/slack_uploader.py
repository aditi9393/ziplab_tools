from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

class SlackZipUploader:
    def __init__(self, slack_token: str, channel: str = "#general"):
        self.client = WebClient(token=slack_token)
        self.channel = channel

    def send_zip(self, zip_path: str):
        """
        Uploads the given .zip file to the configured Slack channel.
        """
        try:
            response = self.client.files_upload_v2(
                channel=self.channel,
                file=zip_path,
                title="DM Profiles",
                initial_comment="output pipeline for DM"
            )
            print(f"✅ Uploaded ZIP to Slack: {response['file']['permalink']}")
        except SlackApiError as e:
            print(f"❌ Slack API Error: {e.response['error']}")


