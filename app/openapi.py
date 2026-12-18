"""OpenAPI 3.x input: structured API test cases + Playwright API suite.

Deterministic and offline (ADR-0012): the spec itself is the source of
truth, so no LLM is needed to derive contract checks. JSON specs are
supported natively; YAML would need a third-party parser, so YAML input
gets a clear error asking for JSON (most tools can export JSON, and
``/openapi.json`` is what FastAPI/Swagger serve by default).

Generated cases use the same schema as the requirement generator, so
persistence, review workflow, export and both UIs work unchanged.
The Playwright artefact is an API suite (``request`` fixture) following
docs/TESTING_STANDARDS.md: env-driven ``API_BASE_URL``, token from
``API_TOKEN`` env var only, tags ``@api`` + ``@smoke``/``@regression``,
data-independent unique payloads, no hard-coded secrets.
"""

from __future__ import annotations

import json
import re
from collections import Counter

_HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
_PAGINATION_PARAMS = {"page", "limit", "offset", "cursor", "per_page",
                      "page_size", "pagesize"}
_SUCCESS = ("200", "201", "202", "204")


class OpenAPIError(ValueError):
    """Raised for unparseable or unsupported OpenAPI input."""


def parse_spec(spec: dict | str) -> dict:
    """Accept a spec object or JSON string; return a validated dict."""
    if isinstance(spec, str):
        text = spec.strip()
        if not text:
            raise OpenAPIError("OpenAPI spec is empty.")
        try:
            spec = json.loads(text)
        except json.JSONDecodeError as exc:
            raise OpenAPIError(
                "Could not parse the spec as JSON. YAML specs are not "
                "supported yet (no YAML dependency by design) - convert "
                "to JSON first, e.g. fetch /openapi.json from the API. "
                f"JSON error: {exc.msg} at line {exc.lineno}."
            ) from exc
    if not isinstance(spec, dict):
        raise OpenAPIError("OpenAPI spec must be a JSON object.")
    version = str(spec.get("openapi", ""))
    if not version.startswith("3."):
        raise OpenAPIError(
            f"Only OpenAPI 3.x specs are supported (got openapi={version!r}). "
            "Swagger/OpenAPI 2.0 specs need converting to 3.x first.")
    paths = spec.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise OpenAPIError("OpenAPI spec has no paths to generate tests from.")
    return spec


def _resolve(spec: dict, node):
    """Resolve a local ``$ref`` (one level at a time, cycle-safe enough)."""
    seen = set()
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if ref in seen or not ref.startswith("#/"):
            break
        seen.add(ref)
        target = spec
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target:
                return {}
            target = target[part]
        node = target
    return node if isinstance(node, dict) else {}


def operations(spec: dict) -> list[dict]:
    """Flatten paths into operations with merged parameters/security."""
    result = []
    for path, path_item in spec["paths"].items():
        if not isinstance(path_item, dict):
            continue
        shared_params = path_item.get("parameters", []) or []
        for method in _HTTP_METHODS:
            operation = path_item.get(method)
            if not isinstance(operation, dict):
                continue
            params, seen = [], set()
            for raw in list(shared_params) + list(operation.get("parameters", []) or []):
                param = _resolve(spec, raw)
                key = (param.get("name"), param.get("in"))
                if param.get("name") and key not in seen:
                    seen.add(key)
                    params.append(param)
            result.append({
                "method": method.upper(),
                "path": path,
                "operation_id": operation.get("operationId", ""),
                "summary": operation.get("summary", ""),
                "parameters": params,
                "request_body": _resolve(spec, operation.get("requestBody", {})),
                "responses": operation.get("responses", {}) or {},
                # Operation security overrides global; [] means explicitly public.
                "security": operation.get("security", spec.get("security")),
            })
    return result


