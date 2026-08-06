import sqlite3
import time
import random
import string
import requests
from playwright.sync_api import sync_playwright
from playwright_stealth import stealth_sync

# --- CONFIGURATION & DATABASE SETUP ---
DB_NAME = "referral_bot_logs.db"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT,
            referral_url TEXT,
            account_num INTEGER,
            email TEXT,
            password TEXT,
            status TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def log_to_db(batch_id, ref_url, acc_num, email, password, status):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
          INSERT INTO accounts (batch_id, referral_url, account_num, email, password, status)
          VALUES (?, ?, ?, ?, ?, ?)
    ''', (batch_id, ref_url, acc_num, email, password, status))
    conn.commit()
    conn.close()

def generate_random_password(length=12):
    chars = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(random.choice(chars) for _ in range(length))

# --- TEMP MAIL HANDLER (Example using Mail.tm Free Public API) ---
class TempMailClient:
    def __init__(self):
        self.base_url = "https://api.mail.tm"
        self.session = requests.Session()
        self.email = None
        self.password = None
        self.token = None

    def create_account(self):
        # Get domains
        resp = self.session.get(f"{self.base_url}/domains")
        domain = resp.json()['hydra:member'][0]['domain']
        
        username = ''.join(random.choices(string.ascii_lowercase + string.digits, k=10))
        self.email = f"{username}@{domain}"
        self.password = generate_random_password()
        
        # Register mailbox
        res = self.session.post(f"{self.base_url}/accounts", json={
            "address": self.email,
            "password": self.password
        })
        if res.status_code == 201:
            # Get Token
            token_res = self.session.post(f"{self.base_url}/token", json={
                "address": self.email,
                "password": self.password
            })
            self.token = token_res.json().get("token")
            return self.email
        raise Exception("Failed to create temporary email account.")

    def get_verification_link(self, timeout=60):
        headers = {"Authorization": f"Bearer {self.token}"}
        start_time = time.time()
        while time.time() - start_time < timeout:
            res = self.session.get(f"{self.base_url}/messages", headers=headers)
            if res.status_code == 200:
                messages = res.json().get("hydra:member", [])
                if messages:
                    msg_id = messages[0]["id"]
                    msg_detail = self.session.get(f"{self.base_url}/messages/{msg_id}", headers=headers).json()
                    text_content = msg_detail.get("text", "")
                    # Simple parser example for a verification link pattern
                    import re
                    links = re.findall(r'(https?://[^\s<>"]+|www\.[^\s<>"]+)', text_content)
                    for link in links:
                        if "verify" in link or "confirm" in link:
                            return link
            time.sleep(5)
        raise TimeoutError("Verification email did not arrive within the allotted time.")

# --- MAIN EXECUTION LOOP ---
def run_batch_automation(referral_url, target_count):
    init_db()
    batch_id = f"BATCH_{int(time.time())}"
    
    print(f"[*] Starting Batch: {batch_id} for Target URL: {referral_url}")
    print(f"[*] Target Volume: {target_count} accounts\n")

    with sync_playwright() as p:
        for i in range(1, target_count + 1):
            print(f"\n--- Processing Account {i} of {target_count} ---")
            email_client = TempMailClient()
            password = generate_random_password()
            
            try:
                # 1. Generate Temp Email
                email = email_client.create_account()
                print(dl := f"[+] Generated Email: {email}")

                # 2. Launch Isolated Browser Context (Simulates a totally clean device)
                browser = p.chromium.launch(headless=False, args=["--disable-blink-features=AutomationControlled"])
                context = browser.new_context(
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                    proxy=None # Add proxy dict here if rotating: {"server": "http://ip:port", "username": "user", "password": "pwd"}
                )
                page = context.new_page()
                stealth_sync(page) # Apply anti-bot fingerprint masking

                # 3. Execute Referral & Registration Workflow
                print("[*] Navigating to referral link...")
                page.goto(referral_url)
                
                # NOTE: Update these generic selectors to match your target website's actual DOM elements
                page.fill("input[name='email']", email)
                page.fill("input[name='password']", password)
                
                # Human-like typing delay simulation
                time.sleep(random.uniform(1.0, 3.0))
                page.click("button[type='submit']")
                print("[*] Registration form submitted. Awaiting verification email...")

                # 4. Intercept Inbox for Verification Link
                verify_link = email_client.get_verification_link()
                print(f"[+] Verification link intercepted: {verify_link}")
                
                page.goto(verify_link)
                print("[+] Account successfully verified!")

                # 5. Finalize Session / Login Confirmation
                time.sleep(2)
                log_to_db(batch_id, referral_url, i, email, password, "SUCCESS")

                context.close()
                browser.close()

            except Exception as e:
                print(f"[-] Error on account {i}: {str(e)}")
                log_to_db(batch_id, referral_url, i, email if 'email' in locals() else "N/A", password, f"FAILED: {str(e)}")
                if 'browser' in locals():
                    try:
                        browser.close()
                    except:
                        pass

            # 6. Cooldown Delay Between Iterations
            cooldown = random.uniform(15, 30)
            print(f"[*] Cooling down for {cooldown:.2f} seconds before next iteration...")
            time.sleep(cooldown)

if __name__ == "__main__":
    # Example CLI Execution Trigger
    target_url = input("Enter Target Referral URL: ").strip()
    count = int(input("Enter Number of Accounts to Generate: ").strip())
    run_batch_automation(target_url, count)
