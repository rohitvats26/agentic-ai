# Google Sheet setup: "ShopNow Support Data" / "Team Directory"

1. Go to <https://sheets.google.com> and create a new spreadsheet named **ShopNow Support Data**.
2. Rename the first tab to exactly **Team Directory** (capital T and D, one space).
3. Import the data: **File → Import → Upload** `data/team_directory.csv` → *Replace current sheet*.
   (Or paste the table below with the headers in row 1.)
4. Check that row 1 holds exactly these headers, with no extra spaces:
   `team | owns | typical_symptoms_reported | on_call_contact | escalation_channel`
5. Copy the spreadsheet ID from the URL: `https://docs.google.com/spreadsheets/d/`**`<THIS PART>`**`/edit`.

| team | owns | typical_symptoms_reported | on_call_contact | escalation_channel |
|---|---|---|---|---|
| Payments backend | Payment processing, checkout, refunds | Checkout fails or shows an error at the payment step; card payments declined; customers charged twice; refund not received; order stuck at payment | paymentsoncall@shopnow.example | #payments-oncall |
| Catalog and search | Product listings, search, recommendations | Search returns nothing or the wrong results; products missing or showing the wrong price or image; recommendations look broken | catalogoncall@shopnow.example | #catalog-search |
| Platform and infrastructure *(added)* | Website availability, hosting, performance, networking, deployments | Whole site is down or very slow; pages will not load; error pages (500, 502, 503) for everyone; site unreachable; problems started right after a release | platformoncall@shopnow.example | #platform-oncall |
| Accounts and login *(added)* | Customer accounts, sign-in, passwords, sessions | Customers cannot log in or sign up; password reset emails not arriving; account locked; logged out repeatedly | accountsoncall@shopnow.example | #accounts-oncall |
| Orders and fulfilment *(added)* | Order status, shipping, tracking, delivery notifications | Order status wrong or not updating; tracking number missing; confirmation email missing; wrong item shipped; order not showing in the account | ordersoncall@shopnow.example | #orders-fulfilment |

The first two rows are the assignment's sample data, unchanged. The three added teams are fictional and exist so
that outage, login and order incidents (for example Scenario 3, a site-wide outage) have a sensible owner. All
names, addresses and channels are fictional.

## Connect it to n8n
1. In n8n: **Credentials → Create → Google Sheets OAuth2 API** → *Sign in with Google* (cloud) or follow
   <https://docs.n8n.io/integrations/builtin/credentials/google/oauth-generic/> (self-hosted: create an OAuth client in
   Google Cloud, enable the **Google Sheets API** and **Google Drive API**, add n8n's redirect URL).
2. Open the workflow and, in **both** the **Team Directory** (tool) and **Load Team Directory** nodes:
   * *Credential*: select your Google Sheets credential;
   * *Document*: choose **By ID** and paste the spreadsheet ID (or pick it from the list);
   * *Sheet*: **Team Directory**.
3. Keep the column names unchanged: the Validate node reads `team`, `on_call_contact` and `escalation_channel`.