def example_from_schema(spec: dict, schema, depth: int = 0):
    """Build a valid example value from a JSON Schema (best effort)."""
    schema = _resolve(spec, schema)
    if depth > 6 or not schema:
        return None
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]
    for combiner in ("allOf", "oneOf", "anyOf"):
        if schema.get(combiner):
            if combiner == "allOf":
                merged: dict = {}
                for part in schema["allOf"]:
                    value = example_from_schema(spec, part, depth + 1)
                    if isinstance(value, dict):
                        merged.update(value)
                return merged
            return example_from_schema(spec, schema[combiner][0], depth + 1)
    schema_type = schema.get("type")
    if isinstance(schema_type, list):  # OpenAPI 3.1 nullable unions
        schema_type = next((t for t in schema_type if t != "null"), "string")
    if schema_type == "object" or "properties" in schema:
        properties = schema.get("properties", {}) or {}
        required = schema.get("required", []) or []
        keys = required or list(properties)[:6]
        return {key: example_from_schema(spec, properties.get(key, {}), depth + 1)
                for key in keys}
    if schema_type == "array":
        return [example_from_schema(spec, schema.get("items", {}), depth + 1)]
    if schema_type == "integer":
        return int(schema.get("minimum", 1))
    if schema_type == "number":
        return float(schema.get("minimum", 1.5))
    if schema_type == "boolean":
        return True
    # string (and unknown): honour common formats
    fmt = schema.get("format", "")
    if fmt == "email":
        return "qa.user@example.com"
    if fmt == "uuid":
        return "00000000-0000-4000-8000-000000000001"
    if fmt == "date-time":
        return "2026-01-01T00:00:00Z"
    if fmt == "date":
        return "2026-01-01"
    if fmt == "uri" or fmt == "url":
        return "https://example.com"
    return "example"


def _invalid_value(schema: dict):
    schema_type = schema.get("type")
    if schema_type in ("integer", "number"):
        return "not-a-number"
    if schema_type == "boolean":
        return "not-a-boolean"
    if schema.get("enum"):
        return "__invalid_enum_value__"
    if schema.get("format") == "email":
        return "not-an-email"
    return 12345  # wrong type for a string field


def _body_schema(spec: dict, operation: dict) -> dict:
    content = (operation["request_body"].get("content", {}) or {})
    media = content.get("application/json") or next(iter(content.values()), {})
    return _resolve(spec, (media or {}).get("schema", {}))


def _response_schema(spec: dict, operation: dict, codes=_SUCCESS) -> dict:
    for code in codes:
        response = _resolve(spec, operation["responses"].get(code, {}))
        content = response.get("content", {}) or {}
        media = content.get("application/json") or next(iter(content.values()), {})
        schema = _resolve(spec, (media or {}).get("schema", {}))
        if schema:
            return schema
    return {}


def _success_code(operation: dict) -> str:
    for code in _SUCCESS:
        if code in operation["responses"]:
            return code
    for code in operation["responses"]:
        if str(code).startswith("2"):
            return str(code)
    return "200"


def _required_fields(schema: dict) -> list[str]:
    return list(schema.get("required", []) or [])


def _case(cases: list[dict], operation: dict, title: str, case_type: str,
          priority: str, steps: list[str], test_data: str,
          expected: str, tags: list[str]) -> None:
    cases.append({
        "id": f"API-{len(cases) + 1:03d}",
        "title": f"{operation['method']} {operation['path']} — {title}",
        "type": case_type,
        "priority": priority,
        "preconditions": "API is reachable at API_BASE_URL; "
                         "valid token in API_TOKEN env var (if secured).",
        "steps": steps,
        "test_data": test_data,
        "expected_result": expected,
        "tags": tags,
    })


