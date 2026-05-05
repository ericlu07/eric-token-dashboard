"""
dashboard.py - Local web dashboard served on localhost:8080.
"""

import json
import os
import sqlite3
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import datetime

DB_PATH = Path.home() / ".claude" / "usage.db"


def get_dashboard_data(db_path=DB_PATH):
    if not db_path.exists():
        return {"error": "Database not found. Run: python cli.py scan"}

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    model_rows = conn.execute("""
        SELECT COALESCE(model, 'unknown') as model
        FROM turns
        GROUP BY model
        ORDER BY SUM(input_tokens + output_tokens) DESC
    """).fetchall()
    all_models = [r["model"] for r in model_rows]

    daily_rows = conn.execute("""
        SELECT
            substr(timestamp, 1, 10)   as day,
            COALESCE(model, 'unknown') as model,
            SUM(input_tokens)          as input,
            SUM(output_tokens)         as output,
            SUM(cache_read_tokens)     as cache_read,
            SUM(cache_creation_tokens) as cache_creation,
            COUNT(*)                   as turns
        FROM turns
        GROUP BY day, model
        ORDER BY day, model
    """).fetchall()

    daily_by_model = [{
        "day":            r["day"],
        "model":          r["model"],
        "input":          r["input"] or 0,
        "output":         r["output"] or 0,
        "cache_read":     r["cache_read"] or 0,
        "cache_creation": r["cache_creation"] or 0,
        "turns":          r["turns"] or 0,
    } for r in daily_rows]

    hourly_rows = conn.execute("""
        SELECT
            substr(timestamp, 1, 10)                  as day,
            CAST(substr(timestamp, 12, 2) AS INTEGER) as hour,
            COALESCE(model, 'unknown')                as model,
            SUM(output_tokens)                        as output,
            COUNT(*)                                  as turns
        FROM turns
        WHERE timestamp IS NOT NULL AND length(timestamp) >= 13
        GROUP BY day, hour, model
        ORDER BY day, hour, model
    """).fetchall()

    hourly_by_model = [{
        "day":    r["day"],
        "hour":   r["hour"] if r["hour"] is not None else 0,
        "model":  r["model"],
        "output": r["output"] or 0,
        "turns":  r["turns"] or 0,
    } for r in hourly_rows]

    session_rows = conn.execute("""
        SELECT
            session_id, project_name, first_timestamp, last_timestamp,
            total_input_tokens, total_output_tokens,
            total_cache_read, total_cache_creation, model, turn_count,
            git_branch
        FROM sessions
        ORDER BY last_timestamp DESC
    """).fetchall()

    sessions_all = []
    for r in session_rows:
        try:
            t1 = datetime.fromisoformat(r["first_timestamp"].replace("Z", "+00:00"))
            t2 = datetime.fromisoformat(r["last_timestamp"].replace("Z", "+00:00"))
            duration_min = round((t2 - t1).total_seconds() / 60, 1)
        except Exception:
            duration_min = 0
        sessions_all.append({
            "session_id":    r["session_id"][:8],
            "project":       r["project_name"] or "unknown",
            "branch":        r["git_branch"] or "",
            "last":          (r["last_timestamp"] or "")[:16].replace("T", " "),
            "last_date":     (r["last_timestamp"] or "")[:10],
            "duration_min":  duration_min,
            "model":         r["model"] or "unknown",
            "turns":         r["turn_count"] or 0,
            "input":         r["total_input_tokens"] or 0,
            "output":        r["total_output_tokens"] or 0,
            "cache_read":    r["total_cache_read"] or 0,
            "cache_creation": r["total_cache_creation"] or 0,
        })

    conn.close()

    return {
        "all_models":      all_models,
        "daily_by_model":  daily_by_model,
        "hourly_by_model": hourly_by_model,
        "sessions_all":    sessions_all,
        "generated_at":    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Claude Usage</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg:       #07090f;
    --surface:  #0e1117;
    --card:     #141720;
    --border:   #1e2233;
    --border2:  #262a3d;
    --text:     #e8eaf0;
    --muted:    #6b7494;
    --dim:      #3d4460;
    --accent:   #e8865a;
    --accent2:  #f0a070;
    --blue:     #5b8ff9;
    --purple:   #a78bfa;
    --green:    #3dd68c;
    --yellow:   #f5c842;
    --red:      #f87171;
    --radius:   10px;
    --radius-sm:6px;
    /* model colors */
    --opus:     #f87171;
    --sonnet:   #5b8ff9;
    --haiku:    #3dd68c;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html { scroll-behavior: smooth; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', sans-serif;
    font-size: 13px;
    line-height: 1.5;
    min-height: 100vh;
  }

  ::-webkit-scrollbar { width: 6px; height: 6px; }
  ::-webkit-scrollbar-track { background: var(--bg); }
  ::-webkit-scrollbar-thumb { background: var(--border2); border-radius: 3px; }
  ::-webkit-scrollbar-thumb:hover { background: var(--dim); }

  /* ── Header ────────────────────────────────────────────────────────────── */
  header {
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    padding: 0 28px;
    height: 56px;
    display: flex;
    align-items: center;
    gap: 16px;
    position: sticky;
    top: 0;
    z-index: 100;
  }
  .header-logo {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .header-logo-icon {
    width: 28px; height: 28px;
    background: linear-gradient(135deg, var(--accent), #d4605a);
    border-radius: 7px;
    display: flex; align-items: center; justify-content: center;
    font-size: 14px; flex-shrink: 0;
  }
  .header-title { font-size: 15px; font-weight: 600; color: var(--text); letter-spacing: -0.01em; }
  .header-title span { color: var(--muted); font-weight: 400; }
  .header-spacer { flex: 1; }
  .header-right { display: flex; align-items: center; gap: 12px; }
  .header-today {
    font-size: 12px;
    color: var(--green);
    font-weight: 600;
    background: rgba(61,214,140,0.1);
    border: 1px solid rgba(61,214,140,0.2);
    border-radius: var(--radius-sm);
    padding: 4px 10px;
    white-space: nowrap;
  }
  .header-today span { color: var(--muted); font-weight: 400; }
  .header-meta { color: var(--muted); font-size: 11px; white-space: nowrap; }
  /* IMPROVEMENT 10: Peak hours live badge */
  .peak-now-badge {
    display: none;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    font-weight: 600;
    color: var(--red);
    background: rgba(248,113,113,0.1);
    border: 1px solid rgba(248,113,113,0.25);
    border-radius: var(--radius-sm);
    padding: 4px 9px;
    white-space: nowrap;
    animation: pulse 2s ease-in-out infinite;
  }
  .peak-now-badge.visible { display: flex; }
  @keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.7; }
  }
  #rescan-btn {
    background: var(--card);
    border: 1px solid var(--border2);
    color: var(--muted);
    padding: 5px 14px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    font-size: 12px;
    font-family: inherit;
    transition: all 0.15s;
    white-space: nowrap;
  }
  #rescan-btn:hover { color: var(--text); border-color: var(--accent); background: rgba(232,134,90,0.07); }
  #rescan-btn:disabled { opacity: 0.4; cursor: not-allowed; }

  /* ── Filter bar ────────────────────────────────────────────────────────── */
  #filter-bar {
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    padding: 0 28px;
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    min-height: 46px;
  }
  .filter-label {
    font-size: 10px; font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.08em;
    color: var(--dim); white-space: nowrap;
  }
  .filter-sep { width: 1px; height: 20px; background: var(--border); flex-shrink: 0; margin: 0 4px; }
  #model-checkboxes { display: flex; flex-wrap: wrap; gap: 5px; }
  .model-cb-label {
    display: flex; align-items: center; gap: 5px;
    padding: 3px 10px; border-radius: 20px;
    border: 1px solid var(--border2);
    cursor: pointer; font-size: 11px; color: var(--muted);
    transition: all 0.12s; user-select: none; white-space: nowrap;
  }
  .model-cb-label:hover { border-color: var(--accent); color: var(--text); }
  .model-cb-label.checked { background: rgba(232,134,90,0.1); border-color: rgba(232,134,90,0.5); color: var(--accent2); }
  .model-cb-label input { display: none; }
  .filter-btn {
    padding: 3px 10px; border-radius: var(--radius-sm);
    border: 1px solid var(--border2); background: transparent;
    color: var(--muted); font-size: 11px; font-family: inherit;
    cursor: pointer; white-space: nowrap; transition: all 0.12s;
  }
  .filter-btn:hover { border-color: var(--accent); color: var(--text); }
  .range-group {
    display: flex; border: 1px solid var(--border2);
    border-radius: var(--radius-sm); overflow: hidden; flex-shrink: 0;
  }
  .range-btn {
    padding: 4px 13px; background: transparent;
    border: none; border-right: 1px solid var(--border2);
    color: var(--muted); font-size: 11px; font-family: inherit;
    cursor: pointer; transition: all 0.12s; white-space: nowrap;
  }
  .range-btn:last-child { border-right: none; }
  .range-btn:hover { background: rgba(255,255,255,0.04); color: var(--text); }
  .range-btn.active { background: rgba(232,134,90,0.12); color: var(--accent); font-weight: 600; }
  /* IMPROVEMENT 6: keyboard shortcut hints */
  .kb-hint {
    font-size: 9px;
    color: var(--dim);
    margin-left: auto;
    white-space: nowrap;
    user-select: none;
  }
  .kb-hint kbd {
    background: var(--card);
    border: 1px solid var(--border2);
    border-radius: 3px;
    padding: 1px 4px;
    font-family: monospace;
    font-size: 9px;
    color: var(--muted);
  }

  /* ── Layout ────────────────────────────────────────────────────────────── */
  .container { max-width: 1480px; margin: 0 auto; padding: 24px 28px 48px; }

  /* ── Stat cards ────────────────────────────────────────────────────────── */
  .stats-row {
    display: grid;
    grid-template-columns: repeat(8, 1fr);
    gap: 12px;
    margin-bottom: 20px;
  }
  .stat-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px 18px;
    position: relative;
    overflow: hidden;
    transition: border-color 0.15s, transform 0.15s;
    cursor: default;
  }
  .stat-card:hover { border-color: var(--border2); transform: translateY(-1px); }
  .stat-card::before {
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0;
    height: 2px;
    background: var(--stat-accent, var(--border));
    border-radius: var(--radius) var(--radius) 0 0;
  }
  .stat-card .icon { font-size: 15px; margin-bottom: 8px; display: block; }
  .stat-card .label {
    color: var(--muted); font-size: 10px; font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 4px;
  }
  .stat-card .value {
    font-size: 20px; font-weight: 700;
    letter-spacing: -0.02em; line-height: 1.1;
  }
  .stat-card .sub { color: var(--muted); font-size: 10px; margin-top: 4px; }
  .stat-card .sub-green { color: var(--green); font-size: 10px; margin-top: 4px; font-weight: 600; }

  /* ── Chart grid ────────────────────────────────────────────────────────── */
  .charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 20px; }
  .chart-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px 24px; }
  .chart-card.wide { grid-column: 1 / -1; }
  .chart-title { font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 18px; }
  .chart-header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 18px; }
  .chart-header .chart-title { margin-bottom: 0; }
  .chart-header-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .chart-day-count { font-size: 10px; color: var(--muted); }
  .chart-wrap { position: relative; height: 260px; }
  .chart-wrap.tall { height: 300px; }
  .tz-group { display: flex; border: 1px solid var(--border2); border-radius: var(--radius-sm); overflow: hidden; }
  .tz-btn {
    padding: 3px 10px; background: transparent;
    border: none; border-right: 1px solid var(--border2);
    color: var(--muted); font-size: 10px; font-family: inherit;
    cursor: pointer; text-transform: uppercase; letter-spacing: 0.06em; font-weight: 700; transition: all 0.12s;
  }
  .tz-btn:last-child { border-right: none; }
  .tz-btn:hover { background: rgba(255,255,255,0.04); color: var(--text); }
  .tz-btn.active { background: rgba(232,134,90,0.12); color: var(--accent); }
  .peak-legend { display: inline-flex; align-items: center; gap: 5px; font-size: 10px; color: var(--muted); }
  .peak-swatch { width: 8px; height: 8px; background: rgba(248,113,113,0.75); border-radius: 2px; display: inline-block; }

  /* ── Tables ────────────────────────────────────────────────────────────── */
  .table-card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 20px 24px;
    margin-bottom: 12px; overflow-x: auto;
  }
  .section-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; gap: 12px; flex-wrap: wrap; }
  .section-header-left { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; flex: 1; }
  .section-title { font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; white-space: nowrap; }
  .export-btn {
    background: transparent; border: 1px solid var(--border2);
    color: var(--muted); padding: 3px 10px; border-radius: var(--radius-sm);
    cursor: pointer; font-size: 10px; font-family: inherit; transition: all 0.12s; white-space: nowrap;
  }
  .export-btn:hover { color: var(--text); border-color: var(--accent); }

  /* IMPROVEMENT 4: Session search */
  .search-input {
    background: var(--surface);
    border: 1px solid var(--border2);
    border-radius: var(--radius-sm);
    color: var(--text);
    font-size: 12px;
    font-family: inherit;
    padding: 4px 10px;
    outline: none;
    width: 200px;
    transition: border-color 0.12s;
  }
  .search-input::placeholder { color: var(--dim); }
  .search-input:focus { border-color: var(--accent); }

  table { width: 100%; border-collapse: collapse; }
  thead tr { border-bottom: 1px solid var(--border); }
  th {
    text-align: left; padding: 8px 12px;
    font-size: 10px; font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.07em;
    color: var(--dim); white-space: nowrap;
  }
  th.sortable { cursor: pointer; user-select: none; transition: color 0.12s; }
  th.sortable:hover { color: var(--text); }
  .sort-icon { font-size: 8px; }
  td {
    padding: 9px 12px; border-bottom: 1px solid var(--border);
    font-size: 12px; vertical-align: middle;
  }
  tr:last-child td { border-bottom: none; }
  tbody tr { transition: background 0.1s; }
  tbody tr:hover td { background: rgba(255,255,255,0.02); }
  td.today-row { border-left: 2px solid var(--green); }

  .model-tag {
    display: inline-block; padding: 2px 8px;
    border-radius: 20px; font-size: 10px; font-weight: 600;
    letter-spacing: 0.02em; white-space: nowrap;
  }
  .model-opus   { background: rgba(248,113,113,0.12); color: var(--opus); }
  .model-sonnet { background: rgba(91,143,249,0.12);  color: var(--sonnet); }
  .model-haiku  { background: rgba(61,214,140,0.12);  color: var(--haiku); }
  .model-other  { background: rgba(107,116,148,0.12); color: var(--muted); }

  .cost    { color: var(--green); font-family: 'SF Mono','Fira Code',monospace; font-size: 11px; }
  .cost-na { color: var(--dim); font-family: monospace; font-size: 10px; }
  .num     { font-family: 'SF Mono','Fira Code',monospace; font-size: 11px; }
  .muted-td { color: var(--muted); }
  .session-id { font-family: monospace; font-size: 10px; color: var(--dim); }
  .project-name { font-weight: 500; }

  /* IMPROVEMENT 5: Load more button */
  .load-more-wrap { text-align: center; padding: 14px 0 2px; }
  .load-more-btn {
    background: transparent; border: 1px solid var(--border2);
    color: var(--muted); padding: 6px 20px; border-radius: var(--radius-sm);
    cursor: pointer; font-size: 12px; font-family: inherit;
    transition: all 0.15s;
  }
  .load-more-btn:hover { border-color: var(--accent); color: var(--text); }

  /* IMPROVEMENT 8: Empty state */
  .empty-state {
    text-align: center;
    padding: 40px 20px;
    color: var(--muted);
  }
  .empty-state .empty-icon { font-size: 32px; margin-bottom: 12px; opacity: 0.5; }
  .empty-state p { font-size: 13px; margin-bottom: 4px; }
  .empty-state small { font-size: 11px; color: var(--dim); }

  /* ── Footer ────────────────────────────────────────────────────────────── */
  footer { border-top: 1px solid var(--border); padding: 24px 28px; margin-top: 8px; }
  .footer-content { max-width: 1480px; margin: 0 auto; }
  .footer-content p { color: var(--dim); font-size: 11px; line-height: 1.7; margin-bottom: 4px; }
  .footer-content p:last-child { margin-bottom: 0; }
  .footer-content a { color: var(--blue); text-decoration: none; }
  .footer-content a:hover { text-decoration: underline; }
  .kb-footer { margin-top: 8px; }
  .kb-footer kbd { background: var(--card); border: 1px solid var(--border2); border-radius: 3px; padding: 1px 5px; font-family: monospace; font-size: 10px; color: var(--muted); margin-right: 3px; }

  @media (max-width: 1200px) { .stats-row { grid-template-columns: repeat(4, 1fr); } }
  @media (max-width: 768px) {
    .stats-row { grid-template-columns: repeat(2, 1fr); }
    .charts-grid { grid-template-columns: 1fr; }
    .chart-card.wide { grid-column: 1; }
  }
