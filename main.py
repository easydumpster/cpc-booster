import os
import logging
from datetime import datetime
from flask import Flask
from google.cloud import secretmanager
from google.oauth2 import service_account
import gspread
from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException

# ===== CONFIG =====
CAMPAIGN_NAME = os.environ.get("CAMPAIGN_NAME", "FL-WPB-CPAmb")
GOOGLE_SHEET_NAME = os.environ.get("GOOGLE_SHEET_NAME", "CPC_Booster_Log")
SECRET_NAME = os.environ.get(
    "SERVICE_ACCOUNT_SECRET", 
    "projects/YOUR_PROJECT_ID/secrets/service_account/versions/latest"
)

logging.basicConfig(level=logging.INFO)
app = Flask(__name__)

# ===== Deferred Google Sheets setup =====
sheet = None

def get_sheet():
    global sheet
    if sheet:
        return sheet
    try:
        client = secretmanager.SecretManagerServiceClient()
        response = client.access_secret_version(name=SECRET_NAME)
        service_account_info = response.payload.data.decode("UTF-8")
        creds = service_account.Credentials.from_service_account_info(
            eval(service_account_info),
            scopes=[
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive"
            ]
        )
        gs_client = gspread.authorize(creds)
        sheet = gs_client.open(GOOGLE_SHEET_NAME).sheet1
        logging.info(f"Connected to Google Sheet: {GOOGLE_SHEET_NAME}")
        return sheet
    except Exception as e:
        logging.error(f"Failed to connect to Google Sheets: {e}")
        return None

# ===== Initialize Google Ads client =====
def get_ads_client():
    try:
        client = GoogleAdsClient.load_from_storage("google-ads.yaml")
        return client
    except Exception as e:
        logging.error(f"Failed to load Google Ads client: {e}")
        return None

# ===== Report current first-page CPCs =====
def report_first_page_bids():
    """Fetch current 1st-page CPCs for keywords and log to Google Sheet."""
    client = get_ads_client()
    if not client:
        logging.error("Google Ads client not available for reporting.")
        return

    try:
        ga_service = client.get_service("GoogleAdsService")
        customer_id = client.login_customer_id
        query = f"""
            SELECT
                ad_group.id,
                ad_group_criterion.criterion_id,
                ad_group_criterion.keyword.text,
                ad_group_criterion.first_page_cpc_micros,
                ad_group_criterion.cpc_bid_micros,
                ad_group_criterion.resource_name
            FROM keyword_view
            WHERE campaign.name = '{CAMPAIGN_NAME}'
        """
        stream = ga_service.search_stream(customer_id=customer_id, query=query)
        sh = get_sheet()
        if not sh:
            logging.error("Google Sheet not available for reporting.")
            return

        now_str = str(datetime.now())
        for batch in stream:
            for row in batch.results:
                keyword = row.ad_group_criterion.keyword.text
                current_bid = row.ad_group_criterion.cpc_bid_micros / 1_000_000
                first_page_cpc = row.ad_group_criterion.first_page_cpc_micros / 1_000_000
                logging.info(f"{keyword}: Current={current_bid}, 1stPage={first_page_cpc}")
                try:
                    sh.append_row([now_str, keyword, current_bid, first_page_cpc])
                except Exception as e:
                    logging.error(f"Failed to log {keyword} to Sheet: {e}")

    except GoogleAdsException as ex:
        logging.error(f"Google Ads API error in reporting: {ex}")
    except Exception as e:
        logging.error(f"Error in report_first_page_bids: {e}")

# ===== Flask route =====
@app.route("/", methods=["GET", "POST"])
def cpc_report():
    now = datetime.now()
    logging.info(f"Reporting first-page CPCs at {now}")
    report_first_page_bids()
    return f"First-page CPC report executed at {now}", 200

# ===== Start Flask server =====
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
