import os
import json
import requests
import pandas as pd
from datetime import datetime, timezone
from dotenv import load_dotenv

# ==========================================
# 1. INITIALIZATION & ENVIRONMENT SETUP
# ==========================================
print("1. Initializing script and loading environment...")
load_dotenv()

current_utc_iso = datetime.now(timezone.utc).isoformat()

JIRA_URL = os.environ.get('JIRA_URL')
JIRA_EMAIL = os.environ.get('JIRA_EMAIL')
JIRA_TOKEN = os.environ.get('JIRA_TOKEN') 
JIRA_FILTER_ID = os.environ.get('JIRA_FILTER_ID')

if JIRA_URL and JIRA_URL.startswith('http'):
    clean_domain = JIRA_URL.replace('https://', '').replace('http://', '').split('/')[0]
    api_url = f'https://{clean_domain}/rest/api/3/search/jql'
else:
    api_url = f'https://{JIRA_URL}/rest/api/3/search/jql'

favicon_emoji = "\U0001F947"


# ==========================================
# 2. JIRA API EXTRACTION LOOP
# ==========================================
print("\n2. Connecting to Jira API...")
all_issues = []
next_page_token = None
max_results = 100

headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
auth = (JIRA_EMAIL, JIRA_TOKEN)

while True:
    payload = {
        'jql': f'filter = {JIRA_FILTER_ID}',
        'maxResults': max_results,
        'fields': [
            'summary', 'status', 'assignee', 
            'customfield_10040', 'customfield_10041', 'customfield_10042'
        ],
    }
    if next_page_token:
        payload['nextPageToken'] = next_page_token

    try:
        response = requests.post(api_url, data=json.dumps(payload), headers=headers, auth=auth)
        if response.status_code != 200:
            print(f'   -> Error Payload Response: {response.text}')
            break

        data = response.json()
        batch = data.get('issues', [])
        if not batch:
            break

        all_issues.extend(batch)
        next_page_token = data.get('nextPageToken')
        if not next_page_token:
            break
            
    except Exception as e:
        print(f"   -> Network/Request Exception occurred: {str(e)}")
        break


# ==========================================
# 3. DATA CLEANING & REFORMATTING
# ==========================================
print(f"\n3. Processing Data (Total Issues Downloaded: {len(all_issues)})...")

