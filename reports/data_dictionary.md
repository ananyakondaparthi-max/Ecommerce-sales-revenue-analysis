\# Data Dictionary



\*\*Source:\*\* Brazilian E-Commerce Public Dataset by Olist (Kaggle). 9 CSV files in `data/raw/`.

\*\*Currency:\*\* Brazilian Real (BRL).

\*\*Types:\*\* as read by pandas 3 before cleaning (`str` = text). Null and unique counts come from `notebooks/01\_data\_inspection.ipynb`.



\## Tables



| Table | Rows | Columns | One row is | Primary key (checked: no duplicates) |

|---|---|---|---|---|

| orders | 99,441 | 8 | an order | `order\_id` |

| customers | 99,441 | 5 | a customer ID (one per order) | `customer\_id` |

| order\_items | 112,650 | 7 | an item within an order | (`order\_id`, `order\_item\_id`) |

| order\_payments | 103,886 | 5 | a payment for an order | (`order\_id`, `payment\_sequential`) |

| order\_reviews | 99,224 | 7 | a review linked to an order | (`review\_id`, `order\_id`) |

| products | 32,951 | 9 | a product | `product\_id` |

| sellers | 3,095 | 4 | a seller | `seller\_id` |

| geolocation | 1,000,163 | 5 | a zip prefix location point | none (contains duplicates) |

| product\_category\_name\_translation | 71 | 2 | a category name translation | `product\_category\_name` |



\## Relationships



| From | To | Rows with no match |

|---|---|---|

| orders.customer\_id | customers.customer\_id | 0 |

| order\_items.order\_id | orders.order\_id | 0 |

| order\_items.product\_id | products.product\_id | 0 |

| order\_items.seller\_id | sellers.seller\_id | 0 |

| order\_payments.order\_id | orders.order\_id | 0 |

| order\_reviews.order\_id | orders.order\_id | 0 |

| customers.customer\_zip\_code\_prefix | geolocation.geolocation\_zip\_code\_prefix | 278 |

| sellers.seller\_zip\_code\_prefix | geolocation.geolocation\_zip\_code\_prefix | 7 |

| products.product\_category\_name | translation.product\_category\_name | 2 categories |



\## orders



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| order\_id | str | Order identifier | 0 | 99,441 |

| customer\_id | str | Customer ID for this order (links to customers) | 0 | 99,441 |

| order\_status | str | Order status (8 values) | 0 | 8 |

| order\_purchase\_timestamp | str (datetime) | When the order was placed | 0 | 98,875 |

| order\_approved\_at | str (datetime) | When payment was approved | 160 | 90,733 |

| order\_delivered\_carrier\_date | str (datetime) | When the order was handed to the carrier | 1,783 | 81,018 |

| order\_delivered\_customer\_date | str (datetime) | When the customer received the order | 2,965 | 95,664 |

| order\_estimated\_delivery\_date | str (date) | Estimated delivery date shown to the customer (no time part) | 0 | 459 |



\## customers



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| customer\_id | str | Customer ID created per order | 0 | 99,441 |

| customer\_unique\_id | str | Identifies the actual person across orders. \*\*Use this for customer analysis.\*\* | 0 | 96,096 |

| customer\_zip\_code\_prefix | int64 | First 5 digits of the zip code (leading zeros lost when read) | 0 | 14,994 |

| customer\_city | str | City | 0 | 4,119 |

| customer\_state | str | State code | 0 | 27 |



\## order\_items



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| order\_id | str | Order identifier | 0 | 98,666 |

| order\_item\_id | int64 | Item sequence number within the order | 0 | 21 |

| product\_id | str | Product identifier | 0 | 32,951 |

| seller\_id | str | Seller identifier | 0 | 3,095 |

| shipping\_limit\_date | str (datetime) | Deadline for the seller to hand the item to the carrier | 0 | 93,318 |

| price | float64 | Item price (BRL) | 0 | 5,968 |

| freight\_value | float64 | Freight charged for the item (BRL) | 0 | 6,999 |



\## order\_payments



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| order\_id | str | Order identifier | 0 | 99,440 |

| payment\_sequential | int64 | Sequence number when an order has several payments | 0 | 29 |

| payment\_type | str | credit\_card, boleto, voucher, debit\_card, not\_defined | 0 | 5 |

| payment\_installments | int64 | Number of installments | 0 | 24 |

| payment\_value | float64 | Amount paid (BRL) | 0 | 29,077 |



\## order\_reviews



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| review\_id | str | Review identifier (can be linked to more than one order) | 0 | 98,410 |

| order\_id | str | Order identifier (an order can have more than one review) | 0 | 98,673 |

| review\_score | int64 | Score from 1 to 5 | 0 | 5 |

| review\_comment\_title | str | Optional comment title | 87,656 | 4,527 |

| review\_comment\_message | str | Optional comment text | 58,247 | 36,159 |

| review\_creation\_date | str (date) | Date the review survey was sent (no time part) | 0 | 636 |

| review\_answer\_timestamp | str (datetime) | When the customer answered | 0 | 98,248 |



\## products



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| product\_id | str | Product identifier | 0 | 32,951 |

| product\_category\_name | str | Category name in Portuguese | 610 | 73 |

| product\_name\_lenght | float64 | Characters in product name (misspelled in source) | 610 | 66 |

| product\_description\_lenght | float64 | Characters in description (misspelled in source) | 610 | 2,960 |

| product\_photos\_qty | float64 | Number of product photos | 610 | 19 |

| product\_weight\_g | float64 | Weight in grams | 2 | 2,204 |

| product\_length\_cm | float64 | Length in cm | 2 | 99 |

| product\_height\_cm | float64 | Height in cm | 2 | 102 |

| product\_width\_cm | float64 | Width in cm | 2 | 95 |



\## sellers



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| seller\_id | str | Seller identifier | 0 | 3,095 |

| seller\_zip\_code\_prefix | int64 | First 5 digits of the zip code (leading zeros lost when read) | 0 | 2,246 |

| seller\_city | str | City | 0 | 611 |

| seller\_state | str | State code | 0 | 23 |



\## geolocation



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| geolocation\_zip\_code\_prefix | int64 | First 5 digits of the zip code (leading zeros lost when read) | 0 | 19,015 |

| geolocation\_lat | float64 | Latitude | 0 | 717,372 |

| geolocation\_lng | float64 | Longitude | 0 | 717,615 |

| geolocation\_city | str | City | 0 | 8,011 |

| geolocation\_state | str | State code | 0 | 27 |



\## product\_category\_name\_translation



| Column | Type | Description | Nulls | Unique |

|---|---|---|---|---|

| product\_category\_name | str | Category name in Portuguese | 0 | 71 |

| product\_category\_name\_english | str | Category name in English | 0 | 71 |

