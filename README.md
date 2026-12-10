# E-Commerce Sales and Revenue Analysis

![Python](https://img.shields.io/badge/Python-pandas%20%7C%20NumPy-3776AB?logo=python&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-database-4479A1?logo=mysql&logoColor=white)
![Power BI](https://img.shields.io/badge/Power%20BI-PBIP%20project-F2C811?logo=powerbi&logoColor=black)
![Status](https://img.shields.io/badge/status-dashboard%20in%20progress-orange)

End-to-end analysis of the Brazilian Olist marketplace: about 99,000 orders placed between 2016 and 2018. The project cleans and validates the raw data in Python, loads it into MySQL, and analyses revenue, customer retention, payments, geography and delivery, and RFM customer segments. The results feed a Power BI dashboard.

> **Status:** Modules 1-8 are complete. Module 9 (Power BI dashboard) is in progress: the data preparation, data model, relationships and DAX measures are finished, and the report visuals are being built.

**Links:** [Dataset on Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) · [Repository](https://github.com/ananyakondaparthi-max/Ecommerce-sales-revenue-analysis)

---

## Contents

- [Business Problem](#business-problem)
- [Objectives](#objectives)
- [Dataset](#dataset)
- [Tools and Technologies](#tools-and-technologies)
- [Workflow](#workflow)
- [Project Structure](#project-structure)
- [Module Progress](#module-progress)
- [Key Findings](#key-findings)
- [Power BI Dashboard](#power-bi-dashboard)
- [Installation](#installation)
- [Running the Project](#running-the-project)
- [Skills Demonstrated](#skills-demonstrated)
- [Author](#author)

---

## Business Problem

An online marketplace needs to know where its revenue comes from, whether customers come back after their first order, how customers pay, and where delivery problems hurt customer satisfaction. Without this, it cannot decide where to spend on marketing, logistics or customer retention.

## Objectives

1. Measure revenue, orders, average order value and customers, and break them down by product category, state and time.
2. Measure how many customers return, and test whether a poor first order (late delivery or a low review) is linked to lower retention.
3. Profile payment methods and instalments, and reconcile payments against order values.
4. Compare delivery speed, late-delivery rates and review scores across Brazilian states.
5. Segment customers with RFM (Recency, Frequency, Monetary) scoring and suggest an action for each segment.
6. Present the results in an interactive Power BI dashboard.

## Dataset

**Source:** [Brazilian E-Commerce Public Dataset by Olist (Kaggle)](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). See the Kaggle page for the licence and terms of use.

The dataset has 9 related tables. Row counts are from `reports/cleaning_report.md`.

| Table | Raw rows | Contents |
|---|---:|---|
| orders | 99,441 | Order status and purchase, approval and delivery timestamps |
| customers | 99,441 | Customer ID, city, state and zip prefix |
| order_items | 112,650 | Products, sellers, price and freight per order |
| order_payments | 103,886 | Payment type, instalments and value |
| order_reviews | 99,224 | Review score and comments |
| products | 32,951 | Product category and dimensions |
| sellers | 3,095 | Seller location |
| geolocation | 1,000,163 | Zip prefix coordinates (reduced to 19,015 prefixes during cleaning) |
| category translation | 71 | Portuguese to English category names |

- **Period:** first purchase on 2016-09-04 and last purchase on 2018-10-17. Monthly trends use January 2017 to August 2018, because the months outside that window have very few orders.
- **Raw and processed data are not committed** to this repository. Download the CSVs from Kaggle (see [Installation](#installation)).

### Analysis scopes

Each module uses the scope that suits its question, so the totals differ slightly between modules. All scopes reconcile with each other in the result files.

| Scope | Orders | Customers | Item revenue (R$) | Used in |
|---|---:|---:|---:|---|
| Revenue orders (not canceled or unavailable) | 98,207 | 94,990 | 13,494,400.74 | Headline KPIs, Modules 4, 5 and 9 |
| Revenue orders with items and payments | 98,198 | - | 13,494,265.77 | Module 6 (payments) |
| Delivered orders | 96,478 | 93,358 | 13,221,498.11 | Module 7 (geography, delivery, reviews) |
| RFM scope (purchased on or before 2018-08-21, with items) | 97,515 | 94,326 | 13,418,106.05 | Module 8 (RFM) |

**Revenue** means item price only. Freight is reported separately.

## Tools and Technologies

| Tool | Use |
|---|---|
| Python (pandas, NumPy) | Data inspection, cleaning, validation and analysis scripts |
| Jupyter Notebook | Data inspection and cleaning notebooks |
| MySQL and SQL | Relational database (`olist_ecommerce`), schema and KPI queries |
| Power BI Desktop | Dashboard, saved as a Power BI Project (PBIP) |
| Power Query (M) | Loading the dashboard tables |
| DAX | Dashboard measures |
| PowerShell | Script that generates report pages |
| Git and GitHub | Version control |

## Workflow

```text
Kaggle CSVs (data/raw/)
   │  Modules 1-2: inspect, clean, flag and validate
   ▼
Clean CSVs (data/processed/)
   │  Module 3: create schema and load
   ▼
MySQL database: olist_ecommerce
   │  Modules 4-8: KPI queries and Python analysis scripts
   ▼
Text results (reports/results/)
   │  Module 9: build and validate dashboard tables
   ▼
Dashboard CSVs (data/processed/powerbi/)  ──►  Power BI project (powerbi/pbip/)
```

## Project Structure

```text
Ecommerce-sales-revenue-analysis/
├── data/                         # data folders (CSV files are not committed)
├── docs/                         # reserved for diagrams (currently empty)
├── notebooks/
│   ├── 01_data_inspection.ipynb
│   └── 02_data_cleaning.ipynb
├── powerbi/
│   ├── pbip/                     # Power BI Project
│   │   ├── ecommerce_sales_dashboard.pbip
│   │   ├── ecommerce_sales_dashboard.Report/          # report pages (PBIR, JSON)
│   │   └── ecommerce_sales_dashboard.SemanticModel/   # data model (TMDL)
│   ├── screenshots/              # dashboard screenshots (pending)
│   ├── build_visuals.ps1         # generates report pages and visuals
│   ├── measures.dax              # DAX measure definitions
│   ├── power_query.m             # Power Query load steps
│   ├── olist_theme.json          # report themes
│   └── olist_modern_theme.json
├── reports/
│   ├── data_quality_report.md    # Module 1
│   ├── data_dictionary.md        # Module 1
│   ├── cleaning_report.md        # Module 2
│   ├── cleaning_log.csv          # Module 2
│   ├── figures/                  # reserved (currently empty)
│   └── results/                  # text output of Modules 5-9
├── sql/
│   ├── 01_create_schema.sql
│   └── 02_kpi_queries.sql
├── src/
│   ├── clean_data.py             # Module 2
│   ├── db_utils.py, load_to_mysql.py                         # Module 3
│   ├── retention_analysis.py, retention_final.py             # Module 5
│   ├── payment_profile.py, payment_followup.py, payment_analysis.py  # Module 6
│   ├── geography_profile.py, geography_analysis.py           # Module 7
│   ├── rfm_profile.py, rfm_analysis.py                       # Module 8
│   ├── powerbi_prep.py           # Module 9
│   └── run_analysis.py, customer_analysis.py
├── .env.example                  # template for MySQL credentials
├── requirements.txt
└── README.md
```

## Module Progress

| # | Module | Status | Output |
|---|---|---|---|
| 1 | Data Inspection and Profiling | ✅ Complete | `reports/data_quality_report.md`, `reports/data_dictionary.md` |
| 2 | Data Cleaning and Preprocessing | ✅ Complete (117 of 117 validation checks passed) | `reports/cleaning_report.md`, `reports/cleaning_log.csv` |
| 3 | MySQL Database Creation and Loading | ✅ Complete | `olist_ecommerce` database |
| 4 | SQL KPI and Revenue Analysis | ✅ Complete | `sql/02_kpi_queries.sql` |
| 5 | Customer Retention and Cohort Analysis | ✅ Complete | `reports/results/module5_retention_final.txt` |
| 6 | Payment Analysis | ✅ Complete | `reports/results/module6_*.txt` |
| 7 | Geographic and Delivery Analysis | ✅ Complete | `reports/results/module7_*.txt` |
| 8 | RFM Customer Segmentation | ✅ Complete | `reports/results/module8_*.txt` |
| 9 | Power BI Dashboard | 🟡 In progress: model and measures done, visuals being built | `powerbi/`, `reports/results/module9_powerbi_validation.txt` |

---

## Key Findings

All figures come from the files in `reports/results/`. Findings about customer behaviour are **associations, not proof of cause**.

### Business overview (all revenue orders)

| Metric | Value |
|---|---:|
| Item revenue | R$ 13,494,400.74 |
| Freight | R$ 2,241,126.29 |
| Revenue orders | 98,207 |
| Unique customers | 94,990 |
| Average order value* | R$ 137.42 |
| Average review score | 4.12 (4.16 for delivered orders) |
| Late delivery rate (delivered orders) | 6.77% |
| Median delivery time (delivered orders) | 10.2 days |

\*Item revenue divided by the 98,199 orders that contain items. 8 revenue orders have no item records.

- **Yearly revenue:** R$ 6.11M from 44,379 orders in 2017, and R$ 7.34M from 53,532 orders in 2018 (data ends in 2018).
- **Categories:** 74 categories in total. The top three are health & beauty (9.31%), watches & gifts (8.88%) and bed, bath & table (7.68%). The top 10 categories make up 62.4% of revenue.

### Customer retention (Module 5)

**Almost all customers buy once.** How many count as repeat customers depends on the definition:

| Definition | Repeat customers | % of customers | % of revenue |
|---|---:|---:|---:|
| 2+ distinct orders, any timing | 2,888 | 3.04% | 5.56% |
| **2+ purchases at least 24 hours apart (genuine repeat)** | **2,040** | **2.15%** | **4.09%** |
| 2+ purchases at least 7 days apart | 1,879 | 1.98% | 3.72% |

The first definition counts orders split across a single shopping session as repeats, which overstates repeat buying. On that definition, 92,102 customers have exactly one order. This project uses the 24-hour definition.

**Fixed-window retention.** This counts genuine returns within 90 or 180 days of the first purchase. Only customers with a full window before the 2018-08-21 cutoff are included.

| Window | Eligible customers | Returned | Retention | 95% CI |
|---|---:|---:|---:|---|
| 90 days | 75,912 | 973 | **1.28%** | 1.20-1.36% |
| 180 days | 55,138 | 1,081 | **1.96%** | 1.85-2.08% |

- Among customers who returned within 180 days, 34.1% first returned between day 91 and day 180.
- **Low first review:** customers who gave 1-2 stars returned within 90 days less often than those who gave 4-5 stars, 1.03% vs 1.36% (-0.33 pp, CI -0.54 to -0.12).
- **Late first delivery:** 90-day retention was 1.02% vs 1.31% for on-time deliveries (-0.29 pp, CI -0.56 to -0.01). The 180-day difference was not statistically significant.
- Among customers who still gave 3-5 stars, a late delivery made no measurable difference. This suggests the customer's experience matters more than the delay itself.

### Payment analysis (Module 6)

| Payment type | % of orders using it | % of payment value |
|---|---:|---:|
| Credit card | 77.00% | 78.47% |
| Boleto | 19.89% | 17.96% |
| Voucher | 3.81% | 2.22% |
| Debit card | 1.54% | 1.35% |

- **Instalments:** 68% of credit-card-only orders use 2 or more instalments. Above R$ 500, 92.2% do, with an average of 7.2 instalments.
- **Split payments:** 2.97% of orders use more than one payment, mostly in combination with vouchers.
- **Reconciliation:** 99.69% of orders (97,897 of 98,198) match price plus freight to within one cent. 262 orders were overpaid and 39 underpaid.
- Payment method has no meaningful link with review score (average 4.06-4.19) or with repeat purchase.

### Geographic and delivery analysis (Module 7, delivered orders)

- **Revenue is concentrated.** São Paulo, Rio de Janeiro and Minas Gerais generate 63.4% of revenue, and 7 states reach 80%. São Paulo alone has 38.3% of revenue and 42.0% of orders.
- **Order value and freight:** São Paulo has the lowest average order value (R$ 125.12). Northern and north-eastern states spend more per order and pay a larger share in freight. For example, Paraíba has an AOV of R$ 217.77 with freight at 22.4% of price. The rank correlation between AOV and freight share is 0.64.
- **Delivery speed:** the median delivery time ranges from 7.2 days (São Paulo) to 25.9 days (Amazonas). The late-delivery rate ranges from 2.8% to 21.4% (Alagoas).
- **Late deliveries and reviews:** late orders score far lower. In the state-level results, late orders average roughly 1.8-2.9 stars, compared with 4.1-4.4 for on-time orders. Maranhão (3.83) and Alagoas (3.85) have the lowest average scores and the highest late-delivery rates.
- **Rio de Janeiro** is the second-largest market (12.8% of orders), yet 12.1% of its orders are late and its average score is 3.97.

### RFM customer segmentation (Module 8)

**Scope:** 94,326 customers, 97,515 orders and R$ 13,418,106.05 in item revenue, covering purchases on or before 2018-08-21.

Each customer gets a score from 1 to 5 for Recency (R) and Monetary value (M), based on quintiles. Frequency (F) counts shopping occasions, with orders less than 24 hours apart counted as one occasion.

| Segment | Rule | Customers | % of customers | % of revenue | Suggested action |
|---|---|---:|---:|---:|---|
| Champions | F≥2, R4-5 | 1,063 | 1.13% | 2.20% | Rewards, referrals, early access |
| Loyal Customers | F≥2, R3 | 387 | 0.41% | 0.78% | Personalised recommendations |
| At Risk | F≥2, R1-2 | 566 | 0.60% | 1.10% | Win-back campaign |
| New Customers | F1, R5 | 18,299 | 19.40% | 19.18% | Onboarding, push toward a second order |
| Promising | F1, R4 | 18,285 | 19.38% | 19.42% | Second-purchase incentive |
| About to Sleep | F1, R3 | 18,623 | 19.74% | 18.26% | Low-cost reminder |
| Lapsed High-Value | F1, R1-2, M5 | 7,266 | 7.70% | 22.27% | Targeted, category-specific win-back |
| Hibernating | F1, R1-2, M1-4 | 29,837 | 31.63% | 16.78% | Low priority, generic campaigns |

- **Lapsed High-Value** customers are 7.7% of customers but 22.3% of revenue, which makes them the largest win-back opportunity.
- The top 20% of customers by spend generate 56.7% of revenue, and the top 1% generate 11.5%.
- 2,016 repeat customers (2.14%) generate 4.08% of revenue. On average they spend R$ 271.61, compared with R$ 139.43 for one-time customers. The RFM scope has 24 fewer repeat customers than Module 5 (2,040 there), because of the cutoff date and orders without items. The difference is reconciled in `module8_rfm_analysis.txt`.

---

## Power BI Dashboard

**Status: in progress.** The data preparation, data model, relationships and DAX measures are complete. The report visuals are being built.

### Format

The dashboard is saved as a **Power BI Project (PBIP)**. The report is stored as PBIR JSON files and the semantic model as TMDL text files, so changes can be tracked in Git. The `.pbix` file is not committed, because it embeds the full dataset.

### Data model (star schema)

`src/powerbi_prep.py` builds these tables and checks every total against independent SQL queries (`reports/results/module9_powerbi_validation.txt`).

| Table | Rows | Role |
|---|---:|---|
| `fact_orders` | 98,207 | One row per revenue order |
| `fact_order_items` | 112,101 | One row per order item |
| `dim_customer` | 94,990 | Customers, including RFM segment |
| `dim_product` | 32,729 | Products and categories |
| `dim_date` | 1,096 | Calendar |
| `dim_state` | 27 | Brazilian states |

### Pages

| # | Page | Focus | Status |
|---|---|---|---|
| 1 | Executive Overview | Headline KPIs and trends | 🟡 In progress: KPI cards for Item Revenue, Orders, Customers and Average Order Value |
| 2 | Products & Categories | Sales and product analysis | 🟡 In development |
| 3 | Customers & RFM | Customer and RFM analysis | 🟡 In development |
| 4 | Delivery & Reviews | Delivery times, late deliveries and review scores | 🟡 In development |

### Screenshots

*Pending. Screenshots will be added to `powerbi/screenshots/` when the dashboard is complete.*

---

## Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/ananyakondaparthi-max/Ecommerce-sales-revenue-analysis.git
   cd Ecommerce-sales-revenue-analysis
   ```
2. **Create and activate a virtual environment:**
   - Windows: `python -m venv venv`, then `venv\Scripts\activate`
   - macOS/Linux: `python3 -m venv venv`, then `source venv/bin/activate`
3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
4. **Download the data:** get the CSV files from [Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and place them in `data/raw/`.
5. **Set up MySQL:** create a MySQL user for the project. Copy `.env.example` to `.env` and enter that user's connection details. `.env` stays on your machine, so never commit it.

## Running the Project

Run each step from the project root, with the virtual environment active, in this order:

| Step | Module | Run |
|---|---|---|
| 1 | Inspection | `notebooks/01_data_inspection.ipynb` |
| 2 | Cleaning | `notebooks/02_data_cleaning.ipynb`, then `python src/clean_data.py` |
| 3 | Database | Run `sql/01_create_schema.sql` in MySQL, then `python src/load_to_mysql.py` |
| 4 | SQL KPIs | Run `sql/02_kpi_queries.sql` in MySQL |
| 5 | Retention | `python src/retention_analysis.py`, then `python src/retention_final.py` |
| 6 | Payments | `python src/payment_profile.py`, `python src/payment_followup.py`, `python src/payment_analysis.py` |
| 7 | Geography and delivery | `python src/geography_profile.py`, `python src/geography_analysis.py` |
| 8 | RFM | `python src/rfm_profile.py`, then `python src/rfm_analysis.py` |
| 9 | Power BI data | `python src/powerbi_prep.py` (writes `data/processed/powerbi/`) |

Results are written to `reports/results/`.

**To open the dashboard:**

1. Open `powerbi/pbip/ecommerce_sales_dashboard.pbip` in a recent version of Power BI Desktop.
2. If your data folder is in a different location, update the source path in Power Query (**Transform data**).
3. Click **Home > Refresh**.

## Skills Demonstrated

- **Data cleaning and quality:** issues are flagged instead of rows being deleted, every decision is documented, and 117 automated validation checks pass
- **Database work:** MySQL schema design and a Python-to-MySQL loading pipeline
- **SQL and Python analysis:** KPIs, fixed-window retention, payment reconciliation and state-level comparisons
- **Statistical reasoning:** 95% confidence intervals, sensitivity checks on definitions, and separating association from causation
- **Customer analytics:** RFM scoring, segment design and value concentration
- **Reconciliation:** every module's totals are checked against earlier modules and against independent SQL
- **BI development:** star-schema model, DAX, Power Query, and a Power BI project in PBIP format under version control

## Author

**Ananya Kondaparthi**
GitHub: [@ananyakondaparthi-max](https://github.com/ananyakondaparthi-max)
