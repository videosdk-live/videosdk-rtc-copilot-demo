"""VideoSDK participant tokens, signed here so the secret never reaches a browser."""

import time

import jwt

import config


def create_token(ttl_s: int = 2 * 60 * 60) -> str:
    if not (config.VIDEOSDK_API_KEY and config.VIDEOSDK_SECRET_KEY):
        raise RuntimeError("VIDEOSDK_API_KEY and VIDEOSDK_SECRET_KEY must be set in .env")
    now = int(time.time())
    payload = {
        "apikey": config.VIDEOSDK_API_KEY,
        "permissions": ["allow_join", "allow_mod"],
        "version": 2,
        "iat": now,
        "exp": now + ttl_s,
    }
    return jwt.encode(payload, config.VIDEOSDK_SECRET_KEY, algorithm="HS256")