</style>
</head>
<body>

<header>
  <div class="header-logo">
    <div class="header-logo-icon">◆</div>
    <div class="header-title">Claude <span>Usage</span></div>
  </div>
  <div class="header-spacer"></div>
  <div class="header-right">
    <!-- IMPROVEMENT 3: Today's live cost in header -->
    <div class="header-today" id="header-today" style="display:none"><span>Today</span> <span id="today-cost-val">—</span></div>
    <!-- IMPROVEMENT 10: Peak hours live badge -->
    <div class="peak-now-badge" id="peak-now-badge">⚡ Peak Hours</div>
    <div class="header-meta" id="meta">Loading...</div>
    <button id="rescan-btn" onclick="triggerRescan()" title="Rebuild the database from all JSONL files.">↻ Rescan</button>
  </div>
</header>

<div id="filter-bar">
  <span class="filter-label">Models</span>
  <div id="model-checkboxes"></div>
  <button class="filter-btn" onclick="selectAllModels()">All</button>
  <button class="filter-btn" onclick="clearAllModels()">None</button>
  <div class="filter-sep"></div>
  <span class="filter-label">Range</span>
  <div class="range-group">
    <button class="range-btn" data-range="week"       onclick="setRange('week')">This Week</button>
    <button class="range-btn" data-range="month"      onclick="setRange('month')">This Month</button>
    <button class="range-btn" data-range="prev-month" onclick="setRange('prev-month')">Prev Month</button>
    <button class="range-btn" data-range="7d"         onclick="setRange('7d')">7d</button>
    <button class="range-btn" data-range="30d"        onclick="setRange('30d')">30d</button>
    <button class="range-btn" data-range="90d"        onclick="setRange('90d')">90d</button>
    <button class="range-btn" data-range="all"        onclick="setRange('all')">All</button>
  </div>
  <!-- IMPROVEMENT 6: keyboard hint -->
  <span class="kb-hint"><kbd>W</kbd>eek <kbd>M</kbd>onth <kbd>7</kbd> <kbd>3</kbd>0d <kbd>9</kbd>0d <kbd>A</kbd>ll</span>
