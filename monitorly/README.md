# Monitorly

Monitorly subscribes to MQTT topics, displays incoming messages in a web UI,
and publishes them to a local ZeroMQ channel for other processes.

## Run the web application

```bash
rye run uvicorn monitorly:app --reload
```

Or for production

```bash
uvicorn monitorly:app --host 127.0.0.1 --port 8000 \
  >> /var/log/monitorly/monitorly.log 2>&1
```

The Python application binds a ZeroMQ publisher to
`tcp://127.0.0.1:5556` and publishes on the `mqtt` channel.

## Connect to the message center

In another terminal:

```bash
cd message_center
cargo run
```

The Rust service subscribes to the `mqtt` channel, prints each message, and
broadcasts it to every connected WebSocket client. It listens on all network
interfaces at:

```text
ws://<monitorly-machine-ip>:9001/ws
```

For example, a browser on another machine can connect with:

```javascript
const socket = new WebSocket("ws://10.10.10.3:9001/ws");
socket.onmessage = (event) => console.log(JSON.parse(event.data));
```

Allow incoming TCP port `9001` through the host firewall if necessary.

Messages use this JSON structure:

```json
{
  "topic": "place/roof",
  "payload": "{\"temperature\": 24.1}",
  "json": {"temperature": 24.1}
}
```

The `json` value is `null` when the MQTT payload is not valid JSON.

The expected output when running `node examples/index.js`

```
Connected
{
  json: { pressure: 40, temperature: 55 },
  payload: '{"temperature": 55, "pressure": 40}',
  topic: 'place/basement'
}
{
  json: { pressure: 41.40733102106134, temperature: 40.489986458872295 },
  payload: '{"temperature": 40.489986458872295, "pressure": 41.40733102106134}',
  topic: 'place/roof'
}
{
  json: { pressure: 40, temperature: 55 },
  payload: '{"temperature": 55, "pressure": 40}',
  topic: 'place/basement'
}
{
  json: { pressure: 41.40733102106134, temperature: 40.489986458872295 },
  payload: '{"temperature": 40.489986458872295, "pressure": 41.40733102106134}',
  topic: 'place/roof'
}

```

Note: Node version should be 22+ to support websocket without installing any dependency
