"""Curated OpenUI Lang 1.0 streaming & live edit-merge scenarios for openui-qt."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DemoScenario:
    id: str
    title: str
    subtitle: str
    initial_program: str
    edit_patch: str
    patch_description: str


SCENARIOS: list[DemoScenario] = [
    DemoScenario(
        id="keepline-parts",
        title="1. Keepline Focus & Edit-Merge Proof",
        subtitle="Type in the filter box mid-stream, then inject a live BarChart ABOVE it without losing cursor focus.",
        initial_program="""$query = ""
$maxMs = 250
items = [
  {part: "Titanium Bolt M6", zone: "Bay A", latency: 42, stock: 184},
  {part: "Carbon Gasket 12mm", zone: "Bay B", latency: 118, stock: 64},
  {part: "Brass Bolt M8", zone: "Bay A", latency: 85, stock: 310},
  {part: "Ceramic Bearing 608", zone: "Bay C", latency: 210, stock: 29},
  {part: "Stainless Bolt M4", zone: "Bay B", latency: 61, stock: 540},
  {part: "Silicone O-Ring Kit", zone: "Bay C", latency: 194, stock: 120}
]
byName = @Filter(items, "part", "contains", $query)
visible = @Filter(byName, "latency", "<=", $maxMs)
sorted = @Sort(visible, "latency", "asc")

root = Stack([hdr, controls, tbl, actions], "column", "m")
hdr = CardHeader("Warehouse Sensor Dispatch", "Live OpenUI Lang 1.0 stream -> native QWidget tree")
controls = Card([searchRow, sliderCtrl], "card", "column", "s")
searchRow = FormControl("Filter parts (keep typing during edit-merge!)", searchInput, "Matches part name reactively via @Filter")
searchInput = Input("part_filter", "Try typing: Bolt", "text", null, $query)
sliderCtrl = Slider("max_latency", 50, 250, 10, $maxMs, "Max Latency (ms)")
tbl = Table([cPart, cZone, cLat, cStock])
cPart = Col("Part", sorted.part, "string")
cZone = Col("Zone", sorted.zone, "string")
cLat = Col("Latency ms", sorted.latency, "number")
cStock = Col("In Stock", sorted.stock, "number")
actions = Buttons([resetBtn, copyBtn, askBtn], "row")
resetBtn = Button("Reset Filters", @Reset($query, $maxMs), "secondary")
copyBtn = Button("Copy Count", @CopyToClipboard("Matched: " + @Count(sorted)), "secondary")
askBtn = Button("Dispatch Picklist", @ToAssistant("Dispatch selected parts", {count: @Count(sorted), filter: $query}), "primary")
""",
        edit_patch="""root = Stack([hdr, summaryCard, controls, tbl, actions], "column", "m")
summaryCard = Card([kpiRow, latChart], "accent", "column", "s")
kpiRow = Stack([mMatched, mTotalStock, mAvgLat], "row", "s")
mMatched = Metric("Matched SKUs", @Count(sorted), "Live edit-merge")
mTotalStock = Metric("Units Available", @Sum(sorted.stock), "Reactive @Sum")
mAvgLat = Metric("Avg Latency", @Round(@Avg(sorted.latency), 1) + " ms", "Zero focus loss")
latChart = BarChart(sorted.part, [{category: "Latency (ms)", values: sorted.latency}], "grouped", "", "", 175)
""",
        patch_description="Injects summaryCard (KPIs + BarChart) ABOVE controls via merge_statements() while QLineEdit keeps focus & caret.",
    ),
    DemoScenario(
        id="acoustic-rig",
        title="2. Acoustic Studio Rig Configurator",
        subtitle="Reactive @Sum/@Round pricing, Tabs, Switch toggles, and @Each cards — zero LLM round-trip.",
        initial_program="""$hours = 4
$engineer = true
$tier = "ribbon"
rooms = [
  {name: "Live Room A", rate: 140, tier: "ribbon", mics: 14},
  {name: "Vocal Booth B", rate: 75, tier: "condenser", mics: 4},
  {name: "Mastering Suite C", rate: 190, tier: "ribbon", mics: 8}
]
matched = @Filter(rooms, "tier", "==", $tier)
baseTotal = @Sum(matched.rate) * $hours
engFee = $engineer ? 65 * $hours : 0
grandTotal = baseTotal + engFee

