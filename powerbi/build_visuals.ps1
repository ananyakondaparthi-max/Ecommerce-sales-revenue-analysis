# build_visuals.ps1 - adds missing measures + 4 dashboard pages to the PBIP project.
$ErrorActionPreference = "Stop"
Set-Location "C:\Users\anany\Documents\projects\ecommerce-sales-revenue-analysis"
$root = "powerbi\pbip"
$rep  = "$root\ecommerce_sales_dashboard.Report\definition"
$sm   = "$root\ecommerce_sales_dashboard.SemanticModel\definition"
$utf8 = New-Object System.Text.UTF8Encoding($false)
function Halt($m) { Write-Host "STOPPED: $m" -ForegroundColor Red; Write-Host "Nothing was changed."; exit 1 }
function Save($p, $t) { $full = Join-Path (Get-Location) $p; [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($full)) | Out-Null; [IO.File]::WriteAllText($full, $t, $utf8) }
function ToJson($o) { ConvertTo-Json -InputObject $o -Depth 50 }

# ---------- safety checks ----------
if (Get-Process PBIDesktop -ErrorAction SilentlyContinue) { Halt "Power BI Desktop is open. Press Ctrl+S, close it, and run again." }
foreach ($p in @($rep, $sm, "$rep\pages\pages.json", "$sm\tables")) { if (-not (Test-Path $p)) { Halt "missing $p" } }
$ourPages = @("Executive Overview", "Products & Categories", "Customers & RFM", "Delivery & Reviews")
$existingNames = @(Get-ChildItem "$rep\pages" -Recurse -Filter page.json | ForEach-Object { (Get-Content $_.FullName -Raw | ConvertFrom-Json).displayName })
$dup = @($ourPages | Where-Object { $existingNames -contains $_ })
if ($dup.Count) { Halt ("these pages already exist: " + ($dup -join ", ")) }

# ---------- read the model ----------
$cols = @{}; $meas = @{}; $files = @{}
foreach ($f in Get-ChildItem "$sm\tables" -Filter *.tmdl) {
  $t = $f.BaseName; $txt = [IO.File]::ReadAllText($f.FullName); $files[$t] = $f.FullName
  foreach ($m in [regex]::Matches($txt, "(?m)^\tcolumn\s+(?:'([^']+)'|([^\s=]+))")) { $n = if ($m.Groups[1].Success) { $m.Groups[1].Value } else { $m.Groups[2].Value }; $cols["$t|$n"] = $true }
  foreach ($m in [regex]::Matches($txt, "(?m)^\tmeasure\s+(?:'([^']+)'|([^\s=]+))")) { $n = if ($m.Groups[1].Success) { $m.Groups[1].Value } else { $m.Groups[2].Value }; $meas[$n] = $t }
}
$existingMeasureCount = $meas.Count

