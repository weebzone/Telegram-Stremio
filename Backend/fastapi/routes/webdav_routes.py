"""
WebDAV endpoint for Telegram-Stremio.

URL:  /webdav/{token}/...

Auth:
  - Path token = valid API token (same as Stremio)
  - Optional HTTP Basic: WEBDAV_USER / WEBDAV_PASSWORD from config.env

Methods: OPTIONS, PROPFIND, HEAD, GET  (read-only)

Supports the same media as Stremio streams:
  - single files
  - multi-quality (each quality is a separate file in the folder)
  - split parts (.001/.002) joined as one virtual file
  - split zip archives (via existing zip streamer)

Compatibility notes (2026-08):
  - Always returns absolute hrefs in PROPFIND (required by many Android / media apps)
  - Avoids relative paths that cause clients to fall back to port 80 on HTTPS hosts
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
from datetime import datetime, timezone
from typing import List
from urllib.parse import quote, unquote, urljoin
from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import APIRouter, HTTPException, Request, Response

from Backend.config import Telegram
from Backend.fastapi.routes import stream_routes as sr
from Backend.fastapi.security.tokens import verify_token
from Backend.helper.encrypt import decode_string
from Backend.helper.settings_manager import SettingsManager
from Backend.helper.visibility import is_owner_token, token_can_view
from Backend.helper.webdav_fs import VNode, fs, normalize_path
from Backend.logger import LOGGER

router = APIRouter(tags=["WebDAV"])

DAV_NS = "DAV:"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def _webdav_credentials():
    """Prefer live Settings page values; fall back to config.env."""
    try:
        s = SettingsManager.current()
        user = (getattr(s, "webdav_user", None) or "").strip()
        password = getattr(s, "webdav_password", None) or ""
        if user or password:
            return user, password
    except Exception:
        pass
    return (getattr(Telegram, "WEBDAV_USER", "") or "", getattr(Telegram, "WEBDAV_PASSWORD", "") or "")


def _basic_ok(request: Request) -> bool:
    user, password = _webdav_credentials()
    if not user and not password:
        return True  # Basic auth disabled
    header = request.headers.get("Authorization") or ""
    if not header.lower().startswith("basic "):
        return False
    try:
        decoded = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
        u, _, p = decoded.partition(":")
        user_ok = hmac.compare_digest(u.encode("utf-8"), user.encode("utf-8"))
        password_ok = hmac.compare_digest(p.encode("utf-8"), password.encode("utf-8"))
        return user_ok and password_ok
    except Exception:
        return False


async def _require_webdav_auth(request: Request, token: str) -> dict:
    if not _basic_ok(request):
        raise HTTPException(
            status_code=401,
            detail="WebDAV Basic auth required. Set username/password in Settings → WebDAV, or clear both fields to disable Basic auth.",
            headers={"WWW-Authenticate": 'Basic realm="Telegram-Stremio WebDAV"'},
        )
    try:
        token_data = await verify_token(token)
    except HTTPException as e:
        # Re-raise as 401 JSON-friendly (do not use admin login redirect)
        raise HTTPException(status_code=401, detail=f"Invalid API token for WebDAV: {e.detail}")
    if token_data.get("subscription_expired") or token_data.get("limit_exceeded"):
        raise HTTPException(status_code=403, detail="Token expired or limit exceeded")
    return token_data


def _can_view(node: VNode, token_data: dict) -> bool:
    return token_can_view(node.visibility, node.allowed_tokens, token_data)


async def _resolve_visible(vpath: str, token_data: dict) -> VNode:
    node = await fs.resolve(vpath)
    if node is None or not _can_view(node, token_data):
        raise HTTPException(status_code=404, detail="Not found")
    return node


async def _visible_children(vpath: str, token_data: dict) -> List[VNode]:
    return [c for c in await fs.list_dir(vpath) if _can_view(c, token_data)]


# ---------------------------------------------------------------------------
# PROPFIND helpers (absolute hrefs for maximum client compatibility)
# ---------------------------------------------------------------------------

def _href(request: Request, token: str, path: str, is_dir: bool) -> str:
    """
    Return an absolute href.
    Many Android / media WebDAV clients break on relative paths and fall back
    to port 80 even when the original URL was https://.
    """
    path = normalize_path(path)
    segments = [quote(s, safe="") for s in path.strip("/").split("/") if s]
    rel = f"/webdav/{token}/" + "/".join(segments)
    if is_dir and not rel.endswith("/"):
        rel += "/"

    #----- Prefer the panel base_url, then env BASE_URL, otherwise the request itself
    try:
        base = SettingsManager.current().base_url
    except Exception:
        base = ""
    if not base:
        base = (getattr(Telegram, "BASE_URL", None) or "").rstrip("/")
    if not base:
        base = str(request.base_url).rstrip("/")
    return urljoin(base + "/", rel.lstrip("/"))


#----- stable across restarts/rebuilds (Python hash() is randomised per process); changes only with the content
def _etag(node: VNode) -> str:
    body = hashlib.md5(node.nfo_body).hexdigest() if node.nfo_body is not None else ""
    key = f"{node.path}|{node.size}|{node.stream_id or ''}|{body}"
    return f'"{hashlib.md5(key.encode("utf-8")).hexdigest()[:16]}"'


def _http_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")


def _iso_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _prop_response(request: Request, token: str, node: VNode) -> Element:
    resp = Element(f"{{{DAV_NS}}}response")
    href = SubElement(resp, f"{{{DAV_NS}}}href")
    href.text = _href(request, token, node.path, node.is_dir)

    propstat = SubElement(resp, f"{{{DAV_NS}}}propstat")
    prop = SubElement(propstat, f"{{{DAV_NS}}}prop")

    SubElement(prop, f"{{{DAV_NS}}}displayname").text = node.name or "root"
    SubElement(prop, f"{{{DAV_NS}}}getlastmodified").text = _http_date(node.mtime)
    SubElement(prop, f"{{{DAV_NS}}}getetag").text = _etag(node)
    SubElement(prop, f"{{{DAV_NS}}}creationdate").text = _iso_date(node.mtime)

    if node.is_dir:
        rt = SubElement(prop, f"{{{DAV_NS}}}resourcetype")
        SubElement(rt, f"{{{DAV_NS}}}collection")
        SubElement(prop, f"{{{DAV_NS}}}getcontentlength").text = "0"
    else:
        SubElement(prop, f"{{{DAV_NS}}}resourcetype")
        SubElement(prop, f"{{{DAV_NS}}}getcontentlength").text = str(max(0, node.size))
        SubElement(prop, f"{{{DAV_NS}}}getcontenttype").text = node.content_type

    SubElement(propstat, f"{{{DAV_NS}}}status").text = "HTTP/1.1 200 OK"
    return resp


def _multistatus_xml(request: Request, token: str, nodes: List[VNode]) -> bytes:
    root = Element(f"{{{DAV_NS}}}multistatus")
    for node in nodes:
        root.append(_prop_response(request, token, node))
    return tostring(root, encoding="utf-8", xml_declaration=True)


# ---------------------------------------------------------------------------
# Video streaming — reuses Stremio stream_routes (single / split / zip)
# ---------------------------------------------------------------------------

async def _stream_video(request: Request, node: VNode, token: str, token_data: dict):
    if not node.stream_id:
        raise HTTPException(status_code=404, detail="No stream id for this file")

    try:
        decoded = await decode_string(node.stream_id)
    except Exception as e:
        LOGGER.warning("[WebDAV] decode stream id failed: %s", e)
        raise HTTPException(status_code=400, detail="Invalid stream id")

    sid = node.stream_id

    # Same dispatch order as stream_routes.stream_handler
    if decoded.get("global"):
        if decoded.get("zip"):
            return await sr.global_zip_media_streamer(
                request=request,
                parts_payload=decoded["parts"],
                token=token,
                token_data=token_data,
                stream_id_hash=sid,
            )
        if "parts" in decoded:
            return await sr.global_virtual_media_streamer(
                request=request,
                parts_payload=decoded["parts"],
                token=token,
                token_data=token_data,
                stream_id_hash=sid,
            )
        return await sr.global_media_streamer(
            request=request,
            chat_id=int(decoded["chat_id"]),
            msg_id=int(decoded["msg_id"]),
            token=token,
            token_data=token_data,
            stream_id_hash=sid,
        )

    if "parts" in decoded:
        if decoded.get("zip"):
            return await sr.db_zip_media_streamer(
                request=request,
                parts_payload=decoded["parts"],
                token=token,
                token_data=token_data,
                stream_id_hash=sid,
            )
        return await sr.virtual_media_streamer(
            request=request,
            parts_payload=decoded["parts"],
            token=token,
            token_data=token_data,
            stream_id_hash=sid,
        )

    msg_id = decoded.get("msg_id")
    if not msg_id:
        raise HTTPException(status_code=400, detail="Missing msg_id in stream id")
    chat_id = int(f"-100{decoded['chat_id']}")
    return await sr.media_streamer(
        request=request,
        chat_id=chat_id,
        msg_id=int(msg_id),
        token=token,
        token_data=token_data,
        stream_id_hash=sid,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.options("/webdav/{token}")
@router.options("/webdav/{token}/{path:path}")
async def webdav_options(token: str, path: str = ""):
    return Response(
        status_code=200,
        headers={
            "Allow": "OPTIONS, GET, HEAD, PROPFIND",
            "DAV": "1, 2",
            "MS-Author-Via": "DAV",
            "Accept-Ranges": "bytes",
        },
    )


@router.api_route("/webdav/{token}", methods=["PROPFIND"])
@router.api_route("/webdav/{token}/{path:path}", methods=["PROPFIND"])
async def webdav_propfind(request: Request, token: str, path: str = ""):
    token_data = await _require_webdav_auth(request, token)
    depth = request.headers.get("Depth", "1")
    vpath = normalize_path("/" + unquote(path or ""))
    node = await _resolve_visible(vpath, token_data)

    nodes: List[VNode] = [node]
    if node.is_dir and depth != "0":
        nodes.extend(await _visible_children(vpath, token_data))

    return Response(
        content=_multistatus_xml(request, token, nodes),
        status_code=207,
        media_type="application/xml; charset=utf-8",
        headers={"DAV": "1, 2"},
    )


@router.head("/webdav/{token}")
@router.head("/webdav/{token}/{path:path}")
@router.get("/webdav/{token}")
@router.get("/webdav/{token}/{path:path}")
async def webdav_get(request: Request, token: str, path: str = ""):
    token_data = await _require_webdav_auth(request, token)
    vpath = normalize_path("/" + unquote(path or ""))
    node = await _resolve_visible(vpath, token_data)

    if node.is_dir:
        children = await _visible_children(vpath, token_data)
        rows = []
        parent = normalize_path("/".join(vpath.rstrip("/").split("/")[:-1]) or "/")
        if vpath not in ("", "/"):
            parent_href = html.escape(_href(request, token, parent, True), quote=True)
            rows.append(f'<li><a href="{parent_href}">../</a></li>')
        for c in sorted(children, key=lambda n: (not n.is_dir, n.name.lower())):
            href = html.escape(_href(request, token, c.path, c.is_dir), quote=True)
            label = html.escape(c.name + ("/" if c.is_dir else ""))
            size = "" if c.is_dir else f" ({c.size} bytes)"
            rows.append(f'<li><a href="{href}">{label}</a>{size}</li>')
        title = html.escape(vpath)
        body = (
            f"<!DOCTYPE html><html><head><meta charset=utf-8><title>Index of {title}</title></head>"
            f"<body><h1>Index of {title}</h1><ul>{''.join(rows)}</ul>"
            f"<p><em>Telegram-Stremio WebDAV</em></p></body></html>"
        ).encode("utf-8")
        return Response(content=body, media_type="text/html; charset=utf-8")

    if node.nfo_body is not None:
        headers = {
            "Content-Type": node.content_type,
            "Content-Length": str(len(node.nfo_body)),
            "Accept-Ranges": "bytes",
        }
        if request.method == "HEAD":
            return Response(status_code=200, headers=headers)
        return Response(content=node.nfo_body, media_type=node.content_type, headers=headers)

    if node.kind in ("movie_video", "episode_video"):
        if request.method == "HEAD":
            return Response(
                status_code=200,
                headers={
                    "Content-Type": node.content_type,
                    "Content-Length": str(max(1, node.size)),
                    "Accept-Ranges": "bytes",
                },
            )
        return await _stream_video(request, node, token, token_data)

    raise HTTPException(status_code=404, detail="Unsupported node type")


@router.api_route(
    "/webdav/{token}",
    methods=["PUT", "DELETE", "MKCOL", "MOVE", "COPY", "LOCK", "UNLOCK", "PROPPATCH"],
)
@router.api_route(
    "/webdav/{token}/{path:path}",
    methods=["PUT", "DELETE", "MKCOL", "MOVE", "COPY", "LOCK", "UNLOCK", "PROPPATCH"],
)
async def webdav_readonly(token: str, path: str = ""):
    return Response(status_code=403, content="WebDAV is read-only")


@router.post("/webdav/{token}/refresh")
async def webdav_refresh(request: Request, token: str):
    token_data = await _require_webdav_auth(request, token)
    if not is_owner_token(token_data):
        raise HTTPException(status_code=403, detail="Only the owner can refresh the WebDAV cache")
    refreshed = await fs.refresh()
    message = "WebDAV filesystem cache refreshed" if refreshed else "WebDAV filesystem cache was refreshed recently"
    return {"status": "ok", "refreshed": refreshed, "built_at": fs.built_at, "message": message}
