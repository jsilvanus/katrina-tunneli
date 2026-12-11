# NOTE: The Tunnus discovery client in this file is used by simple-event-funnel (SiEvE).
# A copy lives in riksunsrk-side tunnus-packages (python/tunnus-discovery). If a Python
# discovery client is ever published upstream, configure SiEvE to use that package
# instead of this module. Until then this file stays as is.
import os
import base64
import asyncio
import logging
from typing import Any, Callable, Coroutine, Dict, Optional

import httpx

logger = logging.getLogger("simple-event-funnel.discovery")


class TunnusDiscoveryClient:
    """
    Active Tunnus Service Discovery client (mirrors @tunnus/discovery):
    - PUT {tunnus_url}/api/v1/discovery/services/{service_id}
    - POST {tunnus_url}/api/v1/discovery/services/{service_id}/heartbeat
    - DELETE {tunnus_url}/api/v1/discovery/services/{service_id} on shutdown
    """

    def __init__(
        self,
        service_id: str = "simple-event-funnel",
        heartbeat_interval_sec: int = 60,
        retry_interval_sec: int = 10,
        max_retry_interval_sec: int = 60,
    ):
        self.service_id = service_id
        self.heartbeat_interval_sec = max(5, heartbeat_interval_sec)
        self.retry_interval_sec = max(1, retry_interval_sec)
        self.max_retry_interval_sec = max(self.retry_interval_sec, max_retry_interval_sec)
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._registered = False
        self._payload_builder: Optional[Callable[[], Coroutine[Any, Any, Dict[str, Any]]]] = None

    @staticmethod
    def _resolve_config() -> Optional[Dict[str, str]]:
        # DISCOVERY_ENABLED=false turns off the Tunnus registration without removing the client secrets.
        if os.getenv("DISCOVERY_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
            return None
        client_id = os.getenv("TUNNUS_CLIENT_ID", "").strip()
        client_secret = os.getenv("TUNNUS_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            return None
        tunnus_url = (
            os.getenv("TUNNUS_ISSUER_URL", os.getenv("TUNNUS_ISSUER", "https://tunnus.riihimaenseurakunta.fi"))
            .strip()
            .rstrip("/")
        )
        return {
            "tunnus_url": tunnus_url,
            "client_id": client_id,
            "client_secret": client_secret,
        }

    @staticmethod
    def _basic_auth_header(client_id: str, client_secret: str) -> str:
        raw = f"{client_id}:{client_secret}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    @property
    def is_registered(self) -> bool:
        return self._registered

    async def register_once(self, payload: Dict[str, Any]) -> bool:
        cfg = self._resolve_config()
        if not cfg:
            return False

        endpoint = f"{cfg['tunnus_url']}/api/v1/discovery/services/{self.service_id}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": self._basic_auth_header(cfg["client_id"], cfg["client_secret"]),
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.put(endpoint, json=payload, headers=headers)
            res.raise_for_status()
        self._registered = True
        logger.info("Registered service '%s' with Tunnus discovery at %s", self.service_id, cfg["tunnus_url"])
        return True

    async def send_heartbeat(self) -> bool:
        cfg = self._resolve_config()
        if not cfg:
            return False

        endpoint = f"{cfg['tunnus_url']}/api/v1/discovery/services/{self.service_id}/heartbeat"
        headers = {
            "Authorization": self._basic_auth_header(cfg["client_id"], cfg["client_secret"]),
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.post(endpoint, headers=headers)
            res.raise_for_status()
        return True

    async def deregister(self) -> bool:
        cfg = self._resolve_config()
        if not cfg or not self._registered:
            return False

        endpoint = f"{cfg['tunnus_url']}/api/v1/discovery/services/{self.service_id}"
        headers = {
            "Authorization": self._basic_auth_header(cfg["client_id"], cfg["client_secret"]),
        }
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.delete(endpoint, headers=headers)
                self._registered = False
                return res.status_code in (200, 204, 404)
        except Exception as exc:
            logger.warning("Failed to deregister '%s' from Tunnus discovery: %s", self.service_id, exc)
            return False

    async def refresh(self) -> None:
        """Re-registers with updated metadata (e.g. after tenant CRUD in /admin)."""
        if not self._payload_builder or not self._resolve_config():
            return
        try:
            payload = await self._payload_builder()
            await self.register_once(payload)
        except Exception as exc:
            logger.warning("Failed to refresh Tunnus discovery metadata: %s", exc)

    async def _loop(self) -> None:
        retry_delay = self.retry_interval_sec
        while not self._stop_event.is_set():
            try:
                if not self._registered and self._payload_builder:
                    payload = await self._payload_builder()
                    await self.register_once(payload)
                elif self._registered:
                    await self.send_heartbeat()
                retry_delay = self.retry_interval_sec
                wait_for = self.heartbeat_interval_sec
            except Exception as exc:
                self._registered = False
                logger.warning("Tunnus discovery sync error (retrying in %ss): %s", retry_delay, exc)
                wait_for = retry_delay
                retry_delay = min(self.max_retry_interval_sec, retry_delay * 2)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait_for)
            except asyncio.TimeoutError:
                continue

    def start(self, payload_builder: Callable[[], Coroutine[Any, Any, Dict[str, Any]]]) -> None:
        self._payload_builder = payload_builder
        if not self._resolve_config():
            logger.info("TUNNUS_CLIENT_ID/SECRET not set; skipping active Tunnus discovery registration.")
            return
        if self._task and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.deregister()


discovery_client = TunnusDiscoveryClient()