# ---------- measures from measures.dax (Freight renamed to Freight Total) ----------
$R = 'R$ #,0'; $R2 = 'R$ #,0.00'; $P = '0.0%'; $D = '0.00'; $N = '#,0'
$M = @(
 @('fact_orders','Orders','COUNTROWS ( fact_orders )',$N),
 @('fact_orders','Orders with Items','CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[has_items] = 1 )',$N),
 @('fact_orders','Item Revenue','SUM ( fact_orders[item_revenue] )',$R),
 @('fact_orders','Freight Total','SUM ( fact_orders[freight] )',$R),
 @('fact_orders','Gross Order Value','[Item Revenue] + [Freight Total]',$R),
 @('fact_orders','AOV','DIVIDE ( [Item Revenue], [Orders with Items] )',$R2),
 @('fact_orders','Customers','DISTINCTCOUNT ( fact_orders[customer_unique_id] )',$N),
 @('fact_orders','Revenue per Customer','DIVIDE ( [Item Revenue], [Customers] )',$R2),
 @('fact_orders','Freight % of Revenue','DIVIDE ( [Freight Total], [Item Revenue] )',$P),
 @('fact_orders','Revenue Prev Month','CALCULATE ( [Item Revenue], DATEADD ( dim_date[date], -1, MONTH ) )',$R),
 @('fact_orders','Revenue MoM %','DIVIDE ( [Item Revenue] - [Revenue Prev Month], [Revenue Prev Month] )',$P),
 @('fact_orders','New Customers','SUM ( fact_orders[is_first_order] )',$N),
 @('fact_orders','Returning Customers','CALCULATE ( DISTINCTCOUNT ( fact_orders[customer_unique_id] ), fact_orders[purchase_type] = "Repeat purchase" )',$N),
 @('fact_orders','Repeat Purchase Orders','CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[purchase_type] = "Repeat purchase" )',$N),
 @('fact_orders','Repeat Order Share %','DIVIDE ( [Repeat Purchase Orders], [Orders] )',$P),
 @('fact_orders','Delivered Orders','CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[is_delivered] = 1 )',$N),
 @('fact_orders','Timed Deliveries','SUM ( fact_orders[is_timed] )',$N),
 @('fact_orders','Late Deliveries','SUM ( fact_orders[is_late] )',$N),
 @('fact_orders','Late Delivery %','DIVIDE ( [Late Deliveries], [Timed Deliveries] )',$P),
 @('fact_orders','Avg Delivery Days','AVERAGE ( fact_orders[delivery_days] )',$D),
 @('fact_orders','Avg Days vs Estimate','AVERAGE ( fact_orders[days_vs_estimate] )',$D),
 @('fact_orders','Reviewed Orders','COUNT ( fact_orders[review_score] )',$N),
 @('fact_orders','Avg Review Score','AVERAGE ( fact_orders[review_score] )',$D),
 @('fact_orders','Avg Review (Delivered)','CALCULATE ( [Avg Review Score], fact_orders[is_delivered] = 1 )',$D),
 @('fact_orders','Low Review %','DIVIDE ( CALCULATE ( COUNT ( fact_orders[review_score] ), fact_orders[review_score] <= 2 ), [Reviewed Orders] )',$P),
 @('fact_orders','Avg Review (Late)','CALCULATE ( [Avg Review Score], fact_orders[is_late] = 1 )',$D),
 @('fact_orders','Avg Review (On Time)','CALCULATE ( [Avg Review Score], fact_orders[is_timed] = 1, fact_orders[is_late] = 0 )',$D),
 @('fact_orders','RFM Scope Revenue','CALCULATE ( [Item Revenue], fact_orders[in_rfm_scope] = 1 )',$R),
 @('fact_order_items','Items Sold','COUNTROWS ( fact_order_items )',$N),
 @('fact_order_items','Product Revenue','SUM ( fact_order_items[price] )',$R),
 @('fact_order_items','Product Freight','SUM ( fact_order_items[freight_value] )',$R),
 @('fact_order_items','Product Freight %','DIVIDE ( [Product Freight], [Product Revenue] )',$P),
 @('fact_order_items','Orders Containing','DISTINCTCOUNT ( fact_order_items[order_id] )',$N),
 @('fact_order_items','Avg Item Price','AVERAGE ( fact_order_items[price] )',$R2),
 @('fact_order_items','Category Revenue Share %','DIVIDE ( [Product Revenue], CALCULATE ( [Product Revenue], REMOVEFILTERS ( dim_product ) ) )',$P),
 @('dim_customer','Customer Count','COUNTROWS ( dim_customer )',$N),
 @('dim_customer','Repeat Customers','CALCULATE ( COUNTROWS ( dim_customer ), dim_customer[customer_type] = "Repeat" )',$N),
 @('dim_customer','Repeat Customer Rate','DIVIDE ( [Repeat Customers], [Customer Count] )',$P),
 @('dim_customer','Cohort Size','COUNTROWS ( dim_customer )',$N),
 @('dim_customer','Cohort Retention %','DIVIDE ( [Customers], [Cohort Size] )',$P),
 @('dim_customer','RFM Customers','CALCULATE ( COUNTROWS ( dim_customer ), dim_customer[in_rfm_scope] = 1 )',$N),
 @('dim_customer','RFM Revenue','SUM ( dim_customer[rfm_monetary] )',$R),
 @('dim_customer','RFM Customer Share %','DIVIDE ( [RFM Customers], CALCULATE ( [RFM Customers], REMOVEFILTERS ( dim_customer[rfm_segment], dim_customer[segment_order] ) ) )',$P),
 @('dim_customer','RFM Revenue Share %','DIVIDE ( [RFM Revenue], CALCULATE ( [RFM Revenue], REMOVEFILTERS ( dim_customer[rfm_segment], dim_customer[segment_order] ) ) )',$P),
 @('dim_customer','Avg Recency (days)','AVERAGE ( dim_customer[rfm_recency_days] )',$D),
 @('dim_customer','Median Recency (days)','MEDIAN ( dim_customer[rfm_recency_days] )',$D),
 @('dim_customer','Avg Frequency','AVERAGE ( dim_customer[rfm_occasions] )',$D),
 @('dim_customer','Avg Monetary','AVERAGE ( dim_customer[rfm_monetary] )',$R2),
 @('dim_customer','Median Monetary','MEDIAN ( dim_customer[rfm_monetary] )',$R2),
 @('dim_customer','Avg Lifetime Spend','AVERAGE ( dim_customer[lifetime_item_revenue] )',$R2)
)
$add = @{}; $addedNames = @()
foreach ($d in $M) {
  $t = $d[0]; $n = $d[1]; $e = $d[2]; $fmt = $d[3]
  if ($meas.ContainsKey($n)) { continue }
  if (-not $files.ContainsKey($t)) { Halt "table $t not found" }
  if ($cols.ContainsKey("$t|$n")) { Halt "measure '$n' clashes with a column in $t" }
  if (-not $add.ContainsKey($t)) { $add[$t] = "" }
  $add[$t] += "`n`tmeasure '$n' = $e`n`t`tformatString: $fmt`n`t`tlineageTag: $([guid]::NewGuid())`n"
  $meas[$n] = $t; $addedNames += $n
}

