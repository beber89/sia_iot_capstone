from collections import deque
from contextlib import asynccontextmanager
import json
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock, Thread
from typing import Any

import paho.mqtt.client as mqtt
import zmq
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates


ZMQ_ENDPOINT = "tcp://127.0.0.1:5556"
ZMQ_CHANNEL = b"mqtt"
outbound_messages: Queue[dict[str, Any]] = Queue()
publisher_stop = Event()
publisher_thread: Thread | None = None


def publish_messages():
    context = zmq.Context.instance()
    socket = context.socket(zmq.PUB)
    socket.bind(ZMQ_ENDPOINT)
    print(f"ZeroMQ publisher listening on {ZMQ_ENDPOINT}")

    try:
        while not publisher_stop.is_set():
            try:
                message = outbound_messages.get(timeout=0.2)
            except Empty:
                continue

            socket.send_multipart(
                [ZMQ_CHANNEL, json.dumps(message, ensure_ascii=False).encode("utf-8")]
            )
    finally:
        socket.close(linger=0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global publisher_thread

    publisher_stop.clear()
    publisher_thread = Thread(target=publish_messages, daemon=True)
    publisher_thread.start()
    yield
    publisher_stop.set()
    publisher_thread.join(timeout=2)
    publisher_thread = None


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parents[2] / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parents[2] / "templates")

client: mqtt.Client | None = None
broker_address = ("localhost", 1883)
topics: set[str] = set()
messages: deque[dict[str, Any]] = deque(maxlen=100)
state_lock = Lock()


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"Connected with result code {reason_code}")
    if reason_code == 0:
        with state_lock:
            current_topics = tuple(topics)
        for topic in current_topics:
            client.subscribe(topic)


def on_message(client, userdata, message):
    payload = message.payload.decode("utf-8", errors="replace")
    print(f"Topic: {message.topic}, Message: {payload}")

    json_fields = None
    parsed_payload = None
    try:
        parsed_payload = json.loads(payload)
        if isinstance(parsed_payload, dict):
            json_fields = [
                {"label": str(label), "value": format_json_value(value)}
                for label, value in parsed_payload.items()
            ]
        elif isinstance(parsed_payload, list):
            json_fields = [
                {"label": str(index), "value": format_json_value(value)}
                for index, value in enumerate(parsed_payload)
            ]
    except json.JSONDecodeError:
        pass

    with state_lock:
        messages.appendleft(
            {"topic": message.topic, "payload": payload, "json_fields": json_fields}
        )

    outbound_messages.put(
        {
            "topic": message.topic,
            "payload": payload,
            "json": parsed_payload,
        }
    )


def format_json_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def render_connection(
    request: Request,
    connected: bool,
    ip: str,
    port: int,
    status: str,
):
    return templates.TemplateResponse(
        request=request,
        name="connection.html",
        context={
            "connected": connected,
            "ip": ip,
            "port": port,
            "status": status,
        },
    )


def render_topics(request: Request):
    with state_lock:
        current_topics = sorted(topics)
    return templates.TemplateResponse(
        request=request,
        name="topics.html",
        context={"topics": current_topics},
    )


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    ip, port = broker_address
    connected = client is not None and client.is_connected()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "connected": connected,
            "ip": ip,
            "port": port,
            "status": f"Connected to {ip}:{port}" if connected else "Not connected",
        },
    )


@app.post("/connect", response_class=HTMLResponse)
async def connect(request: Request, ip: str = Form(...), port: int = Form(...)):
    global broker_address, client

    if client is not None:
        client.disconnect()
        client.loop_stop()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(ip, port, 60)
        client.loop_start()
        broker_address = (ip, port)
        return render_connection(request, True, ip, port, f"Connected to {ip}:{port}")
    except (OSError, ValueError) as error:
        client = None
        return render_connection(
            request,
            False,
            ip,
            port,
            f"Connection failed: {error}",
        )


@app.post("/disconnect", response_class=HTMLResponse)
async def disconnect(request: Request):
    global client

    ip, port = broker_address
    if client is not None:
        client.disconnect()
        client.loop_stop()
        client = None
    return render_connection(request, False, ip, port, "Not connected")


@app.get("/topics", response_class=HTMLResponse)
async def list_topics(request: Request):
    return render_topics(request)


@app.post("/topics", response_class=HTMLResponse)
async def add_topic(request: Request, topic: str = Form(...)):
    topic = topic.strip()
    if topic:
        with state_lock:
            topics.add(topic)
        if client is not None and client.is_connected():
            client.subscribe(topic)
    return render_topics(request)


@app.delete("/topics", response_class=HTMLResponse)
async def remove_topic(request: Request, topic: str):
    with state_lock:
        topics.discard(topic)
    if client is not None and client.is_connected():
        client.unsubscribe(topic)
    return render_topics(request)


@app.get("/messages", response_class=HTMLResponse)
async def list_messages(request: Request):
    with state_lock:
        current_messages = list(messages)
    return templates.TemplateResponse(
        request=request,
        name="messages.html",
        context={"messages": current_messages},
    )
