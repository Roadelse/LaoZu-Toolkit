"""QQ 官方 API 的凭证、附件下载和分片回图，沿用旧版收发协议。

< Last Update @ 2026-12-01 >

CHANGELOG
    - 2026-12-01 将旧版消息传输接入 Web 联合服务。
"""

import asyncio
import hashlib
import ipaddress
import socket
import time
from urllib.parse import quote, urljoin, urlsplit

import httpx


API = "https://api.bot.qq.com"
MAX_BYTES = 20 * 1024 * 1024
CDN_DOMAINS = ("qq.com", "qq.com.cn", "qpic.cn", "gtimg.com", "myqcloud.com")


class APIError(Exception):
    def __init__(self, status, code=None):
        self.status = status
        self.code = code
        safe_code = code if isinstance(code, (int, str)) and str(code).isdigit() else "unknown"
        super().__init__(f"QQ API HTTP {status}, code {safe_code}")


async def public_url(url, *, attachment=False):
    """限制附件和上传地址为公开的 HTTPS 服务。"""
    if url.startswith("//"):
        url = "https:" + url
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme != "https" or not host or parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("不支持的附件地址")
    if attachment and not any(host == domain or host.endswith("." + domain) for domain in CDN_DOMAINS):
        raise ValueError("附件必须来自 QQ 图片服务")
    answers = await asyncio.to_thread(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    if not answers or any(not ipaddress.ip_address(answer[4][0]).is_global for answer in answers):
        raise ValueError("不支持的网络地址")
    return url


class QQAPI:
    def __init__(self, config):
        self.config = config
        self.http = httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False)
        self._token = None
        self._expires = 0
        self._lock = asyncio.Lock()

    async def token(self):
        """获取并缓存 QQ 网关与 API 共用的访问令牌。"""
        async with self._lock:
            if self._token and time.monotonic() < self._expires:
                return self._token
            response = await self.http.post(API + "/app/getAppAccessToken", json={
                "appId": self.config.app_id, "clientSecret": self.config.app_secret,
            })
            data = self.checked(response)
            if not data.get("access_token"):
                raise APIError(response.status_code, data.get("code"))
            self._token = data["access_token"]
            self._expires = time.monotonic() + max(1, int(data["expires_in"]) - 55)
            return self._token

    @staticmethod
    def checked(response):
        try:
            data = response.json() if response.content else {}
        except ValueError:
            raise APIError(response.status_code) from None
        if not isinstance(data, dict):
            raise APIError(response.status_code)
        if not response.is_success or data.get("code") not in (None, 0):
            raise APIError(response.status_code, data.get("code"))
        return data

    async def call(self, method, path, body=None):
        """凭证失效时刷新一次，采用安全错误信息。"""
        for attempt in range(2):
            token = await self.token()
            response = await self.http.request(method, API + path, json=body, headers={
                "Authorization": "QQBot " + token, "X-Union-Appid": self.config.app_id,
            })
            if response.status_code == 401 and attempt == 0:
                self._expires = 0
                continue
            return self.checked(response)
        raise APIError(401)

    @staticmethod
    def route(scope, target):
        if scope not in ("users", "groups") or not target or len(target) > 200:
            raise ValueError("消息目标无效")
        return f"/v2/{scope}/{quote(target, safe='')}"

    async def download(self, url):
        """流式下载 QQ 原图，逐跳校验域名和体积。"""
        for _ in range(4):
            url = await public_url(url, attachment=True)
            async with self.http.stream("GET", url) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                if not response.is_success:
                    raise APIError(response.status_code)
                if int(response.headers.get("content-length", 0)) > MAX_BYTES:
                    raise ValueError("图片过大")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_BYTES:
                        raise ValueError("图片过大")
                return bytes(content)
        raise ValueError("附件重定向过多")

    async def upload(self, scope, target, data):
        """将 Web 渲染的 PNG 上传至 QQ，取得回信需要的文件信息。"""
        if len(data) > MAX_BYTES:
            raise ValueError("结果图过大")
        route = self.route(scope, target)
        prepare = await self.call("POST", route + "/upload_prepare", {
            "file_type": 1, "file_size": str(len(data)), "file_name": "layout.png",
            "md5": hashlib.md5(data).hexdigest(), "sha1": hashlib.sha1(data).hexdigest(),
            "md5_10m": hashlib.md5(data[:10002432]).hexdigest(),
        })
        upload_id = prepare["upload_id"]
        block = int(prepare["block_size"])
        parts = sorted(prepare["parts"], key=lambda part: part["index"])
        indexes = [part["index"] for part in parts]
        # QQ 返回过从 0 和从 1 开始的索引，字节位置由排序后的次序决定。
        if block <= 0 or not indexes or indexes[0] not in (0, 1):
            raise ValueError("分片上传响应无效")
        if indexes != list(range(indexes[0], indexes[0] + (len(data) + block - 1) // block)):
            raise ValueError("分片上传响应无效")
        for offset, part in enumerate(parts):
            chunk = data[offset * block:(offset + 1) * block]
            url = await public_url(part["presigned_url"])
            for attempt in range(3):
                response = await self.http.put(url, content=chunk)
                if response.is_success:
                    break
                if attempt == 2:
                    raise APIError(response.status_code)
                await asyncio.sleep(1)
            await self.call("POST", route + "/upload_part_finish", {
                "upload_id": upload_id, "part_index": part["index"], "block_size": str(len(chunk)),
                "md5": hashlib.md5(chunk).hexdigest(),
            })
        result = await self.call("POST", route + "/files", {
            "file_type": 1, "srv_send_msg": False, "file_name": "layout.png", "upload_id": upload_id,
        })
        return result["file_info"]

    async def reply(self, scope, target, msg_id, *, sequence, file_info=None, text=None):
        """使用收到的消息标识在原会话中被动回复。"""
        body = {"msg_id": msg_id, "msg_seq": sequence, "msg_type": 7 if file_info else 0}
        if file_info:
            body["media"] = {"file_info": file_info}
        else:
            body["content"] = text
        return await self.call("POST", self.route(scope, target) + "/messages", body)