def _operation_cases(spec: dict, operation: dict) -> list[dict]:
    cases: list[dict] = []
    method, path = operation["method"], operation["path"]
    params = operation["parameters"]
    path_params = [p for p in params if p.get("in") == "path"]
    query_params = [p for p in params if p.get("in") == "query"]
    required_params = [p for p in params if p.get("required")]
    body_schema = _body_schema(spec, operation)
    body_example = example_from_schema(spec, body_schema) if body_schema else None
    success = _success_code(operation)
    secured = bool(operation["security"])
    base_tags = ["api", method.lower()]
    send_step = f"Send {method} {path} with valid parameters" + (
        " and a valid JSON body" if body_schema else "") + "."

    # Happy path + contract validation
    response_schema = _response_schema(spec, operation)
    required_response = _required_fields(response_schema)
    _case(cases, operation, "happy path returns documented success",
          "api", "High",
          [send_step, "Inspect the status code and response body."],
          json.dumps(body_example) if body_example is not None else "Valid parameters",
          f"Status {success}" + (
              f"; body matches the documented schema (required fields: "
              f"{', '.join(required_response)})." if required_response
              else "; body matches the documented schema."),
          base_tags + ["smoke", "contract"])

    # Missing / invalid parameters
    for param in required_params:
        if param.get("in") == "path":
            continue  # covered by not-found / invalid-id cases below
        _case(cases, operation,
              f"missing required {param['in']} parameter '{param['name']}'",
              "negative", "High",
              [f"Send {method} {path} without the '{param['name']}' "
               f"{param['in']} parameter."],
              f"Omit '{param['name']}'",
              "Status 400 (or 422); error body names the missing parameter; "
              "no state change.",
              base_tags + ["regression", "validation"])
    for param in params:
        schema = _resolve(spec, param.get("schema", {}))
        if schema.get("type") in ("integer", "number", "boolean") or schema.get("enum"):
            _case(cases, operation,
                  f"invalid value for parameter '{param['name']}'",
                  "negative", "Medium",
                  [f"Send {method} {path} with {param['name']}="
                   f"{_invalid_value(schema)!r}."],
                  f"{param['name']}={_invalid_value(schema)!r}",
                  "Status 400 (or 422) with a validation error body; "
                  "the request is not processed.",
                  base_tags + ["regression", "validation"])
            break  # one representative invalid-param case per operation

    # Request-body validation
    if body_schema:
        for field_name in _required_fields(body_schema)[:3]:
            _case(cases, operation, f"missing required body field '{field_name}'",
                  "negative", "High",
                  [f"Send {method} {path} with a JSON body missing "
                   f"'{field_name}'."],
                  f"Body without '{field_name}'",
                  "Status 400 (or 422); error body names the field; "
                  "no resource is created/changed.",
                  base_tags + ["regression", "validation"])
        properties = body_schema.get("properties", {}) or {}
        for field_name, field_schema in properties.items():
            resolved = _resolve(spec, field_schema)
            if resolved.get("format") == "email" or resolved.get("enum"):
                _case(cases, operation,
                      f"invalid body field '{field_name}'",
                      "negative", "Medium",
                      [f"Send {method} {path} with {field_name}="
                       f"{_invalid_value(resolved)!r}."],
                      f"{field_name}={_invalid_value(resolved)!r}",
                      "Status 400 (or 422) with a validation error body.",
                      base_tags + ["regression", "validation"])
                break
        _case(cases, operation, "malformed JSON body",
              "negative", "Medium",
              [f"Send {method} {path} with a malformed JSON body and "
               "Content-Type: application/json."],
              "{not json",
              "Status 400; error body follows the documented error shape; "
              "no 500/stack trace leaked.",
              base_tags + ["regression", "validation"])

    # Auth
    if secured:
        _case(cases, operation, "unauthenticated request is rejected",
              "security", "High",
              [f"Send {method} {path} with no Authorization header."],
              "No token",
              "Status 401; error body follows the documented error shape; "
              "no data leaked.",
              base_tags + ["smoke", "auth"])
        if "403" in operation["responses"]:
            _case(cases, operation, "insufficient permissions are rejected",
                  "security", "High",
                  [f"Send {method} {path} with a valid token lacking the "
                   "required role/scope."],
                  "Low-privilege token (API_TOKEN_LOW_PRIVILEGE)",
                  "Status 403; the operation is not performed.",
                  base_tags + ["regression", "auth"])

    # Not found for path params
    if path_params:
        names = ", ".join(p["name"] for p in path_params)
        _case(cases, operation, f"unknown {names} returns not found",
              "negative", "High",
              [f"Send {method} {path} with a non-existent {names} value."],
              "Non-existent identifier (e.g. 999999999)",
              "Status 404; error body follows the documented error shape.",
              base_tags + ["regression", "not-found"])

    # Error body shape (where an error schema is documented)
    error_schema = _response_schema(spec, operation, codes=("400", "404", "422"))
    error_fields = _required_fields(error_schema)
    if error_fields:
        _case(cases, operation, "error responses follow the documented error shape",
              "api", "Medium",
              ["Trigger a documented 4xx response.",
               "Inspect the error body fields and types."],
              "Any invalid request",
              f"Error body contains required fields: {', '.join(error_fields)}; "
              "no stack traces or internal details.",
              base_tags + ["regression", "contract"])

    # Idempotency for PUT/DELETE
    if method in ("PUT", "DELETE"):
        _case(cases, operation, f"{method} is idempotent",
              "api", "High",
              [send_step, f"Repeat the identical {method} request.",
               "Compare the resulting resource state."],
              json.dumps(body_example) if body_example is not None else "Same request twice",
              "Second call leaves the same end state as the first "
              f"({success} or documented 404 for DELETE); no duplicates, "
              "no error from replaying.",
              base_tags + ["regression", "idempotency"])

    # Pagination
    pagination = [p["name"] for p in query_params
                  if p["name"].lower() in _PAGINATION_PARAMS]
    if pagination:
        _case(cases, operation, "pagination parameters are honoured",
              "api", "Medium",
              [f"Send {method} {path} with small page size "
               f"({', '.join(pagination)}).",
               "Request the next page and compare items."],
              "Page size 1-2 against seeded data",
              "Pages are disjoint, ordered consistently, and totals/"
              "links match the documented schema; oversized page size "
              "is capped or rejected as documented.",
              base_tags + ["regression", "pagination"])
    return cases