</div>

<div class="container">
  <div class="stats-row" id="stats-row"></div>

  <div class="charts-grid">
    <div class="chart-card wide">
      <div class="chart-title" id="daily-chart-title">Daily Token Usage</div>
      <!-- IMPROVEMENT 1: cost overlay is rendered in same chart -->
      <div class="chart-wrap tall"><canvas id="chart-daily"></canvas></div>
    </div>
    <div class="chart-card wide">
      <div class="chart-header">
        <div class="chart-title" id="hourly-chart-title">Average Hourly Distribution</div>
        <div class="chart-header-right">
          <span class="peak-legend" title="Mon–Fri 05:00–11:00 PT — Anthropic peak-hour throttling window">
            <span class="peak-swatch"></span>Peak hours (PT)
          </span>
          <span class="chart-day-count" id="hourly-day-count"></span>
          <div class="tz-group">
            <button class="tz-btn" data-tz="local" onclick="setHourlyTZ('local')">Local</button>
            <button class="tz-btn" data-tz="utc"   onclick="setHourlyTZ('utc')">UTC</button>
          </div>
        </div>
      </div>
      <div class="chart-wrap"><canvas id="chart-hourly"></canvas></div>
    </div>
    <div class="chart-card">
      <div class="chart-title">By Model</div>
      <div class="chart-wrap"><canvas id="chart-model"></canvas></div>
    </div>
    <div class="chart-card">
      <div class="chart-title">Top Projects by Tokens</div>
      <div class="chart-wrap"><canvas id="chart-project"></canvas></div>
    </div>
  </div>

  <div class="table-card">
    <div class="section-header">
      <div class="section-title">Cost by Model</div>
    </div>
    <table>
      <thead><tr>
        <th>Model</th>
        <th class="sortable" onclick="setModelSort('turns')">Turns <span class="sort-icon" id="msort-turns"></span></th>
        <th class="sortable" onclick="setModelSort('sessions')">Sessions <span class="sort-icon" id="msort-sessions"></span></th>
        <th class="sortable" onclick="setModelSort('input')">Input <span class="sort-icon" id="msort-input"></span></th>
        <th class="sortable" onclick="setModelSort('output')">Output <span class="sort-icon" id="msort-output"></span></th>
        <th class="sortable" onclick="setModelSort('cache_read')">Cache Read <span class="sort-icon" id="msort-cache_read"></span></th>
        <th class="sortable" onclick="setModelSort('cache_creation')">Cache Write <span class="sort-icon" id="msort-cache_creation"></span></th>
        <th class="sortable" onclick="setModelSort('cost')">Est. Cost <span class="sort-icon" id="msort-cost"></span></th>
      </tr></thead>
      <tbody id="model-cost-body"></tbody>
    </table>
  </div>

  <div class="table-card">
    <div class="section-header">
      <div class="section-header-left">
        <div class="section-title">Recent Sessions</div>
        <!-- IMPROVEMENT 4: search input -->
        <input class="search-input" id="session-search" type="text" placeholder="Search project…" oninput="onSessionSearch()">
      </div>
      <button class="export-btn" onclick="exportSessionsCSV()">↓ CSV</button>
    </div>
    <table>
      <thead><tr>
        <th>Session</th>
        <th>Project</th>
        <th class="sortable" onclick="setSessionSort('last')">Last Active <span class="sort-icon" id="sort-icon-last"></span></th>
        <th class="sortable" onclick="setSessionSort('duration_min')">Duration <span class="sort-icon" id="sort-icon-duration_min"></span></th>
        <th>Model</th>
        <th class="sortable" onclick="setSessionSort('turns')">Turns <span class="sort-icon" id="sort-icon-turns"></span></th>
        <th class="sortable" onclick="setSessionSort('input')">Input <span class="sort-icon" id="sort-icon-input"></span></th>
        <th class="sortable" onclick="setSessionSort('output')">Output <span class="sort-icon" id="sort-icon-output"></span></th>
        <th class="sortable" onclick="setSessionSort('cost')">Est. Cost <span class="sort-icon" id="sort-icon-cost"></span></th>
      </tr></thead>
      <tbody id="sessions-body"></tbody>
    </table>
    <!-- IMPROVEMENT 5: load more -->
    <div class="load-more-wrap" id="sessions-load-more-wrap">
      <button class="load-more-btn" onclick="loadMoreSessions()">Show more sessions</button>
    </div>
  </div>

  <div class="table-card">
    <div class="section-header">
      <div class="section-title">Cost by Project</div>
      <button class="export-btn" onclick="exportProjectsCSV()">↓ CSV</button>
    </div>
    <table>
      <thead><tr>
        <th>Project</th>
        <th class="sortable" onclick="setProjectSort('sessions')">Sessions <span class="sort-icon" id="psort-sessions"></span></th>
        <th class="sortable" onclick="setProjectSort('turns')">Turns <span class="sort-icon" id="psort-turns"></span></th>
        <th class="sortable" onclick="setProjectSort('input')">Input <span class="sort-icon" id="psort-input"></span></th>
        <th class="sortable" onclick="setProjectSort('output')">Output <span class="sort-icon" id="psort-output"></span></th>
        <th class="sortable" onclick="setProjectSort('cost')">Est. Cost <span class="sort-icon" id="psort-cost"></span></th>
      </tr></thead>
      <tbody id="project-cost-body"></tbody>
    </table>
    <div class="load-more-wrap" id="projects-load-more-wrap">
      <button class="load-more-btn" onclick="loadMoreProjects()">Show more projects</button>
    </div>
  </div>

  <div class="table-card">
    <div class="section-header">
      <div class="section-title">Cost by Project &amp; Branch</div>
      <button class="export-btn" onclick="exportProjectBranchCSV()">↓ CSV</button>
    </div>
    <table>
      <thead><tr>
        <th>Project</th>
        <th>Branch</th>
        <th class="sortable" onclick="setProjectBranchSort('sessions')">Sessions <span class="sort-icon" id="pbsort-sessions"></span></th>
        <th class="sortable" onclick="setProjectBranchSort('turns')">Turns <span class="sort-icon" id="pbsort-turns"></span></th>
        <th class="sortable" onclick="setProjectBranchSort('input')">Input <span class="sort-icon" id="pbsort-input"></span></th>
        <th class="sortable" onclick="setProjectBranchSort('output')">Output <span class="sort-icon" id="pbsort-output"></span></th>
        <th class="sortable" onclick="setProjectBranchSort('cost')">Est. Cost <span class="sort-icon" id="pbsort-cost"></span></th>
      </tr></thead>
      <tbody id="project-branch-cost-body"></tbody>
    </table>
  </div>
</div>

<footer>
  <div class="footer-content">
    <p>Cost estimates based on Anthropic API pricing as of April 2026. Only models containing <em>opus</em>, <em>sonnet</em>, or <em>haiku</em> are included. Max/Pro subscriber costs differ from API pricing.</p>
    <p>Source: <a href="https://github.com/phuryn/claude-usage" target="_blank">github.com/phuryn/claude-usage</a> &nbsp;&middot;&nbsp; MIT License</p>
    <p class="kb-footer">Keyboard shortcuts: <kbd>W</kbd> This Week &nbsp; <kbd>M</kbd> This Month &nbsp; <kbd>P</kbd> Prev Month &nbsp; <kbd>7</kbd> 7 days &nbsp; <kbd>3</kbd> 30 days &nbsp; <kbd>9</kbd> 90 days &nbsp; <kbd>A</kbd> All time &nbsp; <kbd>R</kbd> Rescan</p>
  </div>
</footer>

<script>
function esc(s) {
  const d = document.createElement('div');
  d.textContent = String(s);
  return d.innerHTML;
}

