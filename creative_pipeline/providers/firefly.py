"""Adobe Firefly Services (Firefly Image API v3).

Firefly API access is provisioned to enterprise organizations through the Adobe
Developer Console (OAuth server-to-server credentials). This adapter follows the
documented flow but could not be exercised end to end without enterprise credentials;
see README "Limitations".

Flow:
  1. POST https://ims-na1.adobelogin.com/ims/token/v3 (client_credentials) -> access token
  2. POST https://firefly-api.adobe.io/v3/images/generate -> presigned image URL
  3. GET the presigned URL -> image bytes
"""
from __future__ import annotations

import os
import time

import requests

from .base import ImageProvider, normalize_png

IMS_URL = "https://ims-na1.adobelogin.com/ims/token/v3"
GENERATE_URL = "https://firefly-api.adobe.io/v3/images/generate"
DEFAULT_SCOPES = "openid,AdobeID,session,additional_info,read_organizations,firefly_api,ff_apis"


class FireflyProvider(ImageProvider):
    name = "firefly"
    est_cost_per_image = 0.0  # contract-priced; leave at 0 in the estimate

    def __init__(self):
        self.client_id = os.environ["FIREFLY_CLIENT_ID"]
        self.client_secret = os.environ["FIREFLY_CLIENT_SECRET"]
        self.scopes = os.getenv("FIREFLY_SCOPES", DEFAULT_SCOPES)
        self._token: str | None = None
        self._token_expiry = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        r = requests.post(
            IMS_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": self.scopes,
            },
            timeout=30,
        )
        r.raise_for_status()
        body = r.json()
        self._token = body["access_token"]
        self._token_expiry = time.time() + int(body.get("expires_in", 86400))
        return self._token

    def generate(self, prompt: str, width: int = 2048, height: int = 2048) -> bytes:
        headers = {
            "Authorization": f"Bearer {self._access_token()}",
            "x-api-key": self.client_id,
            "Content-Type": "application/json",
        }
        payload = {
            "prompt": prompt,
            "numVariations": 1,
            "contentClass": "photo",
            "size": {"width": 2048, "height": 2048},
        }
        r = requests.post(GENERATE_URL, json=payload, headers=headers, timeout=120)
        r.raise_for_status()
        url = r.json()["outputs"][0]["image"]["url"]
        img = requests.get(url, timeout=120)
        img.raise_for_status()
        return normalize_png(img.content)
