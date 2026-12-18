"""SportsEdgePro MCP server.

Exposes the SportsEdgePro greyhound and horse racing data APIs as MCP tools so an
AI assistant can pull Betfair prices, results, racecards and ratings itself.

The tools are generated from each API's public OpenAPI spec at startup, so they
always match the live API. Everything is a read-only GET. Your API key stays on
your machine and is only ever sent to the SportsEdgePro host it belongs to.

Configuration (environment variables):
    SEP_GREYHOUNDS_API_KEY   key from https://greyhounds.sportsedgepro.co.uk/developer/account
    SEP_HORSES_API_KEY       key from https://horses.sportsedgepro.co.uk/developer/account
Set one or both; only the sports with a key are exposed.
"""
import asyncio
import json
import os
import re
import sys
from urllib.parse import quote

import httpx
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

SPORTS = {
    'greyhounds': {
        'base': 'https://greyhounds.sportsedgepro.co.uk',
        'key_env': 'SEP_GREYHOUNDS_API_KEY',
        'base_env': 'SEP_GREYHOUNDS_BASE_URL',
    },
    'horses': {
        'base': 'https://horses.sportsedgepro.co.uk',
        'key_env': 'SEP_HORSES_API_KEY',
        'base_env': 'SEP_HORSES_BASE_URL',
    },
}

# Bulk CSV downloads are a poor fit for a chat tool call: use the REST API
# directly for those.
SKIP_PATH_PREFIXES = ('/api/v1/export',)

MAX_CHARS = 60_000
TIMEOUT = 30.0

INSTRUCTIONS = (
    "Read-only access to SportsEdgePro Betfair BSP price, result, racecard and ratings data "
    "for greyhound and horse racing. Tools are prefixed greyhounds_ or horses_. "
    "List endpoints are paginated: use `limit` and `offset`, and narrow with date, track and "
    "country filters rather than pulling everything. Dates are YYYY-MM-DD. "
    "Request quotas and history depth depend on the user's plan; call *_usage to check. "
    "The data is licensed for the user's personal use only: do not republish raw rows."
)


def log(msg):
    print(f'[sep-mcp] {msg}', file=sys.stderr, flush=True)


def _tool_name(sport, path):
    """/api/v1/prices/race/{event_id} -> greyhounds_prices_race_by_event_id"""
    parts = [p for p in path.replace('/api/v1/', '', 1).strip('/').split('/') if p]
    static = [re.sub(r'\W+', '_', p) for p in parts if not p.startswith('{')]
    params = [p.strip('{}') for p in parts if p.startswith('{')]
    tokens = [sport] + static
    tokens = [t for i, t in enumerate(tokens) if i == 0 or t != tokens[i - 1]]  # horses_horses -> horses
    name = '_'.join(tokens)
    if params:
        name += '_by_' + '_'.join(params)
    return name


def _param_schema(param):
    schema = dict(param.get('schema') or {'type': 'string'})
    keep = {k: schema[k] for k in ('type', 'enum', 'minimum', 'maximum', 'default', 'format', 'items')
            if k in schema}
    keep.setdefault('type', 'string')
    if param.get('description'):
        keep['description'] = param['description']
    return keep


def build_tools(sport, spec):
    """Return {tool_name: {...}} for every GET operation in an OpenAPI spec."""
    tools = {}
    for path, methods in spec.get('paths', {}).items():
        if path.startswith(SKIP_PATH_PREFIXES) or 'get' not in methods:
            continue
        op = methods['get']
        props, required, path_params, query_params = {}, [], [], []
        for p in op.get('parameters', []):
            loc = p.get('in')
            if loc not in ('query', 'path'):
                continue
            props[p['name']] = _param_schema(p)
            (path_params if loc == 'path' else query_params).append(p['name'])
            if p.get('required') or loc == 'path':
                required.append(p['name'])
        desc = ' '.join(x for x in (op.get('summary'), op.get('description')) if x)
        name = _tool_name(sport, path)
        tools[name] = {
            'tool': types.Tool(
                name=name,
                description=f'[{sport}] {desc}'.strip(),
                inputSchema={'type': 'object', 'properties': props, 'required': required},
                annotations=types.ToolAnnotations(readOnlyHint=True, openWorldHint=True),
            ),
            'sport': sport,
            'path': path,
            'path_params': path_params,
            'query_params': query_params,
        }
    return tools


def load_tools():
    registry, clients = {}, {}
    for sport, cfg in SPORTS.items():
        key = os.environ.get(cfg['key_env'], '').strip()
        if not key:
            continue
        base = os.environ.get(cfg['base_env'], cfg['base']).rstrip('/')
        try:
            r = httpx.get(f'{base}/api/v1/openapi.json', timeout=TIMEOUT, follow_redirects=False)
            r.raise_for_status()
            spec = r.json()
        except Exception as e:
            log(f'could not load the {sport} API spec ({type(e).__name__}); skipping {sport}')
            continue
        registry.update(build_tools(sport, spec))
        # follow_redirects stays off so the key can never be forwarded to another host.
        clients[sport] = httpx.AsyncClient(
            base_url=base, timeout=TIMEOUT, follow_redirects=False,
            headers={'Authorization': f'Bearer {key}', 'User-Agent': 'sep-mcp/0.1'})
        log(f'{sport}: {sum(1 for t in registry.values() if t["sport"] == sport)} tools')
    return registry, clients


def make_server(registry, clients):
    server = Server('sportsedgepro', instructions=INSTRUCTIONS)

    @server.list_tools()
    async def _list_tools():
        return [t['tool'] for t in registry.values()]

    @server.call_tool()
    async def _call_tool(name, arguments):
        entry = registry.get(name)
        if not entry:
            raise ValueError(f'Unknown tool: {name}')
        args = {k: v for k, v in (arguments or {}).items() if v is not None}
        path = entry['path']
        for p in entry['path_params']:
            if p not in args:
                raise ValueError(f'Missing required argument: {p}')
            path = path.replace('{' + p + '}', quote(str(args.pop(p)), safe=''))
        query = {k: (','.join(map(str, v)) if isinstance(v, list) else v)
                 for k, v in args.items() if k in entry['query_params']}
        try:
            resp = await clients[entry['sport']].get(path, params=query)
        except httpx.HTTPError as e:
            raise RuntimeError(f'Request failed: {type(e).__name__}')
        try:
            body = resp.json()
            text = json.dumps(body, separators=(',', ':'), ensure_ascii=False)
        except ValueError:
            text = resp.text
        if resp.status_code >= 400:
            raise RuntimeError(f'HTTP {resp.status_code}: {text[:2000]}')
        if len(text) > MAX_CHARS:
            text = (text[:MAX_CHARS] + f'\n... [truncated at {MAX_CHARS:,} characters. '
                    'Use a smaller `limit`, a narrower date range or filters, and `offset` to page.]')
        return [types.TextContent(type='text', text=text)]

    return server


async def _run():
    registry, clients = load_tools()
    if not registry:
        log('no tools available. Set SEP_GREYHOUNDS_API_KEY and/or SEP_HORSES_API_KEY.')
        sys.exit(1)
    server = make_server(registry, clients)
    try:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        for c in clients.values():
            await c.aclose()


def main():
    asyncio.run(_run())


if __name__ == '__main__':
    main()