if all_issues:
    df = pd.json_normalize(all_issues)

    columns_to_keep = {
        'key': 'Issue Key',
        'fields.summary': 'Summary',
        'fields.status.name': 'Status',
        'fields.assignee.displayName': 'Assignee',
        'fields.customfield_10040': 'Job Title',
        'fields.customfield_10041': 'Company',
        'fields.customfield_10042.value': 'Source',
    }

    existing_columns = [col for col in columns_to_keep.keys() if col in df.columns]
    df_clean = df[existing_columns].rename(columns=columns_to_keep)

    if 'Issue Key' in df_clean.columns:
        df_clean = df_clean.set_index('Issue Key')

    desired_order = ['Summary', 'Status', 'Assignee', 'Job Title', 'Company', 'Source']
    df_clean = df_clean.reindex(columns=desired_order).fillna("Unknown")

    df_clean['Source'] = df_clean['Source'].astype(str)
    df_clean['Status'] = df_clean['Status'].astype(str)

    def clean_source_casing(src):
        mapping = {
            'linkedin': 'LinkedIn', 'builtin': 'Builtin', 
            'networking': 'Networking', 'indeed': 'Indeed', 
            'dad': 'Dad', 'scoutify': 'Scoutify',
            'recruiter': 'Recruiter', 'ziprecruiter': 'ZipRecruiter',
            'hackajob': 'hackajob'
        }
        return mapping.get(src.strip().lower(), src.strip())

    df_clean['Source'] = df_clean['Source'].apply(clean_source_casing)

    def map_and_filter_status(status_val):
        if status_val == 'Screened':
            return 'Screened > Pending'
        elif status_val == 'Second Round':
            return 'Second Round (Pending)'
        elif status_val == 'Third Round':
            return 'Third Round (Pending)'
        return status_val

    df_clean['Status'] = df_clean['Status'].apply(map_and_filter_status)

    # ==========================================
    # 4. SOURCE DISTRIBUTION COUNTS (QA)
    # ==========================================
    print("\n4. Counting Applications by Source...")
    raw_source_counts = df_clean['Source'].value_counts()
    print(raw_source_counts)

    # ==========================================
    # 5. FILTERING STATUS DISTRIBUTION COUNTS (QA)
    # ==========================================
    print("\n5. Filtering Status Distribution Counts...")
    raw_status_counts = df_clean['Status'].value_counts()
    print(raw_status_counts)

    valid_statuses = [
        'Applied', 'Applied > Pending', 'Applied > No Response', 'Applied > Position on Hold', 'Applied > Rejected', 
        'Screened > Pending', 'Screened > No Response', 'Screened > Rejected', 'Screened > Recruiter', 
        'Interviewed (Hiring Manager)', 'Interviewed (Hiring Manager) > Rejected',
        'Second Round (Pending)', 'Third Round (Pending)', 'Third Round > Rejected'
    ]
    
    df_filtered = df_clean[df_clean['Status'].isin(valid_statuses)]
    print(f"   -> Count after matching against valid pipeline statuses: {len(df_filtered)}")


    # ==========================================
    # 6. SANKEY PIPELINE COUNTS & NODE GENERATION
    # ==========================================
    total_applied = len(df_filtered)
    source_counts = df_filtered['Source'].value_counts().to_dict()
    status_counts = df_filtered['Status'].value_counts().to_dict()

    applied_pending_count = status_counts.get('Applied', 0) + status_counts.get('Applied > Pending', 0)
    
    screened_pending_count = status_counts.get('Screened > Pending', 0)
    screened_rejected_count = status_counts.get('Screened > Rejected', 0)
    screened_recruiter_count = status_counts.get('Screened > Recruiter', 0)
    
    interviewed_base_count = status_counts.get('Interviewed (Hiring Manager)', 0)
    interviewed_rejected_count = status_counts.get('Interviewed (Hiring Manager) > Rejected', 0)
    
    second_round_pending_count = status_counts.get('Second Round (Pending)', 0)
    
    third_round_pending_count = status_counts.get('Third Round (Pending)', 0)
    third_round_rejected_count = status_counts.get('Third Round > Rejected', 0)
    third_round_total_count = third_round_pending_count + third_round_rejected_count

    second_round_total_count = second_round_pending_count + third_round_total_count
    
    interviewed_total_count = interviewed_base_count + interviewed_rejected_count + second_round_total_count
    combined_screened = screened_pending_count + screened_rejected_count + screened_recruiter_count + interviewed_total_count + status_counts.get('Screened > No Response', 0)

    raw_nodes_config = [
        # Column 0: Sources
        {"id_key": "Builtin",                "type": "source", "name": f"Builtin ({source_counts.get('Builtin', 0)})",                     "column": 0, "color": "#07006c", "count": source_counts.get('Builtin', 0)},
        {"id_key": "Dad",                    "type": "source", "name": f"Dad ({source_counts.get('Dad', 0)})",                             "column": 0, "color": "#d4af37", "count": source_counts.get('Dad', 0)},
        {"id_key": "hackajob",               "type": "source", "name": f"hackajob ({source_counts.get('hackajob', 0)})",                   "column": 0, "color": "#22f196", "count": source_counts.get('hackajob', 0)},
        {"id_key": "Indeed",                 "type": "source", "name": f"Indeed ({source_counts.get('Indeed', 0)})",                       "column": 0, "color": "#2164f3", "count": source_counts.get('Indeed', 0)},
        {"id_key": "JobLeads",               "type": "source", "name": f"JobLeads ({source_counts.get('JobLeads', 0)})",                   "column": 0, "color": "#eb6c65", "count": source_counts.get('JobLeads', 0)},
        {"id_key": "LinkedIn",               "type": "source", "name": f"LinkedIn ({source_counts.get('LinkedIn', 0)})",                   "column": 0, "color": "#0072b1", "count": source_counts.get('LinkedIn', 0)},
        {"id_key": "Me",                     "type": "source", "name": f"Me ({source_counts.get('Me', 0)})",                               "column": 0, "color": "#27a6f5", "count": source_counts.get('Me', 0)},
        {"id_key": "Networking",             "type": "source", "name": f"Networking ({source_counts.get('Networking', 0)})",               "column": 0, "color": "#fa9214", "count": source_counts.get('Networking', 0)},
        {"id_key": "Recruiter",              "type": "source", "name": f"Recruiter ({source_counts.get('Recruiter', 0)})",                 "column": 0, "color": "#8b5cf6", "count": source_counts.get('Recruiter', 0)},
        {"id_key": "Scoutify",               "type": "source", "name": f"Scoutify ({source_counts.get('Scoutify', 0)})",                   "column": 0, "color": "#7bcd9d", "count": source_counts.get('Scoutify', 0)},
        {"id_key": "Simplify",               "type": "source", "name": f"Simplify ({source_counts.get('Simplify', 0)})",                   "column": 0, "color": "#3bc4d7", "count": source_counts.get('Simplify', 0)},
        {"id_key": "ZipRecruiter",           "type": "source", "name": f"ZipRecruiter ({source_counts.get('ZipRecruiter', 0)})",           "column": 0, "color": "#002855", "count": source_counts.get('ZipRecruiter', 0)},
        
        # Column 1: Root Applied
        {"id_key": "TotalApplied",           "type": "root",   "name": f"Applied ({total_applied})",                                       "column": 1, "color": "#64748b", "count": total_applied},
        
        # Column 2: Initial Statuses
        {"id_key": "Applied > Pending",         "type": "status", "name": f"Applied > Pending ({applied_pending_count})",                       "column": 2, "color": "#2ecc71", "count": applied_pending_count},
        {"id_key": "Applied > No Response",     "type": "status", "name": f"Applied > No Response ({status_counts.get('Applied > No Response', 0)})",   "column": 2, "color": "#f1c40f", "count": status_counts.get('Applied > No Response', 0)},
        {"id_key": "Applied > Position on Hold", "type": "status", "name": f"Applied > Position on Hold ({status_counts.get('Applied > Position on Hold', 0)})", "column": 2, "color": "#7f8c8d", "count": status_counts.get('Applied > Position on Hold', 0)},
        {"id_key": "Applied > Rejected",        "type": "status", "name": f"Applied > Rejected ({status_counts.get('Applied > Rejected', 0)})",        "column": 2, "color": "#e74c3c", "count": status_counts.get('Applied > Rejected', 0)},
        {"id_key": "Screened",                  "type": "status", "name": f"Screened ({combined_screened})",                                            "column": 2, "color": "#2ecc71", "count": combined_screened},
        
        # Column 3: Secondary Statuses
        {"id_key": "Screened > Pending",                      "type": "status", "name": f"Screened > Pending ({screened_pending_count})",                                   "column": 3, "color": "#06b6d4", "count": screened_pending_count},
        {"id_key": "Screened > No Response",                  "type": "status", "name": f"Screened > No Response ({status_counts.get('Screened > No Response', 0)})",             "column": 3, "color": "#f1c40f", "count": status_counts.get('Screened > No Response', 0)},
        {"id_key": "Screened > Rejected",                     "type": "status", "name": f"Screened > Rejected ({screened_rejected_count})",                                 "column": 3, "color": "#e74c3c", "count": screened_rejected_count},
        {"id_key": "Screened > Recruiter",                    "type": "status", "name": f"Screened > Recruiter ({screened_recruiter_count})",                                 "column": 3, "color": "#2ecc71", "count": screened_recruiter_count},
        {"id_key": "Interviewed (Hiring Manager)",            "type": "status", "name": f"Interviewed (Hiring Manager) ({interviewed_total_count})",                        "column": 3, "color": "#2ecc71", "count": interviewed_total_count},
        
        # Column 4: Round 2 & Round 3 Grouping Nodes
        {"id_key": "Interviewed (Hiring Manager) > Pending",  "type": "status", "name": f"Interviewed (Hiring Manager) > Pending ({interviewed_base_count})", "column": 4, "color": "#06b6d4", "count": interviewed_base_count},
        {"id_key": "Interviewed (Hiring Manager) > Rejected", "type": "status", "name": f"Interviewed (Hiring Manager) > Rejected ({interviewed_rejected_count})", "column": 4, "color": "#e74c3c", "count": interviewed_rejected_count},
        {"id_key": "Second Round (Pending)",                  "type": "status", "name": f"Second Round (Pending) ({second_round_pending_count})",               "column": 4, "color": "#2ecc71", "count": second_round_pending_count},
        {"id_key": "Interviewed (Third Round)",               "type": "status", "name": f"Interviewed (Third Round) ({third_round_total_count})",                 "column": 4, "color": "#2ecc71", "count": third_round_total_count},

        # Column 5: Round 3 Terminal Outcomes
        {"id_key": "Third Round (Pending)",                   "type": "status", "name": f"Third Round (Pending) ({third_round_pending_count})",                  "column": 5, "color": "#06b6d4", "count": third_round_pending_count},
        {"id_key": "Third Round > Rejected",                  "type": "status", "name": f"Third Round > Rejected ({third_round_rejected_count})",               "column": 5, "color": "#e74c3c", "count": third_round_rejected_count}
    ]

    nodes_config = [node for node in raw_nodes_config if node["count"] > 0]
    active_keys = {n["id_key"] for n in nodes_config}
    node_name_to_idx = {n["name"]: i for i, n in enumerate(nodes_config)}
    
    root_node_name = f"Applied ({total_applied})"
    source_to_node = {src: f"{src} ({source_counts.get(src, 0)})" for src in source_counts.keys()}
    shared_screened_label = f"Screened ({combined_screened})"
    
    col3_interview_name = f"Interviewed (Hiring Manager) ({interviewed_total_count})"
    col4_interview_pend_name = f"Interviewed (Hiring Manager) > Pending ({interviewed_base_count})"
    col4_second_round_name = f"Second Round (Pending) ({second_round_pending_count})"
    col4_third_round_group_name = f"Interviewed (Third Round) ({third_round_total_count})"
    
    col5_third_round_pend_name = f"Third Round (Pending) ({third_round_pending_count})"
    col5_third_round_rej_name = f"Third Round > Rejected ({third_round_rejected_count})"

    status_to_node = {
        'Applied': f"Applied > Pending ({applied_pending_count})",
        'Applied > Pending': f"Applied > Pending ({applied_pending_count})",
        'Applied > No Response': f"Applied > No Response ({status_counts.get('Applied > No Response', 0)})",
        'Applied > Position on Hold': f"Applied > Position on Hold ({status_counts.get('Applied > Position on Hold', 0)})",
        'Applied > Rejected': f"Applied > Rejected ({status_counts.get('Applied > Rejected', 0)})",
        'Screened > Pending': f"Screened > Pending ({screened_pending_count})",
        'Screened > No Response': f"Screened > No Response ({status_counts.get('Screened > No Response', 0)})",
        'Screened > Rejected': f"Screened > Rejected ({screened_rejected_count})",
        'Screened > Recruiter': f"Screened > Recruiter ({screened_recruiter_count})",
        'Interviewed (Hiring Manager)': col4_interview_pend_name,
        'Interviewed (Hiring Manager) > Rejected': f"Interviewed (Hiring Manager) > Rejected ({interviewed_rejected_count})",
        'Second Round (Pending)': col4_second_round_name,
        'Third Round (Pending)': col5_third_round_pend_name,
        'Third Round > Rejected': col5_third_round_rej_name
    }


    # ==========================================
    # 7. HIGH-ACCURACY DATA LINK ROUTING LOOP
    # ==========================================
    links_raw = []

    for _, row in df_clean.iterrows():
        src = row['Source']
        status = row['Status']
        
        if status not in valid_statuses or src not in source_to_node:
            continue
        if src not in active_keys or "TotalApplied" not in active_keys:
            continue

        src_node = source_to_node[src]
        
        links_raw.append({"source": src_node, "target": root_node_name, "origin": src, "status_attr": status})

        if status.startswith('Screened >') or status in ['Interviewed (Hiring Manager)', 'Interviewed (Hiring Manager) > Rejected', 'Second Round (Pending)', 'Third Round (Pending)', 'Third Round > Rejected']:
            links_raw.append({"source": root_node_name, "target": shared_screened_label, "origin": src, "status_attr": status})
            
            if status == 'Screened > Pending':
                col_name = f"Screened > Pending ({screened_pending_count})"
                links_raw.append({"source": shared_screened_label, "target": col_name, "origin": src, "status_attr": status})
            elif status == 'Screened > No Response':
                col_name = f"Screened > No Response ({status_counts.get('Screened > No Response', 0)})"
                links_raw.append({"source": shared_screened_label, "target": col_name, "origin": src, "status_attr": status})
            elif status == 'Screened > Rejected':
                col_name = f"Screened > Rejected ({screened_rejected_count})"
                links_raw.append({"source": shared_screened_label, "target": col_name, "origin": src, "status_attr": status})
            elif status == 'Screened > Recruiter':
                col_name = f"Screened > Recruiter ({screened_recruiter_count})"
                links_raw.append({"source": shared_screened_label, "target": col_name, "origin": src, "status_attr": status})
            elif status == 'Interviewed (Hiring Manager)':
                links_raw.append({"source": shared_screened_label, "target": col3_interview_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col3_interview_name, "target": col4_interview_pend_name, "origin": src, "status_attr": status})
            elif status == 'Interviewed (Hiring Manager) > Rejected':
                col4_interview_rej_name = f"Interviewed (Hiring Manager) > Rejected ({interviewed_rejected_count})"
                links_raw.append({"source": shared_screened_label, "target": col3_interview_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col3_interview_name, "target": col4_interview_rej_name, "origin": src, "status_attr": status})
            elif status == 'Second Round (Pending)':
                links_raw.append({"source": shared_screened_label, "target": col3_interview_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col3_interview_name, "target": col4_second_round_name, "origin": src, "status_attr": status})
            elif status == 'Third Round (Pending)':
                links_raw.append({"source": shared_screened_label, "target": col3_interview_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col3_interview_name, "target": col4_third_round_group_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col4_third_round_group_name, "target": col5_third_round_pend_name, "origin": src, "status_attr": status})
            elif status == 'Third Round > Rejected':
                links_raw.append({"source": shared_screened_label, "target": col3_interview_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col3_interview_name, "target": col4_third_round_group_name, "origin": src, "status_attr": status})
                links_raw.append({"source": col4_third_round_group_name, "target": col5_third_round_rej_name, "origin": src, "status_attr": status})
            
        else:
            dest_node = status_to_node.get(status)
            if dest_node and dest_node in node_name_to_idx:
                links_raw.append({"source": root_node_name, "target": dest_node, "origin": src, "status_attr": status})

    links_config = []
    if links_raw:
        links_df = pd.DataFrame(links_raw)
        grouped = links_df.groupby(['source', 'target'])
        for (src_name, tgt_name), group in grouped:
            if src_name in node_name_to_idx and tgt_name in node_name_to_idx:
                origin_counts = group['origin'].value_counts().to_dict()
                status_attr_counts = group['status_attr'].value_counts().to_dict()
                links_config.append({
                    "source": node_name_to_idx[src_name],
                    "target": node_name_to_idx[tgt_name],
                    "value": len(group),
                    "origins": origin_counts,
                    "status_attrs": status_attr_counts
                })

    for n in nodes_config:
        n.pop("id_key", None)
        n.pop("type", None)
        n.pop("count", None)

    d3_data_json = json.dumps({"nodes": nodes_config, "links": links_config})


    # ==========================================
    # 8. D3.JS RUNTIME HTML TEMPLATE GENERATION
    # ==========================================
    print("\n6. Compiling HTML template data with custom column sorting...")
    html_template = '''<!DOCTYPE html>
    <html>
    <head>
        <title>Jira Application Source Pipeline (D3.js)</title>
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500;600&family=Space+Grotesk:wght@500;700&display=swap" rel="stylesheet">
        <link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>''' + favicon_emoji + '''</text></svg>">
        <script src="https://d3js.org/d3.v7.min.js"></script>
        <script src="https://cdn.jsdelivr.net/npm/d3-sankey@0.12.3/dist/d3-sankey.min.js"></script>
        <style>
            :root {
                --bg-body: #0f172a;
                --container-bg: #1e293b;
                --container-border: #334155;
                --text-main: #f8fafc;
                --text-sub: #94a3b8;
                --timestamp-bg: #0f172a;
                --timestamp-border: #334155;
                --timestamp-color: #38bdf8;
                
                --panel-bg: #111827;
                --panel-border: #374151;
                --panel-label: #9ca3af;
                --card-bg: #1f2937;
                --card-border: #374151;
                --card-title: #9ca3af;
                --card-val: #f9fafb;
                
                --node-text: #cbd5e1;
                --toggle-track-bg: #334155;
                --toggle-knob-bg: #1e293b;
                --toggle-text-inactive: #94a3b8;
                --toggle-text-active: #f8fafc;
                --toggle-border: #475569;
            }

            [data-theme="light"] {
                --bg-body: #f8fafc;
                --container-bg: #ffffff;
                --container-border: #e2e8f0;
                --text-main: #0f172a;
                --text-sub: #64748b;
                --timestamp-bg: #f1f5f9;
                --timestamp-border: #e2e8f0;
                --timestamp-color: #0284c7;
                
                --panel-bg: #f8fafc;
                --panel-border: #cbd5e1;
                --panel-label: #475569;
                --card-bg: #ffffff;
                --card-border: #cbd5e1;
                --card-title: #475569;
                --card-val: #0f172a;
                
                --node-text: #334155;
                --toggle-track-bg: #e2e8f0;
                --toggle-knob-bg: #ffffff;
                --toggle-text-inactive: #64748b;
                --toggle-text-active: #0f172a;
                --toggle-border: #cbd5e1;
            }

            body { font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background-color: var(--bg-body); color: var(--text-main); padding: 15px; margin: 0; display: flex; flex-direction: column; align-items: center; transition: background-color 0.3s ease; }
            .container { width: 100%; max-width: 95vw; background: var(--container-bg); border: 1px solid var(--container-border); border-radius: 12px; box-shadow: 0 10px 25px -5px rgba(0,0,0,0.15); padding: 20px; box-sizing: border-box; position: relative; transition: background-color 0.3s ease, border-color 0.3s ease; }
            
            .header-layout { display: flex; flex-direction: column; gap: 20px; margin-bottom: 15px; position: relative; }
            @media (min-width: 850px) {
                .header-layout { display: grid; grid-template-columns: 1fr 340px; align-items: start; }
            }

            .title-area h2 { 
                font-family: 'Space Grotesk', sans-serif;
                color: var(--text-main); 
                margin: 0 0 6px 0; 
                font-size: 1.85rem; 
                font-weight: 700;
                letter-spacing: -0.03em;
                display: flex;
                align-items: center;
                gap: 12px;
                flex-wrap: wrap;
            }
            .title-area p { 
                color: var(--text-sub); 
                margin: 0 0 8px 0; 
                font-size: 13.5px; 
                line-height: 1.5;
            }
            .title-area .timestamp-container {
                font-family: 'Space Grotesk', sans-serif;
                font-size: 11.5px;
                color: var(--text-sub);
                margin-bottom: 4px;
                display: flex;
                align-items: center;
                gap: 6px;
                font-weight: 500;
            }
            .title-area #local-timestamp {
                font-family: 'Space Grotesk', sans-serif;
                font-size: 11.5px;
                background: var(--timestamp-bg);
                border: 1px solid var(--timestamp-border);
                padding: 4px 10px;
                border-radius: 12px;
                color: var(--timestamp-color);
                font-weight: 500;
                letter-spacing: -0.01em;
            }
            .title-area .interaction-hint {
                font-family: 'Fira Code', monospace;
                font-size: 11px;
                color: var(--text-sub);
                margin-top: 4px;
                font-weight: 500;
                opacity: 0.85;
            }

            .header-controls {
                display: inline-flex;
                align-items: center;
                gap: 8px;
                vertical-align: middle;
                margin-left: 8px;
                flex-wrap: wrap;
            }

            .theme-switch {
                display: inline-flex;
                align-items: center;
                background: var(--toggle-track-bg);
                border: 1px solid var(--toggle-border);
                border-radius: 20px;
                padding: 2px;
                cursor: pointer;
                user-select: none;
                box-shadow: inset 0 2px 4px rgba(0,0,0,0.1);
                transition: background-color 0.3s ease, border-color 0.3s ease;
            }
            .theme-option {
                font-family: 'Fira Code', monospace;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 10px;
                border-radius: 16px;
                display: inline-flex;
                align-items: center;
                gap: 4px;
                color: var(--toggle-text-inactive);
                transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
            }
            .theme-switch[data-active="light"] .light-opt,
            .theme-switch[data-active="dark"] .dark-opt {
                background: var(--toggle-knob-bg);
                color: var(--toggle-text-active);
                box-shadow: 0 2px 5px rgba(0,0,0,0.15);
            }

            .refresh-btn {
                font-family: 'Fira Code', monospace;
                font-size: 11px;
                font-weight: 600;
                background: var(--toggle-track-bg);
                border: 1px solid var(--toggle-border);
                color: var(--text-main);
                padding: 6px 12px;
                border-radius: 16px;
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                gap: 5px;
                transition: all 0.2s ease;
            }
            .refresh-btn:hover:not(:disabled) {
                background: #0284c7;
                border-color: #0284c7;
                color: #ffffff;
            }
            .refresh-btn:disabled {
                opacity: 0.6;
                cursor: not-allowed;
            }

            .kpi-panel {
                background: var(--panel-bg);
                border: 1px solid var(--panel-border);
                border-radius: 12px;
                padding: 14px;
                box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
                transition: background-color 0.3s ease, border-color 0.3s ease;
            }
            .kpi-badge-row {
                display: flex;
                align-items: center;
                justify-content: space-between;
                margin-bottom: 12px;
            }
            .kpi-label {
                font-family: 'Fira Code', monospace;
                font-size: 10px;
                text-transform: uppercase;
                letter-spacing: 0.8px;
                color: var(--panel-label);
                font-weight: 700;
            }
            .kpi-focus-badge {
                font-family: 'Space Grotesk', sans-serif;
                font-size: 11px;
                font-weight: 700;
                padding: 3px 10px;
                border-radius: 20px;
                transition: all 0.3s ease;
            }

            .kpi-grid {
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 8px;
            }
            .kpi-card {
                background: var(--card-bg);
                border: 1px solid var(--card-border);
                border-radius: 8px;
                padding: 8px 10px;
                transition: background-color 0.3s ease, border-color 0.3s ease;
            }
            .kpi-card .card-title {
                font-family: 'Fira Code', monospace;
                font-size: 9.5px;
                text-transform: uppercase;
                color: var(--card-title);
                font-weight: 600;
                letter-spacing: 0.5px;
            }
            .kpi-card .card-val {
                font-family: 'Space Grotesk', sans-serif;
                font-size: 1.35rem;
                font-weight: 700;
                margin-top: 2px;
                line-height: 1.1;
                color: var(--card-val);
            }

            .svg-wrapper { 
                width: 100%; 
                position: relative; 
                overflow-x: auto;
                overflow-y: hidden;
                white-space: nowrap;
            }

            .svg-wrapper::-webkit-scrollbar {
                height: 8px;
            }

            .svg-wrapper::-webkit-scrollbar-track {
                background: var(--panel-bg);
                border-radius: 4px;
            }

            .svg-wrapper::-webkit-scrollbar-thumb {
                background: var(--toggle-border);
                border-radius: 4px;
            }

            .svg-wrapper::-webkit-scrollbar-thumb:hover {
                background: var(--text-sub);
            }
            #sankey_svg { width: 1900px; height: 500px; display: block; }
            
            .node rect { fill-opacity: 0.95; shape-rendering: geometricPrecision; stroke: var(--container-bg); stroke-width: 2px; cursor: pointer; }
            .node rect:hover { filter: brightness(1.15); }
            .node text { font-size: 11.5px; font-weight: 600; fill: var(--node-text); pointer-events: none; }
            .link { fill: none; stroke-opacity: 0.4; transition: stroke-opacity 0.2s, opacity 0.2s, stroke-width 0.2s; }
            .link:hover { stroke-opacity: 0.85 !important; }
            #tooltip { position: absolute; padding: 8px 12px; background: rgba(15, 23, 42, 0.95); border: 1px solid #334155; color: white; border-radius: 6px; font-size: 12px; pointer-events: none; opacity: 0; transition: opacity 0.15s ease; font-weight: bold; box-shadow: 0 4px 12px rgba(0,0,0,0.3); z-index: 100; }
            
            #cohort-hud { 
                position: relative; 
                background: var(--panel-bg); 
                border: 1px solid var(--panel-border); 
                box-shadow: 0 6px 20px rgba(0, 0, 0, 0.1);
                color: var(--text-main); 
                padding: 18px; 
                border-radius: 12px; 
                font-size: 13px; 
                display: none; 
                width: 100%; 
                box-sizing: border-box; 
                line-height: 1.5; 
                margin-top: 16px; 
                animation: fadeIn 0.2s ease-in-out;
                transition: background-color 0.3s ease, border-color 0.3s ease;
            }

            @keyframes fadeIn {
                from { opacity: 0; transform: translateY(-4px); }
                to   { opacity: 1; transform: translateY(0); }
            }

            #cohort-hud h4 { margin: 0 0 10px 0; color: #0284c7; border-bottom: 1px solid var(--panel-border); padding-bottom: 6px; font-size: 14px; font-weight: 700; font-family: 'Space Grotesk', sans-serif; }
            #cohort-hud ul { margin: 0; padding-left: 18px; color: var(--text-sub); }
            #cohort-hud ul li { margin-bottom: 3px; }
            .faded { opacity: 0.05 !important; }
            .highlighted-link { stroke-opacity: 0.85 !important; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header-layout">
                <div class="title-area">
                    <h2>
                        Jira Application Source Pipeline
                        <div class="header-controls">
                            <div class="theme-switch" id="theme-switch" data-active="dark" onclick="toggleTheme()">
                                <span class="theme-option light-opt">☀️ Light</span>
                                <span class="theme-option dark-opt">🌙 Dark</span>
                            </div>
                            <button id="refresh-pipeline-btn" class="refresh-btn" onclick="triggerPipelineRefresh()">
                                🔄 Refresh Jira
                            </button>
                        </div>
                    </h2>
                    <div class="timestamp-container">
                        <span>Last Synchronized:</span> <span id="local-timestamp">Calculating...</span>
                    </div>
                    <div class="interaction-hint">
                        💡 Click any source or status node in the chart below to inspect related funnel metrics and breakdowns.
                    </div>
                </div>

                <div class="kpi-panel">
                    <div class="kpi-badge-row">
                        <span class="kpi-label">Selected Focus</span>
                        <span id="focus-badge" class="kpi-focus-badge" style="background-color: rgba(2, 132, 199, 0.15); color: #0284c7; border: 1px solid rgba(2, 132, 199, 0.4); box-shadow: 0 0 10px rgba(2, 132, 199, 0.15);">
                            Global Pipeline
                        </span>
                    </div>
                    <div class="kpi-grid">
                        <div class="kpi-card">
                            <div class="card-title">Total Apps</div>
                            <div id="kpi-total" class="card-val">0</div>
                        </div>
                        <div class="kpi-card">
                            <div class="card-title">Active / Pending</div>
                            <div id="kpi-active" class="card-val" style="color: #2ecc71;">0</div>
                        </div>
                        <div class="kpi-card">
                            <div class="card-title">Screened Rate</div>
                            <div id="kpi-screened-rate" class="card-val" style="color: #2ecc71;">0.0%</div>
                        </div>
                        <div class="kpi-card">
                            <div class="card-title">Rejection Rate</div>
                            <div id="kpi-rejection-rate" class="card-val" style="color: #e74c3c;">0.0%</div>
                        </div>
                    </div>
                </div>
            </div>

            <div class="svg-wrapper">
                <svg id="sankey_svg" width="1900" height="500" style="min-width: 1900px;"></svg>
            </div>

            <div id="cohort-hud"></div>
        </div>
        <div id="tooltip"></div>

        <script>
            function setTheme(theme) {
                const body = document.body;
                const switchEl = document.getElementById("theme-switch");
                
                if (theme === "light") {
                    body.setAttribute("data-theme", "light");
                    switchEl.setAttribute("data-active", "light");
                    localStorage.setItem("theme", "light");
                } else {
                    body.removeAttribute("data-theme");
                    switchEl.setAttribute("data-active", "dark");
                    localStorage.setItem("theme", "dark");
                }
            }

            function toggleTheme() {
                const currentTheme = document.body.getAttribute("data-theme");
                setTheme(currentTheme === "light" ? "dark" : "light");
            }

            (function() {
                const savedTheme = localStorage.getItem("theme");
                if (savedTheme === "light") {
                    setTheme("light");
                } else {
                    setTheme("dark");
                }
            })();

            async function triggerPipelineRefresh() {
                const btn = document.getElementById('refresh-pipeline-btn');
                btn.disabled = true;
                btn.innerText = '⏳ Triggering...';

                const pipedreamUrl = 'https://eou1nnahbcdjjr8.m.pipedream.net';

                try {
                    const response = await fetch(pipedreamUrl, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ source: 'webpage-ui-button' })
                    });

                    if (response.ok) {
                        showNotification('✅ Refresh triggered successfully! GitHub Actions is now updating your live dashboard.', 'success');
                    } else {
                        showNotification('❌ Failed to refresh. Check console.', 'error');
                    }
                } catch (error) {
                    console.error('Network error:', error);
                    showNotification('❌ Network error while trying to trigger refresh.', 'error');
                } finally {
                    setTimeout(() => {
                        btn.disabled = false;
                        btn.innerText = '🔄 Refresh Jira';
                    }, 3000);
                }
            }

            function showNotification(message, type) {
                let notif = document.getElementById('custom-notification');
                if (!notif) {
                    notif = document.createElement('div');
                    notif.id = 'custom-notification';
                    notif.style.cssText = 'margin-top: 12px; padding: 10px 14px; border-radius: 8px; font-size: 12px; font-family: "Fira Code", monospace; font-weight: 500; transition: all 0.3s ease;';
                    document.querySelector('.title-area').appendChild(notif);
                }
                
                if (type === 'success') {
                    notif.style.background = 'rgba(46, 204, 113, 0.15)';
                    notif.style.border = '1px solid rgba(46, 204, 113, 0.4)';
                    notif.style.color = '#2ecc71';
                } else {
                    notif.style.background = 'rgba(231, 76, 60, 0.15)';
                    notif.style.border = '1px solid rgba(231, 76, 60, 0.4)';
                    notif.style.color = '#e74c3c';
                }
                
                notif.innerText = message;
                notif.style.display = 'block';

                setTimeout(() => { notif.style.display = 'none'; }, 5000);
            }

            const graphData = ''' + d3_data_json + ''';
            graphData.links.forEach(l => { l.originalWidth = l.width; });
            
            const svg = d3.select("#sankey_svg"), width = 1900, height = 500;
            svg.on("click", function(event) { if (event.target.tagName === "svg") resetSankeyEffects(); });
            
            const globalTotalApps = ''' + str(total_applied) + ''';
            const globalActive = ''' + str(status_counts.get('Applied', 0) + status_counts.get('Applied > Pending', 0) + status_counts.get('Screened > Pending', 0) + status_counts.get('Screened > Recruiter', 0) + status_counts.get('Interviewed (Hiring Manager)', 0) + status_counts.get('Second Round (Pending)', 0) + status_counts.get('Third Round (Pending)', 0)) + ''';
            const globalScreened = ''' + str(combined_screened) + ''';
            const globalRejected = ''' + str(status_counts.get('Applied > Rejected', 0) + screened_rejected_count + interviewed_rejected_count + third_round_rejected_count) + ''';

            function updateKPIPanel(name, color, total, active, screened, rejected) {
                const badge = d3.select("#focus-badge");
                badge.text(name)
                     .style("background-color", color + "25")
                     .style("color", color)
                     .style("border", "1px solid " + color + "60")
                     .style("box-shadow", "0 0 10px " + color + "30");

                d3.select("#kpi-total").text(total);
                d3.select("#kpi-active").text(active);
                
                const screenRate = total > 0 ? ((screened / total) * 100).toFixed(1) : "0.0";
                const rejRate = total > 0 ? ((rejected / total) * 100).toFixed(1) : "0.0";

                d3.select("#kpi-screened-rate").text(screenRate + "%");
                d3.select("#kpi-rejection-rate").text(rejRate + "%");
            }

            function resetSankeyEffects() { 
                linkElements.classed("faded", false).classed("highlighted-link", false).style("stroke-width", d => Math.max(1.5, d.originalWidth)); 
                nodeElements.classed("faded", false); 
                d3.select("#cohort-hud").style("display", "none"); 
                isHighlighted = false; 

                updateKPIPanel("Global Pipeline", "#0284c7", globalTotalApps, globalActive, globalScreened, globalRejected);
            }
            
            const sankey = d3.sankey()
                .nodeWidth(20)
                .nodePadding(12)
                .extent([[60, 10], [width - 160, height - 10]]);

            let graph = sankey(graphData);
            
            const totalCols = 6, colWidth = (width - 320) / (totalCols - 1);
            graph.nodes.forEach(node => { 
                node.x0 = node.column * colWidth; 
                node.x1 = node.x0 + sankey.nodeWidth(); 
            });
            sankey.update(graph);

            const explicitOrders = {
                2: [
                    "Applied > Pending",
                    "Screened",
                    "Applied > Position on Hold",
                    "Applied > No Response",
                    "Applied > Rejected"
                ],
                3: [
                    "Screened > Pending",
                    "Interviewed (Hiring Manager)",
                    "Screened > No Response",
                    "Screened > Rejected",
                    "Screened > Recruiter"
                ],
                4: [
                    "Interviewed (Hiring Manager) > Pending",
                    "Second Round (Pending)",
                    "Interviewed (Third Round)",
                    "Interviewed (Hiring Manager) > Rejected"
                ],
                5: [
                    "Third Round (Pending)",
                    "Third Round > Rejected"
                ]
            };

            [2, 3, 4, 5].forEach(colIndex => {
                const colNodes = graph.nodes.filter(n => n.column === colIndex);
                const orderArray = explicitOrders[colIndex] || [];
                
                colNodes.sort((a, b) => {
                    let aClean = a.name.split(" (")[0];
                    let bClean = b.name.split(" (")[0];
                    return orderArray.indexOf(aClean) - orderArray.indexOf(bClean);
                });

                let currentY = 10;
                colNodes.forEach(node => {
                    let nodeHeight = node.y1 - node.y0;
                    node.y0 = currentY;
                    node.y1 = currentY + nodeHeight;
                    currentY += nodeHeight + sankey.nodePadding();
                });
            });

            sankey.update(graph);
            
            graph.nodes.forEach(node => {
                if (node.column >= 1 && node.column <= 4) {
                    node.sourceLinks.sort((a, b) => {
                        return a.target.y0 - b.target.y0;
                    });
                }
            });
            sankey.update(graph);

            const tooltip = d3.select("#tooltip");
            const defs = svg.append("defs");
            
            graph.links.forEach((link, i) => {
                const gradientId = `grad-${i}`;
                const grad = defs.append("linearGradient").attr("id", gradientId).attr("gradientUnits", "userSpaceOnUse").attr("x1", link.source.x1).attr("x2", link.target.x0);
                grad.append("stop").attr("offset", "0%").attr("stop-color", link.source.color);
                grad.append("stop").attr("offset", "100%").attr("stop-color", link.target.color);
                link.gradientId = gradientId;
            });
            
            const linkElements = svg.append("g").attr("fill", "none").selectAll("path").data(graph.links).enter().append("path").attr("class", "link").attr("d", d3.sankeyLinkHorizontal()).attr("stroke", (d, i) => `url(#grad-${i})`).style("stroke-width", d => Math.max(1.5, d.width));
            
            linkElements.on("mouseover", function(event, d) {
                d3.select(this).style("stroke-opacity", 0.85);
                let htmlContent = `<strong>${d.source.name.split(' (')[0]} ➔ ${d.target.name.split(' (')[0]}</strong><br/>Volume: ${d.value}`;
                
                if (d.origins && Object.keys(d.origins).length > 0) {
                    htmlContent += `<br/><span style="color: #38bdf8; font-size: 11px;">Sources:</span>`;
                    for (let [src, count] of Object.entries(d.origins)) {
                        htmlContent += `<br/>&nbsp;&nbsp;• ${src}: ${count}`;
                    }
                }
                
                if (d.status_attrs && Object.keys(d.status_attrs).length > 0) {
                    htmlContent += `<br/><span style="color: #f43f5e; font-size: 11px;">Statuses:</span>`;
                    for (let [st, count] of Object.entries(d.status_attrs)) {
                        htmlContent += `<br/>&nbsp;&nbsp;• ${st}: ${count}`;
                    }
                }

                tooltip.html(htmlContent)
                       .style("opacity", 1)
                       .style("left", (event.pageX + 12) + "px")
                       .style("top", (event.pageY - 28) + "px");
            })
            .on("mousemove", function(event) {
                tooltip.style("left", (event.pageX + 12) + "px").style("top", (event.pageY - 28) + "px");
            })
            .on("mouseout", function() {
                d3.select(this).style("stroke-opacity", null);
                tooltip.style("opacity", 0);
            });

            const nodeElements = svg.append("g").selectAll("g").data(graph.nodes).enter().append("g").attr("class", "node").attr("transform", d => `translate(${d.x0},${d.y0})`);
            
            let isHighlighted = false;
            nodeElements.append("rect").attr("height", d => Math.max(4, d.y1 - d.y0)).attr("width", d => d.x1 - d.x0).attr("rx", 4).attr("ry", 4).style("fill", d => d.color).on("click", function(event, clickedNode) {
                event.stopPropagation();
                const activeNodes = new Set(), activeLinks = new Set();
                activeNodes.add(clickedNode.index);

                let focusName = clickedNode.name.split(" (")[0];

                if (clickedNode.column === 0) {
                    let platformFilter = focusName;
                    let downstreamStatuses = {};

                    linkElements.each(function(l) {
                        let pCount = (l.origins && l.origins[platformFilter]) || 0;
                        if (pCount > 0) {
                            activeLinks.add(l);
                            activeNodes.add(l.source.index);
                            activeNodes.add(l.target.index);

                            let statusName = l.target.name.split(" (")[0];
                            
                            if (l.target.column === 2 && statusName !== "Screened") {
                                downstreamStatuses[statusName] = (downstreamStatuses[statusName] || 0) + pCount;
                            } else if (l.target.column >= 3) {
                                downstreamStatuses[statusName] = (downstreamStatuses[statusName] || 0) + pCount;
                            }
                        }
                    });

                    let totalPlatformApps = Object.values(downstreamStatuses).reduce((a, b) => a + b, 0);

                    if (totalPlatformApps > 0) {
                        let pendingCount = (downstreamStatuses["Applied > Pending"] || 0) + (downstreamStatuses["Screened > Pending"] || 0) + (downstreamStatuses["Screened > Recruiter"] || 0) + (downstreamStatuses["Interviewed (Hiring Manager) > Pending"] || 0) + (downstreamStatuses["Second Round (Pending)"] || 0) + (downstreamStatuses["Third Round (Pending)"] || 0);
                        let interviewCount = (downstreamStatuses["Interviewed (Hiring Manager)"] || 0) + (downstreamStatuses["Interviewed (Third Round)"] || 0);
                        let noResponseCount = downstreamStatuses["Applied > No Response"] || 0;
                        let rejectedCount = (downstreamStatuses["Applied > Rejected"] || 0) + (downstreamStatuses["Screened > Rejected"] || 0) + (downstreamStatuses["Interviewed (Hiring Manager) > Rejected"] || 0) + (downstreamStatuses["Third Round > Rejected"] || 0);

                        let pendingPctRaw = totalPlatformApps > 0 ? (pendingCount / totalPlatformApps) * 100 : 0;
                        let interviewPctRaw = totalPlatformApps > 0 ? (interviewCount / totalPlatformApps) * 100 : 0;
                        let noResponsePctRaw = totalPlatformApps > 0 ? (noResponseCount / totalPlatformApps) * 100 : 0;
                        let rejectedPctRaw = totalPlatformApps > 0 ? (rejectedCount / totalPlatformApps) * 100 : 0;

                        let totalRawSum = pendingPctRaw + interviewPctRaw + noResponsePctRaw + rejectedPctRaw;
                        if (totalRawSum > 0 && totalRawSum !== 100) {
                            pendingPctRaw = (pendingPctRaw / totalRawSum) * 100;
                            interviewPctRaw = (interviewPctRaw / totalRawSum) * 100;
                            noResponsePctRaw = (noResponsePctRaw / totalRawSum) * 100;
                            rejectedPctRaw = (rejectedPctRaw / totalRawSum) * 100;
                        }

                        let pendingPctText = pendingPctRaw.toFixed(1);
                        let interviewPctText = interviewPctRaw.toFixed(1);
                        let noResponsePctText = noResponsePctRaw.toFixed(1);
                        let rejectedPctText = rejectedPctRaw.toFixed(1);

                        let screenedCount = Object.keys(downstreamStatuses)
                            .filter(st => st.startsWith("Screened") || st.startsWith("Interviewed") || st.startsWith("Second Round") || st.startsWith("Third Round"))
                            .reduce((sum, st) => sum + downstreamStatuses[st], 0);

                        updateKPIPanel(platformFilter, clickedNode.color, totalPlatformApps, pendingCount + interviewCount, screenedCount, rejectedCount);

                        let barSegmentsHtml = "";
                        let labelsHtml = "";
                        let currentOffset = 0;

                        const segmentsData = [
                            { name: "Pending", count: pendingCount, rawPct: pendingPctRaw, textPct: pendingPctText, color: "#2ecc71" },
                            { name: "Interviewed", count: interviewCount, rawPct: interviewPctRaw, textPct: interviewPctText, color: "#2ecc71" },
                            { name: "No Response", count: noResponseCount, rawPct: noResponsePctRaw, textPct: noResponsePctText, color: "#f1c40f" },
                            { name: "Rejected", count: rejectedCount, rawPct: rejectedPctRaw, textPct: rejectedPctText, color: "#e74c3c" }
                        ];

                        segmentsData.forEach(seg => {
                            if (seg.count > 0) {
                                barSegmentsHtml += `<div style="width: ${seg.rawPct}%; background: ${seg.color};" title="${seg.name}: ${seg.count} (${seg.textPct}%)"></div>`;
                                labelsHtml += `<span style="position: absolute; left: ${currentOffset}%; color: ${seg.color};">${seg.name} ${seg.textPct}%</span>`;
                            }
                            currentOffset += seg.rawPct;
                        });

                        let hudHtml = `
                            <h4>${platformFilter} Performance</h4>
                            <div style="margin-bottom: 10px;">
                                <strong style="font-size: 11px; text-transform: uppercase; color: var(--panel-label);">Funnel Composition</strong>
                                <div style="display: flex; height: 12px; width: 100%; background: var(--card-border); border-radius: 6px; overflow: hidden; margin-top: 6px;">
                                    ${barSegmentsHtml}
                                </div>
                                <div style="position: relative; height: 18px; font-size: 10.5px; margin-top: 4px; font-family: 'Fira Code', monospace; white-space: nowrap;">
                                    ${labelsHtml}
                                </div>
                            </div>
                            <div style="border-top: 1px solid var(--panel-border); margin-top: 8px; padding-top: 8px;">
                                <strong style="color: var(--text-main);">Terminal Status Breakdown:</strong>
                                <ul style="margin-top: 4px; padding-left: 16px;">
                                    ` + (pendingCount > 0 ? `<li><strong>Pending / Active:</strong> ${pendingCount} (${pendingPctText}%)</li>` : '') + `
                                    ` + (interviewCount > 0 ? `<li><strong>Interviewed:</strong> ${interviewCount} (${interviewPctText}%)</li>` : '') + `
                                    ` + (noResponseCount > 0 ? `<li><strong>No Response:</strong> ${noResponseCount} (${noResponsePctText}%)</li>` : '') + `
                                    ` + (rejectedCount > 0 ? `<li><strong>Rejected:</strong> ${rejectedCount} (${rejectedPctText}%)</li>` : '') + `
                                </ul>
                            </div>
                        `;
                        d3.select("#cohort-hud").html(hudHtml).style("display", "block");
                    }

                } else if (clickedNode.column === 1) {
                    linkElements.each(function(l) {
                        activeLinks.add(l);
                        activeNodes.add(l.source.index);
                        activeNodes.add(l.target.index);
                    });
                    d3.select("#cohort-hud").style("display", "none");
                    updateKPIPanel("Global Pipeline", "#0284c7", globalTotalApps, globalActive, globalScreened, globalRejected);

                } else {
                    let queue = [clickedNode.index];
                    let visitedNodes = new Set([clickedNode.index]);

                    while (queue.length > 0) {
                        let currIdx = queue.shift();
                        linkElements.each(function(l) {
                            if (l.target.index === currIdx) {
                                activeLinks.add(l);
                                activeNodes.add(l.source.index);
                                activeNodes.add(l.target.index);
                                if (!visitedNodes.has(l.source.index)) {
                                    visitedNodes.add(l.source.index);
                                    queue.push(l.source.index);
                                }
                            }
                        });
                    }

                    queue = [clickedNode.index];
                    while (queue.length > 0) {
                        let currIdx = queue.shift();
                        linkElements.each(function(l) {
                            if (l.source.index === currIdx) {
                                activeLinks.add(l);
                                activeNodes.add(l.source.index);
                                activeNodes.add(l.target.index);
                                if (!visitedNodes.has(l.target.index)) {
                                    visitedNodes.add(l.target.index);
                                    queue.push(l.target.index);
                                }
                            }
                        });
                    }

                    let exactSlices = {};
                    linkElements.each(function(l) {
                        if (l.source.column === 0 && activeNodes.has(l.source.index) && activeNodes.has(l.target.index)) {
                            if (l.origins) {
                                Object.keys(l.origins).forEach(p => {
                                    exactSlices[p] = (exactSlices[p] || 0) + l.origins[p];
                                });
                            }
                        }
                    });

                    let totalCohortApps = Object.values(exactSlices).reduce((a, b) => a + b, 0);
                    updateKPIPanel(focusName, clickedNode.color, clickedNode.value || totalCohortApps, 0, focusName.startsWith("Screened") || focusName.includes("Interviewed") || focusName.includes("Second Round") || focusName.includes("Third Round") ? clickedNode.value : 0, focusName.includes("Rejected") ? clickedNode.value : 0);

                    let hudHtml = `<h4>${focusName} Source Breakdown</h4><ul>`;
                    let platformKeys = Object.keys(exactSlices).sort((a,b) => exactSlices[b] - exactSlices[a]);
                    if (platformKeys.length === 0) {
                        hudHtml += `<li>No source cohorts found</li>`;
                    } else {
                        platformKeys.forEach(p => {
                            hudHtml += `<li><strong>${p}</strong>: ${exactSlices[p]} application(s)</li>`;
                        });
                    }
                    hudHtml += `</ul>`;
                    d3.select("#cohort-hud").html(hudHtml).style("display", "block");
                }

                linkElements.classed("faded", l => !activeLinks.has(l)).classed("highlighted-link", l => activeLinks.has(l));
                nodeElements.classed("faded", n => !activeNodes.has(n.index));
                isHighlighted = true;
            });
            
            nodeElements.append("text").attr("x", d => d.x1 - d.x0 + 10).attr("y", d => (d.y1 - d.y0) / 2).attr("dy", "0.35em").text(d => d.name);
            document.getElementById("local-timestamp").innerText = new Date("''' + current_utc_iso + '''").toLocaleString();
            
            updateKPIPanel("Global Pipeline", "#0284c7", globalTotalApps, globalActive, globalScreened, globalRejected);
        </script>
    </body>
    </html>
    '''

    # ==========================================
    # 9. ABSOLUTE DIRECTORY FILE WRITE
    # ==========================================
    print("\n7. Writing 'application_sankey.html' file locally...")
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        target_path = os.path.join(script_dir, "application_sankey.html")
        
        with open(target_path, "w", encoding="utf-8") as file:
            file.write(html_template)
        print("   -> SUCCESS: File written successfully.")
        
    except Exception as e:
        print(f"   -> ERROR writing file: {str(e)}")
else:
    print("\n[!] Skipping file update because no data was retrieved from the Jira API.")