# E-Commerce Sales and Revenue Analysis

> **Status:** In progress. The project skeleton has been created. Findings, charts and dashboard screenshots will be added as each module is completed.

## Overview

An end-to-end data analytics project on the **Brazilian E-Commerce Public Dataset by Olist**. It covers data inspection and cleaning, a relational MySQL database, SQL business queries, exploratory data analysis, RFM customer segmentation, cohort retention analysis, delivery and review analysis, and a four-page interactive Power BI dashboard. It ends with data-backed business insights and recommendations.

## Dataset

- **Source:** [Brazilian E-Commerce Public Dataset by Olist (Kaggle)](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)
- **Description:** Multi-table data on orders placed at Olist Store, covering orders, items, payments, reviews, customers, products and sellers. The schema and date range are verified in Module 1.
- **License:** CC BY-NC-SA 4.0
- The data is **not included** in this repository. Download it from Kaggle and put the CSV files in `data/raw/`.

## Technology Stack

| Tool | Purpose |
|---|---|
| Python (Pandas, NumPy) | Data inspection, cleaning, analysis |
| Matplotlib, Seaborn | Visualization |
| Jupyter Notebook | Analysis environment |
| MySQL | Relational database and SQL analysis |
| SQLAlchemy, PyMySQL | Python to MySQL connectivity |
| Power BI | Interactive dashboard |

## Planned Modules

| # | Module | Status |
|---|---|---|
| 1 | Data Inspection and Profiling | Not started |
| 2 | Data Cleaning | Not started |
| 3 | Database Creation and Loading (MySQL) | Not started |
| 4 | SQL Analysis (20-25 business queries) | Not started |
| 5 | Exploratory Data Analysis | Not started |
| 6 | Monthly and Category Revenue Analysis | Not started |
| 7 | Customer Behaviour Analysis | Not started |
| 8 | RFM Customer Segmentation | Not started |
| 9 | Cohort Analysis | Not started |
| 10 | Delivery and Review Analysis | Not started |
| 11 | Power BI Dashboard (4 pages) | Not started |
| 12 | Business Insights and Recommendations | Not started |

## Project Structure

```
ecommerce-sales-revenue-analysis/
├── data/            # raw/ and processed/ datasets (not committed)
├── docs/            # ERD and architecture diagrams
├── notebooks/       # Jupyter notebooks, numbered in execution order
├── powerbi/         # .pbix dashboard and page screenshots
├── reports/         # Data dictionary, quality, validation, metrics, insights
├── scripts/         # Runnable Python scripts (e.g. data loading, validation)
├── sql/             # DDL, load, validation, views, analysis queries
└── src/             # Reusable helper module(s) imported by notebooks and scripts
```

## Setup

1. Clone the repository.
2. Create and activate a virtual environment:
   - Windows: `python -m venv venv` then `venv\Scripts\activate`
   - macOS/Linux: `python3 -m venv venv` then `source venv/bin/activate`
3. Install dependencies: `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and fill in your local MySQL credentials.
5. Download the dataset from Kaggle into `data/raw/`.
6. Run the notebooks and SQL scripts in numbered order.

## Key Findings

_To be added after the analysis is complete._

## Dashboard

_Screenshots will be added to `powerbi/screenshots/` once the dashboard is built._

## Author

[Your Name] | [LinkedIn] | [GitHub]
