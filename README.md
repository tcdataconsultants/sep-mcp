# SportsEdgePro MCP server

Lets an AI assistant (Claude Desktop, Claude Code, Cursor, etc.) query the
SportsEdgePro **greyhound** and **horse racing** data APIs directly: Betfair BSP prices,
official results, racecards and derived ratings. Ask it to pull data, backtest an idea or
hunt for systems, and it makes the API calls itself.

Read-only. Tools are generated from each API's public OpenAPI spec at startup, so they
always match the live API. Your key stays on your machine and is only sent to the
SportsEdgePro host it belongs to.

## Get a key
An active plan is required (the API key is what unlocks the data; this server contains none).
Start a 7-day free trial and create a key from your account page:
- Greyhounds: https://greyhounds.sportsedgepro.co.uk/developer/account
- Horses: https://horses.sportsedgepro.co.uk/developer/account

(Greyhound and horse keys are separate. The Basic Bundle gives you both.)

## Install
Requires Python 3.10+.
```
pip install git+https://github.com/tcdataconsultants/sep-mcp.git
```
or run it without installing (uses [uv](https://docs.astral.sh/uv/)):
`uvx --from git+https://github.com/tcdataconsultants/sep-mcp.git sep-mcp`

## Configure
Set one or both keys; only the sports with a key are exposed.

**Claude Desktop** (`claude_desktop_config.json`):
```json
{
  "mcpServers": {
    "sportsedgepro": {
      "command": "sep-mcp",
      "env": {
        "SEP_GREYHOUNDS_API_KEY": "sep_live_...",
        "SEP_HORSES_API_KEY": "sep_live_..."
      }
    }
  }
}
```

**Claude Code:**
```
claude mcp add sportsedgepro -e SEP_GREYHOUNDS_API_KEY=sep_live_... -e SEP_HORSES_API_KEY=sep_live_... -- sep-mcp
```

## Tools
`greyhounds_prices`, `greyhounds_ratings`, `greyhounds_results`, `greyhounds_racecards`,
`greyhounds_cards`, `greyhounds_dogs_by_dog_name`, `greyhounds_tracks`, `greyhounds_usage`, ...
and `horses_prices`, `horses_racecards`, `horses_by_horse_name`, `horses_tracks`,
`horses_usage`, ... Run your client's tool list for the full set with every filter.

Bulk CSV export endpoints are not exposed (use the REST API directly). Responses over
60,000 characters are truncated with a hint to narrow the query or page with `offset`.

## Limits and licence
Your plan's rate limits, quotas and history depth apply (see `*_usage`). Data is licensed
for your personal use under section 6 of the Terms of Service; don't republish raw rows.

## Test against a local server
Override the host with `SEP_GREYHOUNDS_BASE_URL` / `SEP_HORSES_BASE_URL`.
