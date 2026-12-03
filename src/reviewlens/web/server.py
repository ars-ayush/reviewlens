"""Zero-dependency HTTP server for the ReviewLens analytics dashboard and JSON API."""

from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from reviewlens import __version__
from reviewlens.pipeline import (
    compare_single_vs_self_consistent,
    load_reviews_from_file,
    parse_reviews_from_text,
    render_markdown_report,
    run_analysis,
)
from reviewlens.prompts import get_prompt_catalog
from reviewlens.providers import ProviderError
from reviewlens.schemas import AnalysisConfig, ReviewInput, SellerContext
from reviewlens.structured_output import StructuredOutputError

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _find_data_dir() -> Path:
    # Look for data/ relative to cwd or package root
    pkg_root = Path(__file__).resolve().parents[3]
    for candidate in (pkg_root / "data", Path.cwd() / "data"):
        if candidate.is_dir():
            return candidate
    return pkg_root / "data"


def _list_datasets() -> list[dict[str, Any]]:
    data_dir = _find_data_dir()
    if not data_dir.exists():
        return []
    datasets: list[dict[str, Any]] = []
    for path in sorted(data_dir.iterdir()):
        if path.suffix.lower() not in (".json", ".csv"):
            continue
        try:
            reviews, ctx = load_reviews_from_file(path)
            datasets.append(
                {
                    "id": path.name,
                    "filename": path.name,
                    "format": path.suffix.lstrip(".").upper(),
                    "review_count": len(reviews),
                    "seller_context": ctx.to_dict(),
                }
            )
        except Exception:
            continue
    return datasets


def _resolve_reviews_and_context(body: dict[str, Any]) -> tuple[list[ReviewInput], SellerContext]:
    ctx_raw = body.get("seller_context") or {}
    dataset_id = body.get("dataset_id")
    raw_text = body.get("raw_text")
    reviews_payload = body.get("reviews")

    if dataset_id:
        data_dir = _find_data_dir().resolve()
        target = (data_dir / Path(str(dataset_id)).name).resolve()
        if target.parent != data_dir or not target.exists():
            raise FileNotFoundError(f"Unknown dataset: {dataset_id}")
        reviews, file_ctx = load_reviews_from_file(target)
        merged_ctx = SellerContext(
            shop_name=ctx_raw.get("shop_name") or file_ctx.shop_name,
            platform=ctx_raw.get("platform") or file_ctx.platform,
            product_name=ctx_raw.get("product_name") or file_ctx.product_name,
            category=ctx_raw.get("category") or file_ctx.category,
            price_tier=ctx_raw.get("price_tier") or file_ctx.price_tier,
        )
        return reviews, merged_ctx

    ctx = SellerContext(
        shop_name=ctx_raw.get("shop_name") or "Independent Seller Shop",
        platform=ctx_raw.get("platform") or "Etsy / Shopify",
        product_name=ctx_raw.get("product_name") or "Custom Product",
        category=ctx_raw.get("category") or "Small-Batch Goods",
        price_tier=ctx_raw.get("price_tier") or "mid-range",
    )

    if isinstance(reviews_payload, list) and reviews_payload:
        reviews = [
            ReviewInput(
                id=str(item.get("id") or f"rev-{idx + 1}"),
                text=str(item["text"]),
                rating=float(item["rating"]) if item.get("rating") is not None else None,
                author=item.get("author"),
            )
            for idx, item in enumerate(reviews_payload)
            if isinstance(item, dict) and str(item.get("text", "")).strip()
        ]
        return reviews, ctx

    if isinstance(raw_text, str) and raw_text.strip():
        reviews = parse_reviews_from_text(raw_text)
        return reviews, ctx

    raise ValueError("Provide 'dataset_id', 'raw_text', or a non-empty 'reviews' array.")


def _json_response(status: int, payload: Any) -> tuple[int, str, bytes]:
    return status, "application/json; charset=utf-8", json.dumps(payload).encode("utf-8")


def _static_response(rel_path: str) -> tuple[int, str, bytes]:
    clean = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
    target = (STATIC_DIR / clean).resolve()
    if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "Not found"})
    mime, _ = mimetypes.guess_type(str(target))
    return HTTPStatus.OK, f"{mime or 'application/octet-stream'}; charset=utf-8", target.read_bytes()


