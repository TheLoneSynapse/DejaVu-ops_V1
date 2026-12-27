import asyncio
import logging
from typing import Awaitable, Callable, Optional
from urllib.parse import urlparse

import httpx
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp
from slack_sdk import WebClient

from ..config import settings

logger = logging.getLogger(__name__)

MAX_SLACK_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB
_ALLOWED_SLACK_HOST_SUFFIXES = (".slack.com", ".slack-files.com", ".slack-edge.com")


def _is_safe_slack_file_url(url: Optional[str]) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(host.endswith(suffix) for suffix in _ALLOWED_SLACK_HOST_SUFFIXES)


class SlackListener:
    """Async Slack Socket Mode listener with safe authenticated file downloads."""

    def __init__(
        self,
        on_message: Callable[[dict], Awaitable[None]],
        on_image: Callable[[dict], Awaitable[None]],
    ):
        self.app = AsyncApp(
            token=settings.SLACK_BOT_TOKEN,
            signing_secret=settings.SLACK_SIGNING_SECRET,
        )
        self.on_message = on_message
        self.on_image = on_image
        self.handler: Optional[AsyncSocketModeHandler] = None
        self._setup_handlers()

    async def _download_private_file(self, url: str) -> Optional[bytes]:
        if not _is_safe_slack_file_url(url):
            logger.warning("Refusing to download Slack file from untrusted URL host")
            return None
        headers = {"Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}"}
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as http:
            async with http.stream("GET", url, headers=headers) as resp:
                resp.raise_for_status()
                chunks = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_SLACK_IMAGE_BYTES:
                        logger.warning("Slack image exceeded %d byte cap; skipped", MAX_SLACK_IMAGE_BYTES)
                        return None
                    chunks.append(chunk)
                return b"".join(chunks)

    def _setup_handlers(self):
        @self.app.event("message")
        async def handle_message(event: dict, client):
            try:
                if event.get("subtype") == "bot_message":
                    return

                channel_id = event.get("channel")
                if channel_id != settings.SLACK_INCIDENT_CHANNEL:
                    return

                text = event.get("text", "")
                user = event.get("user", "unknown")
                ts = event.get("ts")

                for file_info in event.get("files", []) or []:
                    if not (file_info.get("mimetype") or "").startswith("image/"):
                        continue
                    download_url = file_info.get("url_private_download") or file_info.get("url_private")
                    if not download_url:
                        continue
                    image_data = await self._download_private_file(download_url)
                    if image_data:
                        await self.on_image(
                            {
                                "user": user,
                                "image_data": image_data,
                                "timestamp": ts,
                                "channel": channel_id,
                                "filename": file_info.get("name", "image"),
                            }
                        )

                if text:
                    await self.on_message(
                        {
                            "user": user,
                            "text": text,
                            "timestamp": ts,
                            "channel": channel_id,
                        }
                    )

            except Exception as e:
                logger.error("Error handling Slack message: %s", e)

        @self.app.event("file_shared")
        async def handle_file_shared(event: dict, client):
            try:
                channel_id = event.get("channel_id")
                if channel_id and channel_id != settings.SLACK_INCIDENT_CHANNEL:
                    return
                file_id = event.get("file_id")
                if not file_id:
                    return
                response = await client.files_info(file=file_id)
                file_info = response.get("file") or {}
                if not (file_info.get("mimetype") or "").startswith("image/"):
                    return
                download_url = file_info.get("url_private_download") or file_info.get("url_private")
                if not download_url:
                    return
                image_data = await self._download_private_file(download_url)
                if image_data:
                    await self.on_image(
                        {
                            "user": file_info.get("user", "unknown"),
                            "image_data": image_data,
                            "timestamp": file_info.get("created"),
                            "channel": channel_id,
                            "filename": file_info.get("name", "image"),
                        }
                    )
            except Exception as e:
                logger.error("Error handling file share: %s", e)

    async def start(self):
        try:
            self.handler = AsyncSocketModeHandler(self.app, settings.SLACK_APP_TOKEN)
            logger.info("Starting Slack async Socket Mode listener...")
            await self.handler.start_async()
        except Exception as e:
            logger.error("Failed to start Slack listener: %s", e)
            raise

    async def stop(self):
        if self.handler:
            await self.handler.close_async()
            logger.info("Slack listener stopped")

    async def post_warning_to_channel(self, warning_message: str, channel: str):
        try:
            client = WebClient(token=settings.SLACK_BOT_TOKEN, timeout=5, retry_handlers=[])
            await asyncio.to_thread(
                client.chat_postMessage,
                channel=channel,
                text=f"⚠️ *DejaVu Ops Warning*\n\n{warning_message}",
                unfurl_links=False,
            )
        except Exception as e:
            logger.error("Failed to post warning to Slack: %s", e)

    async def post_co_responder_to_channel(self, message: str, channel: str):
        try:
            client = WebClient(token=settings.SLACK_BOT_TOKEN, timeout=5, retry_handlers=[])
            await asyncio.to_thread(
                client.chat_postMessage,
                channel=channel,
                text=f"🧠 {message}",
                unfurl_links=False,
            )
        except Exception as e:
            logger.error("Failed to post co-responder message to Slack: %s", e)
