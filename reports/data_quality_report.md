# \# Data Quality Report (Module 1: Dataset Inspection)

# 

# \*\*Dataset:\*\* Brazilian E-Commerce Public Dataset by Olist (9 CSV files, 126,186,995 bytes)

# \*\*Notebook:\*\* `notebooks/01\_data\_inspection.ipynb`

# \*\*Scope:\*\* raw data before any cleaning

# 

# \## 1. Summary

# 

# \- All 9 files load without errors. Core table links are complete (0 orphan rows).

# \- Orders cover 2016-09-04 to 2018-10-17. Jan 2017 to Aug 2018 holds 99,092 of 99,441 orders (99.65%).

# \- The main issues are duplicate geolocation rows, reviews that don't map one-to-one to orders, a small number of timeline errors, and formatting issues (text dates, zip codes stored as numbers).

# 

# \## 2. Checks passed

# 

# | Check | Result |

# |---|---|

# | Primary key duplicates (orders, customers, products, sellers, items, payments, reviews) | 0 |

# | Fully duplicated rows (all tables except geolocation) | 0 |

# | Orphan rows in core links (orders, items, products, sellers, payments, reviews) | 0 |

# | Date values that could not be parsed (8 date columns) | 0 |

# | Item price <= 0 | 0 |

# | Order approved before purchase | 0 |

# | Order delivered before purchase | 0 |

# 

# \## 3. Order status

# 

# | Status | Orders | Share |

# |---|---|---|

# | delivered | 96,478 | 97.02% |

# | shipped | 1,107 | 1.11% |

# | canceled | 625 | 0.63% |

# | unavailable | 609 | 0.61% |

# | invoiced | 314 | 0.32% |

# | processing | 301 | 0.30% |

# | created | 5 | 0.01% |

# | approved | 2 | <0.01% |

# 

# \## 4. Issues found

# 

# | ID | Issue | Count | Action (Module 2) |

# |---|---|---|---|

# | DQ-01 | Date columns stored as text | 8 columns | Convert to datetime |

# | DQ-02 | Zip prefixes read as integers (leading zeros lost) | 3 columns | Store as 5-character text, zero-padded |

# | DQ-03 | Misspelled column names | `product\_name\_lenght`, `product\_description\_lenght` | Rename to `...\_length` |

# | DQ-04 | Fully duplicated geolocation rows | 261,831 of 1,000,163 (26.18%) | Keep one row per zip prefix (median lat/lng) |

# | DQ-05 | Zip prefixes not found in geolocation | 278 customer rows, 7 seller rows | Keep rows; coordinates left empty |

# | DQ-06 | Categories with no English translation | 2 (`pc\_gamer`, `portateis\_cozinha\_e\_preparadores\_de\_alimentos`) | Add `pc\_gamer` and `portable\_kitchen\_and\_food\_preparers` |

# | DQ-07 | Products missing category, name length, description length and photo count (same rows) | 610 | Category set to `unknown` |

# | DQ-08 | Products with no weight/dimensions; products with weight 0 g | 2; 4 | Treat 0 g as missing |

# | DQ-09 | Review IDs linked to more than one order; orders with more than one review | 789; 547 | Keep the latest review per order for order-level analysis |

# | DQ-10 | Orders with no items (unavailable 603, canceled 164, created 5, invoiced 2, shipped 1) | 775 | Keep; they add nothing to item-based revenue |

# | DQ-11 | Delivered order with items but no payment (`bfbd0f9bdef84302105ad712db648a6c`) | 1 | Keep; flag |

# | DQ-12 | Delivered orders missing dates: approval / carrier / customer delivery | 14 / 2 / 8 | Flag; exclude the 8 from delivery-time analysis |

# | DQ-13 | Carrier pickup before purchase | 166 | Flag; exclude from delivery-stage analysis |

# | DQ-14 | Delivered to customer before carrier pickup | 23 | Flag; exclude from delivery-stage analysis |

# | DQ-15 | Canceled orders that have a customer delivery date | 6 | Flag; exclude from delivery-stage analysis |

# | DQ-16 | Payment value of 0 (3 of them `not\_defined`) | 9 | Open item |

# | DQ-17 | Payment installments of 0 | 2 | Open item |

# | DQ-18 | Shipping limit date after 2018 (max 2020-04-09) | 4 | Open item |

# | DQ-19 | Orders where payments differ from price + freight by more than 1 BRL | 249 of 98,665 (0.25%) | Open item (cause not yet investigated) |

# | DQ-20 | Sparse months: Sep 2016 (4), Oct 2016 (324), Nov 2016 (0), Dec 2016 (1), Sep 2018 (16), Oct 2018 (4) | 349 orders | Keep in database; exclude from trend charts |

# 

# \## 5. Expected gaps (not errors)

# 

# \- Missing carrier and delivery dates for shipped, invoiced, processing, unavailable and created orders match their status (the order had not reached that stage).

# \- Review comments are optional: title empty in 87,656 rows (88.34%), message empty in 58,247 rows (58.70%).

# \- 383 items have freight of 0 (likely free shipping).

# \- 768 orders have no review.

# \- `customer\_id` is created per order: 99,441 customer IDs belong to 96,096 unique customers (`customer\_unique\_id`).

# 

# \## 6. Approved decisions

# 

# | # | Decision |

# |---|---|

# | 1 | Trend analysis uses Jan 2017 to Aug 2018. All orders stay in the database. |

# | 2 | Revenue excludes `canceled` and `unavailable` orders. |

# | 3 | Product, category and seller revenue use item `price`. Payment analysis uses `payment\_value`. |

# | 4 | Orders with several reviews: keep the latest review per order for order-level analysis. |

# | 5 | Geolocation: remove duplicates, one row per zip prefix (median lat/lng). |

# | 6 | Add the 2 missing category translations manually. |

# | 7 | Timeline errors (166, 23, 6) are flagged, not deleted, and excluded from delivery-stage analysis only. |

# | 8 | Missing product category becomes `unknown`; weight of 0 g is treated as missing. |

# 

# \## 7. Open items for Module 2

# 

# \- DQ-16: which payment types the 6 non-`not\_defined` zero-value payments have, and how to treat them.

# \- DQ-17: how to treat the 2 payments with 0 installments.

# \- DQ-18: how to treat the 4 shipping limit dates after 2018.

# \- DQ-19: investigate why 249 orders' payments differ from price + freight.

# \- DQ-08: check whether the 2 products with no dimensions are among the 610 products missing category info.

