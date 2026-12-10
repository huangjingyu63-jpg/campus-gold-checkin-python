# auth.py —— 登录安全：密码加盐哈希 + 签名 token
# 对应 Java 版的 PasswordUtil + JwtUtil + JwtAuthInterceptor。
# Java 版密码是无盐 MD5（同一个密码哈希永远一样，容易被彩虹表破解），
# 这里用标准库 pbkdf2_hmac 加盐慢哈希修掉这个问题，面试能讲。
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

# token 签名密钥：从环境变量读。缺省值只适合本地演示，正式部署必须设置 CHECKIN_SECRET。
SECRET = os.environ.get("CHECKIN_SECRET", "dev-secret-change-me")

TOKEN_TTL_SECONDS = 12 * 60 * 60  # token 有效期 12 小时，与原系统一致


def hash_password(password, salt=None):
    """把明文密码变成 (哈希, 盐)。盐是每人不同的随机串，和哈希一起存数据库。

    例：hash_password('admin123') → ('9f2c...', 'a1b2...')，两次调用结果不同（盐不同）。
    """
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return digest.hex(), salt


def verify_password(password, password_hash, salt):
    """校验密码：用存下来的盐重新算一遍哈希，和存的哈希比对。"""
    digest, _ = hash_password(password, salt)
    return hmac.compare_digest(digest, password_hash)


def create_token(username):
    """生成签名 token：base64(payload) + '.' + HMAC签名。

    payload 里放用户名和过期时间；签名用 SECRET 算，别人改不了 payload
    （改了签名就对不上）。这就是 JWT 的核心思想，这里用标准库手写一遍看清原理。
    """
    payload = {"u": username, "exp": int(time.time()) + TOKEN_TTL_SECONDS}
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")
    signature = hmac.new(SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{signature}"


def verify_token(token):
    """校验 token：签名对、没过期 → 返回用户名；否则返回 None。"""
    if not token or "." not in token:
        return None
    payload_b64, signature = token.rsplit(".", 1)
    expected = hmac.new(SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode("utf-8")).decode("utf-8"))
    except Exception:
        return None
    if payload.get("exp", 0) < int(time.time()):
        return None
    return payload.get("u")