// ── State ──────────────────────────────────────────────────────────────────
let rawData = null;
let selectedModels = new Set();
let selectedRange = '30d';
let charts = {};
let sessionSortCol = 'last';
let sessionSortDir = 'desc';
let modelSortCol = 'cost';
let modelSortDir = 'desc';
let projectSortCol = 'cost';
let projectSortDir = 'desc';
let branchSortCol = 'cost';
let branchSortDir = 'desc';
let lastFilteredSessions = [];
let lastByProject = [];
let lastByProjectBranch = [];
let sessionShowCount = 20;
let projectShowCount = 20;
let sessionSearchTerm = '';
let hourlyTZ = 'local';

// ── Chart defaults ─────────────────────────────────────────────────────────
Chart.defaults.color = '#6b7494';
Chart.defaults.borderColor = '#1e2233';
Chart.defaults.font.family = "-apple-system, BlinkMacSystemFont, 'Inter', sans-serif";

// IMPROVEMENT 7: Consistent model colors across all charts and tags
const MODEL_COLORS_NAMED = { opus: '#f87171', sonnet: '#5b8ff9', haiku: '#3dd68c', other: '#a78bfa' };
function modelColor(model) {
  if (!model) return MODEL_COLORS_NAMED.other;
  const m = model.toLowerCase();
  if (m.includes('opus'))   return MODEL_COLORS_NAMED.opus;
  if (m.includes('sonnet')) return MODEL_COLORS_NAMED.sonnet;
  if (m.includes('haiku'))  return MODEL_COLORS_NAMED.haiku;
  return MODEL_COLORS_NAMED.other;
}
function modelTagClass(model) {
  if (!model) return 'model-other';
  const m = model.toLowerCase();
  if (m.includes('opus'))   return 'model-opus';
  if (m.includes('sonnet')) return 'model-sonnet';
  if (m.includes('haiku'))  return 'model-haiku';
  return 'model-other';
}

const TOKEN_COLORS = {
  input:          'rgba(91,143,249,0.7)',
  output:         'rgba(167,139,250,0.7)',
  cache_read:     'rgba(61,214,140,0.5)',
  cache_creation: 'rgba(245,200,66,0.5)',
};
const PEAK_HOURS_UTC = new Set([12, 13, 14, 15, 16, 17]);

// ── Pricing ────────────────────────────────────────────────────────────────
const PRICING = {
  'claude-opus-4-7':   { input:  5.00, output: 25.00, cache_write:  6.25, cache_read: 0.50 },
  'claude-opus-4-6':   { input:  5.00, output: 25.00, cache_write:  6.25, cache_read: 0.50 },
  'claude-opus-4-5':   { input:  5.00, output: 25.00, cache_write:  6.25, cache_read: 0.50 },
  'claude-sonnet-4-7': { input:  3.00, output: 15.00, cache_write:  3.75, cache_read: 0.30 },
  'claude-sonnet-4-6': { input:  3.00, output: 15.00, cache_write:  3.75, cache_read: 0.30 },
  'claude-sonnet-4-5': { input:  3.00, output: 15.00, cache_write:  3.75, cache_read: 0.30 },
  'claude-haiku-4-7':  { input:  1.00, output:  5.00, cache_write:  1.25, cache_read: 0.10 },
  'claude-haiku-4-6':  { input:  1.00, output:  5.00, cache_write:  1.25, cache_read: 0.10 },
  'claude-haiku-4-5':  { input:  1.00, output:  5.00, cache_write:  1.25, cache_read: 0.10 },
};

function isBillable(model) {
  if (!model) return false;
  const m = model.toLowerCase();
  return m.includes('opus') || m.includes('sonnet') || m.includes('haiku');
}

function getPricing(model) {
  if (!model) return null;
  if (PRICING[model]) return PRICING[model];
  for (const key of Object.keys(PRICING)) {
    if (model.startsWith(key)) return PRICING[key];
  }
  const m = model.toLowerCase();
  if (m.includes('opus'))   return PRICING['claude-opus-4-7'];
  if (m.includes('sonnet')) return PRICING['claude-sonnet-4-6'];
  if (m.includes('haiku'))  return PRICING['claude-haiku-4-5'];
  return null;
}

function calcCost(model, inp, out, cacheRead, cacheCreation) {
  if (!isBillable(model)) return 0;
  const p = getPricing(model);
  if (!p) return 0;
  return (inp * p.input + out * p.output + cacheRead * p.cache_read + cacheCreation * p.cache_write) / 1e6;
}

// IMPROVEMENT 2: Cache savings = what you would have paid vs what you paid
function calcCacheSavings(model, cacheReadTokens) {
  const p = getPricing(model);
  if (!p) return 0;
  return cacheReadTokens * (p.input - p.cache_read) / 1e6;
}

// ── Formatting ─────────────────────────────────────────────────────────────
function fmt(n) {
  if (n >= 1e9) return (n/1e9).toFixed(2)+'B';
  if (n >= 1e6) return (n/1e6).toFixed(2)+'M';
  if (n >= 1e3) return (n/1e3).toFixed(1)+'K';
  return n.toLocaleString();
}
function fmtCost(c)    { return '$' + c.toFixed(4); }
function fmtCostBig(c) { return '$' + c.toFixed(2); }

function relativeDate(dateStr) {
  if (!dateStr) return '';
  const d = new Date(dateStr.replace(' ', 'T') + 'Z');
  const now = new Date();
  const diffMs = now - d;
  const diffMin = Math.floor(diffMs / 60000);
  if (diffMin < 1) return 'just now';
  if (diffMin < 60) return diffMin + 'm ago';
  const diffH = Math.floor(diffMin / 60);
  if (diffH < 24) return diffH + 'h ago';
  const diffD = Math.floor(diffH / 24);
  if (diffD < 7) return diffD + 'd ago';
  return dateStr.slice(0, 10);
}

// ── Time range ─────────────────────────────────────────────────────────────
const RANGE_LABELS = {
  'week': 'This Week', 'month': 'This Month', 'prev-month': 'Prev Month',
  '7d': 'Last 7 Days', '30d': 'Last 30 Days', '90d': 'Last 90 Days', 'all': 'All Time'
};
const RANGE_TICKS = { 'week': 7, 'month': 15, 'prev-month': 15, '7d': 7, '30d': 15, '90d': 13, 'all': 12 };
const VALID_RANGES = Object.keys(RANGE_LABELS);

function rangeIncludesToday(range) {
  if (range === 'all') return true;
  const { start, end } = getRangeBounds(range);
  const today = new Date().toISOString().slice(0, 10);
  if (start && today < start) return false;
  if (end && today > end) return false;
  return true;
}

function getRangeBounds(range) {
  if (range === 'all') return { start: null, end: null };
  const today = new Date();
  const iso = d => d.toISOString().slice(0, 10);
  if (range === 'week') {
    const day = today.getDay();
    const diffToMon = day === 0 ? 6 : day - 1;
    const mon = new Date(today); mon.setDate(today.getDate() - diffToMon);
    const sun = new Date(mon); sun.setDate(mon.getDate() + 6);
    return { start: iso(mon), end: iso(sun) };
  }
  if (range === 'month') {
    return { start: iso(new Date(today.getFullYear(), today.getMonth(), 1)), end: iso(new Date(today.getFullYear(), today.getMonth() + 1, 0)) };
  }
  if (range === 'prev-month') {
    return { start: iso(new Date(today.getFullYear(), today.getMonth() - 1, 1)), end: iso(new Date(today.getFullYear(), today.getMonth(), 0)) };
  }
  const days = range === '7d' ? 7 : range === '30d' ? 30 : 90;
  const d = new Date(); d.setDate(d.getDate() - days);
  return { start: iso(d), end: null };
}

function readURLRange() {
  const p = new URLSearchParams(window.location.search).get('range');
  return VALID_RANGES.includes(p) ? p : '30d';
}

function setRange(range) {
  selectedRange = range;
  document.querySelectorAll('.range-btn').forEach(btn =>
    btn.classList.toggle('active', btn.dataset.range === range)
  );
  updateURL();
  applyFilter();
  scheduleAutoRefresh();
}

function setHourlyTZ(mode) {
  hourlyTZ = mode;
  document.querySelectorAll('.tz-btn').forEach(btn =>
    btn.classList.toggle('active', btn.dataset.tz === mode)
  );
  applyFilter();
}

// ── TZ helpers ─────────────────────────────────────────────────────────────
function localOffsetHours() { return Math.round(-new Date().getTimezoneOffset() / 60); }
function displayHourToUTC(h, tz) { return tz === 'utc' ? h : ((h - localOffsetHours()) % 24 + 24) % 24; }
function utcHourToDisplay(h, tz) { return tz === 'utc' ? h : ((h + localOffsetHours()) % 24 + 24) % 24; }
function isPeakHour(h, tz) { return PEAK_HOURS_UTC.has(displayHourToUTC(h, tz)); }
function formatHourLabel(h) { return String(h).padStart(2, '0') + ':00'; }
function tzDisplayName(tz) {
  if (tz === 'utc') return 'UTC';
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local'; } catch(e) { return 'Local'; }
}

