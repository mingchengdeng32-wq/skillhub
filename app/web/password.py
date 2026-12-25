"""管理密码散列：标准库 PBKDF2-HMAC-SHA256，零外部依赖"""
import hashlib
import hmac
import os

# 迭代次数：10 万，兼顾安全性与校验耗时
_ITERATIONS = 100_000


def hash_password(raw: str) -> str:
    """对明文密码做加盐 PBKDF2 散列，返回 "salt_hex:hash_hex" 格式"""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", raw.encode(), salt, _ITERATIONS)
    return f"{salt.hex()}:{digest.hex()}"


def verify(raw: str, stored: str) -> bool:
    """校验明文与存储散列是否匹配；格式非法返回 False 不抛异常"""
    try:
        salt_hex, hash_hex = stored.split(":")
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", raw.encode(), salt, _ITERATIONS)
    return hmac.compare_digest(digest, expected)
