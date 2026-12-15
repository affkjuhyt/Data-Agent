"""Client of the ml-forecast service: a series goes in, one FitResult comes back.

A 422 (the service refusing the series) re-raises as the same ValueError an in-process `fit`
raises. Anything else (no answer, 5xx, oversized or malformed body) is TrainerUnavailable.
The response is untrusted: its size is capped while read and its shape checked before use."""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any, Literal

import httpx

from .shapes import Candidate, FitResult, Forecast, Point

REQUEST_TIMEOUT_S = 60.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ITEMS = 1000
MAX_PARAMS_DEPTH = 4
MAX_PARAMS_NODES = 200
UNAVAILABLE_MESSAGE = "Dịch vụ dự báo không phản hồi"


class TrainerUnavailable(RuntimeError):
    """The forecast service could not give an answer (not: it refused the series)."""


def _finite_number(value: Any, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError("number")
    return float(value)


def _iso_date(value: Any) -> dt.date:
    if not isinstance(value, str):
        raise ValueError("date")
    return dt.date.fromisoformat(value)


def _string(value: Any, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise ValueError("text")
    return value


def _bounded_list(value: Any) -> list[Any]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise ValueError("list")
    return value


def _reject_json_constant(name: str) -> Any:
    raise ValueError(name)


def _bounded_json(value: Any, depth: int, remaining_nodes: list[int]) -> Any:
    """Finite JSON, at most MAX_PARAMS_DEPTH deep with MAX_PARAMS_NODES values in all (it is stored as jsonb)."""
    remaining_nodes[0] -= 1
    if remaining_nodes[0] < 0 or (isinstance(value, dict | list) and depth > MAX_PARAMS_DEPTH):
        raise ValueError("params")
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("params")
        return {key: _bounded_json(item, depth + 1, remaining_nodes) for key, item in value.items()}
    if isinstance(value, list):
        return [_bounded_json(item, depth + 1, remaining_nodes) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("params")
    if value is None or isinstance(value, str | bool | int | float):
        return value
    raise ValueError("params")


def _parse_fit_result(body: Any) -> FitResult:
    """Raises ValueError, TypeError or KeyError when the JSON is not a FitResult."""
    if not isinstance(body, dict) or not isinstance(body["params"], dict):
        raise ValueError("object")
    params = _bounded_json(body["params"], 1, [MAX_PARAMS_NODES])
    return FitResult(
        chosen=_string(body["chosen"], optional=True),
        reason=_string(body["reason"], optional=True),
        candidates=[
            Candidate(
                algorithm=_string(candidate["algorithm"]) or "",
                mase=_finite_number(candidate["mase"], optional=True),
                smape=_finite_number(candidate["smape"], optional=True),
                coverage80=_finite_number(candidate["coverage80"], optional=True),
                coverage95=_finite_number(candidate["coverage95"], optional=True),
                in_sample_mase=_finite_number(candidate["in_sample_mase"], optional=True),
            )
            for candidate in _bounded_list(body["candidates"])
        ],
        cutoffs=[_iso_date(cutoff) for cutoff in _bounded_list(body["cutoffs"])],
        predictions=[
            Forecast(
                period=_iso_date(prediction["period"]),
                point=_finite_number(prediction["point"]) or 0.0,
                lo80=_finite_number(prediction["lo80"]) or 0.0,
                hi80=_finite_number(prediction["hi80"]) or 0.0,
                lo95=_finite_number(prediction["lo95"]) or 0.0,
                hi95=_finite_number(prediction["hi95"]) or 0.0,
            )
            for prediction in _bounded_list(body["predictions"])
        ],
        interval_method=_string(body["interval_method"], optional=True),
        params=params,
    )


async def fit_remote(
    url: str,
    series: list[Point],
    *,
    frequency: Literal["month", "quarter"],
    horizon: int,
) -> FitResult:
    payload = {
        "series": [{"period": p.period.isoformat(), "value": p.value} for p in series],
        "frequency": frequency,
        "horizon": horizon,
    }
    try:
        async with (
            httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client,
            client.stream("POST", url.rstrip("/") + "/fit", json=payload) as response,
        ):
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_RESPONSE_BYTES:
                    raise TrainerUnavailable(UNAVAILABLE_MESSAGE)
            status = response.status_code
    except httpx.HTTPError as exc:
        raise TrainerUnavailable(UNAVAILABLE_MESSAGE) from exc
    try:
        decoded = json.loads(body, parse_constant=_reject_json_constant)
    except ValueError as exc:
        raise TrainerUnavailable(UNAVAILABLE_MESSAGE) from exc
    if status == 422:
        detail = decoded.get("detail") if isinstance(decoded, dict) else None
        if isinstance(detail, str):
            raise ValueError(detail)
        raise TrainerUnavailable(UNAVAILABLE_MESSAGE)
    if status != 200:
        raise TrainerUnavailable(UNAVAILABLE_MESSAGE)
    try:
        return _parse_fit_result(decoded)
    except (ValueError, TypeError, KeyError) as exc:
        raise TrainerUnavailable(UNAVAILABLE_MESSAGE) from exc