// IMPROVEMENT 10: Check if current UTC hour is peak
function isCurrentlyPeak() {
  return PEAK_HOURS_UTC.has(new Date().getUTCHours());
}
function updatePeakBadge() {
  const badge = document.getElementById('peak-now-badge');
  badge.classList.toggle('visible', isCurrentlyPeak());
}

// ── Model filter ───────────────────────────────────────────────────────────
function modelPriority(m) {
  const ml = m.toLowerCase();
  if (ml.includes('opus'))   return 0;
  if (ml.includes('sonnet')) return 1;
  if (ml.includes('haiku'))  return 2;
  return 3;
}

function readURLModels(allModels) {
  const param = new URLSearchParams(window.location.search).get('models');
  if (!param) return new Set(allModels.filter(m => isBillable(m)));
  const fromURL = new Set(param.split(',').map(s => s.trim()).filter(Boolean));
  return new Set(allModels.filter(m => fromURL.has(m)));
}

function isDefaultModelSelection(allModels) {
  const billable = allModels.filter(m => isBillable(m));
  if (selectedModels.size !== billable.length) return false;
  return billable.every(m => selectedModels.has(m));
}

function buildFilterUI(allModels) {
  const sorted = [...allModels].sort((a, b) => {
    const pa = modelPriority(a), pb = modelPriority(b);
    return pa !== pb ? pa - pb : a.localeCompare(b);
  });
  selectedModels = readURLModels(allModels);
  const container = document.getElementById('model-checkboxes');
  container.innerHTML = sorted.map(m => {
    const checked = selectedModels.has(m);
    return `<label class="model-cb-label ${checked ? 'checked' : ''}" data-model="${esc(m)}">
      <input type="checkbox" value="${esc(m)}" ${checked ? 'checked' : ''} onchange="onModelToggle(this)">
      ${esc(m)}
    </label>`;
  }).join('');
}

function onModelToggle(cb) {
  const label = cb.closest('label');
  if (cb.checked) { selectedModels.add(cb.value); label.classList.add('checked'); }
  else { selectedModels.delete(cb.value); label.classList.remove('checked'); }
  updateURL(); applyFilter();
}

function selectAllModels() {
  document.querySelectorAll('#model-checkboxes input').forEach(cb => {
    cb.checked = true; selectedModels.add(cb.value); cb.closest('label').classList.add('checked');
  });
  updateURL(); applyFilter();
}

function clearAllModels() {
  document.querySelectorAll('#model-checkboxes input').forEach(cb => {
    cb.checked = false; selectedModels.delete(cb.value); cb.closest('label').classList.remove('checked');
  });
  updateURL(); applyFilter();
}

// ── URL ────────────────────────────────────────────────────────────────────
function updateURL() {
  const allModels = Array.from(document.querySelectorAll('#model-checkboxes input')).map(cb => cb.value);
  const params = new URLSearchParams();
  if (selectedRange !== '30d') params.set('range', selectedRange);
  if (!isDefaultModelSelection(allModels)) params.set('models', Array.from(selectedModels).join(','));
  const search = params.toString() ? '?' + params.toString() : '';
  history.replaceState(null, '', window.location.pathname + search);
}

// IMPROVEMENT 6: Keyboard shortcuts
document.addEventListener('keydown', e => {
  if (e.target.tagName === 'INPUT') return;
  const map = { 'w': 'week', 'm': 'month', 'p': 'prev-month', '7': '7d', '3': '30d', '9': '90d', 'a': 'all' };
  if (map[e.key.toLowerCase()]) { setRange(map[e.key.toLowerCase()]); return; }
  if (e.key.toLowerCase() === 'r') { triggerRescan(); }
});

// ── Sort helpers ───────────────────────────────────────────────────────────
function setSessionSort(col) {
  sessionSortDir = sessionSortCol === col ? (sessionSortDir === 'desc' ? 'asc' : 'desc') : 'desc';
  sessionSortCol = col;
  updateSortIcons();
  applyFilter();
}
function updateSortIcons() {
  document.querySelectorAll('.sort-icon').forEach(el => el.textContent = '');
  const icon = document.getElementById('sort-icon-' + sessionSortCol);
  if (icon) icon.textContent = sessionSortDir === 'desc' ? ' ▼' : ' ▲';
}
function sortSessions(sessions) {
  return [...sessions].sort((a, b) => {
    let av, bv;
    if (sessionSortCol === 'cost') {
      av = calcCost(a.model, a.input, a.output, a.cache_read, a.cache_creation);
      bv = calcCost(b.model, b.input, b.output, b.cache_read, b.cache_creation);
    } else if (sessionSortCol === 'duration_min') {
      av = parseFloat(a.duration_min) || 0; bv = parseFloat(b.duration_min) || 0;
    } else { av = a[sessionSortCol] ?? 0; bv = b[sessionSortCol] ?? 0; }
    if (av < bv) return sessionSortDir === 'desc' ? 1 : -1;
    if (av > bv) return sessionSortDir === 'desc' ? -1 : 1;
    return 0;
  });
}

function setModelSort(col) {
  modelSortDir = modelSortCol === col ? (modelSortDir === 'desc' ? 'asc' : 'desc') : 'desc';
  modelSortCol = col;
  updateModelSortIcons();
  applyFilter();
}
function updateModelSortIcons() {
  document.querySelectorAll('[id^="msort-"]').forEach(el => el.textContent = '');
  const icon = document.getElementById('msort-' + modelSortCol);
  if (icon) icon.textContent = modelSortDir === 'desc' ? ' ▼' : ' ▲';
}
function sortModels(byModel) {
  return [...byModel].sort((a, b) => {
    let av, bv;
    if (modelSortCol === 'cost') {
      av = calcCost(a.model, a.input, a.output, a.cache_read, a.cache_creation);
      bv = calcCost(b.model, b.input, b.output, b.cache_read, b.cache_creation);
    } else { av = a[modelSortCol] ?? 0; bv = b[modelSortCol] ?? 0; }
    if (av < bv) return modelSortDir === 'desc' ? 1 : -1;
    if (av > bv) return modelSortDir === 'desc' ? -1 : 1;
    return 0;
  });
}

function setProjectSort(col) {
  projectSortDir = projectSortCol === col ? (projectSortDir === 'desc' ? 'asc' : 'desc') : 'desc';
  projectSortCol = col;
  updateProjectSortIcons();
  applyFilter();
}
function updateProjectSortIcons() {
  document.querySelectorAll('[id^="psort-"]').forEach(el => el.textContent = '');
  const icon = document.getElementById('psort-' + projectSortCol);
  if (icon) icon.textContent = projectSortDir === 'desc' ? ' ▼' : ' ▲';
}
function sortProjects(byProject) {
  return [...byProject].sort((a, b) => {
    const av = a[projectSortCol] ?? 0, bv = b[projectSortCol] ?? 0;
    if (av < bv) return projectSortDir === 'desc' ? 1 : -1;
    if (av > bv) return projectSortDir === 'desc' ? -1 : 1;
    return 0;
  });
}

function setProjectBranchSort(col) {
  branchSortDir = branchSortCol === col ? (branchSortDir === 'desc' ? 'asc' : 'desc') : 'desc';
  branchSortCol = col;
  updateProjectBranchSortIcons();
  applyFilter();
}
function updateProjectBranchSortIcons() {
  document.querySelectorAll('[id^="pbsort-"]').forEach(el => el.textContent = '');
  const icon = document.getElementById('pbsort-' + branchSortCol);
  if (icon) icon.textContent = branchSortDir === 'desc' ? ' ▼' : ' ▲';
}
function sortProjectBranch(rows) {
  return [...rows].sort((a, b) => {
    const av = a[branchSortCol] ?? 0, bv = b[branchSortCol] ?? 0;
    if (av < bv) return branchSortDir === 'desc' ? 1 : -1;
    if (av > bv) return branchSortDir === 'desc' ? -1 : 1;
    return 0;
  });
}