root = Stack([hdr, tabs], "column", "m")
hdr = CardHeader("Session Quote Builder", "Every slider & toggle recomputes native Qt widgets locally")
tabs = Tabs([tabConfig, tabBreakdown])
tabConfig = TabItem("cfg", "Configure Rig", [cfgCard, kpiStrip, actRow])
tabBreakdown = TabItem("brk", "Cost Breakdown", [chartCard, noteBox])

cfgCard = Card([tierCtrl, hrSlider, engSwitch], "card", "column", "s")
tierCtrl = FormControl("Microphone Locker Tier", tierSel)
tierSel = Select("tier", [SelectItem("ribbon", "Vintage Ribbon Locker"), SelectItem("condenser", "Modern Condenser Locker")], "Pick locker", null, $tier)
hrSlider = Slider("hours", 1, 12, 1, $hours, "Session Hours")
engSwitch = Switch("engineer", "Include Senior Mix Engineer (+$65/hr)", $engineer)

kpiStrip = Stack([kBase, kEng, kGrand], "row", "s")
kBase = Metric("Rooms Subtotal", @FormatCurrency(baseTotal))
kEng = Metric("Engineer Fee", @FormatCurrency(engFee))
kGrand = Metric("Total Quote", @FormatCurrency(grandTotal), $hours + " hrs")

actRow = Buttons([btnBook, btnReset], "row")
btnBook = Button("Lock Studio Slot", @ToAssistant("Book studio", {hours: $hours, tier: $tier, total: grandTotal}), "primary")
btnReset = Button("Reset Defaults", @Reset($hours, $engineer, $tier), "secondary")

chartCard = Card([CardHeader("Hourly Rate Comparison"), rateChart], "card", "column", "s")
rateChart = BarChart(rooms.name, [{category: "USD / hr", values: rooms.rate}], "grouped", "", "", 190)
noteBox = Callout("Zero Round-Trip Math", "Reactive $hours, $tier, and $engineer re-evaluate @Filter, @Sum, and @FormatCurrency at 60fps in pure Python + Qt.", "success")
""",
        edit_patch="""$hours = 6
noteBox = Callout("Edit-Merge Applied", "Patched default session length to 6 hours and added a pie breakdown without remounting the active tab.", "warning")
tabBreakdown = TabItem("brk", "Cost Breakdown", [chartCard, splitPie, noteBox])
splitPie = PieChart([{category: "Room Rental", value: baseTotal}, {category: "Mix Engineer", value: engFee}], 190)
""",
        patch_description="Patches Cost Breakdown tab with a native QPainter PieChart while preserving active QTabWidget state.",
    ),
    DemoScenario(
        id="conformance-lab",
        title="3. Forward Refs, @Each & Multiline Ternary",
        subtitle="Demonstrates OpenUI Lang 1.0 forward references, @Each template loops, and form validation.",
        initial_program="""$mode = "compact"
$email = ""
nodes = [
  {id: "eu-west-1", load: 34, status: "healthy"},
  {id: "us-east-2", load: 78, status: "warm"},
  {id: "ap-south-1", load: 52, status: "healthy"}
]

root = Stack([topBar, viewArea, alertForm], "column", "m")
topBar = Stack([Header("Edge Cluster Status", "Forward-referenced components & @Each template expansion"), modeBtns], "row", "s")
modeBtns = Buttons([btnCompact, btnChart], "row")
btnCompact = Button("List View", @Set($mode, "compact"), "secondary")
btnChart = Button("Chart View", @Set($mode, "chart"), "primary")

viewArea = $mode == "chart"
  ? Card([CardHeader("Node CPU Load (%)"), loadLine], "card", "column", "s")
  : List(@Each(nodes, n, ListItem(n.id, "CPU utilization: " + n.load + "%", n.status)))

loadLine = LineChart(nodes.id, [{category: "CPU %", values: nodes.load}], "", "", 190)
alertForm = Card([CardHeader("Incident Escalation"), Form("escalation", Buttons([subBtn], "row"), [emailCtrl])], "sunk", "column", "s")
emailCtrl = FormControl("On-call Email", Input("email", "ops@example.com", "email", {required: true, email: true}, $email), "Validated via OpenUI 1.0 structured rules")
subBtn = Button("Save Escalation", @ToAssistant("Update on-call contact"), "primary")
""",
        edit_patch="""$mode = "chart"
nodes = [
  {id: "eu-west-1", load: 34, status: "healthy"},
  {id: "us-east-2", load: 91, status: "hot"},
  {id: "ap-south-1", load: 52, status: "healthy"},
  {id: "us-west-1", load: 44, status: "healthy"}
]
""",
        patch_description="Streams a 4th node and switches multiline ternary root branch live to LineChart.",
    ),
]
