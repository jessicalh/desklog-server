use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use reqwest::Client;
use serde::{Deserialize, Serialize};
use thiserror::Error;
use tokio::net::UdpSocket;
use tokio::sync::{mpsc, Mutex};
use tokio_tungstenite::{connect_async, tungstenite::Message, WebSocketStream, MaybeTlsStream};
use url::Url;

#[derive(Error, Debug)]
pub enum DesklogError {
    #[error("UDP error: {0}")]
    Udp(#[from] std::io::Error),
    #[error("WebSocket error: {0}")]
    WebSocket(#[from] tokio_tungstenite::tungstenite::Error),
    #[error("HTTP error: {0}")]
    Http(#[from] reqwest::Error),
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("URL parse error: {0}")]
    UrlParse(#[from] url::ParseError),
    #[error("Connection not established")]
    NotConnected,
    #[error("Send channel closed")]
    SendChannelClosed,
}

pub type Result<T> = std::result::Result<T, DesklogError>;

pub struct DesklogClient {
    host: String,
    http_port: u16,
    udp_port: u16,
    http_client: Client,
    websocket: Arc<Mutex<Option<WebSocketConnection>>>,
}

struct WebSocketConnection {
    sender: mpsc::UnboundedSender<Message>,
    shutdown_tx: mpsc::UnboundedSender<()>,
}

impl DesklogClient {
    pub fn new(host: impl Into<String>, http_port: u16, udp_port: u16) -> Self {
        let http_client = Client::builder()
            .timeout(Duration::from_secs(30))
            .build()
            .expect("Failed to create HTTP client");

        Self {
            host: host.into(),
            http_port,
            udp_port,
            http_client,
            websocket: Arc::new(Mutex::new(None)),
        }
    }

    pub fn default() -> Self {
        Self::new("127.0.0.1", 3000, 3001)
    }

    pub async fn send_udp_packet(&self, data: &[u8]) -> Result<()> {
        let socket = UdpSocket::bind("0.0.0.0:0").await?;
        let addr = format!("{}:{}", self.host, self.udp_port);
        socket.send_to(data, &addr).await?;
        Ok(())
    }

    pub async fn setup_websocket<F>(&self, mut on_message: F) -> Result<()>
    where
        F: FnMut(String) + Send + 'static,
    {
        // Close existing connection if any
        self.teardown_websocket().await?;

        let ws_url = format!("ws://{}:{}/ws", self.host, self.http_port);
        let url = Url::parse(&ws_url)?;
        
        let (ws_stream, _) = connect_async(url).await?;
        let (mut write, mut read) = ws_stream.split();

        let (message_tx, mut message_rx) = mpsc::unbounded_channel::<Message>();
        let (shutdown_tx, mut shutdown_rx) = mpsc::unbounded_channel::<()>();

        // Store connection info
        {
            let mut websocket = self.websocket.lock().await;
            *websocket = Some(WebSocketConnection {
                sender: message_tx,
                shutdown_tx,
            });
        }

        // Spawn write task
        let write_handle = tokio::spawn(async move {
            loop {
                tokio::select! {
                    message = message_rx.recv() => {
                        match message {
                            Some(msg) => {
                                if let Err(e) = write.send(msg).await {
                                    eprintln!("WebSocket write error: {}", e);
                                    break;
                                }
                            }
                            None => break,
                        }
                    }
                    _ = shutdown_rx.recv() => {
                        break;
                    }
                }
            }
        });

        // Spawn read task
        let read_handle = tokio::spawn(async move {
            while let Some(message) = read.next().await {
                match message {
                    Ok(Message::Text(text)) => {
                        on_message(text);
                    }
                    Ok(Message::Binary(data)) => {
                        if let Ok(text) = String::from_utf8(data) {
                            on_message(text);
                        }
                    }
                    Ok(Message::Close(_)) => {
                        break;
                    }
                    Err(e) => {
                        eprintln!("WebSocket read error: {}", e);
                        break;
                    }
                    _ => {}
                }
            }
        });

        // Spawn cleanup task
        tokio::spawn(async move {
            let _ = tokio::join!(write_handle, read_handle);
        });

        Ok(())
    }

    pub async fn teardown_websocket(&self) -> Result<()> {
        let mut websocket = self.websocket.lock().await;
        if let Some(connection) = websocket.take() {
            let _ = connection.shutdown_tx.send(());
            // Give it a moment to clean up
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        Ok(())
    }

    pub async fn send_websocket_message(&self, message: &str) -> Result<()> {
        let websocket = self.websocket.lock().await;
        if let Some(connection) = websocket.as_ref() {
            connection
                .sender
                .send(Message::Text(message.to_string()))
                .map_err(|_| DesklogError::SendChannelClosed)?;
            Ok(())
        } else {
            Err(DesklogError::NotConnected)
        }
    }

    pub async fn send_http_message<T: Serialize>(
        &self,
        endpoint: &str,
        method: HttpMethod,
        data: Option<&T>,
    ) -> Result<reqwest::Response> {
        let url = format!("http://{}:{}{}", self.host, self.http_port, endpoint);
        
        let request = match method {
            HttpMethod::Get => self.http_client.get(&url),
            HttpMethod::Post => {
                let mut req = self.http_client.post(&url);
                if let Some(data) = data {
                    req = req.json(data);
                }
                req
            }
            HttpMethod::Put => {
                let mut req = self.http_client.put(&url);
                if let Some(data) = data {
                    req = req.json(data);
                }
                req
            }
            HttpMethod::Delete => self.http_client.delete(&url),
        };

        let response = request.send().await?;
        Ok(response)
    }

    pub async fn receive_http_message<T: for<'de> Deserialize<'de>>(
        &self,
        endpoint: &str,
    ) -> Result<T> {
        let response = self.send_http_message::<()>(endpoint, HttpMethod::Get, None).await?;
        let data = response.json::<T>().await?;
        Ok(data)
    }

    pub async fn receive_http_message_text(&self, endpoint: &str) -> Result<String> {
        let response = self.send_http_message::<()>(endpoint, HttpMethod::Get, None).await?;
        let text = response.text().await?;
        Ok(text)
    }

    pub async fn get_status(&self) -> Result<HashMap<String, serde_json::Value>> {
        self.receive_http_message("/status").await
    }
}

#[derive(Debug, Clone)]
pub enum HttpMethod {
    Get,
    Post,
    Put,
    Delete,
}

impl Drop for DesklogClient {
    fn drop(&mut self) {
        // Note: async drop is not stable yet, so we can't properly clean up
        // the WebSocket connection here. Users should call teardown_websocket()
        // manually before dropping the client.
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn test_client_creation() {
        let client = DesklogClient::default();
        assert_eq!(client.host, "127.0.0.1");
        assert_eq!(client.http_port, 3000);
        assert_eq!(client.udp_port, 3001);
    }

    #[tokio::test]
    async fn test_websocket_setup_teardown() {
        let client = DesklogClient::default();
        
        // This will fail without a running server, but tests the basic flow
        let result = client.setup_websocket(|_msg| {}).await;
        // Expected to fail without server
        assert!(result.is_err());
        
        // Teardown should always succeed
        let result = client.teardown_websocket().await;
        assert!(result.is_ok());
    }
}