// ── Aggregation ─────────────────────────────────────────────────────────────
function applyFilter() {
  if (!rawData) return;

  const { start, end } = getRangeBounds(selectedRange);

  const filteredDaily = rawData.daily_by_model.filter(r =>
    selectedModels.has(r.model) && (!start || r.day >= start) && (!end || r.day <= end)
  );

  // Daily aggregation including cost per day (IMPROVEMENT 1)
  const dailyMap = {};
  const dayCostMap = {};
  for (const r of filteredDaily) {
    if (!dailyMap[r.day]) { dailyMap[r.day] = { day: r.day, input: 0, output: 0, cache_read: 0, cache_creation: 0 }; dayCostMap[r.day] = 0; }
    const d = dailyMap[r.day];
    d.input          += r.input;
    d.output         += r.output;
    d.cache_read     += r.cache_read;
    d.cache_creation += r.cache_creation;
    dayCostMap[r.day] += calcCost(r.model, r.input, r.output, r.cache_read, r.cache_creation);
  }
  const daily = Object.values(dailyMap).sort((a, b) => a.day.localeCompare(b.day));
  daily.forEach(d => { d.cost = dayCostMap[d.day] || 0; });

  const modelMap = {};
  for (const r of filteredDaily) {
    if (!modelMap[r.model]) modelMap[r.model] = { model: r.model, input: 0, output: 0, cache_read: 0, cache_creation: 0, turns: 0, sessions: 0 };
    const m = modelMap[r.model];
    m.input += r.input; m.output += r.output; m.cache_read += r.cache_read; m.cache_creation += r.cache_creation; m.turns += r.turns;
  }

  const filteredSessions = rawData.sessions_all.filter(s =>
    selectedModels.has(s.model) && (!start || s.last_date >= start) && (!end || s.last_date <= end)
  );

  for (const s of filteredSessions) {
    if (modelMap[s.model]) modelMap[s.model].sessions++;
  }

  const byModel = Object.values(modelMap).sort((a, b) => (b.input + b.output) - (a.input + a.output));

  const projMap = {};
  for (const s of filteredSessions) {
    if (!projMap[s.project]) projMap[s.project] = { project: s.project, input: 0, output: 0, cache_read: 0, cache_creation: 0, turns: 0, sessions: 0, cost: 0 };
    const p = projMap[s.project];
    p.input += s.input; p.output += s.output; p.cache_read += s.cache_read; p.cache_creation += s.cache_creation;
    p.turns += s.turns; p.sessions++; p.cost += calcCost(s.model, s.input, s.output, s.cache_read, s.cache_creation);
  }
  const byProject = Object.values(projMap).sort((a, b) => (b.input + b.output) - (a.input + a.output));

  const projBranchMap = {};
  for (const s of filteredSessions) {
    const key = s.project + '\x00' + (s.branch || '');
    if (!projBranchMap[key]) projBranchMap[key] = { project: s.project, branch: s.branch || '', input: 0, output: 0, cache_read: 0, cache_creation: 0, turns: 0, sessions: 0, cost: 0 };
    const pb = projBranchMap[key];
    pb.input += s.input; pb.output += s.output; pb.cache_read += s.cache_read; pb.cache_creation += s.cache_creation;
    pb.turns += s.turns; pb.sessions++; pb.cost += calcCost(s.model, s.input, s.output, s.cache_read, s.cache_creation);
  }
  const byProjectBranch = Object.values(projBranchMap).sort((a, b) => b.cost - a.cost);

  const totals = {
    sessions:       filteredSessions.length,
    turns:          byModel.reduce((s, m) => s + m.turns, 0),
    input:          byModel.reduce((s, m) => s + m.input, 0),
    output:         byModel.reduce((s, m) => s + m.output, 0),
    cache_read:     byModel.reduce((s, m) => s + m.cache_read, 0),
    cache_creation: byModel.reduce((s, m) => s + m.cache_creation, 0),
    cost:           byModel.reduce((s, m) => s + calcCost(m.model, m.input, m.output, m.cache_read, m.cache_creation), 0),
    // IMPROVEMENT 2: cache savings
    cache_savings:  byModel.reduce((s, m) => s + calcCacheSavings(m.model, m.cache_read), 0),
  };

  // IMPROVEMENT 9: avg daily cost
  totals.avg_daily_cost = daily.length > 0 ? totals.cost / daily.length : 0;

  const hourlySrc = (rawData.hourly_by_model || []).filter(r =>
    selectedModels.has(r.model) && (!start || r.day >= start)
  );
  const hourlyAgg = aggregateHourly(hourlySrc, hourlyTZ);

  document.getElementById('daily-chart-title').textContent = 'Daily Token Usage — ' + RANGE_LABELS[selectedRange];
  document.getElementById('hourly-chart-title').textContent = 'Average Hourly Distribution — ' + RANGE_LABELS[selectedRange];

  renderStats(totals);
  renderDailyChart(daily);
  renderHourlyChart(hourlyAgg);
  renderModelChart(byModel);
  renderProjectChart(byProject);

  lastFilteredSessions = sortSessions(filteredSessions);
  lastByProject = sortProjects(byProject);
  lastByProjectBranch = sortProjectBranch(byProjectBranch);

  sessionShowCount = 20;
  projectShowCount = 20;
  renderSessionsTable();
  renderModelCostTable(byModel);
  renderProjectCostTable();
  renderProjectBranchCostTable(lastByProjectBranch.slice(0, 20));
}

// ── Stat cards ─────────────────────────────────────────────────────────────
function renderStats(t) {
  const rl = RANGE_LABELS[selectedRange];
  const avgLabel = t.avg_daily_cost > 0 ? 'avg ' + fmtCostBig(t.avg_daily_cost) + '/day' : rl;
  const stats = [
    { label: 'Est. Cost',     value: fmtCostBig(t.cost),      sub: rl,                  subGreen: avgLabel !== rl ? avgLabel : null, accent: '#3dd68c', icon: '💰' },
    { label: 'Cache Savings', value: fmtCostBig(t.cache_savings), sub: 'vs full input price', accent: '#f5c842', icon: '⚡' },
    { label: 'Sessions',      value: t.sessions.toLocaleString(), sub: rl,               accent: '#5b8ff9', icon: '🗂' },
    { label: 'Turns',         value: fmt(t.turns),             sub: rl,                  accent: '#a78bfa', icon: '↩' },
    { label: 'Output Tokens', value: fmt(t.output),            sub: rl,                  accent: '#e8865a', icon: '✦' },
    { label: 'Input Tokens',  value: fmt(t.input),             sub: rl,                  accent: '#5b8ff9', icon: '↗' },
    { label: 'Cache Read',    value: fmt(t.cache_read),        sub: 'from cache',         accent: '#3dd68c', icon: '◎' },
    { label: 'Cache Written', value: fmt(t.cache_creation),    sub: 'to cache',           accent: '#f5c842', icon: '◈' },
  ];
  // IMPROVEMENT 8: Handle empty state
  if (t.sessions === 0 && t.turns === 0) {
    document.getElementById('stats-row').innerHTML = `
      <div class="empty-state" style="grid-column:1/-1">
        <div class="empty-icon">🔍</div>
        <p>No data for this filter</p>
        <small>Try selecting more models or a wider date range</small>
      </div>`;
    return;
  }
  document.getElementById('stats-row').innerHTML = stats.map(s => `
    <div class="stat-card" style="--stat-accent:${s.accent}">
      <span class="icon">${s.icon}</span>
      <div class="label">${s.label}</div>
      <div class="value" style="color:${s.accent}">${esc(s.value)}</div>
      ${s.subGreen ? `<div class="sub-green">${esc(s.subGreen)}</div>` : `<div class="sub">${esc(s.sub)}</div>`}
    </div>`).join('');
}

// ── Hourly chart ───────────────────────────────────────────────────────────
function aggregateHourly(rows, tzMode) {
  const byHour = {};
  for (let h = 0; h < 24; h++) byHour[h] = { turns: 0, output: 0 };
  const days = new Set();
  for (const r of rows) {
    const dh = utcHourToDisplay(r.hour, tzMode);
    byHour[dh].turns  += r.turns  || 0;
    byHour[dh].output += r.output || 0;
    if (r.day) days.add(r.day);
  }
  const dayCount = days.size;
  return {
    dayCount,
    hours: Array.from({ length: 24 }, (_, h) => ({
      hour: h,
      avgTurns:  dayCount ? byHour[h].turns  / dayCount : 0,
      avgOutput: dayCount ? byHour[h].output / dayCount : 0,
      peak: isPeakHour(h, tzMode),
    }))
  };
}

const TOOLTIP_DEFAULTS = {
  backgroundColor: '#141720', borderColor: '#1e2233', borderWidth: 1,
  titleColor: '#e8eaf0', bodyColor: '#6b7494', padding: 10,
};

function renderHourlyChart(agg) {
  document.getElementById('hourly-day-count').textContent = agg.dayCount
    ? agg.dayCount + ' day' + (agg.dayCount === 1 ? '' : 's') + ' averaged · ' + tzDisplayName(hourlyTZ)
    : 'No data · ' + tzDisplayName(hourlyTZ);

  const ctx = document.getElementById('chart-hourly').getContext('2d');
  if (charts.hourly) charts.hourly.destroy();
  const barColors = agg.hours.map(h => h.peak ? 'rgba(248,113,113,0.65)' : 'rgba(91,143,249,0.65)');

  charts.hourly = new Chart(ctx, {
    data: {
      labels: agg.hours.map(h => formatHourLabel(h.hour)),
      datasets: [
        { type: 'bar', label: 'Avg turns/hour', data: agg.hours.map(h => h.avgTurns), backgroundColor: barColors, borderRadius: 3, yAxisID: 'y', order: 2 },
        { type: 'line', label: 'Avg output tokens/hour', data: agg.hours.map(h => h.avgOutput), borderColor: 'rgba(167,139,250,0.9)', backgroundColor: 'rgba(167,139,250,0.08)', borderWidth: 2, pointRadius: 2, tension: 0.4, fill: true, yAxisID: 'y1', order: 1 },
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { labels: { boxWidth: 10, padding: 16, font: { size: 11 } } },
        tooltip: { ...TOOLTIP_DEFAULTS, callbacks: {
          title: items => { if (!items.length) return ''; const h = agg.hours[items[0].dataIndex]; return formatHourLabel(h.hour) + ' ' + tzDisplayName(hourlyTZ) + (h.peak ? ' · Peak hours' : ''); },
          label: item => item.dataset.label.includes('turns') ? '  Avg turns: ' + item.parsed.y.toFixed(2) : '  Avg output: ' + fmt(item.parsed.y),
        }},
      },
      scales: {
        x: { ticks: { maxRotation: 0, autoSkip: false, font: { size: 10 } }, grid: { color: '#1e2233' } },
        y:  { position: 'left',  beginAtZero: true, ticks: { callback: v => v.toFixed(1) }, grid: { color: '#1e2233' }, title: { display: true, text: 'Avg turns', font: { size: 10 } } },
        y1: { position: 'right', beginAtZero: true, ticks: { callback: v => fmt(v) }, grid: { drawOnChartArea: false }, title: { display: true, text: 'Avg output tokens', font: { size: 10 } } },
      }
    }
  });
}

