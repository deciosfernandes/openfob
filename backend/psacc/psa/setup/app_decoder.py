#!/usr/bin/env python3
import json
import logging
from dataclasses import dataclass

import requests

from psacc.psa.constants import BRAND
from psacc.psa.setup.apk_parser import ApkParser
from psacc.psa.setup.github import urlretrieve_from_github
from psacc.psa.setup.paths import apk_dir, cert_paths

logger = logging.getLogger(__name__)

GITHUB_USER = "flobz"
GITHUB_REPO = "psa_apk"
TIMEOUT_IN_S = 30


def get_content_from_apk(filename: str, country_code: str) -> ApkParser:
    local = urlretrieve_from_github(GITHUB_USER, GITHUB_REPO, "", filename, dest_dir=apk_dir())
    apk_parser = ApkParser(str(local), country_code)
    apk_parser.retrieve_content_from_apk()
    return apk_parser


@dataclass(frozen=True)
class AppCredentials:
    """What the login needs from the brand app and the PSA account, before any OAuth token exists."""

    client_id: str
    client_secret: str
    realm: str
    brand: str
    country_code: str
    customer_id: str
    user_vehicles: list[dict]  # raw "vehicles" of the user-info answer (for labels)


def fetch_app_credentials(package_name: str, email: str, password: str, country_code: str) -> AppCredentials:
    """Client id/secret from the brand APK (APK and client certificate saved under the data dir), the brand id
    login, then the user info (customer id, the account's vehicles). Errors carry HTTP status and type only."""
    filename = package_name.split(".")[-1] + ".apk"
    apk_parser = get_content_from_apk(filename, country_code)
    token = _brand_id_token(apk_parser, email, password)
    user_info = _fetch_user_info(package_name, apk_parser.culture, apk_parser.version, apk_parser.site_code, token)
    brand = BRAND[package_name]
    vehicles = user_info.get("vehicles")
    return AppCredentials(client_id=apk_parser.client_id, client_secret=apk_parser.client_secret,
                          realm=brand["realm"], brand=brand["brand_code"], country_code=country_code,
                          customer_id=brand["brand_code"] + "-" + user_info["id"],
                          user_vehicles=[v for v in vehicles if isinstance(v, dict)] if isinstance(vehicles, list)
                          else [])


def _brand_id_token(apk_parser: ApkParser, client_email: str, client_password: str) -> str:
    res = None
    try:
        res = requests.post(apk_parser.host_brandid_prod + "/GetAccessToken",
                            headers={
                                "Connection": "Keep-Alive",
                                "Content-Type": "application/json",
                                "User-Agent": "okhttp/2.3.0"
                            },
                            params={"jsonRequest": json.dumps(
                                {"siteCode": apk_parser.site_code, "culture": "fr-FR", "action": "authenticate",
                                 "fields": {"USR_EMAIL": {"value": client_email},
                                            "USR_PASSWORD": {"value": client_password}}
                                 }
                            )},
                            timeout=TIMEOUT_IN_S
                            )
        data = res.json()
        if token := data.get("accessToken"):
            return token
        if token := data.get("token"):
            return token
        raise ConnectionError(f"No access token in response (HTTP {res.status_code})")
    except ConnectionError as e:
        raise e
    except Exception as ex:
        # never the response body: it can carry personal data or tokens
        msg = f"brand id login failed: HTTP {getattr(res, 'status_code', None)} ({type(ex).__name__})"
        logger.error(msg)
        raise ConnectionError(msg) from None


def _fetch_user_info(package_name: str, culture: str, version: str, site_code: str, token: str) -> dict:
    res2 = None
    try:
        res2 = requests.post(
            f"https://mw-{BRAND[package_name]['brand_code'].lower()}-m2c.mym.awsmpsa.com/api/v1/user",
            params={
                "culture": culture,
                "width": 1080,
                "version": version
            },
            data=json.dumps({"site_code": site_code, "ticket": token}),
            headers={
                "Connection": "Keep-Alive",
                "Content-Type": "application/json;charset=UTF-8",
                "Source-Agent": "App-Android",
                "Token": token,
                "User-Agent": "okhttp/4.8.0",
                "Version": version
            },
            cert=cert_paths(),
            timeout=TIMEOUT_IN_S
        )

        res_dict = res2.json()["success"]
    except Exception as ex:
        # never the response body: it is the user's profile
        msg = f"user info request failed: HTTP {getattr(res2, 'status_code', None)} ({type(ex).__name__})"
        logger.error(msg)
        raise ConnectionError(msg) from None
    return res_dict
