package desklog

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"time"

	"github.com/gorilla/websocket"
)

// DesklogClient represents a client for communicating with the Desklog server
type DesklogClient struct {
	host     string
	httpPort int
	udpPort  int
	
	// HTTP client with timeout and panic recovery
	httpClient *http.Client
	
	// WebSocket connection management via channels
	wsCommandCh chan wsCommand
	wsStatusCh  chan wsStatus
	
	// Message handler for WebSocket
	messageHandler func(message string)
}

// wsCommand represents commands sent to the WebSocket goroutine
type wsCommand struct {
	action   string // "connect", "disconnect", "send", "status"
	message  string // for "send" action
	handler  func(message string) // for "connect" action
	response chan wsResponse
}

// wsResponse represents responses from WebSocket operations
type wsResponse struct {
	success bool
	error   error
}

// wsStatus represents the current WebSocket connection status
type wsStatus struct {
	connected bool
	conn      *websocket.Conn
}

// ClientConfig holds configuration for the Desklog client
type ClientConfig struct {
	Host         string
	HTTPPort     int
	UDPPort      int
	HTTPTimeout  time.Duration
}

// DefaultConfig returns default configuration
func DefaultConfig() *ClientConfig {
	return &ClientConfig{
		Host:        "127.0.0.1",
		HTTPPort:    3000,
		UDPPort:     3001,
		HTTPTimeout: 30 * time.Second,
	}
}

// NewClient creates a new Desklog client with the given configuration
func NewClient(config *ClientConfig) *DesklogClient {
	if config == nil {
		config = DefaultConfig()
	}
	
	client := &DesklogClient{
		host:     config.Host,
		httpPort: config.HTTPPort,
		udpPort:  config.UDPPort,
		httpClient: &http.Client{
			Timeout: config.HTTPTimeout,
		},
		wsCommandCh: make(chan wsCommand),
		wsStatusCh:  make(chan wsStatus, 1),
	}
	
	// Start WebSocket manager goroutine
	go client.webSocketManager()
	
	return client
}

// SendUDPPacket sends a UDP packet to the server
func (c *DesklogClient) SendUDPPacket(data []byte) error {
	addr := fmt.Sprintf("%s:%d", c.host, c.udpPort)
	
	conn, err := net.Dial("udp", addr)
	if err != nil {
		return fmt.Errorf("failed to connect to UDP server: %w", err)
	}
	defer conn.Close()
	
	_, err = conn.Write(data)
	if err != nil {
		return fmt.Errorf("failed to send UDP packet: %w", err)
	}
	
	return nil
}

// SetupWebSocket establishes a WebSocket connection to the server
func (c *DesklogClient) SetupWebSocket(messageHandler func(message string)) error {
	response := make(chan wsResponse)
	
	c.wsCommandCh <- wsCommand{
		action:   "connect",
		handler:  messageHandler,
		response: response,
	}
	
	resp := <-response
	return resp.error
}

// webSocketManager manages WebSocket connections via channels
func (c *DesklogClient) webSocketManager() {
	var conn *websocket.Conn
	var messageHandler func(string)
	var closeCh chan struct{}
	var readDoneCh chan struct{}
	
	defer func() {
		if r := recover(); r != nil {
			fmt.Printf("WebSocket manager panic recovered: %v\n", r)
		}
		if conn != nil {
			conn.Close()
		}
	}()
	
	for {
		select {
		case cmd := <-c.wsCommandCh:
			switch cmd.action {
			case "connect":
				// Close existing connection
				if conn != nil {
					conn.Close()
					if closeCh != nil {
						close(closeCh)
					}
					if readDoneCh != nil {
						<-readDoneCh
					}
				}
				
				// Create new connection
				wsURL := url.URL{
					Scheme: "ws",
					Host:   fmt.Sprintf("%s:%d", c.host, c.httpPort),
					Path:   "/ws",
				}
				
				newConn, _, err := websocket.DefaultDialer.Dial(wsURL.String(), nil)
				if err != nil {
					cmd.response <- wsResponse{success: false, error: fmt.Errorf("failed to connect to WebSocket: %w", err)}
					continue
				}
				
				conn = newConn
				messageHandler = cmd.handler
				closeCh = make(chan struct{})
				readDoneCh = make(chan struct{})
				
				// Start read goroutine
				go c.readWebSocketMessages(conn, messageHandler, closeCh, readDoneCh)
				
				// Update status channel
				select {
				case c.wsStatusCh <- wsStatus{connected: true, conn: conn}:
				default:
					// Status channel full, drain it first
					select {
					case <-c.wsStatusCh:
					default:
					}
					c.wsStatusCh <- wsStatus{connected: true, conn: conn}
				}
				
				cmd.response <- wsResponse{success: true, error: nil}
				
			case "disconnect":
				if conn != nil {
					conn.Close()
					if closeCh != nil {
						close(closeCh)
					}
					if readDoneCh != nil {
						<-readDoneCh
					}
					conn = nil
					messageHandler = nil
					
					// Update status channel
					select {
					case c.wsStatusCh <- wsStatus{connected: false, conn: nil}:
					default:
						select {
						case <-c.wsStatusCh:
						default:
						}
						c.wsStatusCh <- wsStatus{connected: false, conn: nil}
					}
				}
				cmd.response <- wsResponse{success: true, error: nil}
				
			case "send":
				if conn == nil {
					cmd.response <- wsResponse{success: false, error: fmt.Errorf("WebSocket connection not established")}
					continue
				}
				
				err := conn.WriteMessage(websocket.TextMessage, []byte(cmd.message))
				if err != nil {
					cmd.response <- wsResponse{success: false, error: err}
				} else {
					cmd.response <- wsResponse{success: true, error: nil}
				}
			}
		}
	}
}