// IMPROVEMENT 1: Daily chart with cost line overlay
function renderDailyChart(daily) {
  const ctx = document.getElementById('chart-daily').getContext('2d');
  if (charts.daily) charts.daily.destroy();
  charts.daily = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: daily.map(d => d.day),
      datasets: [
        { label: 'Input',          data: daily.map(d => d.input),          backgroundColor: TOKEN_COLORS.input,          stack: 'io',    yAxisID: 'y1', borderRadius: 2, order: 2 },
        { label: 'Output',         data: daily.map(d => d.output),         backgroundColor: TOKEN_COLORS.output,         stack: 'io',    yAxisID: 'y1', borderRadius: 2, order: 2 },
        { label: 'Cache Read',     data: daily.map(d => d.cache_read),     backgroundColor: TOKEN_COLORS.cache_read,     stack: 'cache', yAxisID: 'y',  borderRadius: 2, order: 2 },
        { label: 'Cache Creation', data: daily.map(d => d.cache_creation), backgroundColor: TOKEN_COLORS.cache_creation, stack: 'cache', yAxisID: 'y',  borderRadius: 2, order: 2 },
        {
          type: 'line', label: 'Daily Cost ($)',
          data: daily.map(d => d.cost),
          borderColor: 'rgba(61,214,140,0.9)',
          backgroundColor: 'rgba(61,214,140,0.06)',
          borderWidth: 2, pointRadius: 3, pointBackgroundColor: 'rgba(61,214,140,0.9)',
          tension: 0.3, fill: false, yAxisID: 'y2', order: 1,
        },
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { labels: { boxWidth: 10, padding: 16, font: { size: 11 } } },
        tooltip: { ...TOOLTIP_DEFAULTS, callbacks: {
          label: item => item.dataset.label === 'Daily Cost ($)'
            ? '  Cost: ' + fmtCost(item.parsed.y)
            : '  ' + item.dataset.label + ': ' + fmt(item.parsed.y),
        }},
      },
      scales: {
        x: { ticks: { maxTicksLimit: RANGE_TICKS[selectedRange] }, grid: { color: '#1e2233' } },
        y:  { position: 'left',  ticks: { color: '#3dd68c', callback: v => fmt(v) }, grid: { color: '#1e2233' }, title: { display: true, text: 'Cache', color: '#3dd68c', font: { size: 10 } } },
        y1: { position: 'right', ticks: { color: '#5b8ff9', callback: v => fmt(v) }, grid: { drawOnChartArea: false }, title: { display: true, text: 'Input / Output', color: '#5b8ff9', font: { size: 10 } } },
        y2: { position: 'right', ticks: { color: '#3dd68c', callback: v => '$' + v.toFixed(0) }, grid: { drawOnChartArea: false }, title: { display: true, text: 'Cost ($)', color: '#3dd68c', font: { size: 10 } }, offset: true },
      }
    }
  });
}

// IMPROVEMENT 7: Model chart uses consistent model colors
function renderModelChart(byModel) {
  const ctx = document.getElementById('chart-model').getContext('2d');
  if (charts.model) charts.model.destroy();
  if (!byModel.length) {
    charts.model = null;
    ctx.canvas.parentElement.innerHTML = '<div class="empty-state"><div class="empty-icon">📊</div><p>No model data</p></div>';
    return;
  }
  charts.model = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: byModel.map(m => m.model),
      datasets: [{ data: byModel.map(m => m.input + m.output), backgroundColor: byModel.map(m => modelColor(m.model)), borderWidth: 2, borderColor: '#141720' }]
    },
    options: {
      responsive: true, maintainAspectRatio: false, cutout: '62%',
      plugins: {
        legend: { position: 'bottom', labels: { boxWidth: 10, padding: 12, font: { size: 10 } } },
        tooltip: { ...TOOLTIP_DEFAULTS, callbacks: { label: ctx => '  ' + ctx.label + ': ' + fmt(ctx.raw) + ' tokens' } }
      }
    }
  });
}

// IMPROVEMENT 7: Project chart also uses model-consistent colors (by position)
function renderProjectChart(byProject) {
  const top = byProject.slice(0, 10);
  const ctx = document.getElementById('chart-project').getContext('2d');
  if (charts.project) charts.project.destroy();
  if (!top.length) {
    charts.project = null;
    ctx.canvas.parentElement.innerHTML = '<div class="empty-state"><div class="empty-icon">📁</div><p>No project data</p></div>';
    return;
  }
  charts.project = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: top.map(p => p.project.length > 24 ? '…' + p.project.slice(-22) : p.project),
      datasets: [
        { label: 'Input',  data: top.map(p => p.input),  backgroundColor: TOKEN_COLORS.input, borderRadius: 3 },
        { label: 'Output', data: top.map(p => p.output), backgroundColor: TOKEN_COLORS.output, borderRadius: 3 },
      ]
    },
    options: {
      indexAxis: 'y', responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { labels: { boxWidth: 10, padding: 16, font: { size: 11 } } },
        tooltip: { ...TOOLTIP_DEFAULTS, callbacks: { label: item => '  ' + item.dataset.label + ': ' + fmt(item.parsed.x) } },
      },
      scales: {
        x: { ticks: { callback: v => fmt(v) }, grid: { color: '#1e2233' } },
        y: { ticks: { font: { size: 10 } }, grid: { color: '#1e2233' } },
      }
    }
  });
}

// ── Session table with search + load more ─────────────────────────────────
// IMPROVEMENT 4: session search
function onSessionSearch() {
  sessionSearchTerm = document.getElementById('session-search').value.toLowerCase().trim();
  sessionShowCount = 20;
  renderSessionsTable();
}

function getFilteredSessionsList() {
  if (!sessionSearchTerm) return lastFilteredSessions;
  return lastFilteredSessions.filter(s =>
    s.project.toLowerCase().includes(sessionSearchTerm) ||
    s.session_id.toLowerCase().includes(sessionSearchTerm) ||
    s.branch.toLowerCase().includes(sessionSearchTerm)
  );
}

// IMPROVEMENT 5: load more sessions
function loadMoreSessions() {
  sessionShowCount += 20;
  renderSessionsTable();
}

// IMPROVEMENT 10: today badge for sessions
function renderSessionsTable() {
  const today = new Date().toISOString().slice(0, 10);
  const list = getFilteredSessionsList();
  const page = list.slice(0, sessionShowCount);
  const wrap = document.getElementById('sessions-load-more-wrap');

  if (list.length === 0) {
    document.getElementById('sessions-body').innerHTML = `<tr><td colspan="9"><div class="empty-state"><div class="empty-icon">🔍</div><p>No sessions found</p><small>${sessionSearchTerm ? 'Try a different search term' : 'Adjust filters above'}</small></div></td></tr>`;
    if (wrap) wrap.style.display = 'none';
    return;
  }

  document.getElementById('sessions-body').innerHTML = page.map(s => {
    const cost = calcCost(s.model, s.input, s.output, s.cache_read, s.cache_creation);
    const isToday = s.last_date === today;
    const costCell = isBillable(s.model) ? `<td class="cost">${fmtCost(cost)}</td>` : `<td class="cost-na">n/a</td>`;
    return `<tr title="${isToday ? 'Today' : ''}">
      <td class="session-id ${isToday ? 'today-row' : ''}">${esc(s.session_id)}…</td>
      <td class="project-name">${esc(s.project)}</td>
      <td class="muted-td" title="${esc(s.last)}">${esc(relativeDate(s.last))}</td>
      <td class="muted-td">${esc(s.duration_min)}m</td>
      <td><span class="model-tag ${modelTagClass(s.model)}">${esc(s.model)}</span></td>
      <td class="num">${s.turns}</td>
      <td class="num">${fmt(s.input)}</td>
      <td class="num">${fmt(s.output)}</td>
      ${costCell}
    </tr>`;
  }).join('');

  if (wrap) {
    const hasMore = list.length > sessionShowCount;
    wrap.style.display = hasMore ? 'block' : 'none';
    if (hasMore) wrap.querySelector('button').textContent = `Show more (${list.length - sessionShowCount} remaining)`;
  }
}