# ---------- visual builders ----------
$vcSchema = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.4.0/schema.json"
$pgSchema = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json"
$missing = New-Object System.Collections.ArrayList
function NewId { -join ((1..20) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) }) }
function C($t, $c) { if (-not $cols.ContainsKey("$t|$c")) { [void]$missing.Add("column $t.$c") }
  [ordered]@{ field = @{ Column = [ordered]@{ Expression = @{ SourceRef = @{ Entity = $t } }; Property = $c } }; queryRef = "$t.$c"; nativeQueryRef = $c } }
function Ms($n) { $t = $meas[$n]; if (-not $t) { [void]$missing.Add("measure $n"); $t = "MISSING" }
  [ordered]@{ field = @{ Measure = [ordered]@{ Expression = @{ SourceRef = @{ Entity = $t } }; Property = $n } }; queryRef = "$t.$n"; nativeQueryRef = $n } }
$script:z = 0
function Vis($type, $x, $y, $w, $h, $roles, $objects) {
  $script:z++
  $qs = [ordered]@{}; foreach ($k in $roles.Keys) { $qs[$k] = @{ projections = @($roles[$k]) } }
  $v = [ordered]@{ visualType = $type; query = @{ queryState = $qs }; drillFilterOtherVisuals = $true }
  if ($objects) { $v.objects = $objects }
  [ordered]@{ '$schema' = $vcSchema; name = (NewId)
    position = [ordered]@{ x = $x; y = $y; z = $script:z * 1000; height = $h; width = $w; tabOrder = $script:z * 1000 }; visual = $v } }
function Cards($names, $w) { $i = 0; foreach ($n in $names) { Vis 'card' (20 + $i * ($w + 12)) 70 $w 110 ([ordered]@{ Values = @(Ms $n) }); $i++ } }
$dropdown = @{ data = @( @{ properties = @{ mode = @{ expr = @{ Literal = @{ Value = "'Dropdown'" } } } } } ) }
function Slicer($t, $c) { Vis 'slicer' 1060 10 200 50 ([ordered]@{ Values = @(C $t $c) }) $dropdown }

