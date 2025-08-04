import requests

class SlackNotifier:
    def __init__(self, webhook_url):
        self.webhook_url = webhook_url

    def send_message(self, message):
        payload = {
            "text": message
        }
        response = requests.post(self.webhook_url, json=payload)
        response.raise_for_status()


if __name__ == '__main__':

    # webhook_url = 'https://hooks.slack.com/services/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'

    webhook_url = "https://hooks.slack.com/services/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"


    notifier = SlackNotifier(webhook_url)

    notifier.send_message("TARGET3_18April_companies_batch1.csv: https://docs.google.com/spreadsheets/d/1PKx_1eQvkUCktZRb20ndyPQRxAkYdXxn/edit?usp=drivesdk&ouid=104018246631671101411&rtpof=true&sd=true")