def _risks(spec: dict, ops: list[dict]) -> list[str]:
    risks = []
    if not spec.get("servers"):
        risks.append("Spec has no servers entry - API_BASE_URL must be "
                     "configured per environment.")
    unsecured = [f"{op['method']} {op['path']}" for op in ops if not op["security"]]
    if unsecured and spec.get("components", {}).get("securitySchemes"):
        risks.append("Operations without security (verify intentionally "
                     f"public): {', '.join(unsecured[:5])}.")
    if not spec.get("components", {}).get("securitySchemes"):
        risks.append("No securitySchemes defined - auth behaviour is "
                     "undocumented; confirm how the API authenticates.")
    undocumented_errors = [
        f"{op['method']} {op['path']}" for op in ops
        if not any(str(code).startswith("4") for code in op["responses"])]
    if undocumented_errors:
        risks.append("Operations with no documented 4xx responses: "
                     f"{', '.join(undocumented_errors[:5])}.")
    missing_ids = [f"{op['method']} {op['path']}" for op in ops
                   if not op["operation_id"]]
    if missing_ids:
        risks.append("Operations missing operationId (harder to trace "
                     f"tests to spec): {', '.join(missing_ids[:5])}.")
    return risks


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "api"


def _ts_literal(value) -> str:
    return json.dumps(value)