# ---------- the 4 pages (1280 x 720) ----------
$pages = [ordered]@{}
$pages["Executive Overview"] = @(
  Slicer 'dim_date' 'year'
  Cards @('Item Revenue', 'Orders', 'AOV', 'Customers', 'Avg Review Score', 'Late Delivery %') 196
  Vis 'lineChart' 20 200 820 500 ([ordered]@{ Category = @(C 'dim_date' 'year_month'); Y = @(Ms 'Item Revenue') })
  Vis 'clusteredBarChart' 860 200 400 500 ([ordered]@{ Category = @(C 'dim_state' 'state'); Y = @(Ms 'Item Revenue') })
)
$pages["Products & Categories"] = @(
  Slicer 'dim_date' 'year'
  Cards @('Product Revenue', 'Items Sold', 'Avg Item Price', 'Product Freight %') 301
  Vis 'clusteredBarChart' 20 200 620 500 ([ordered]@{ Category = @(C 'dim_product' 'category'); Y = @(Ms 'Product Revenue') })
  Vis 'tableEx' 660 200 600 500 ([ordered]@{ Values = @((C 'dim_product' 'category'), (Ms 'Items Sold'), (Ms 'Product Revenue'), (Ms 'Category Revenue Share %')) })
)
$pages["Customers & RFM"] = @(
  Slicer 'dim_customer' 'customer_state'
  Cards @('Customer Count', 'Repeat Customers', 'Repeat Customer Rate', 'RFM Customers', 'Avg Lifetime Spend') 238
  Vis 'clusteredBarChart' 20 200 620 500 ([ordered]@{ Category = @(C 'dim_customer' 'rfm_segment'); Y = @(Ms 'RFM Customers') })
  Vis 'tableEx' 660 200 600 500 ([ordered]@{ Values = @((C 'dim_customer' 'rfm_segment'), (Ms 'RFM Customers'), (Ms 'RFM Revenue'), (Ms 'RFM Revenue Share %'), (Ms 'Avg Recency (days)')) })
)
$pages["Delivery & Reviews"] = @(
  Slicer 'dim_date' 'year'
  Cards @('Delivered Orders', 'Avg Delivery Days', 'Late Delivery %', 'Avg Review (On Time)', 'Avg Review (Late)') 238
  Vis 'clusteredColumnChart' 20 200 620 500 ([ordered]@{ Category = @(C 'dim_state' 'state'); Y = @(Ms 'Late Delivery %') })
  Vis 'tableEx' 660 200 600 500 ([ordered]@{ Values = @((C 'dim_state' 'state'), (Ms 'Orders'), (Ms 'Late Delivery %'), (Ms 'Avg Delivery Days'), (Ms 'Avg Review Score')) })
)
if ($missing.Count) { Halt ("these fields don't exist in your model: " + (($missing | Select-Object -Unique) -join ", ")) }

# ---------- backup ----------
$bk = "$root\_backup\" + (Get-Date -Format "yyyyMMdd_HHmmss")
New-Item -ItemType Directory $bk -Force | Out-Null
Copy-Item "$root\ecommerce_sales_dashboard.Report", "$root\ecommerce_sales_dashboard.SemanticModel" $bk -Recurse
Get-ChildItem $bk -Recurse -Directory -Force -Filter .pbi | Remove-Item -Recurse -Force
Write-Host "Backup: $bk"

# ---------- write measures ----------
foreach ($t in $add.Keys) {
  $txt = [IO.File]::ReadAllText($files[$t]); $s = $add[$t]
  if ($txt -match "`r`n") { $s = $s.Replace("`n", "`r`n"); $nl = "`r`n" } else { $nl = "`n" }
  if (-not $txt.EndsWith($nl)) { $txt += $nl }
  [IO.File]::WriteAllText($files[$t], $txt + $s, $utf8)
}

# ---------- write pages + visuals ----------
$newIds = @()
foreach ($disp in $pages.Keys) {
  $pn = NewId; $newIds += $pn; $pdir = "$rep\pages\$pn"
  Save "$pdir\page.json" (ToJson ([ordered]@{ '$schema' = $pgSchema; name = $pn; displayName = $disp; displayOption = "FitToPage"; height = 720; width = 1280 }))
  foreach ($v in $pages[$disp]) { Save "$pdir\visuals\$($v.name)\visual.json" (ToJson $v) }
}
$pm = Get-Content "$rep\pages\pages.json" -Raw | ConvertFrom-Json
$order = @($newIds) + @($pm.pageOrder | Where-Object { $_ })
Save "$rep\pages\pages.json" (ToJson ([ordered]@{ '$schema' = $pm.'$schema'; pageOrder = $order; activePageName = $newIds[0] }))

# ---------- verify ----------
$bad = @(); $n = 0
foreach ($f in Get-ChildItem "$rep\pages" -Recurse -Filter *.json) { $n++; try { Get-Content $f.FullName -Raw | ConvertFrom-Json | Out-Null } catch { $bad += $f.FullName } }
$final = (Get-ChildItem "$sm\tables" -Filter *.tmdl | Select-String '^\tmeasure ' | Measure-Object).Count
Write-Host ""
Write-Host "Measures: $existingMeasureCount already there, $($addedNames.Count) added, $final total"
Write-Host "Pages added: $($pages.Keys -join ', ')"
Write-Host "Visuals added: $(($pages.Values | ForEach-Object { $_ }).Count)"
Write-Host "JSON files checked: $n, unreadable: $($bad.Count) $($bad -join ', ')"
Write-Host "DONE. Open powerbi\pbip\ecommerce_sales_dashboard.pbip" -ForegroundColor Green