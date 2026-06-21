"""Local WebSocket relay for MCMOT backend and Cesium frontend."""

import asyncio
import base64
import hashlib
import json
import os
import struct
import time

from src.config import WEBSOCKET_CONFIG


MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WebSocketRelay:
    def __init__(self):
        self.host = WEBSOCKET_CONFIG.get("relay_host", "localhost")
        self.port = int(WEBSOCKET_CONFIG.get("relay_port", 8000))
        self.path = WEBSOCKET_CONFIG.get("relay_path", "/ws")
        self.clients = set()
        self.project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.log_dir = os.path.join(self.project_root, "logs")
        self.camera_message_log = os.path.join(self.log_dir, "camera_view_messages.jsonl")

    async def start(self):
        server = await asyncio.start_server(self.handle_client, self.host, self.port)
        addresses = ", ".join(str(sock.getsockname()) for sock in server.sockets or [])
        print(f"[WebSocket中转服务] 已启动：{addresses}{self.path}", flush=True)
        async with server:
            await server.serve_forever()

    async def handle_client(self, reader, writer):
        peer = writer.get_extra_info("peername")
        try:
            path = await self.handshake(reader, writer)
            if path != self.path:
                print(f"[WebSocket中转服务] 拒绝连接路径：{path}", flush=True)
                writer.close()
                await writer.wait_closed()
                return

            self.clients.add(writer)
            print(f"[WebSocket中转服务] 客户端已连接：{peer}", flush=True)
            while True:
                message = await self.read_text_frame(reader)
                if message is None:
                    break
                self.save_camera_message_if_needed(message)
                await self.broadcast(message, exclude=None)
        except asyncio.IncompleteReadError:
            pass
        except ConnectionError:
            pass
        except Exception as exc:
            print(f"[WebSocket中转服务] 客户端处理失败：{exc}", flush=True)
        finally:
            self.clients.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            print(f"[WebSocket中转服务] 客户端已断开：{peer}", flush=True)

    async def handshake(self, reader, writer):
        raw_header = await reader.readuntil(b"\r\n\r\n")
        header_text = raw_header.decode("utf-8", errors="replace")
        lines = header_text.split("\r\n")
        request_line = lines[0].split()
        path = request_line[1] if len(request_line) >= 2 else "/"

        headers = {}
        for line in lines[1:]:
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()

        websocket_key = headers.get("sec-websocket-key")
        if not websocket_key:
            raise ConnectionError("缺少 Sec-WebSocket-Key")

        accept_key = base64.b64encode(
            hashlib.sha1((websocket_key + MAGIC_GUID).encode("ascii")).digest()
        ).decode("ascii")
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_key}\r\n"
            "\r\n"
        )
        writer.write(response.encode("ascii"))
        await writer.drain()
        return path

    async def read_text_frame(self, reader):
        first_two = await reader.readexactly(2)
        first_byte, second_byte = first_two
        opcode = first_byte & 0x0F
        masked = bool(second_byte & 0x80)
        payload_length = second_byte & 0x7F

        if payload_length == 126:
            payload_length = struct.unpack("!H", await reader.readexactly(2))[0]
        elif payload_length == 127:
            payload_length = struct.unpack("!Q", await reader.readexactly(8))[0]

        mask_key = await reader.readexactly(4) if masked else b""
        payload = await reader.readexactly(payload_length) if payload_length else b""

        if masked:
            payload = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(payload))

        if opcode == 0x8:
            return None
        if opcode == 0x9:
            return ""
        if opcode != 0x1:
            return ""
        return payload.decode("utf-8", errors="replace")

    @staticmethod
    def build_text_frame(message):
        payload = message.encode("utf-8")
        length = len(payload)
        if length < 126:
            header = bytes([0x81, length])
        elif length < 65536:
            header = bytes([0x81, 126]) + struct.pack("!H", length)
        else:
            header = bytes([0x81, 127]) + struct.pack("!Q", length)
        return header + payload

    async def broadcast(self, message, exclude=None):
        if not message:
            return

        frame = self.build_text_frame(message)
        disconnected = []
        for client in list(self.clients):
            if client is exclude:
                continue
            try:
                client.write(frame)
                await client.drain()
            except Exception:
                disconnected.append(client)

        for client in disconnected:
            self.clients.discard(client)

    def save_camera_message_if_needed(self, message):
        try:
            payload = json.loads(message)
        except Exception:
            return

        message_type = payload.get("type")
        if message_type not in {"view_screenshot", "camera_position", "camera_params", "camera_info"}:
            return

        os.makedirs(self.log_dir, exist_ok=True)
        payload.setdefault("received_at", time.time())
        with open(self.camera_message_log, "a", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False) + "\n")
        print(f"[WebSocket中转服务] 已保存前端相机参数消息：{message_type}", flush=True)


def main():
    relay = WebSocketRelay()
    try:
        asyncio.run(relay.start())
    except OSError as exc:
        print(f"[WebSocket中转服务] 启动失败，端口可能已被占用：{exc}", flush=True)
    except KeyboardInterrupt:
        print("[WebSocket中转服务] 收到中断信号，正在停止", flush=True)


if __name__ == "__main__":
    main()
