# server.py — Unified MCP server
# Imports all tool modules so their @mcp.tool() decorators register with
# the shared FastMCP instance defined in mcp_instance.py.

from mcp_instance import mcp

# Import tool modules to register their tools with the mcp instance
import tools.notion_tools      # Notion workspace management
import tools.calendar_tools    # Google Calendar
import tools.gmail_tools       # Gmail management
import tools.weather_tools     # Weather forecast
import tools.misc_tools        # Square, jokes, etc.
import tools.schedule_tools    # Scheduled tasks and reminders
import tools.image_tools
import tools.file_tools
import tools.news_tools
import tools.drive_tools
import tools.jira_tools        # Jira Cloud
import tools.pakka_tools       # Shared expenses in Pakka (Splitwise-style API)
import tools.board_tools       # Client boards and the team
import tools.web_tools         # Read a public web page (a client's website)

if __name__ == "__main__":
    mcp.run()