# Adding a data source

A source is one file in `src/mcp_open_data/toolsets/` (plus an optional provider module when the
parsing is large). Budget about an hour for a keyless JSON API.

1. Copy mcpkit's [`templates/toolset.py`](https://github.com/MAJIIDMN/mcpkit/blob/main/templates/toolset.py) to `src/mcp_open_data/toolsets/<source>.py`. Set `HOST`, `BASE`, `LICENSE`
   and `ATTRIBUTION`, and rename the toolset, its registry name and its tools. Prefix every tool
   with the source name (`noaa_`, `owid_`) so a client with many servers can tell them apart.
2. Design two to four tools around questions people ask, not one per endpoint. Each tool:
   - has a docstring that says what it returns and when to call it;
   - bounds every argument (`Field(ge=..., le=...)`, `Literal[...]`, `min_length`);
   - validates identifiers that go into URLs with `check_code`;
   - returns a Pydantic model, so clients get an output schema;
   - pages lists with `paginate(...)` and the shared `ctx.budget_tokens`;
   - raises `InputError` with the fix ("call X to list valid codes") for bad input;
   - passes upstream free text through `clean_text`.
3. Import the module in `src/mcp_open_data/toolsets/__init__.py`, add `- impl: <source>` to
   `configs/default.yaml`, and add it to `default_config()` in `src/mcp_open_data/config.py`.
4. Add calls to `SCENARIOS` in `scripts/record_fixtures.py`; trim large catalogues in `trim()`.
   Run `make data` and check `du -sh tests/fixtures` stays under a few MB.
5. Write tests in `tests/integration/test_<source>.py` using the `client` fixture, covering a normal
   answer, pagination or truncation, and each error message.
6. Add two or three tasks to `evals/tasks.yaml` with answers read from the recorded responses, then
   run `make lint test eval`.
7. Read the source's terms of use and add its license to the Data section of the README.
