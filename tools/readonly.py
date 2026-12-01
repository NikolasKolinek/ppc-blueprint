"""Read-only tool allow-list shared by headless sessions (scheduled reports, chat watch).

READ_TOOLS maps a server name from .mcp.json ("<slug>" = client.json → client.slug) to its read tools. Servers missing
in .mcp.json are skipped. Vendor-hosted servers whose tool names differ by product (tasks on Jira/Asana/Notion,
meta-ads) get their read tools via an explicit extra list after checking the names with /mcp.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import SLUG, mcp_servers  # noqa: E402

READ_TOOLS = {
    "google-ads": ["search_search", "customers_list_accessible_customers"],
    "google-analytics": ["run_report", "run_realtime_report", "get_account_summaries", "get_property_details"],
    "merchant-center": ["list_aggregate_product_statuses", "get_file_upload", "list_account_issues", "report_search",
                        "list_data_sources", "get_data_source", "list_products"],
    "mergado": ["list_project_products", "get_import_logs", "get_apply_logs", "get_project", "list_project_rules",
                "get_rule", "list_project_queries", "list_project_elements", "get_export_logs", "query_products"],
    "meta-ads": [],
    "sklik-<slug>": ["campaign_stats", "list_campaigns"],
    "fenix-<slug>": ["shop_overview", "report", "diagnostics", "request_statistics", "shop_items"],
    "heureka-<slug>": ["conversions_summary", "item_state"],
    "beed-<slug>": ["instance_info", "search_cards", "card_detail"],
    "gsc-<slug>": ["list_sites", "search_analytics", "inspect_url"],
    "bq-<slug>": ["list_tables", "table_schema", "query"],
    "chat-<slug>": ["read_channel", "read_thread", "search_messages", "my_mentions", "list_channels", "whoami"],
    "mail-<slug>": ["search_threads", "get_thread"],
    "files-<slug>": ["search_files", "list_folder", "read_file"],
    "tasks-<slug>": ["list_issues", "get_issue", "list_comments", "extract_images", "get_attachment"],  # Linear names
}


def readonly_config(extra=()):
    """(mcpServers dict with only the read servers, allowed tool list incl. Read/Grep/Glob/Skill and extra)."""
    cfg, servers, allowed = mcp_servers(), {}, ["Read", "Grep", "Glob", "Skill"]
    for role, tools in READ_TOOLS.items():
        srv = role.replace("<slug>", SLUG)
        if srv in cfg:
            servers[srv] = cfg[srv]
            allowed += [f"mcp__{srv}__{t}" for t in tools]
    allowed += [a.replace("<slug>", SLUG) for a in extra]
    return servers, allowed