function renderModelCostTable(byModel) {
  // IMPROVEMENT 8: empty state
  if (!byModel.length) {
    document.getElementById('model-cost-body').innerHTML = `<tr><td colspan="8"><div class="empty-state"><div class="empty-icon">📊</div><p>No model data for this range</p></div></td></tr>`;
    return;
  }
  document.getElementById('model-cost-body').innerHTML = sortModels(byModel).map(m => {
    const cost = calcCost(m.model, m.input, m.output, m.cache_read, m.cache_creation);
    const costCell = isBillable(m.model) ? `<td class="cost">${fmtCost(cost)}</td>` : `<td class="cost-na">n/a</td>`;
    return `<tr>
      <td><span class="model-tag ${modelTagClass(m.model)}">${esc(m.model)}</span></td>
      <td class="num">${fmt(m.turns)}</td>
      <td class="num">${m.sessions}</td>
      <td class="num">${fmt(m.input)}</td>
      <td class="num">${fmt(m.output)}</td>
      <td class="num">${fmt(m.cache_read)}</td>
      <td class="num">${fmt(m.cache_creation)}</td>
      ${costCell}
    </tr>`;
  }).join('');
}

function loadMoreProjects() {
  projectShowCount += 20;
  renderProjectCostTable();
}

function renderProjectCostTable() {
  const sorted = sortProjects(lastByProject);
  const page = sorted.slice(0, projectShowCount);
  const wrap = document.getElementById('projects-load-more-wrap');

  if (!sorted.length) {
    document.getElementById('project-cost-body').innerHTML = `<tr><td colspan="6"><div class="empty-state"><div class="empty-icon">📁</div><p>No project data</p></div></td></tr>`;
    if (wrap) wrap.style.display = 'none';
    return;
  }
  document.getElementById('project-cost-body').innerHTML = page.map(p => `<tr>
    <td class="project-name">${esc(p.project)}</td>
    <td class="num">${p.sessions}</td>
    <td class="num">${fmt(p.turns)}</td>
    <td class="num">${fmt(p.input)}</td>
    <td class="num">${fmt(p.output)}</td>
    <td class="cost">${fmtCost(p.cost)}</td>
  </tr>`).join('');
  if (wrap) {
    const hasMore = sorted.length > projectShowCount;
    wrap.style.display = hasMore ? 'block' : 'none';
    if (hasMore) wrap.querySelector('button').textContent = `Show more (${sorted.length - projectShowCount} remaining)`;
  }
}

function renderProjectBranchCostTable(rows) {
  if (!rows.length) {
    document.getElementById('project-branch-cost-body').innerHTML = `<tr><td colspan="7"><div class="empty-state"><div class="empty-icon">🌿</div><p>No branch data</p></div></td></tr>`;
    return;
  }
  document.getElementById('project-branch-cost-body').innerHTML = sortProjectBranch(rows).map(pb => `<tr>
    <td class="project-name">${esc(pb.project)}</td>
    <td class="muted-td" style="font-family:monospace;font-size:11px">${esc(pb.branch || '—')}</td>
    <td class="num">${pb.sessions}</td>
    <td class="num">${fmt(pb.turns)}</td>
    <td class="num">${fmt(pb.input)}</td>
    <td class="num">${fmt(pb.output)}</td>
    <td class="cost">${fmtCost(pb.cost)}</td>
  </tr>`).join('');
}

// ── CSV Export ─────────────────────────────────────────────────────────────
function csvField(val) {
  const s = String(val);
  return (s.includes(',') || s.includes('"') || s.includes('\n')) ? '"' + s.replace(/"/g, '""') + '"' : s;
}
function csvTimestamp() {
  const d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0') + '_' + String(d.getHours()).padStart(2,'0') + String(d.getMinutes()).padStart(2,'0');
}
function downloadCSV(name, header, rows) {
  const lines = [header.map(csvField).join(','), ...rows.map(r => r.map(csvField).join(','))];
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' }));
  a.download = name + '_' + csvTimestamp() + '.csv';
  a.click();
  URL.revokeObjectURL(a.href);
}
function exportSessionsCSV() {
  downloadCSV('sessions', ['Session','Project','Last Active','Duration (min)','Model','Turns','Input','Output','Cache Read','Cache Creation','Est. Cost'],
    getFilteredSessionsList().map(s => [s.session_id, s.project, s.last, s.duration_min, s.model, s.turns, s.input, s.output, s.cache_read, s.cache_creation, calcCost(s.model, s.input, s.output, s.cache_read, s.cache_creation).toFixed(4)]));
}
function exportProjectsCSV() {
  downloadCSV('projects', ['Project','Sessions','Turns','Input','Output','Cache Read','Cache Creation','Est. Cost'],
    lastByProject.map(p => [p.project, p.sessions, p.turns, p.input, p.output, p.cache_read, p.cache_creation, p.cost.toFixed(4)]));
}
function exportProjectBranchCSV() {
  downloadCSV('projects_by_branch', ['Project','Branch','Sessions','Turns','Input','Output','Cache Read','Cache Creation','Est. Cost'],
    lastByProjectBranch.map(pb => [pb.project, pb.branch, pb.sessions, pb.turns, pb.input, pb.output, pb.cache_read, pb.cache_creation, pb.cost.toFixed(4)]));
}

// ── Rescan ─────────────────────────────────────────────────────────────────
async function triggerRescan() {
  const btn = document.getElementById('rescan-btn');
  btn.disabled = true; btn.textContent = '↻ Scanning…';
  try {
    const d = await fetch('/api/rescan', { method: 'POST' }).then(r => r.json());
    btn.textContent = '↻ Rescan (' + d.new + ' new, ' + d.updated + ' updated)';
    await loadData();
  } catch(e) {
    btn.textContent = '↻ Rescan (error)'; console.error(e);
  }
  setTimeout(() => { btn.textContent = '↻ Rescan'; btn.disabled = false; }, 3000);
}

// IMPROVEMENT 3: Compute today's cost from raw data
function updateTodayCost() {
  if (!rawData) return;
  const today = new Date().toISOString().slice(0, 10);
  const todayCost = rawData.daily_by_model
    .filter(r => r.day === today && isBillable(r.model))
    .reduce((sum, r) => sum + calcCost(r.model, r.input, r.output, r.cache_read, r.cache_creation), 0);
  const el = document.getElementById('header-today');
  const val = document.getElementById('today-cost-val');
  if (todayCost > 0) {
    val.textContent = fmtCostBig(todayCost);
    el.style.display = 'flex';
  }
}

// ── Data loading ───────────────────────────────────────────────────────────
async function loadData() {
  try {
    const d = await fetch('/api/data').then(r => r.json());
    if (d.error) {
      document.body.innerHTML = '<div style="padding:40px;color:#f87171;font-family:monospace">' + esc(d.error) + '</div>';
      return;
    }
    const refreshNote = rangeIncludesToday(selectedRange) ? ' · Auto-refresh in 30s' : '';
    document.getElementById('meta').textContent = 'Updated: ' + d.generated_at + refreshNote;

    const isFirstLoad = rawData === null;
    rawData = d;
    updateTodayCost();
    updatePeakBadge();

    if (isFirstLoad) {
      selectedRange = readURLRange();
      document.querySelectorAll('.range-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.range === selectedRange));
      document.querySelectorAll('.tz-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.tz === hourlyTZ));
      buildFilterUI(d.all_models);
      updateSortIcons(); updateModelSortIcons(); updateProjectSortIcons(); updateProjectBranchSortIcons();
    }
    applyFilter();
  } catch(e) { console.error(e); }
}

let autoRefreshTimer = null;
function scheduleAutoRefresh() {
  if (autoRefreshTimer) { clearInterval(autoRefreshTimer); autoRefreshTimer = null; }
  if (rangeIncludesToday(selectedRange)) autoRefreshTimer = setInterval(loadData, 30000);
}

loadData();
scheduleAutoRefresh();
// Update peak badge every 5 minutes
setInterval(updatePeakBadge, 5 * 60 * 1000);
</script>
</body>
</html>
"""


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_TEMPLATE.encode("utf-8"))
        elif self.path == "/api/data":
            data = get_dashboard_data()
            body = json.dumps(data).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/api/rescan":
            import scanner
            db_path = DB_PATH
            if db_path.exists():
                db_path.unlink()
            result = scanner.scan(db_path=db_path, projects_dirs=scanner.DEFAULT_PROJECTS_DIRS, verbose=False)
            body = json.dumps(result).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


def serve(host=None, port=None):
    host = host or os.environ.get("HOST", "localhost")
    port = port or int(os.environ.get("PORT", "8080"))
    server = HTTPServer((host, port), DashboardHandler)
    print(f"Dashboard running at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    serve()
