use std::error::Error;

use axum::{
    Router,
    extract::{State, WebSocketUpgrade, ws::Message, ws::WebSocket},
    response::Response,
    routing::get,
};
use tokio::sync::broadcast;

const ZMQ_ENDPOINT: &str = "tcp://127.0.0.1:5556";
const ZMQ_CHANNEL: &[u8] = b"mqtt";
const WEBSOCKET_ADDRESS: &str = "0.0.0.0:9001";

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let (message_sender, _) = broadcast::channel::<String>(256);
    let zmq_sender = message_sender.clone();

    std::thread::spawn(move || {
        if let Err(error) = receive_zmq_messages(zmq_sender) {
            eprintln!("ZeroMQ subscriber stopped: {error}");
        }
    });

    let app = Router::new()
        .route("/ws", get(websocket_upgrade))
        .with_state(message_sender);
    let listener = tokio::net::TcpListener::bind(WEBSOCKET_ADDRESS).await?;

    println!("WebSocket server listening on ws://{WEBSOCKET_ADDRESS}/ws");
    axum::serve(listener, app).await?;
    Ok(())
}

fn receive_zmq_messages(message_sender: broadcast::Sender<String>) -> Result<(), Box<dyn Error>> {
    let context = zmq::Context::new();
    let subscriber = context.socket(zmq::SUB)?;
    subscriber.connect(ZMQ_ENDPOINT)?;
    subscriber.set_subscribe(ZMQ_CHANNEL)?;

    println!("Message center subscribed to {ZMQ_ENDPOINT}");

    loop {
        let frames = subscriber.recv_multipart(0)?;
        if frames.len() != 2 {
            eprintln!("Ignoring message with {} frames", frames.len());
            continue;
        }

        let channel = String::from_utf8_lossy(&frames[0]);
        match serde_json::from_slice::<serde_json::Value>(&frames[1]) {
            Ok(message) => {
                let message = message.to_string();
                println!("[{channel}] {message}");
                let _ = message_sender.send(message);
            }
            Err(error) => eprintln!("Invalid JSON message: {error}"),
        }
    }
}

async fn websocket_upgrade(
    websocket: WebSocketUpgrade,
    State(message_sender): State<broadcast::Sender<String>>,
) -> Response {
    websocket.on_upgrade(move |socket| handle_websocket(socket, message_sender.subscribe()))
}

async fn handle_websocket(
    mut socket: WebSocket,
    mut message_receiver: broadcast::Receiver<String>,
) {
    loop {
        tokio::select! {
            message = message_receiver.recv() => {
                match message {
                    Ok(message) => {
                        if socket.send(Message::Text(message.into())).await.is_err() {
                            break;
                        }
                    }
                    Err(broadcast::error::RecvError::Lagged(skipped)) => {
                        eprintln!("WebSocket client lagged and skipped {skipped} messages");
                    }
                    Err(broadcast::error::RecvError::Closed) => break,
                }
            }
            incoming = socket.recv() => {
                match incoming {
                    Some(Ok(Message::Close(_))) | None | Some(Err(_)) => break,
                    _ => {}
                }
            }
        }
    }
}
