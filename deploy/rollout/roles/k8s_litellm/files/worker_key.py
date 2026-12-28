"""Make or bring up to date the workers' LiteLLM virtual key, inside the litellm pod.

stdin: {"key": "sk-…", "models": [role, …]}. Prints created, updated or unchanged.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

wanted = json.load(sys.stdin)
headers = {
    "Authorization": "Bearer " + os.environ["LITELLM_MASTER_KEY"],
    "Content-Type": "application/json",
}
grant = {
    "models": sorted(wanted["models"]),
    "allowed_routes": ["llm_api_routes"],
    "key_alias": "dataagent-workers",
}


def call(method, path, body=None):
    request = urllib.request.Request(
        "http://localhost:8500" + path,
        method=method,
        headers=headers,
        data=None if body is None else json.dumps(body).encode(),
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


try:
    info = call("GET", "/key/info?" + urllib.parse.urlencode({"key": wanted["key"]}))["info"]
except urllib.error.HTTPError as exc:
    if exc.code != 404:
        raise
    info = None

if info is None or info.get("status") == "deleted":
    call("POST", "/key/generate", {"key": wanted["key"], **grant})
    print("created")
elif (
    sorted(info.get("models") or []) != grant["models"]
    or (info.get("allowed_routes") or []) != grant["allowed_routes"]
):
    call("POST", "/key/update", {"key": wanted["key"], **grant})
    print("updated")
else:
    print("unchanged")