// readWebSocketMessages handles incoming WebSocket messages with panic recovery
func (c *DesklogClient) readWebSocketMessages(conn *websocket.Conn, handler func(string), closeCh chan struct{}, doneCh chan struct{}) {
	defer func() {
		if r := recover(); r != nil {
			fmt.Printf("WebSocket reader panic recovered: %v\n", r)
		}
		close(doneCh)
	}()
	
	for {
		select {
		case <-closeCh:
			return
		default:
			_, message, err := conn.ReadMessage()
			if err != nil {
				if websocket.IsUnexpectedCloseError(err, websocket.CloseGoingAway, websocket.CloseAbnormalClosure) {
					fmt.Printf("WebSocket read error: %v\n", err)
				}
				return
			}
			
			if handler != nil {
				// Run message handler with panic recovery
				func() {
					defer func() {
						if r := recover(); r != nil {
							fmt.Printf("Message handler panic recovered: %v\n", r)
						}
					}()
					handler(string(message))
				}()
			}
		}
	}
}

// TeardownWebSocket closes the WebSocket connection
func (c *DesklogClient) TeardownWebSocket() error {
	response := make(chan wsResponse)
	
	c.wsCommandCh <- wsCommand{
		action:   "disconnect",
		response: response,
	}
	
	resp := <-response
	return resp.error
}

// SendWebSocketMessage sends a message through the WebSocket connection
func (c *DesklogClient) SendWebSocketMessage(message string) error {
	response := make(chan wsResponse)
	
	c.wsCommandCh <- wsCommand{
		action:   "send",
		message:  message,
		response: response,
	}
	
	resp := <-response
	return resp.error
}

// HTTPResponse represents an HTTP response with panic recovery information
type HTTPResponse struct {
	StatusCode int
	Body       []byte
	Headers    http.Header
	PanicInfo  string // Set if a panic was recovered
}

// SendHTTPMessage sends an HTTP request with panic recovery
func (c *DesklogClient) SendHTTPMessage(ctx context.Context, method, endpoint string, data interface{}) (response *HTTPResponse, err error) {
	// Panic recovery wrapper
	defer func() {
		if r := recover(); r != nil {
			panicInfo := fmt.Sprintf("HTTP request panic recovered: %v", r)
			fmt.Println(panicInfo)
			
			if response == nil {
				response = &HTTPResponse{}
			}
			response.PanicInfo = panicInfo
			
			if err == nil {
				err = fmt.Errorf("panic during HTTP request: %v", r)
			}
		}
	}()
	
	url := fmt.Sprintf("http://%s:%d%s", c.host, c.httpPort, endpoint)
	
	var body io.Reader
	if data != nil {
		jsonData, err := json.Marshal(data)
		if err != nil {
			return nil, fmt.Errorf("failed to marshal request data: %w", err)
		}
		body = bytes.NewReader(jsonData)
	}
	
	req, err := http.NewRequestWithContext(ctx, method, url, body)
	if err != nil {
		return nil, fmt.Errorf("failed to create HTTP request: %w", err)
	}
	
	if data != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("HTTP request failed: %w", err)
	}
	defer resp.Body.Close()
	
	responseBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("failed to read response body: %w", err)
	}
	
	return &HTTPResponse{
		StatusCode: resp.StatusCode,
		Body:       responseBody,
		Headers:    resp.Header,
	}, nil
}

// ReceiveHTTPMessage sends a GET request and returns the response
func (c *DesklogClient) ReceiveHTTPMessage(ctx context.Context, endpoint string) (*HTTPResponse, error) {
	return c.SendHTTPMessage(ctx, "GET", endpoint, nil)
}

// GetStatus is a convenience method to get server status
func (c *DesklogClient) GetStatus(ctx context.Context) (map[string]interface{}, error) {
	resp, err := c.ReceiveHTTPMessage(ctx, "/status")
	if err != nil {
		return nil, err
	}
	
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("unexpected status code: %d", resp.StatusCode)
	}
	
	var status map[string]interface{}
	err = json.Unmarshal(resp.Body, &status)
	if err != nil {
		return nil, fmt.Errorf("failed to unmarshal status response: %w", err)
	}
	
	return status, nil
}

// IsWebSocketConnected checks if WebSocket is currently connected
func (c *DesklogClient) IsWebSocketConnected() bool {
	select {
	case status := <-c.wsStatusCh:
		// Put status back for next check
		select {
		case c.wsStatusCh <- status:
		default:
		}
		return status.connected
	default:
		return false
	}
}

// Close cleans up all connections
func (c *DesklogClient) Close() error {
	err := c.TeardownWebSocket()
	// Close command channel to stop WebSocket manager goroutine
	close(c.wsCommandCh)
	return err
}