def playwright_api_suite(spec: dict, ops: list[dict]) -> dict:
    """Generate a runnable Playwright API suite artefact (files dict)."""
    title = (spec.get("info", {}) or {}).get("title", "API")
    slug = _slug(title)
    tests = []
    for op in ops:
        method, path = op["method"], op["path"]
        body_schema = _body_schema(spec, op)
        body_example = example_from_schema(spec, body_schema) if body_schema else None
        success = _success_code(op)
        path_params = [p for p in op["parameters"] if p.get("in") == "path"]
        url_path = path
        for param in path_params:
            example = example_from_schema(spec, param.get("schema", {}))
            url_path = url_path.replace("{" + param["name"] + "}", str(example))
        # Data independence: unique-ify email-ish strings per run.
        data_note = ""
        if isinstance(body_example, dict):
            for key, value in list(body_example.items()):
                if isinstance(value, str) and "@" in value:
                    body_example[key] = "__UNIQUE_EMAIL__"
                    data_note = "uniqueEmail()"
        body_literal = _ts_literal(body_example)
        if data_note:
            body_literal = body_literal.replace(
                '"__UNIQUE_EMAIL__"', "uniqueEmail()")
        options = []
        if body_example is not None:
            options.append(f"data: {body_literal}")
        options.append("headers: authHeaders()")
        call = (f"await request.{method.lower()}(`" + "${apiBaseUrl()}" +
                f"{url_path}`, {{ {', '.join(options)} }})")
        name = (op["summary"] or op["operation_id"] or f"{method} {path}")
        tests.append(f"""
  test('{method} {path} — {name} @api @smoke', async ({{ request }}) => {{
    const response = await {call};
    expect(response.status()).toBe({success});
  }});""")
        if op["security"]:
            tests.append(f"""
  test('{method} {path} — unauthenticated is rejected @api @regression', async ({{ request }}) => {{
    const response = await request.{method.lower()}(
      `${{apiBaseUrl()}}{url_path}`{f", {{ data: {body_literal} }}" if body_example is not None else ""});
    expect(response.status()).toBe(401);
  }});""")
        if path_params:
            not_found_path = re.sub(r"\{[^}]+\}", "999999999", path)
            tests.append(f"""
  test('{method} {path} — unknown id returns 404 @api @regression', async ({{ request }}) => {{
    const response = await request.{method.lower()}(
      `${{apiBaseUrl()}}{not_found_path}`, {{ headers: authHeaders() }});
    expect(response.status()).toBe(404);
  }});""")
    spec_code = f"""import {{ test, expect }} from '@playwright/test';

/**
 * Generated from the OpenAPI spec for {title} — review before use.
 * Standards: env-driven base URL/token, tags, data independence
 * (docs/TESTING_STANDARDS.md). No hard-coded secrets: the token comes
 * from the API_TOKEN environment variable.
 */
function apiBaseUrl(): string {{
  return (process.env.API_BASE_URL ?? 'http://127.0.0.1:8000').replace(/\\/$/, '');
}}

function authHeaders(): Record<string, string> {{
  const token = process.env.API_TOKEN;
  return token ? {{ Authorization: `Bearer ${{token}}` }} : {{}};
}}

function uniqueEmail(): string {{
  return `qa+${{Date.now()}}-${{Math.random().toString(36).slice(2, 8)}}@example.com`;
}}

test.describe('{title} API @api', () => {{{''.join(tests)}
}});
"""
    config_code = """import { defineConfig } from '@playwright/test';

// API-only project: no browser needed. Base URL and token come from
// the environment so the same suite runs per environment.
export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: process.env.API_BASE_URL ?? 'http://127.0.0.1:8000',
    extraHTTPHeaders: process.env.API_TOKEN
      ? { Authorization: `Bearer ${process.env.API_TOKEN}` }
      : {},
  },
});
"""
    filename = f"tests/{slug}.api.spec.ts"
    return {
        "filename": filename,
        "code": spec_code,
        "files": {filename: spec_code, "playwright.api.config.ts": config_code},
        "run_instructions": (
            "API_BASE_URL=https://staging.example.com API_TOKEN=... "
            "npx playwright test --config=playwright.api.config.ts "
            "--grep @api"),
    }


def generate_from_openapi(spec_input: dict | str, max_cases: int = 100) -> dict:
    """Generate structured API test cases + Playwright suite from a spec."""
    spec = parse_spec(spec_input)
    ops = operations(spec)
    if not ops:
        raise OpenAPIError("OpenAPI spec paths contain no operations.")
    cases: list[dict] = []
    for operation in ops:
        cases.extend(_operation_cases(spec, operation))
    total_generated = len(cases)
    cases = cases[:max_cases]
    for index, case in enumerate(cases, start=1):
        case["id"] = f"API-{index:03d}"
    by_type = Counter(case["type"] for case in cases)
    by_priority = Counter(case["priority"] for case in cases)
    title = (spec.get("info", {}) or {}).get("title", "API")
    risks = _risks(spec, ops)
    if total_generated > len(cases):
        risks.append(f"Generated {total_generated} cases but max_cases="
                     f"{max_cases} truncated the list; raise max_cases "
                     "for full coverage.")
    return {
        "feature": f"{title} (OpenAPI)",
        "engine": "openapi",
        "openapi_version": str(spec.get("openapi")),
        "api_title": title,
        "api_version": str((spec.get("info", {}) or {}).get("version", "")),
        "servers": [server.get("url", "") for server in spec.get("servers", []) or []
                    if isinstance(server, dict)],
        "operations": [
            {"method": op["method"], "path": op["path"],
             "operation_id": op["operation_id"], "summary": op["summary"],
             "secured": bool(op["security"])}
            for op in ops
        ],
        "test_cases": cases,
        "coverage": {
            "total": len(cases),
            "by_type": dict(by_type),
            "by_priority": dict(by_priority),
            "operations": len(ops),
        },
        "risks_and_gaps": risks,
        "playwright": playwright_api_suite(spec, ops),
        "warning": None,
    }