def dispatch_request(method: str, raw_path: str, body_bytes: bytes = b"") -> tuple[int, str, bytes]:
    """Pure HTTP router for GET/POST endpoints and static dashboard assets."""
    path = urlparse(raw_path).path

    if method == "GET":
        if path == "/api/health":
            return _json_response(HTTPStatus.OK, {"status": "ok", "version": __version__})
        if path == "/api/datasets":
            return _json_response(HTTPStatus.OK, {"datasets": _list_datasets()})
        if path.startswith("/api/datasets/"):
            name = Path(path.removeprefix("/api/datasets/")).name
            data_dir = _find_data_dir().resolve()
            target = (data_dir / name).resolve()
            if target.parent != data_dir or not target.is_file():
                return _json_response(HTTPStatus.NOT_FOUND, {"error": f"Dataset '{name}' not found."})
            reviews, ctx = load_reviews_from_file(target)
            return _json_response(
                HTTPStatus.OK,
                {
                    "id": name,
                    "seller_context": ctx.to_dict(),
                    "reviews": [r.to_dict() for r in reviews],
                },
            )
        if path == "/api/prompts":
            return _json_response(HTTPStatus.OK, get_prompt_catalog())
        return _static_response(path)

    if method == "POST":
        try:
            body = json.loads(body_bytes.decode("utf-8")) if body_bytes.strip() else {}
            if not isinstance(body, dict):
                raise ValueError("Request body must be a JSON object.")

            if path == "/api/analyze":
                reviews, ctx = _resolve_reviews_and_context(body)
                cfg_raw = body.get("config") or {}
                cfg = AnalysisConfig(
                    provider=str(cfg_raw.get("provider") or "offline"),
                    model=cfg_raw.get("model") or None,
                    num_passes=max(1, min(9, int(cfg_raw.get("num_passes", 5)))),
                    temperature=max(0.0, min(1.5, float(cfg_raw.get("temperature", 0.7)))),
                    theme_vote_threshold=max(0.1, min(1.0, float(cfg_raw.get("theme_vote_threshold", 0.5)))),
                    disagreement_threshold=max(0.1, min(1.0, float(cfg_raw.get("disagreement_threshold", 0.65)))),
                    base_url=cfg_raw.get("base_url") or None,
                )
                report = run_analysis(reviews=reviews, seller_context=ctx, config=cfg)
                payload = report.to_dict()
                payload["markdown_report"] = render_markdown_report(report)
                return _json_response(HTTPStatus.OK, payload)

            if path == "/api/compare":
                reviews, ctx = _resolve_reviews_and_context(body)
                cfg_raw = body.get("config") or {}
                result = compare_single_vs_self_consistent(
                    reviews=reviews,
                    seller_context=ctx,
                    num_passes=max(2, min(9, int(cfg_raw.get("num_passes", 5)))),
                    temperature=max(0.0, min(1.5, float(cfg_raw.get("temperature", 0.7)))),
                    provider_name=str(cfg_raw.get("provider") or "offline"),
                    model=cfg_raw.get("model") or None,
                )
                return _json_response(HTTPStatus.OK, result)

            return _json_response(HTTPStatus.NOT_FOUND, {"error": f"Unknown API route: {path}"})
        except FileNotFoundError as exc:
            return _json_response(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except (ValueError, json.JSONDecodeError) as exc:
            return _json_response(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except (ProviderError, StructuredOutputError) as exc:
            return _json_response(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
        except Exception as exc:
            return _json_response(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Unexpected error: {exc}"})

    return _json_response(HTTPStatus.METHOD_NOT_ALLOWED, {"error": f"Method {method} not allowed."})


class ReviewLensRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static UI assets and ReviewLens JSON endpoints."""

    server_version = f"ReviewLens/{__version__}"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _write_response(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if content_type.startswith("application/json"):
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        status, ctype, body = dispatch_request("GET", self.path)
        self._write_response(status, ctype, body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b""
        status, ctype, body = dispatch_request("POST", self.path, raw)
        self._write_response(status, ctype, body)


def create_app_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Create the HTTP server instance (useful for both CLI and automated tests)."""
    return ThreadingHTTPServer((host, port), ReviewLensRequestHandler)


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Start blocking HTTP server for ReviewLens Web UI."""
    server = create_app_server(host=host, port=port)
    print(f"ReviewLens dashboard running at http://{host}:{server.server_address[1]}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ReviewLens server.")
    finally:
        server.server_close()
